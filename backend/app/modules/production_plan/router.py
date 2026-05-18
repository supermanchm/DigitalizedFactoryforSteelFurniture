"""生产计划 - API 路由。"""
from __future__ import annotations

import io
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from typing import Optional

import openpyxl
import qrcode
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import load_config
from app.core.database import get_db
from app.core.logging_config import get_logger
from app.modules.order.models import Order, OrderItem
from app.modules.platform.router import _verify_token

from .models import PlanTask, ProductionPlan

router = APIRouter()
MODULE_NAME = "production_plan"

logger = get_logger("production_plan")


class TaskDateUpdateRequest(BaseModel):
    """修改任务计划起止日期（字符串由前端传入，后端再做解析）。"""

    plan_start_date: str
    plan_end_date: str


class TaskScheduleUpdateRequest(BaseModel):
    """修改任务排产：日期 + 班组。"""

    plan_start_date: str
    plan_end_date: str
    team_code: str = Field(..., description="目标班组 code，须与配置一致")


def _parse_date(date_str: str) -> date | None:
    s = (date_str or "").strip()
    if not s:
        return None
    m = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    for fmt in (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%Y.%m.%d",
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
        "%Y.%m.%d %H:%M:%S",
    ):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _norm_label(value: str) -> str:
    """Normalize user/Excel input for robust matching.

    - remove all whitespace
    - normalize common dash variants to "-"
    """
    s = (value or "").strip()
    s = re.sub(r"\s+", "", s)
    s = s.replace("－", "-").replace("–", "-").replace("—", "-").replace("−", "-")
    return s


def _find_process_by_name(config: dict, name: str) -> dict | None:
    for p in config.get("processes", []):
        if p.get("name") == name:
            return p
    return None


async def _generate_serial_no(
    db: AsyncSession,
    *,
    prefix: str,
    column,
) -> str:
    """生成当日递增序号：{prefix}-YYYYMMDD-XXX。"""
    date_str = datetime.now().strftime("%Y%m%d")
    base = f"{prefix}-{date_str}-"
    result = await db.execute(select(column).where(column.like(f"{base}%")))
    max_seq = 0
    for value in result.scalars().all():
        suffix = str(value).rsplit("-", 1)[-1]
        try:
            max_seq = max(max_seq, int(suffix))
        except ValueError:
            continue
    return f"{base}{max_seq + 1:03d}"


async def _generate_plan_no(db: AsyncSession, config: dict) -> str:
    prefix = config.get("plan_prefix", "PLAN")
    return await _generate_serial_no(db, prefix=prefix, column=ProductionPlan.plan_no)


async def _generate_task_no(db: AsyncSession, config: dict) -> str:
    prefix = config.get("task_prefix", "TASK")
    return await _generate_serial_no(db, prefix=prefix, column=PlanTask.task_no)


def _find_team_by_display_name(config: dict, display_name: str) -> dict | None:
    for t in config.get("teams", []):
        if t.get("displayName") == display_name:
            return t
    return None


# ========== 配置端点 ==========

@router.get("/config")
async def get_production_config():
    config = load_config(MODULE_NAME)
    teams = config.get("teams", [])
    departments_raw = config.get("departments", [])

    # 反查聚合：把 teams 按 team.department 字段分组，回填到 departments[*].teams。
    # 这样前端拿到的 departments 结构 (含 teams 子列表) 与重构前完全一致，
    # 但 YAML 里只需要在 teams 列表中维护一处 (单一真相源)，
    # 不会再出现"班组只加了 teams 忘了同步 departments"导致两边数据不一致的隐患。
    departments = []
    for dept in departments_raw:
        dept_name = dept.get("name", "")
        dept_teams = [
            {"code": t["code"], "name": t.get("displayName") or t.get("name", "")}
            for t in teams
            if t.get("department") == dept_name
        ]
        departments.append({"name": dept_name, "teams": dept_teams})

    return {
        "success": True,
        "data": {
            "processes": config.get("processes", []),
            "teams": teams,
            "departments": departments,
            "plan_statuses": config.get("plan_statuses", []),
            "task_statuses": config.get("task_statuses", []),
        }
    }


# ========== Excel 导入 ==========

@router.get("/template")
async def download_template():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "生产计划导入模板"
    headers = ["订单编号", "产品", "型号", "工序", "计划开始日期", "计划结束日期", "班组", "计划数量"]
    for col_idx, header in enumerate(headers, 1):
        ws.cell(row=1, column=col_idx, value=header)
    # 示例数据使用配置中的实际值
    example = ["DEMO-ORD-002", "文件柜", "WJ-900", "下料", "2026-05-20", "2026-05-20", "下料-1组", 2]
    for col_idx, val in enumerate(example, 1):
        ws.cell(row=2, column=col_idx, value=val)
    col_widths = [15, 15, 12, 10, 15, 15, 15, 12]
    for col_idx, width in enumerate(col_widths, 1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(col_idx)].width = width
    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    # HTTP header values must be latin-1 encodable; provide both ASCII filename and UTF-8 filename*.
    filename_ascii = "production_plan_template.xlsx"
    filename_utf8 = quote("生产计划导入模板.xlsx")
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename={filename_ascii}; filename*=UTF-8''{filename_utf8}"
        },
    )


@router.post("/import")
async def import_plans(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    token: dict = Depends(_verify_token),
):
    config = load_config(MODULE_NAME)
    processes = config.get("processes", [])
    teams = config.get("teams", [])
    process_names = {p["name"] for p in processes}
    team_display_names = {t["displayName"] for t in teams}
    process_names_norm = {_norm_label(p["name"]) for p in processes}
    team_display_names_norm = {_norm_label(t["displayName"]) for t in teams}
    process_by_norm = {_norm_label(p["name"]): p for p in processes}
    team_by_norm = {_norm_label(t["displayName"]): t for t in teams}

    errors = []
    valid_rows = []
    order_item_qty_cache: dict[tuple[str, str], int] = {}

    try:
        content = await file.read()
        wb = openpyxl.load_workbook(io.BytesIO(content))
        ws = wb.active
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"文件解析失败: {str(e)}")

    for row_idx, row in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
        vals = list(row) if row else []
        if len(vals) < 7:
            errors.append({"row": row_idx, "message": "列数不足（老模板至少 7 列；新模板为 8 列含型号）"})
            continue
        if len(vals) >= 8:
            order_no, product_name, product_model, process_name, plan_start_date_str, plan_end_date_str, team_display_name, plan_qty = (
                vals[0], vals[1], vals[2], vals[3], vals[4], vals[5], vals[6], vals[7]
            )
        else:
            order_no, product_name, process_name, plan_start_date_str, plan_end_date_str, team_display_name, plan_qty = (
                vals[0], vals[1], vals[2], vals[3], vals[4], vals[5], vals[6]
            )
            product_model = None

        product_model_str = str(product_model).strip() if product_model is not None else ""
        product_model_str = product_model_str or None

        if not all([order_no, product_name, process_name, plan_start_date_str, plan_end_date_str, team_display_name]):
            errors.append({"row": row_idx, "message": "存在空字段"})
            continue
        order_no_str = str(order_no).strip()
        product_name_str = str(product_name).strip()

        # 校验：订单与产品必须存在于订单明细中
        cache_key = (order_no_str, product_name_str)
        if cache_key not in order_item_qty_cache:
            order_id = (
                await db.execute(select(Order.id).where(Order.order_no == order_no_str))
            ).scalar_one_or_none()
            if not order_id:
                errors.append({"row": row_idx, "message": f"订单不存在: {order_no_str}"})
                continue
            qty = (
                await db.execute(
                    select(OrderItem.quantity).where(
                        OrderItem.order_id == order_id,
                        OrderItem.product_name == product_name_str,
                    )
                )
            ).scalar_one_or_none()
            if qty is None:
                errors.append({"row": row_idx, "message": f"产品不存在于订单明细: {product_name_str}"})
                continue
            order_item_qty_cache[cache_key] = int(qty)

        # 解析开始日期
        if isinstance(plan_start_date_str, datetime):
            plan_start_date = plan_start_date_str.date()
        elif isinstance(plan_start_date_str, date):
            plan_start_date = plan_start_date_str
        else:
            plan_start_date = _parse_date(str(plan_start_date_str).strip())
        if plan_start_date is None:
            errors.append({"row": row_idx, "message": f"开始日期格式错误: {plan_start_date_str}"})
            continue

        # 解析结束日期
        if isinstance(plan_end_date_str, datetime):
            plan_end_date = plan_end_date_str.date()
        elif isinstance(plan_end_date_str, date):
            plan_end_date = plan_end_date_str
        else:
            plan_end_date = _parse_date(str(plan_end_date_str).strip())
        if plan_end_date is None:
            errors.append({"row": row_idx, "message": f"结束日期格式错误: {plan_end_date_str}"})
            continue

        if plan_end_date < plan_start_date:
            errors.append({"row": row_idx, "message": "结束日期不能早于开始日期"})
            continue

        if plan_qty is None or str(plan_qty).strip() == "":
            plan_qty = order_item_qty_cache[cache_key]
        else:
            try:
                plan_qty = int(plan_qty)
                if plan_qty <= 0:
                    errors.append({"row": row_idx, "message": "计划数量必须大于0"})
                    continue
            except (ValueError, TypeError):
                errors.append({"row": row_idx, "message": "计划数量必须为整数"})
                continue

        process_name_str = str(process_name).strip()
        process_name_key = _norm_label(process_name_str)
        if process_name_key not in process_names_norm:
            errors.append({"row": row_idx, "message": f"工序不存在: {process_name}"})
            continue

        team_display_name_str = str(team_display_name).strip()
        team_display_name_key = _norm_label(team_display_name_str)
        if team_display_name_key not in team_display_names_norm:
            errors.append({"row": row_idx, "message": f"班组不存在: {team_display_name}"})
            continue

        valid_rows.append({
            "order_no": order_no_str,
            "product_name": product_name_str,
            "product_model": product_model_str,
            "process_name": process_name_str,
            "process_name_key": process_name_key,
            "plan_start_date": plan_start_date,
            "plan_end_date": plan_end_date,
            "team_display_name": team_display_name_str,
            "team_display_name_key": team_display_name_key,
            "plan_qty": plan_qty,
        })

    # 同批次内查重
    seen = set()
    deduplicated_rows = []
    for row in valid_rows:
        key = (
            row["order_no"],
            row["product_name"],
            row.get("product_model") or "",
            row["plan_start_date"],
            row["plan_end_date"],
            row["process_name"],
            row["team_display_name"],
        )
        if key in seen:
            errors.append({"row": None, "message": f"重复行跳过: {row['order_no']} {row['product_name']} {row['process_name']}"})
            continue
        seen.add(key)
        deduplicated_rows.append(row)

    groups = defaultdict(list)
    for row in deduplicated_rows:
        # 一个生产计划可以包含多个工序任务，每个任务允许有不同的日期区间。
        # 计划的合并粒度：订单 + 产品 + 型号（型号可空）；计划日期由任务日期的 min/max 推导。
        group_key = (row["order_no"], row["product_name"], row.get("product_model") or "")
        groups[group_key].append(row)

    created_plan_count = 0
    created_task_count = 0

    # 订单数量校验（同一订单+产品：已排产数量 + 本次导入数量 <= 订单数量）
    import_qty_by_order_product: dict[tuple[str, str], int] = defaultdict(int)
    for (order_no, product_name, _product_model), rows in groups.items():
        group_qty = max(r["plan_qty"] for r in rows)
        import_qty_by_order_product[(order_no, product_name)] += group_qty

    for (order_no, product_name), import_qty in import_qty_by_order_product.items():
        order_qty = order_item_qty_cache.get((order_no, product_name))
        if order_qty is None:
            continue
        existing_planned_qty = (
            await db.execute(
                select(func.coalesce(func.sum(ProductionPlan.plan_qty), 0)).where(
                    ProductionPlan.order_no == order_no,
                    ProductionPlan.product_name == product_name,
                )
            )
        ).scalar_one()
        if int(existing_planned_qty) + int(import_qty) > int(order_qty):
            exceed = int(existing_planned_qty) + int(import_qty) - int(order_qty)
            errors.append({
                "row": None,
                "message": f"订单数量超出: {order_no} {product_name} 超出 {exceed} 个（订单数 {order_qty}，已排 {existing_planned_qty}，本次 {import_qty}）",
            })

    if errors:
        return {"success": True, "created_plan_count": 0, "created_task_count": 0, "errors": errors}

    for (order_no, product_name, _product_model_key), rows in groups.items():
        plan_no = await _generate_plan_no(db, config)
        group_plan_qty = max(r["plan_qty"] for r in rows)
        if any(r["plan_qty"] != group_plan_qty for r in rows):
            errors.append({"row": None, "message": f"同一计划内计划数量不一致: {order_no} {product_name}"})
            continue

        plan_start_date = min(r["plan_start_date"] for r in rows)
        plan_end_date = max(r["plan_end_date"] for r in rows)
        plan_product_model = rows[0].get("product_model")

        plan = ProductionPlan(
            plan_no=plan_no,
            order_no=order_no,
            product_name=product_name,
            product_model=plan_product_model,
            plan_date=plan_start_date,
            plan_start_date=plan_start_date,
            plan_end_date=plan_end_date,
            plan_qty=group_plan_qty,
            status="进行中",
        )
        db.add(plan)
        await db.flush()

        # 生成 QR 码
        qr_content = json.dumps(
            {
                "plan_no": plan_no,
                "order_no": order_no,
                "product": product_name,
                "product_model": plan_product_model,
            },
            ensure_ascii=False,
        )
        qr_img = qrcode.make(qr_content)
        qr_dir = Path(__file__).resolve().parents[3] / "static" / "assets" / "qrcodes"
        qr_dir.mkdir(parents=True, exist_ok=True)
        qr_path = qr_dir / f"{plan_no}.png"
        qr_img.save(str(qr_path))
        plan.qr_code_path = f"/assets/qrcodes/{plan_no}.png"

        created_plan_count += 1

        for row in rows:
            task_no = await _generate_task_no(db, config)
            process_info = process_by_norm.get(row.get("process_name_key", ""))
            team_info = team_by_norm.get(row.get("team_display_name_key", ""))
            if not process_info:
                errors.append({"row": None, "message": f"工序不存在: {row.get('process_name')}"})
                continue
            if not team_info:
                errors.append({"row": None, "message": f"班组不存在: {row.get('team_display_name')}"})
                continue

            task = PlanTask(
                plan_id=plan.id,
                task_no=task_no,
                plan_no=plan_no,
                order_no=order_no,
                product_name=product_name,
                product_model=plan_product_model,
                process_code=process_info["code"],
                process_name=process_info["name"],
                plan_date=row["plan_start_date"],
                plan_start_date=row["plan_start_date"],
                plan_end_date=row["plan_end_date"],
                team_code=team_info["code"],
                team_name=team_info["name"],
                plan_qty=group_plan_qty,
                status="待生产",
            )
            db.add(task)
            # 确保本次事务内生成的 task_no 可被下一次查询看到，避免重复 task_no
            await db.flush()
            created_task_count += 1

    await db.flush()

    # 记录导入日志
    if errors:
        logger.warning(
            "导入生产计划有错误: %s",
            errors,
            extra={"details": {"action": "import_plans", "created_plan_count": created_plan_count, "created_task_count": created_task_count, "error_count": len(errors)}},
        )
    else:
        logger.info(
            "导入生产计划成功: 创建 %d 个计划, %d 个任务",
            created_plan_count,
            created_task_count,
            extra={"details": {"action": "import_plans", "created_plan_count": created_plan_count, "created_task_count": created_task_count}},
        )

    return {
        "success": True,
        "created_plan_count": created_plan_count,
        "created_task_count": created_task_count,
        "errors": errors,
    }


# ========== 计划日历 ==========

@router.get("/calendar")
async def get_calendar(
    start_date: str = Query(None),
    end_date: str = Query(None),
    db: AsyncSession = Depends(get_db),
):
    # 注意：PlanTask.plan_start_date 是 DATE 类型，查询参数必须解析为 date
    if not start_date:
        start = date.today()
    else:
        start = _parse_date(start_date) or date.today()

    if not end_date:
        end = date.today() + timedelta(days=20)
    else:
        end = _parse_date(end_date) or (date.today() + timedelta(days=20))

    # 查询任务：任务的开始日期在查询范围内，或者任务跨越了查询范围
    query = (
        select(PlanTask)
        .where(PlanTask.plan_start_date <= end)
        .where(PlanTask.plan_end_date >= start)
        .order_by(PlanTask.plan_start_date)
    )
    result = await db.execute(query)
    tasks = result.scalars().all()

    config = load_config(MODULE_NAME)
    teams = config.get("teams", [])

    return {"success": True, "teams": teams, "date_labels": [], "tasks": [t.to_dict() for t in tasks]}


@router.put("/tasks/{task_id}/date")
async def update_task_date(
    task_id: int,
    request: TaskDateUpdateRequest,
    db: AsyncSession = Depends(get_db),
    token: dict = Depends(_verify_token),
):
    task = (await db.execute(select(PlanTask).where(PlanTask.id == task_id))).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")

    new_start_date = _parse_date(request.plan_start_date)
    if new_start_date is None:
        raise HTTPException(status_code=400, detail="开始日期格式错误")

    new_end_date = _parse_date(request.plan_end_date)
    if new_end_date is None:
        raise HTTPException(status_code=400, detail="结束日期格式错误")

    if new_end_date < new_start_date:
        raise HTTPException(status_code=400, detail="结束日期不能早于开始日期")

    task.plan_start_date = new_start_date
    task.plan_end_date = new_end_date
    task.plan_date = new_start_date

    await db.flush()
    await db.refresh(task)
    logger.info(
        "修改任务日期: task_id=%d, start=%s, end=%s",
        task_id,
        new_start_date,
        new_end_date,
        extra={"details": {"task_id": task_id, "task_no": task.task_no, "start": str(new_start_date), "end": str(new_end_date)}},
    )
    return {"success": True, "task": task.to_dict()}


@router.put("/tasks/{task_id}/schedule")
async def update_task_schedule(
    task_id: int,
    request: TaskScheduleUpdateRequest,
    db: AsyncSession = Depends(get_db),
    token: dict = Depends(_verify_token),
):
    """更新任务排产（日期 + 班组）。

    约束：
    - 仅允许在"同工序"的不同班组间移动：team.process == task.process_code
    """
    task = (await db.execute(select(PlanTask).where(PlanTask.id == task_id))).scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")

    new_start_date = _parse_date(request.plan_start_date)
    if new_start_date is None:
        raise HTTPException(status_code=400, detail="开始日期格式错误")

    new_end_date = _parse_date(request.plan_end_date)
    if new_end_date is None:
        raise HTTPException(status_code=400, detail="结束日期格式错误")

    if new_end_date < new_start_date:
        raise HTTPException(status_code=400, detail="结束日期不能早于开始日期")

    config = load_config(MODULE_NAME)
    team = next((t for t in config.get("teams", []) if t.get("code") == request.team_code), None)
    if not team:
        raise HTTPException(status_code=400, detail="班组不存在")

    team_process = team.get("process")
    if team_process and team_process != task.process_code:
        raise HTTPException(status_code=400, detail="不允许跨工序移动")

    task.plan_start_date = new_start_date
    task.plan_end_date = new_end_date
    task.plan_date = new_start_date
    task.team_code = request.team_code
    task.team_name = team.get("name") or team.get("displayName") or task.team_name

    await db.flush()
    await db.refresh(task)
    logger.info(
        "修改任务排产: task_id=%d, team=%s, start=%s, end=%s",
        task_id,
        request.team_code,
        new_start_date,
        new_end_date,
        extra={"details": {"task_id": task_id, "task_no": task.task_no, "team_code": request.team_code, "start": str(new_start_date), "end": str(new_end_date)}},
    )
    return {"success": True, "task": task.to_dict()}


@router.post("/clear-all")
async def clear_all_plans(
    db: AsyncSession = Depends(get_db),
    token: dict = Depends(_verify_token),
):
    """清空所有排产计划数据（计划 + 任务）。"""
    logger.warning(
        "清空所有排产计划数据",
        extra={"details": {"action": "clear_all_plans"}},
    )
    await db.execute(text("DELETE FROM production_plan.plan_tasks"))
    await db.execute(text("DELETE FROM production_plan.plans"))
    await db.flush()
    return {"success": True}


# ========== 计划列表 ==========

@router.get("/plans")
async def list_plans(
    order_no: str = Query(None),
    product_name: str = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    query = select(ProductionPlan)
    if order_no:
        query = query.where(ProductionPlan.order_no.ilike(f"%{order_no}%"))
    if product_name:
        query = query.where(ProductionPlan.product_name.ilike(f"%{product_name}%"))

    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar()

    query = query.order_by(ProductionPlan.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    plans = result.scalars().all()

    plan_list = []
    for p in plans:
        tasks_result = await db.execute(select(PlanTask).where(PlanTask.plan_id == p.id))
        tasks = tasks_result.scalars().all()
        # 一个计划的计划数量取第一个任务的数量（同一计划的任务数量相同）
        plan_qty = tasks[0].plan_qty if tasks else 0
        # 已完成数量取所有工序中最大的报工数量（工序是串行的）
        completed_qty = max((t.completed_qty for t in tasks), default=0)
        progress_percent = round(completed_qty / plan_qty * 100) if plan_qty > 0 else 0

        plan_dict = p.to_dict()
        plan_dict["plan_qty"] = plan_qty
        plan_dict["completed_qty"] = completed_qty
        plan_dict["progress_percent"] = progress_percent
        plan_list.append(plan_dict)

    return {"success": True, "data": plan_list, "total": total, "page": page, "page_size": page_size}


@router.get("/plans/export")
async def export_plans(
    order_no: str = Query(None),
    product_name: str = Query(None),
    db: AsyncSession = Depends(get_db),
):
    query = select(ProductionPlan).order_by(ProductionPlan.created_at.desc())
    if order_no:
        query = query.where(ProductionPlan.order_no.ilike(f"%{order_no}%"))
    if product_name:
        query = query.where(ProductionPlan.product_name.ilike(f"%{product_name}%"))

    result = await db.execute(query)
    plans = result.scalars().all()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "生产计划列表"
    headers = ["计划编号", "订单编号", "产品", "型号", "计划起止日期", "计划数量", "已完成数量", "进度%", "状态"]
    for col_idx, header in enumerate(headers, 1):
        ws.cell(row=1, column=col_idx, value=header)

    row_idx = 2
    for p in plans:
        tasks_result = await db.execute(select(PlanTask).where(PlanTask.plan_id == p.id))
        tasks = tasks_result.scalars().all()
        plan_qty = p.plan_qty
        completed_qty = max((t.completed_qty for t in tasks), default=0)
        progress = round(completed_qty / plan_qty * 100) if plan_qty > 0 else 0

        ws.cell(row=row_idx, column=1, value=p.plan_no)
        ws.cell(row=row_idx, column=2, value=p.order_no)
        ws.cell(row=row_idx, column=3, value=p.product_name)
        ws.cell(row=row_idx, column=4, value=p.product_model or "")
        ws.cell(
            row=row_idx,
            column=5,
            value=f"{p.plan_start_date.isoformat() if p.plan_start_date else ''} ~ {p.plan_end_date.isoformat() if p.plan_end_date else ''}",
        )
        ws.cell(row=row_idx, column=6, value=plan_qty)
        ws.cell(row=row_idx, column=7, value=completed_qty)
        ws.cell(row=row_idx, column=8, value=progress)
        ws.cell(row=row_idx, column=9, value=p.status)
        row_idx += 1

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)

    filename_ascii = f"production_plans_{date.today().isoformat()}.xlsx"
    filename_utf8 = quote(f"生产计划_{date.today().isoformat()}.xlsx")
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename={filename_ascii}; filename*=UTF-8''{filename_utf8}"
        },
    )


@router.get("/plans/{plan_id}")
async def get_plan(plan_id: int, db: AsyncSession = Depends(get_db)):
    plan = (await db.execute(select(ProductionPlan).where(ProductionPlan.id == plan_id))).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="计划不存在")

    tasks_result = await db.execute(select(PlanTask).where(PlanTask.plan_id == plan_id).order_by(PlanTask.id))
    tasks = tasks_result.scalars().all()

    return {"success": True, "plan": plan.to_dict(), "tasks": [t.to_dict() for t in tasks]}


# ========== 订单排产进度 ==========

@router.get("/order-progress")
async def order_progress(
    order_no: str = Query(None),
    product_name: str = Query(None),
    db: AsyncSession = Depends(get_db),
):
    query = select(ProductionPlan)
    if order_no:
        query = query.where(ProductionPlan.order_no.ilike(f"%{order_no}%"))
    if product_name:
        query = query.where(ProductionPlan.product_name.ilike(f"%{product_name}%"))

    result = await db.execute(query)
    plans = result.scalars().all()

    groups = defaultdict(lambda: {"planned_qty": 0, "completed_qty": 0})
    for p in plans:
        key = (p.order_no, p.product_name)
        tasks_result = await db.execute(select(PlanTask).where(PlanTask.plan_id == p.id))
        tasks = tasks_result.scalars().all()
        groups[key]["planned_qty"] += int(p.plan_qty or 0)
        groups[key]["completed_qty"] += max((t.completed_qty for t in tasks), default=0)

    data = []
    order_qty_cache: dict[tuple[str, str], int | None] = {}
    for (order_no_val, product_name_val), stats in groups.items():
        planned_qty = stats["planned_qty"]
        completed_qty = stats["completed_qty"]
        progress_percent = round(completed_qty / planned_qty * 100) if planned_qty > 0 else 0
        cache_key = (order_no_val, product_name_val)
        if cache_key not in order_qty_cache:
            order_id = (
                await db.execute(select(Order.id).where(Order.order_no == order_no_val))
            ).scalar_one_or_none()
            if not order_id:
                order_qty_cache[cache_key] = None
            else:
                qty = (
                    await db.execute(
                        select(OrderItem.quantity).where(
                            OrderItem.order_id == order_id,
                            OrderItem.product_name == product_name_val,
                        )
                    )
                ).scalar_one_or_none()
                order_qty_cache[cache_key] = int(qty) if qty is not None else None
        order_qty = order_qty_cache[cache_key]
        unplanned_qty = (order_qty - planned_qty) if (order_qty is not None) else None
        data.append({
            "order_no": order_no_val,
            "product_name": product_name_val,
            "order_qty": order_qty,
            "planned_qty": planned_qty,
            "unplanned_qty": unplanned_qty,
            "completed_qty": completed_qty,
            "progress_percent": progress_percent,
        })

    return {"success": True, "data": data}
