"""平台基础能力 - API 路由。

包含：
- 登录（简化 token）
- 用户管理（创建/编辑/禁用）

无角色概念，每个用户直接维护 menu_permissions JSON。
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.logging_config import get_logger

from .models import User

router = APIRouter()
logger = get_logger("platform")
TOKEN_TTL_HOURS = 12
_TOKENS: dict[str, dict[str, Any]] = {}

# 默认 admin 菜单权限
_DEFAULT_ADMIN_PERMS = {
    "design": True,
    "quotation": True,
    "order": True,
    "production_plan": True,
    "production_report": True,
    "equipment": True,
    "maintenance_execution": True,
    "system": True,
}


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class UserCreateRequest(BaseModel):
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=6)
    display_name: str | None = None
    menu_permissions: dict | None = None
    email: str | None = None
    phone: str | None = None
    department: str | None = None
    team: str | None = None
    job_title: str | None = None
    remark: str | None = None
    status: str = "active"


class UserUpdateRequest(BaseModel):
    display_name: str | None = None
    menu_permissions: dict | None = None
    email: str | None = None
    phone: str | None = None
    department: str | None = None
    team: str | None = None
    job_title: str | None = None
    remark: str | None = None
    status: str | None = None
    password: str | None = Field(default=None, min_length=6)


def _hash_password(plain: str) -> str:
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


def _new_token(username: str) -> str:
    token = secrets.token_urlsafe(32)
    _TOKENS[token] = {
        "username": username,
        "expires_at": datetime.utcnow() + timedelta(hours=TOKEN_TTL_HOURS),
    }
    return token


async def _verify_token(
    authorization: str | None = Header(default=None, alias="Authorization"),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """认证依赖：校验 token 有效性并返回当前用户的身份上下文。

    返回结构（所有受保护接口都通过 Depends 拿到）：
        {
            "username":   str,        # 登录名
            "team":       str | None, # 所属班组 code（如 "bending-1"）；None = 管理员/计划员
            "department": str | None, # 所属部门
            "is_admin":   bool,       # True 表示无班组归属，可看全部数据
        }

    身份字段每次请求都从 DB 重新拉取，确保管理员调整 team 归属或禁用账号后能立即生效，
    避免"在 token 缓存里冻结身份"导致的越权风险。
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="缺少认证令牌")
    token = authorization.removeprefix("Bearer ").strip()
    payload = _TOKENS.get(token)
    if not payload:
        raise HTTPException(status_code=401, detail="无效认证令牌")
    if payload["expires_at"] < datetime.utcnow():
        _TOKENS.pop(token, None)
        raise HTTPException(status_code=401, detail="认证令牌已过期")

    user = (
        await db.execute(select(User).where(User.username == payload["username"]))
    ).scalar_one_or_none()
    if not user or user.status == "disabled":
        _TOKENS.pop(token, None)
        raise HTTPException(status_code=401, detail="账号无效或已被禁用，请重新登录")

    return {
        "username": user.username,
        "team": user.team or None,
        "department": user.department,
        "is_admin": not bool(user.team),
    }


async def _ensure_default_admin(db: AsyncSession) -> None:
    """确保默认管理员用户存在。"""
    admin_user = (
        await db.execute(select(User).where(User.username == "admin"))
    ).scalar_one_or_none()
    if not admin_user:
        db.add(
            User(
                username="admin",
                display_name="系统管理员",
                password_hash=_hash_password("admin123"),
                menu_permissions=_DEFAULT_ADMIN_PERMS.copy(),
                status="active",
            )
        )
        await db.flush()
        return

    # 兼容既有部署：新增模块后，历史 admin 用户的 menu_permissions
    # 不会自动包含新菜单，导致首页卡片被前端权限逻辑隐藏。
    current_perms = admin_user.menu_permissions or {}
    merged_perms = {**_DEFAULT_ADMIN_PERMS, **current_perms}
    if merged_perms != current_perms:
        admin_user.menu_permissions = merged_perms
        await db.flush()


@router.get("/info", summary="平台能力信息")
async def platform_info():
    """返回平台基础能力的简要描述（供前端菜单自检）。"""
    return {
        "success": True,
        "capabilities": [
            {"code": "user", "name": "用户管理"},
            {"code": "basic_data", "name": "基础数据（物料/费率）"},
        ],
    }


@router.get("/me", summary="获取当前登录用户信息")
async def current_user(
    token_payload: dict = Depends(_verify_token),
    db: AsyncSession = Depends(get_db),
):
    """返回当前用户的最新信息（含权限），用于前端缓存刷新和账号状态校验。"""
    # 首页每次加载都会调用 /me 刷新权限；在这里也执行一次默认 admin
    # 权限补齐，避免用户必须退出重新登录后才能看到新增菜单。
    if token_payload.get("username") == "admin":
        await _ensure_default_admin(db)

    user = (
        await db.execute(select(User).where(User.username == token_payload["username"]))
    ).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=401, detail="用户不存在，请重新登录")
    if user.status == "disabled":
        raise HTTPException(status_code=403, detail="账号已禁用，请重新登录")
    return {
        "success": True,
        "user": {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "menu_permissions": user.menu_permissions or {},
            "email": user.email,
            "phone": user.phone,
            "department": user.department,
            "team": user.team,
            "job_title": user.job_title,
            "status": user.status,
            "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        },
    }


@router.post("/auth/login", summary="账号登录")
async def login(request: LoginRequest, db: AsyncSession = Depends(get_db)):
    await _ensure_default_admin(db)
    user = (
        await db.execute(select(User).where(User.username == request.username))
    ).scalar_one_or_none()
    if not user:
        logger.warning(
            "登录失败：用户不存在",
            extra={"details": {"username": request.username}},
        )
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    if user.status == "disabled":
        logger.warning(
            "登录失败：账号已禁用",
            extra={"details": {"username": request.username}},
        )
        raise HTTPException(status_code=403, detail="账号已禁用")
    if user.password_hash != _hash_password(request.password):
        logger.warning(
            "登录失败：密码错误",
            extra={"details": {"username": request.username}},
        )
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    user.last_login_at = datetime.utcnow()
    await db.flush()
    token = _new_token(user.username)
    logger.info(
        "用户登录成功",
        extra={"details": {"username": user.username, "user_id": user.id}},
    )
    return {
        "success": True,
        "token": token,
        "expires_in_hours": TOKEN_TTL_HOURS,
        "user": {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "menu_permissions": user.menu_permissions or {},
        },
    }


@router.get("/users", summary="用户列表")
async def list_users(
    _: dict = Depends(_verify_token),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).order_by(User.id))
    users = result.scalars().all()

    return {
        "success": True,
        "data": [
            {
                "id": u.id,
                "username": u.username,
                "display_name": u.display_name,
                "menu_permissions": u.menu_permissions or {},
                "email": u.email,
                "phone": u.phone,
                "department": u.department,
                "team": u.team,
                "job_title": u.job_title,
                "remark": u.remark,
                "status": u.status,
                "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            }
            for u in users
        ],
    }


@router.post("/users", summary="创建用户")
async def create_user(
    request: UserCreateRequest,
    _: dict = Depends(_verify_token),
    db: AsyncSession = Depends(get_db),
):
    exists = (
        await db.execute(select(User).where(User.username == request.username))
    ).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=400, detail="用户名已存在")
    user = User(
        username=request.username,
        password_hash=_hash_password(request.password),
        display_name=request.display_name,
        menu_permissions=request.menu_permissions,
        email=request.email,
        phone=request.phone,
        department=request.department,
        team=request.team,
        job_title=request.job_title,
        remark=request.remark,
        status=request.status,
    )
    db.add(user)
    await db.flush()
    return {"success": True, "id": user.id}


@router.put("/users/{user_id}", summary="编辑用户")
async def update_user(
    user_id: int,
    request: UserUpdateRequest,
    _: dict = Depends(_verify_token),
    db: AsyncSession = Depends(get_db),
):
    user = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    update_fields = request.model_dump(exclude_unset=True)
    password = update_fields.pop("password", None)
    # admin 账号不允许修改状态
    if user.username == "admin":
        update_fields.pop("status", None)
    for key, value in update_fields.items():
        setattr(user, key, value)
    if password:
        user.password_hash = _hash_password(password)
    await db.flush()
    return {"success": True}


@router.post("/users/{user_id}/disable", summary="禁用用户")
async def disable_user(
    user_id: int,
    _: dict = Depends(_verify_token),
    db: AsyncSession = Depends(get_db),
):
    user = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.username == "admin":
        raise HTTPException(status_code=400, detail="admin 账号不能被禁用")
    user.status = "disabled"
    await db.flush()
    return {"success": True}


@router.post("/users/{user_id}/enable", summary="启用用户")
async def enable_user(
    user_id: int,
    _: dict = Depends(_verify_token),
    db: AsyncSession = Depends(get_db),
):
    user = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.username == "admin":
        raise HTTPException(status_code=400, detail="admin 账号状态固定，无法修改")
    user.status = "active"
    await db.flush()
    return {"success": True}


@router.delete("/users/{user_id}", summary="删除用户")
async def delete_user(
    user_id: int,
    ctx: dict = Depends(_verify_token),
    db: AsyncSession = Depends(get_db),
):
    # 仅 admin 超级管理员可删除
    if ctx.get("username") != "admin":
        raise HTTPException(status_code=403, detail="仅超级管理员可删除用户")

    user = (
        await db.execute(select(User).where(User.id == user_id))
    ).scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.username == "admin":
        raise HTTPException(status_code=400, detail="admin 账号不可删除")

    await db.delete(user)
    await db.flush()
    return {"success": True}
