"""设备管理 - API 路由。"""
from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import load_config
from app.core.database import get_db
from app.core.logging_config import get_logger
from app.modules.platform.router import _verify_token

from .models import Equipment

router = APIRouter()
MODULE_NAME = "equipment"
logger = get_logger("equipment")


class EquipmentReq(BaseModel):
    name: str = Field(..., min_length=1)
    model: str | None = None
    equipment_type: str
    process: str
    remark: str | None = None


def _today(): return date.today()


async def _next_no(db: AsyncSession, model, field, prefix: str) -> str:
    ymd = date.today().strftime("%Y%m%d")
    pattern = f"{prefix}-{ymd}-%"
    count = (await db.execute(select(func.count()).select_from(model).where(field.like(pattern)))).scalar_one()
    return f"{prefix}-{ymd}-{count + 1:03d}"


@router.get("/config")
async def config():
    cfg = load_config(MODULE_NAME)
    return {"success": True, "data": cfg}


@router.get("/equipments")
async def list_equipments(
    search: str | None = Query(None, description="模糊搜索：设备名称、类型、型号、工序"),
    db: AsyncSession = Depends(get_db),
    _: dict = Depends(_verify_token),
):
    """查询设备档案列表。"""
    q = select(Equipment).where(Equipment.is_deleted.is_(False))
    if search:
        keyword = search.strip()
        if keyword:
            pattern = f"%{keyword}%"
            q = q.where(
                or_(
                    Equipment.name.ilike(pattern),
                    Equipment.equipment_type.ilike(pattern),
                    Equipment.model.ilike(pattern),
                    Equipment.process.ilike(pattern),
                )
            )
    rows = (await db.execute(q.order_by(Equipment.created_at.desc()))).scalars().all()
    return {"success": True, "data": [r.to_dict() for r in rows]}


@router.post("/equipments")
async def create_equipment(req: EquipmentReq, db: AsyncSession = Depends(get_db), _: dict = Depends(_verify_token)):
    """新增设备。"""
    e = Equipment(equipment_no=await _next_no(db, Equipment, Equipment.equipment_no, "EQ"), **req.model_dump())
    db.add(e)
    await db.flush()
    logger.info(
        "新增设备：%s（%s）",
        e.equipment_no,
        e.name,
        extra={"details": {"equipment_no": e.equipment_no, "equipment_name": e.name, "equipment_type": e.equipment_type, "process": e.process}},
    )
    return {"success": True, "id": e.id, "equipment_no": e.equipment_no}


@router.put("/equipments/{eid}")
async def update_equipment(eid: int, req: EquipmentReq, db: AsyncSession = Depends(get_db), _: dict = Depends(_verify_token)):
    """编辑设备。"""
    e = (await db.execute(select(Equipment).where(Equipment.id == eid, Equipment.is_deleted == False))).scalar_one_or_none()
    if not e:
        raise HTTPException(404, "设备不存在")
    for k, v in req.model_dump().items():
        setattr(e, k, v)
    await db.flush()
    logger.info(
        "编辑设备：%s（%s）",
        e.equipment_no,
        e.name,
        extra={"details": {"equipment_no": e.equipment_no, "equipment_name": e.name}},
    )
    return {"success": True}


@router.delete("/equipments/{eid}")
async def delete_equipment(eid: int, db: AsyncSession = Depends(get_db), _: dict = Depends(_verify_token)):
    """删除设备（逻辑删除）。"""
    e = (await db.execute(select(Equipment).where(Equipment.id == eid))).scalar_one_or_none()
    if not e:
        raise HTTPException(404, "设备不存在")
    e.is_deleted = True
    await db.flush()
    logger.info(
        "删除设备：%s（%s）",
        e.equipment_no,
        e.name,
        extra={"details": {"equipment_no": e.equipment_no, "equipment_name": e.name}},
    )
    return {"success": True}


@router.get("/equipments/{eid}/history")
async def equipment_history(eid: int, db: AsyncSession = Depends(get_db), _: dict = Depends(_verify_token)):
    """查询设备履历（维保记录）。"""
    try:
        from app.modules.maintenance.models import MaintenanceTask, WorkOrder

        tasks = (await db.execute(
            select(MaintenanceTask).where(MaintenanceTask.equipment_id == eid).order_by(MaintenanceTask.created_at.desc())
        )).scalars().all()
        orders = (await db.execute(
            select(WorkOrder).where(WorkOrder.equipment_id == eid).order_by(WorkOrder.created_at.desc())
        )).scalars().all()
        return {"success": True, "tasks": [t.to_dict() for t in tasks], "work_orders": [w.to_dict() for w in orders]}
    except ImportError:
        # maintenance 模块未部署时返回空履历
        return {"success": True, "tasks": [], "work_orders": []}


@router.get("/templates")
async def templates(_: dict = Depends(_verify_token)):
    """查询维保模板列表。"""
    cfg = load_config(MODULE_NAME)
    data = []
    for key in ("inspectionTemplates", "maintenanceTemplates"):
        data += cfg.get(key, [])
    return {"success": True, "data": data}
