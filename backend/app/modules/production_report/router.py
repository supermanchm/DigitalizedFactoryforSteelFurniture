"""生产报工 - API 路由。"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.logging_config import get_logger
from app.modules.platform.router import _verify_token
from app.modules.production_plan.models import PlanTask, ProductionPlan

from .models import WorkReport

router = APIRouter()
MODULE_NAME = "production_report"
logger = get_logger("production_report")


class WorkReportSubmitRequest(BaseModel):
    task_id: int = Field(..., ge=1)
    completed_qty: int = Field(..., gt=0)
    qualified_qty: int = Field(..., ge=0)
    rework_qty: int = Field(0, ge=0)
    scrap_qty: int = Field(0, ge=0)
    report_date: str | None = Field(default=None, description="报工日期，格式 YYYY-MM-DD")


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="日期格式不正确") from exc


def _task_row_to_dict(row_or_mapping: Any) -> dict:
    data = dict(row_or_mapping._mapping) if hasattr(row_or_mapping, "_mapping") else dict(row_or_mapping)
    for key in ("plan_start_date", "plan_end_date", "created_at", "updated_at"):
        if data.get(key) is not None and hasattr(data[key], "isoformat"):
            data[key] = data[key].isoformat()
    plan_qty = int(data.get("plan_qty") or 0)
    completed_qty = int(data.get("completed_qty") or 0)
    qualified_qty = int(data.get("qualified_qty") or 0)
    defective_qty = int(data.get("defective_qty") or 0)
    data["remaining_qty"] = max(plan_qty - completed_qty, 0)
    data["progress_percent"] = round(completed_qty / plan_qty * 100) if plan_qty > 0 else 0
    data["reported_qty"] = completed_qty
    data["qualified_qty"] = qualified_qty
    data["defective_qty"] = defective_qty
    return data


async def _ensure_product_model_columns(db: AsyncSession) -> None:
    await db.execute(text("ALTER TABLE production_plan.plans ADD COLUMN IF NOT EXISTS product_model VARCHAR(200)"))
    await db.execute(text("ALTER TABLE production_plan.plan_tasks ADD COLUMN IF NOT EXISTS product_model VARCHAR(200)"))
    await db.execute(text("ALTER TABLE production_report.work_reports ADD COLUMN IF NOT EXISTS product_model VARCHAR(200)"))
    await db.execute(text("ALTER TABLE production_report.work_reports ADD COLUMN IF NOT EXISTS rework_qty INTEGER DEFAULT 0"))
    await db.execute(text("ALTER TABLE production_report.work_reports ADD COLUMN IF NOT EXISTS scrap_qty INTEGER DEFAULT 0"))
    await db.execute(text(
        """
        UPDATE production_plan.plan_tasks AS t
        SET product_model = p.product_model
        FROM production_plan.plans AS p
        WHERE t.plan_id = p.id
          AND t.product_model IS NULL
          AND p.product_model IS NOT NULL
        """
    ))


async def _get_task_or_404(db: AsyncSession, task_id: int) -> dict:
    row = (
        await db.execute(
            text(
                """
                SELECT id, plan_id, task_no, plan_no, order_no, product_name, product_model,
                       process_code, process_name, plan_start_date, plan_end_date,
                       team_code, team_name, plan_qty, completed_qty,
                       qualified_qty, defective_qty, status, created_at, updated_at
                FROM production_plan.plan_tasks
                WHERE id = :task_id
                """
            ),
            {"task_id": task_id},
        )
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="任务不存在")
    return dict(row._mapping)


async def _sync_plan_progress(db: AsyncSession, plan_id: int) -> None:
    plan = (await db.execute(select(ProductionPlan).where(ProductionPlan.id == plan_id))).scalar_one_or_none()
    if not plan:
        return

    max_completed = (
        await db.execute(
            select(func.coalesce(func.max(PlanTask.completed_qty), 0)).where(PlanTask.plan_id == plan_id)
        )
    ).scalar_one()
    plan.completed_qty = int(max_completed or 0)
    if plan.completed_qty >= (plan.plan_qty or 0) and (plan.plan_qty or 0) > 0:
        plan.status = "已完成"
    elif plan.completed_qty > 0:
        plan.status = "进行中"


@router.get("/work-report/tasks", summary="查询报工任务")
async def list_work_report_tasks(
    start_date: str = Query(None),
    end_date: str = Query(None),
    status: str = Query(None),
    process_code: str = Query(None),
    team_code: str = Query(None),
    task_no: str = Query(None),
    product_name: str = Query(None),
    db: AsyncSession = Depends(get_db),
    token: dict = Depends(_verify_token),
):
    await _ensure_product_model_columns(db)
    clauses = ["1=1"]
    params: dict[str, Any] = {}

    if start_date:
        clauses.append("plan_start_date >= :start_date")
        params["start_date"] = _parse_date(start_date)
    if end_date:
        clauses.append("plan_end_date <= :end_date")
        params["end_date"] = _parse_date(end_date)
    if status:
        clauses.append("status = :status")
        params["status"] = status
    if process_code:
        clauses.append("process_code = :process_code")
        params["process_code"] = process_code
    if team_code:
        clauses.append("team_code = :team_code")
        params["team_code"] = team_code
    if task_no:
        clauses.append("task_no ILIKE :task_no")
        params["task_no"] = f"%{task_no}%"
    if product_name:
        clauses.append("product_name ILIKE :product_name")
        params["product_name"] = f"%{product_name}%"

    if not token.get("is_admin") and token.get("team"):
        clauses.append("team_code = :token_team")
        params["token_team"] = token["team"]

    sql = text(
        f"""
        SELECT id, plan_id, task_no, plan_no, order_no, product_name, product_model,
               process_code, process_name, plan_start_date, plan_end_date,
               team_code, team_name, plan_qty, completed_qty,
               qualified_qty, defective_qty, status, created_at, updated_at
        FROM production_plan.plan_tasks
        WHERE {' AND '.join(clauses)}
        ORDER BY plan_start_date DESC, id DESC
        """
    )
    rows = (await db.execute(sql, params)).all()
    return {"success": True, "data": [_task_row_to_dict(row) for row in rows]}


@router.post("/work-report/report", summary="提交报工")
async def submit_work_report(
    request: WorkReportSubmitRequest,
    db: AsyncSession = Depends(get_db),
    token: dict = Depends(_verify_token),
):
    await _ensure_product_model_columns(db)
    task = await _get_task_or_404(db, request.task_id)

    if request.qualified_qty > request.completed_qty:
        raise HTTPException(status_code=400, detail="合格数量不能大于完工数量")
    if request.qualified_qty + request.rework_qty + request.scrap_qty != request.completed_qty:
        raise HTTPException(status_code=400, detail="合格数量 + 返工数量 + 报废数量 = 本次完工数量")

    current_completed = int(task.get("completed_qty") or 0)
    current_qualified = int(task.get("qualified_qty") or 0)
    current_defective = int(task.get("defective_qty") or 0)
    new_completed = current_completed + request.completed_qty
    if new_completed > int(task.get("plan_qty") or 0):
        raise HTTPException(status_code=400, detail="报工数量超出计划数量")

    new_qualified = current_qualified + request.qualified_qty
    new_defective = current_defective + request.scrap_qty
    new_status = "已完成" if new_completed >= int(task.get("plan_qty") or 0) else "生产中"

    await db.execute(
        text(
            """
            UPDATE production_plan.plan_tasks
            SET completed_qty = :completed_qty,
                qualified_qty = :qualified_qty,
                defective_qty = :defective_qty,
                status = :status,
                updated_at = now()
            WHERE id = :task_id
            """
        ),
        {
            "completed_qty": new_completed,
            "qualified_qty": new_qualified,
            "defective_qty": new_defective,
            "status": new_status,
            "task_id": task["id"],
        },
    )

    report = WorkReport(
        task_id=task["id"],
        task_no=task["task_no"],
        plan_no=task["plan_no"],
        order_no=task["order_no"],
        product_name=task["product_name"],
        product_model=task.get("product_model"),
        process_code=task["process_code"],
        process_name=task["process_name"],
        team_code=task["team_code"],
        team_name=task["team_name"],
        reported_qty=request.completed_qty,
        qualified_qty=request.qualified_qty,
        rework_qty=request.rework_qty,
        scrap_qty=request.scrap_qty,
        defective_qty=request.scrap_qty,
        report_date=_parse_date(request.report_date) or date.today(),
        reported_by=token.get("username"),
    )
    db.add(report)

    await _sync_plan_progress(db, int(task["plan_id"]))
    await db.flush()

    updated_task = await _get_task_or_404(db, int(task["id"]))
    logger.info(
        "提交报工成功：task_id=%s, task_no=%s, reported_qty=%s",
        task["id"],
        task["task_no"],
        request.completed_qty,
        extra={"details": {"task_id": task["id"], "task_no": task["task_no"], "reported_qty": request.completed_qty, "qualified_qty": request.qualified_qty, "reported_by": token.get("username")}},
    )
    return {"success": True, "report_id": report.id, "task": _task_row_to_dict(updated_task)}


@router.get("/work-report/records", summary="查询报工记录")
async def list_work_report_records(
    start_date: str = Query(None),
    end_date: str = Query(None),
    task_no: str = Query(None),
    product_name: str = Query(None),
    process_code: str = Query(None),
    team_code: str = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    token: dict = Depends(_verify_token),
):
    await _ensure_product_model_columns(db)
    q = select(WorkReport)

    if start_date:
        q = q.where(WorkReport.report_date >= _parse_date(start_date))
    if end_date:
        q = q.where(WorkReport.report_date <= _parse_date(end_date))
    if task_no:
        q = q.where(WorkReport.task_no.ilike(f"%{task_no}%"))
    if product_name:
        q = q.where(WorkReport.product_name.ilike(f"%{product_name}%"))
    if process_code:
        q = q.where(WorkReport.process_code == process_code)
    if team_code:
        q = q.where(WorkReport.team_code == team_code)

    if not token.get("is_admin") and token.get("team"):
        q = q.where(WorkReport.team_code == token["team"])

    count_result = await db.execute(select(func.count()).select_from(q.subquery()))
    total = int(count_result.scalar_one() or 0)

    rows = (
        await db.execute(
            q.order_by(WorkReport.created_at.desc(), WorkReport.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    return {
        "success": True,
        "data": [row.to_dict() for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }
