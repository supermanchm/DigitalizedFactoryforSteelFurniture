"""AI 智能设计模块 - API 路由。"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_config_value, load_config
from app.core.database import get_db
from app.core.llm_client import DashScopeClient, build_client_from_config
from app.core.logging_config import get_logger

from .models import DesignRecord

router = APIRouter()

MODULE_NAME = "design"
logger = get_logger("design")


def _product_series_list(design_config: dict) -> list:
    """产品系列清单（兼容旧键 cabinet_types）。"""
    return design_config.get("product_series") or design_config.get("cabinet_types", [])


def _normalize_extracted_params(params: dict | None) -> dict:
    """将 LLM/历史数据中的 cabinet_type 字段归一为 series_code / series_name。"""
    if not params:
        return {}
    out = dict(params)
    if not out.get("series_code") and out.get("cabinet_type"):
        out["series_code"] = out["cabinet_type"]
    if not out.get("series_name") and out.get("cabinet_type_name"):
        out["series_name"] = out["cabinet_type_name"]
    return out


def get_llm_client() -> DashScopeClient:
    """获取 LLM 客户端（每次基于最新配置构建）。"""
    full_config = load_config()
    return build_client_from_config(full_config, full_config.get("llm"))


# ============================================
# Pydantic 模型
# ============================================


class ParamExtractionRequest(BaseModel):
    """参数提取请求（支持文本 + 图片 + 多轮对话）。"""
    user_input: str = Field(default="", description="用户输入")
    image_data_url: Optional[str] = Field(default=None, description="图片 data URL(base64)")
    current_params: Optional[dict] = Field(default=None, description="当前表单参数（用于多轮对话）")
    chat_history: Optional[list] = Field(default=None, description="聊天记录（用于多轮对话）")


class DesignCreateRequest(BaseModel):
    """创建设计记录请求（全 JSON 存储）。"""
    user_input: Optional[str] = None
    created_by: Optional[str] = None
    # 所有设计参数存 params
    params: dict = Field(default_factory=dict, description="设计参数（JSON）")


class DesignUpdateRequest(BaseModel):
    """更新设计记录请求。"""
    params: Optional[dict] = None
    status: Optional[str] = None


# ============================================
# API 路由
# ============================================


@router.post("/extract-params", summary="AI提取参数")
async def extract_params(request: ParamExtractionRequest):
    config = load_config(MODULE_NAME)
    prompts = config.get("prompts", {})
    prompt_template = prompts.get("param_extraction", "")

    if not prompt_template:
        raise HTTPException(status_code=500, detail="提示词模板未配置")

    if not request.user_input and not request.image_data_url:
        raise HTTPException(status_code=400, detail="请至少提供文本或图片")

    llm = get_llm_client()

    # 构建多轮对话上下文
    context = ""
    if request.current_params:
        current = request.current_params
        context_parts = []
        series = current.get("series_code") or current.get("cabinet_type")
        if series:
            context_parts.append(f"产品系列：{series}")
        if current.get('width'):
            context_parts.append(f"宽度：{current['width']}mm")
        if current.get('depth'):
            context_parts.append(f"深度：{current['depth']}mm")
        if current.get('height'):
            context_parts.append(f"高度：{current['height']}mm")
        if current.get('drawer_count'):
            context_parts.append(f"抽屉数量：{current['drawer_count']}个")
        if current.get('lock_code'):
            context_parts.append(f"锁具：{current['lock_code']}")
        if current.get('hinge_code'):
            context_parts.append(f"铰链：{current['hinge_code']}")
        if current.get('packaging_method'):
            context_parts.append(f"包装：{current['packaging_method']}")

        if context_parts:
            context = "\n\n当前已识别的参数：\n" + "\n".join(context_parts)
            context += "\n\n请根据用户的最新输入，修改或补充上述参数。"

    if request.chat_history:
        history_summary = "\n\n对话历史：\n"
        for msg in request.chat_history[-6:]:
            role = "用户" if msg.get('type') == 'user' else "AI"
            history_summary += f"{role}: {msg.get('content')}\n"
        context += history_summary
        context += "\n请结合对话历史理解用户意图。"

    full_input = request.user_input + context if context else request.user_input

    if request.image_data_url:
        result = await llm.extract_params_with_image(
            full_input, prompt_template, request.image_data_url
        )
    else:
        result = await llm.extract_params(full_input, prompt_template)
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"LLM调用失败: {result['error']}")

    # 参数范围验证（注意：config.yaml 中参数范围定义在每个 product_series 子项中，
    # 此处的 design_rules 验证逻辑当前不会生效）
    validated_params = _normalize_extracted_params(result["params"])
    validation_errors: list[str] = []

    return {
        "success": True,
        "params": validated_params,
        "validation_errors": validation_errors,
        "usage": result.get("usage"),
    }


@router.post("/save", summary="保存设计记录")
async def save_design(request: DesignCreateRequest, db: AsyncSession = Depends(get_db)):
    params = request.params or {}
    record = DesignRecord(
        user_input=request.user_input,
        created_by=request.created_by,
        params=params,
        packaging_method=params.get("packaging_method"),
        status="draft",
    )

    db.add(record)
    await db.flush()

    logger.info(
        "保存设计记录：%d",
        record.id,
        extra={"details": {"design_id": record.id, "series_code": params.get("series_code"), "created_by": request.created_by}},
    )
    return {
        "success": True,
        "design_id": record.id,
        "message": "设计记录已保存",
    }


@router.get("/list", summary="获取设计记录列表")
async def list_designs(
    page: int = 1,
    page_size: int = 100,
    status: Optional[str] = None,
    created_by: Optional[str] = None,
    product_series: Optional[str] = None,
    cabinet_type: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import func
    from sqlalchemy import or_

    series_filter = product_series or cabinet_type
    query = select(DesignRecord)
    if status:
        query = query.where(DesignRecord.status == status)
    if created_by:
        query = query.where(DesignRecord.created_by == created_by)
    if series_filter:
        like = f"%{series_filter}%"
        query = query.where(
            or_(
                DesignRecord.params.op("->>")("series_code").like(like),
                DesignRecord.params.op("->>")("series_name").like(like),
                DesignRecord.params.op("->>")("cabinet_type").like(like),
                DesignRecord.params.op("->>")("cabinet_type_name").like(like),
            )
        )

    # 总数查询
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar()

    query = query.order_by(DesignRecord.created_at.desc())
    offset = (page - 1) * page_size
    query = query.offset(offset).limit(page_size)

    result = await db.execute(query)
    records = result.scalars().all()

    return {
        "success": True,
        "data": [record.to_dict() for record in records],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/config", summary="获取配置信息")
async def get_config_info():
    config = load_config(MODULE_NAME)
    parts = config.get("parts", {})

    return {
        "success": True,
        "product_series": [s["name"] for s in _product_series_list(config)],
        "param_ranges": {},  # 不再使用全局 param_ranges，每个柜体类型有自己的范围
        "locks": parts.get("locks", []),
        "hinges": parts.get("hinges", []),
        "prompts": config.get("prompts", {}),
    }


@router.get("/field-config", summary="获取字段配置（动态渲染表单）")
async def get_field_config():
    """返回完整字段配置，供前端动态渲染表单。"""
    design = load_config(MODULE_NAME)  # 直接获取 design 模块配置

    # 从 config.yaml 读取字段定义
    fields = design.get("fields", [])
    parts = design.get("parts", {})
    packaging = design.get("packaging", {})
    product_series = _product_series_list(design)

    # 处理字段的 options_source（从配件库读取）
    processed_fields = []
    for field in fields:
        field_copy = field.copy()
        options_source = field_copy.pop("options_source", None)

        if options_source == "parts.locks":
            field_copy["options"] = [
                {"code": p["code"], "name": p["name"]}
                for p in parts.get("locks", []) if p.get("is_enabled", True)
            ]
        elif options_source == "parts.hinges":
            field_copy["options"] = [
                {"code": p["code"], "name": p["name"]}
                for p in parts.get("hinges", []) if p.get("is_enabled", True)
            ]
        elif options_source == "packaging.methods":
            field_copy["options"] = packaging.get("methods", [])

        processed_fields.append(field_copy)

    return {
        "success": True,
        "fields": processed_fields,
        "product_series": product_series,
        "packaging_methods": packaging.get("methods", []),
        "parts": {
            "locks": [p for p in parts.get("locks", []) if p.get("is_enabled", True)],
            "hinges": [p for p in parts.get("hinges", []) if p.get("is_enabled", True)],
        },
    }


@router.get("/{design_id}", summary="获取设计记录详情")
async def get_design(design_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(DesignRecord).where(DesignRecord.id == design_id))
    record = result.scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=404, detail="设计记录不存在")
    return {"success": True, "data": record.to_dict()}


@router.put("/{design_id}", summary="更新设计记录")
async def update_design(
    design_id: int,
    request: DesignUpdateRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(DesignRecord).where(DesignRecord.id == design_id))
    record = result.scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=404, detail="设计记录不存在")

    # 更新所有可能的字段
    update_fields = request.model_dump(exclude_unset=True)
    for field, value in update_fields.items():
        if hasattr(record, field):
            setattr(record, field, value)

    if update_fields.get("params"):
        pm = update_fields["params"].get("packaging_method")
        if pm is not None:
            record.packaging_method = pm

    await db.flush()
    await db.refresh(record)
    logger.info(
        "更新设计记录：%d",
        design_id,
        extra={"details": {"design_id": design_id, "updated_fields": list(update_fields.keys())}},
    )
    return {"success": True, "message": "设计记录已更新", "data": record.to_dict()}


@router.delete("/{design_id}", summary="删除设计记录")
async def delete_design(design_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(DesignRecord).where(DesignRecord.id == design_id))
    record = result.scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=404, detail="设计记录不存在")

    await db.delete(record)
    await db.flush()
    logger.info(
        "删除设计记录：%d",
        design_id,
        extra={"details": {"design_id": design_id}},
    )
    return {"success": True, "message": "设计记录已删除"}
