"""维保任务执行模块 - API 路由。"""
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

from .models import MaintenanceTask, WorkOrder

router = APIRouter()
MODULE_NAME = "maintenance"
logger = get_logger("maintenance")


class ExecuteTaskReq(BaseModel):
    results: list[dict]
    remark: str | None = None


class WorkOrderReq(BaseModel):
    equipment_id: int
    fault_description: str = Field(..., min_length=1)


class RepairReq(BaseModel):
    repair_record: str = Field(..., min_length=1)


def _today(): return date.today()


def _parse_date(s: str | None) -> date | None:
    if not s: return None
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="日期格式不正确") from exc


def _process_from_team(team: str | None) -> str | None:
    if not team: return None
    cfg = load_config("production_plan")
    t = next((x for x in cfg.get("teams", []) if x.get("code") == team), None)
    if t:
        p = next((p for p in cfg.get("processes", []) if p.get("code") == t.get("process")), None)
        return p.get("name") if p else None
    return team.split("-")[0].strip() if "-" in team else team.strip()


async def _next_no(db: AsyncSession, model, field, prefix: str) -> str:
    ymd = date.today().strftime("%Y%m%d")
    pattern = f"{prefix}-{ymd}-%"
    count = (await db.execute(select(func.count()).select_from(model).where(field.like(pattern)))).scalar_one()
    return f"{prefix}-{ymd}-{count + 1:03d}"


def _should_generate(cycle: str, d: date) -> bool:
    return cycle == "每天" or (cycle == "每周" and d.weekday() == 0) or (cycle == "每月" and d.day == 1)


@router.post("/tasks/generate")
async def generate_tasks(plan_date: str = Query(None), db: AsyncSession = Depends(get_db), _: dict = Depends(_verify_token)):
    """为指定日期生成点检/保养任务。"""
    d = _parse_date(plan_date) or _today()
    created = await generate_due_tasks(db, d)
    return {"success": True, "created": created}


async def generate_due_tasks(db: AsyncSession, d: date | None = None) -> int:
    """按配置文件为指定日期生成点检/保养任务。

    供 API 手动触发和后台定时任务复用。数据库唯一约束 + 生成前查询共同保证
    "同一设备、同一模板、同一计划日期只生成一次"。
    """
    from app.modules.equipment.models import Equipment

    d = d or _today()
    equipment_cfg = load_config("equipment")
    created = 0
    equipments = (await db.execute(select(Equipment).where(Equipment.is_deleted == False))).scalars().all()
    specs = [
        ("点检", "PM", "待点检", equipment_cfg.get("inspectionTemplates", [])),
        ("保养", "BM", "待保养", equipment_cfg.get("maintenanceTemplates", [])),
    ]
    for task_type, prefix, init_status, tpls in specs:
        for tpl in tpls:
            if tpl.get("status", "启用") != "启用" or not _should_generate(tpl.get("cycle"), d):
                continue
            for e in equipments:
                if e.equipment_type not in tpl.get("applicableEquipment", []):
                    continue
                exists = (await db.execute(
                    select(MaintenanceTask.id).where(
                        MaintenanceTask.task_type == task_type,
                        MaintenanceTask.equipment_id == e.id,
                        MaintenanceTask.template_id == tpl.get("templateId"),
                        MaintenanceTask.plan_date == d,
                    )
                )).scalar_one_or_none()
                if exists:
                    continue
                db.add(MaintenanceTask(
                    task_no=await _next_no(db, MaintenanceTask, MaintenanceTask.task_no, prefix),
                    task_type=task_type,
                    equipment_id=e.id,
                    equipment_no=e.equipment_no,
                    equipment_name=e.name,
                    equipment_type=e.equipment_type,
                    process=e.process,
                    template_id=tpl.get("templateId"),
                    template_name=tpl.get("templateName"),
                    cycle=tpl.get("cycle"),
                    plan_date=d,
                    status=init_status,
                    results=[{**i, "result": None} for i in tpl.get("items", [])],
                ))
                await db.flush()
                created += 1
    if created:
        logger.info(
            "生成维保任务 %d 条（日期 %s）",
            created,
            d,
            extra={"details": {"action": "generate_tasks", "created": created, "date": str(d)}},
        )
    return created


@router.get("/tasks")
async def list_tasks(
    task_type: str,
    start_date: str = Query(None),
    end_date: str = Query(None),
    status: str = Query(None),
    equipment_name: str = Query(None),
    db: AsyncSession = Depends(get_db),
    token: dict = Depends(_verify_token),
):
    """查询维保任务列表。"""
    q = select(MaintenanceTask).where(MaintenanceTask.task_type == task_type)
    if start_date:
        q = q.where(MaintenanceTask.plan_date >= _parse_date(start_date))
    if end_date:
        q = q.where(MaintenanceTask.plan_date <= _parse_date(end_date))
    if status:
        q = q.where(MaintenanceTask.status.in_(status.split(",")))
    if equipment_name:
        q = q.where(MaintenanceTask.equipment_name.ilike(f"%{equipment_name}%"))
    # 点检任务按工序过滤
    if task_type == "点检" and not token.get("is_admin"):
        proc = _process_from_team(token.get("team"))
        if proc:
            q = q.where(MaintenanceTask.process == proc)
    rows = (await db.execute(q.order_by(MaintenanceTask.plan_date.desc(), MaintenanceTask.id.desc()))).scalars().all()
    return {"success": True, "data": [r.to_dict() for r in rows]}


@router.post("/tasks/{tid}/start")
async def start_task(tid: int, db: AsyncSession = Depends(get_db), token: dict = Depends(_verify_token)):
    """开始保养（仅待保养任务）。"""
    t = (await db.execute(select(MaintenanceTask).where(MaintenanceTask.id == tid))).scalar_one_or_none()
    if not t or t.status != "待保养":
        raise HTTPException(400, "只有待保养任务可以开始")
    t.status = "保养中"
    t.executor = token["username"]
    t.started_at = datetime.utcnow()
    await db.flush()
    logger.info(
        "开始保养：%s（执行人 %s）",
        t.task_no,
        t.executor,
        extra={"details": {"task_no": t.task_no, "task_id": tid, "executor": t.executor}},
    )
    return {"success": True}


@router.post("/tasks/{tid}/execute")
async def execute_task(tid: int, req: ExecuteTaskReq, db: AsyncSession = Depends(get_db), token: dict = Depends(_verify_token)):
    """执行点检/保养任务。"""
    t = (await db.execute(select(MaintenanceTask).where(MaintenanceTask.id == tid))).scalar_one_or_none()
    if not t:
        raise HTTPException(404, "任务不存在")
    if t.task_type == "保养" and t.status != "保养中":
        raise HTTPException(400, "请先开始保养")

    abnormal = any(i.get("result") == "异常" for i in req.results)
    if abnormal and not any((i.get("remark") or "").strip() for i in req.results) and not (req.remark or "").strip():
        raise HTTPException(400, "存在异常项目时必须填写备注")

    t.results = req.results
    t.remark = req.remark
    t.executor = t.executor or token["username"]
    t.completed_at = datetime.utcnow()
    t.status = "异常" if abnormal else "已完成"

    if abnormal:
        desc = "；".join([
            f"{i.get('name')}异常：{i.get('remark') or req.remark or ''}"
            for i in req.results if i.get("result") == "异常"
        ])
        wo = WorkOrder(
            work_order_no=await _next_no(db, WorkOrder, WorkOrder.work_order_no, "WO"),
            equipment_id=t.equipment_id,
            equipment_no=t.equipment_no,
            equipment_name=t.equipment_name,
            equipment_type=t.equipment_type,
            fault_description=desc,
            source=f"{t.task_type}异常",
            source_task_no=t.task_no,
            status="待处理",
        )
        db.add(wo)
        logger.warning(
            "维保异常自动生成工单：%s（任务 %s）",
            wo.work_order_no,
            t.task_no,
            extra={"details": {"work_order_no": wo.work_order_no, "task_no": t.task_no, "task_type": t.task_type, "equipment_name": t.equipment_name}},
        )
    await db.flush()
    return {"success": True}


@router.get("/work-orders")
async def list_work_orders(
    status: str = Query(None),
    equipment_name: str = Query(None),
    start_date: str = Query(None),
    end_date: str = Query(None),
    db: AsyncSession = Depends(get_db),
    _: dict = Depends(_verify_token),
):
    """查询维修工单列表。"""
    q = select(WorkOrder)
    if status:
        q = q.where(WorkOrder.status.in_(status.split(",")))
    if equipment_name:
        q = q.where(WorkOrder.equipment_name.ilike(f"%{equipment_name}%"))
    if start_date:
        q = q.where(WorkOrder.created_at >= datetime.combine(_parse_date(start_date), datetime.min.time()))
    if end_date:
        q = q.where(WorkOrder.created_at <= datetime.combine(_parse_date(end_date), datetime.max.time()))
    rows = (await db.execute(q.order_by(WorkOrder.created_at.desc()))).scalars().all()
    return {"success": True, "data": [r.to_dict() for r in rows]}


@router.post("/work-orders")
async def create_work_order(req: WorkOrderReq, db: AsyncSession = Depends(get_db), _: dict = Depends(_verify_token)):
    """手动创建维修工单。"""
    from app.modules.equipment.models import Equipment

    e = (await db.execute(select(Equipment).where(Equipment.id == req.equipment_id, Equipment.is_deleted == False))).scalar_one_or_none()
    if not e:
        raise HTTPException(404, "设备不存在")
    w = WorkOrder(
        work_order_no=await _next_no(db, WorkOrder, WorkOrder.work_order_no, "WO"),
        equipment_id=e.id,
        equipment_no=e.equipment_no,
        equipment_name=e.name,
        equipment_type=e.equipment_type,
        fault_description=req.fault_description,
        source="手动创建",
        status="待处理",
    )
    db.add(w)
    await db.flush()
    return {"success": True, "id": w.id}


@router.post("/work-orders/{wid}/start")
async def start_work_order(wid: int, db: AsyncSession = Depends(get_db), token: dict = Depends(_verify_token)):
    """开始维修（仅待处理工单）。"""
    w = (await db.execute(select(WorkOrder).where(WorkOrder.id == wid))).scalar_one_or_none()
    if not w or w.status != "待处理":
        raise HTTPException(400, "只有待处理工单可以开始")
    w.status = "处理中"
    w.handler = token["username"]
    w.started_at = datetime.utcnow()
    await db.flush()
    logger.info(
        "开始维修工单：%s（处理人 %s）",
        w.work_order_no,
        w.handler,
        extra={"details": {"work_order_no": w.work_order_no, "work_order_id": wid, "handler": w.handler}},
    )
    return {"success": True}


@router.post("/work-orders/{wid}/complete")
async def complete_work_order(wid: int, req: RepairReq, db: AsyncSession = Depends(get_db), _: dict = Depends(_verify_token)):
    """完成维修（仅处理中工单）。"""
    w = (await db.execute(select(WorkOrder).where(WorkOrder.id == wid))).scalar_one_or_none()
    if not w or w.status != "处理中":
        raise HTTPException(400, "只有处理中工单可以完成")
    w.repair_record = req.repair_record
    w.status = "已完成"
    w.completed_at = datetime.utcnow()
    await db.flush()
    logger.info(
        "完成维修工单：%s",
        w.work_order_no,
        extra={"details": {"work_order_no": w.work_order_no, "work_order_id": wid}},
    )
    return {"success": True}
