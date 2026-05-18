#!/usr/bin/env python3
"""测试/演示环境：写入或清空各业务模块演示数据。

用法：
  python scripts/demo_data.py seed          # 预览将写入的内容
  python scripts/demo_data.py seed --yes    # 写入数据库
  python scripts/demo_data.py clear         # 预览将清空的表
  python scripts/demo_data.py clear --yes   # 清空业务数据（保留表结构）
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse

ROOT = Path(os.environ.get("PROJECT_ROOT", Path(__file__).resolve().parent.parent)).resolve()
BACKEND = ROOT / "backend"

for p in (str(ROOT), str(BACKEND)):
    if p not in sys.path:
        sys.path.insert(0, p)

try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    load_dotenv(BACKEND / ".env")
except ImportError:
    pass

# 固定演示业务编号（幂等：已存在则跳过）
DEMO_ORDER_1 = "DEMO-ORD-001"
DEMO_ORDER_2 = "DEMO-ORD-002"
DEMO_PLAN_1 = "DEMO-PLAN-001"
DEMO_PLAN_2 = "DEMO-PLAN-002"
DEMO_QT_1 = "DEMO-QT-001"
DEMO_QT_2 = "DEMO-QT-002"
DEMO_WO = "DEMO-WO-001"

BOM_SAMPLES = [
    (
        "demo_quotation_bom.txt",
        """# 钢制家具 BOM 演示（名称 | 规格 | 数量 | 单位）

SPCC 冷轧钢板 | 0.7mm | 18 | kg
SPCC 冷轧钢板 | 0.8mm | 6 | kg
粉末涂料 | 环氧聚酯 | 2.5 | kg
门锁 | 标准 | 1 | 个
铰链 | 普通钢 | 8 | 个
导轨 | 二节 450mm | 2 | 个
包装纸箱 | 三层瓦楞 | 1 | 个
""",
    ),
    (
        "demo_quotation_bom.csv",
        """物料名称,规格,数量,单位
SPCC 冷轧钢板,0.7mm,18,kg
SPCC 冷轧钢板,0.8mm,6,kg
粉末涂料,环氧聚酯,2.5,kg
门锁,标准,1,个
铰链,普通钢,8,个
导轨,二节 450mm,2,个
包装纸箱,三层瓦楞,1,个
""",
    ),
]

DEFAULT_ADMIN_PERMS = {
    "design": True,
    "quotation": True,
    "order": True,
    "production_plan": True,
    "production_report": True,
    "equipment": True,
    "maintenance_execution": True,
    "system": True,
}


def _hash_password(plain: str) -> str:
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


def _ensure_bom_files() -> list[str]:
    out_dir = ROOT / "docs" / "bom_samples"
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for name, content in BOM_SAMPLES:
        path = out_dir / name
        if not path.exists():
            path.write_text(content.strip() + "\n", encoding="utf-8")
            written.append(str(path))
    return written


def _build_database_url() -> str:
    explicit = os.getenv("DATABASE_URL")
    if explicit:
        return explicit
    db_host = os.getenv("DB_HOST", "localhost")
    db_port = os.getenv("DB_PORT", "5432")
    db_name = os.getenv("DB_NAME", "steel_factory")
    db_user = os.getenv("DB_USER", "postgres")
    db_password = quote_plus(os.getenv("DB_PASSWORD", ""))
    return f"postgresql+asyncpg://{db_user}:{db_password}@{db_host}:{db_port}/{db_name}"


def _asyncpg_dsn(url: str) -> str:
    if url.startswith("postgresql+asyncpg://"):
        return "postgresql://" + url[len("postgresql+asyncpg://") :]
    return url


def _dsn_for_log(url: str) -> str:
    try:
        u = urlparse(url.replace("postgresql+asyncpg://", "postgresql://"))
        host = u.hostname or "?"
        db = (u.path or "/").lstrip("/") or "?"
        user = u.username or "?"
        return f"{user}@{host}/{db}"
    except Exception:
        return "(无法解析)"


def _quote_ident(schema: str, table: str) -> str:
    def q(s: str) -> str:
        return '"' + s.replace('"', '""') + '"'

    return f"{q(schema)}.{q(table)}"


async def cmd_clear(*, execute: bool) -> None:
    import asyncpg

    from app.core.database import SCHEMAS

    url = _build_database_url()
    dsn = _asyncpg_dsn(url)
    print(f"目标库（脱敏）: {_dsn_for_log(url)}")
    print(f"涉及 schema: {', '.join(SCHEMAS)}")
    print()

    conn = await asyncpg.connect(dsn)
    try:
        dbname = await conn.fetchval("SELECT current_database()")
        print(f"已连接数据库名: {dbname}")

        rows = await conn.fetch(
            """
            SELECT schemaname, tablename
            FROM pg_tables
            WHERE schemaname = ANY($1::text[])
            ORDER BY schemaname, tablename
            """,
            list(SCHEMAS),
        )
        if not rows:
            print("未找到任何业务表，退出。")
            return

        targets = [_quote_ident(r["schemaname"], r["tablename"]) for r in rows]
        print(f"将 TRUNCATE 的表（共 {len(targets)} 张）:")
        for r in rows:
            print(f"  - {r['schemaname']}.{r['tablename']}")

        if not execute:
            print()
            print("未加 --yes，未执行任何写入。若确认清空，请追加: --yes")
            return

        sql = "TRUNCATE TABLE " + ", ".join(targets) + " RESTART IDENTITY CASCADE"
        async with conn.transaction():
            await conn.execute(sql)
        print()
        print("已执行 TRUNCATE（业务数据已清空，表结构保留）。")
        print("提示：清空后请运行 seed --yes 重新写入演示数据；admin 用户需重新种子或首次登录时自动创建。")
    finally:
        await conn.close()


async def cmd_seed(*, execute: bool) -> None:
    from sqlalchemy import select

    from app.core.config import load_config
    from app.core.database import async_session_factory, init_db
    from app.modules.design.models import DesignRecord
    from app.modules.equipment.models import Equipment
    from app.modules.maintenance.models import MaintenanceTask, WorkOrder
    from app.modules.maintenance.router import generate_due_tasks
    from app.modules.order.models import Order, OrderItem
    from app.modules.platform.models import User
    from app.modules.production_plan.models import PlanTask, ProductionPlan
    from app.modules.production_report.models import WorkReport
    from app.modules.quotation.calculator import BomCostCalculator
    from app.modules.quotation.defaults import yaml_rate_defaults
    from app.modules.quotation.models import CostLock, MaterialPrice, Quotation, SeriesRate

    stats: dict[str, int] = {}

    def bump(key: str, n: int = 1) -> None:
        stats[key] = stats.get(key, 0) + n

    await init_db()

    d_rates = yaml_rate_defaults()
    default_rates = {
        "waste_rate": d_rates["waste_rate"],
        "manufacture_rate": d_rates["manufacture_rate"],
        "management_rate": d_rates["management_rate"],
        "profit_margin": d_rates["profit_margin"],
        "tax_rate": d_rates["tax_rate"],
    }

    series_list = [
        {"series_code": "activity_cabinet", "series_name": "活动柜"},
        {"series_code": "wall_cabinet", "series_name": "靠墙柜"},
        {"series_code": "file_cabinet", "series_name": "文件柜"},
        {"series_code": "tool_cabinet", "series_name": "工具柜"},
        {"series_code": "locker_cabinet", "series_name": "更衣柜"},
    ]

    material_rows = [
        ("SPCC 冷轧钢板", "0.5mm", "kg", 4.20),
        ("SPCC 冷轧钢板", "0.6mm", "kg", 4.30),
        ("SPCC 冷轧钢板", "0.7mm", "kg", 4.45),
        ("SPCC 冷轧钢板", "0.8mm", "kg", 4.60),
        ("SPCC 冷轧钢板", "1.0mm", "kg", 4.90),
        ("粉末涂料", "环氧聚酯", "kg", 15.00),
        ("门锁", "标准", "个", 18.00),
        ("铰链", "普通钢", "个", 4.50),
        ("导轨", "二节 450mm", "个", 16.00),
        ("包装纸箱", "三层瓦楞", "个", 12.00),
    ]

    demo_bom = [
        {"name": "SPCC 冷轧钢板", "spec": "0.7mm", "unit": "kg", "quantity": 12},
        {"name": "粉末涂料", "spec": "环氧聚酯", "unit": "kg", "quantity": 1.5},
        {"name": "门锁", "spec": "标准", "unit": "个", "quantity": 1},
        {"name": "铰链", "spec": "普通钢", "unit": "个", "quantity": 4},
    ]

    today = date.today()
    plan_start = today
    plan_end = today + timedelta(days=14)
    delivery = today + timedelta(days=30)

    async with async_session_factory() as session:
        # --- platform ---
        users_spec = [
            {
                "username": "admin",
                "display_name": "系统管理员",
                "password": "admin123",
                "menu_permissions": DEFAULT_ADMIN_PERMS.copy(),
                "department": "工厂",
                "team": None,
                "job_title": "管理员",
            },
            {
                "username": "demo_sales",
                "display_name": "演示销售",
                "password": "demo123456",
                "menu_permissions": {
                    "design": True,
                    "quotation": True,
                    "order": True,
                    "production_plan": False,
                    "production_report": False,
                    "equipment": False,
                    "maintenance_execution": False,
                    "system": False,
                },
                "department": "财务",
                "team": None,
                "job_title": "销售",
            },
            {
                "username": "demo_operator",
                "display_name": "演示下料工",
                "password": "demo123456",
                "menu_permissions": {
                    "design": False,
                    "quotation": False,
                    "order": False,
                    "production_plan": True,
                    "production_report": True,
                    "equipment": True,
                    "maintenance_execution": True,
                    "system": False,
                },
                "department": "工厂",
                "team": "cutting-1",
                "job_title": "操作工",
            },
        ]
        for spec in users_spec:
            row = (
                await session.execute(select(User).where(User.username == spec["username"]))
            ).scalar_one_or_none()
            if row:
                if spec["username"] == "admin":
                    merged = {**DEFAULT_ADMIN_PERMS, **(row.menu_permissions or {})}
                    if execute and merged != (row.menu_permissions or {}):
                        row.menu_permissions = merged
                        bump("users_updated")
                continue
            if execute:
                session.add(
                    User(
                        username=spec["username"],
                        display_name=spec["display_name"],
                        password_hash=_hash_password(spec["password"]),
                        menu_permissions=spec["menu_permissions"],
                        department=spec["department"],
                        team=spec["team"],
                        job_title=spec["job_title"],
                        status="active",
                    )
                )
            bump("users")

        # --- quotation masters ---
        existing_rates = {
            r.series_code: r
            for r in (await session.execute(select(SeriesRate))).scalars().all()
        }
        for s in series_list:
            if s["series_code"] in existing_rates:
                continue
            if execute:
                session.add(SeriesRate(series_code=s["series_code"], series_name=s["series_name"], **default_rates))
            bump("series_rates")

        price_map = {
            (r.material_name, r.model, r.unit): r
            for r in (await session.execute(select(MaterialPrice))).scalars().all()
        }
        inserted_price_keys: set[tuple[str, str, str]] = set()
        for material_name, model, unit, purchase_price in material_rows:
            key = (material_name, model, unit)
            if key in price_map or key in inserted_price_keys:
                continue
            if execute:
                session.add(
                    MaterialPrice(
                        material_name=material_name,
                        model=model,
                        unit=unit,
                        purchase_price=purchase_price,
                    )
                )
            bump("material_prices")
            inserted_price_keys.add(key)

        if execute:
            await session.flush()
            price_map = {
                (r.material_name, r.model, r.unit): r
                for r in (await session.execute(select(MaterialPrice))).scalars().all()
            }

        def resolve_bom(raw: list[dict]) -> list[dict]:
            out = []
            for item in raw:
                name = item["name"]
                spec = item.get("spec", "")
                unit = item.get("unit", "")
                qty = float(item.get("quantity", 0))
                row = price_map.get((name, spec, unit))
                unit_price = float(row.purchase_price) if row else 0.0
                out.append(
                    {
                        **item,
                        "unit_price": round(unit_price, 2),
                        "subtotal": round(unit_price * qty, 2),
                    }
                )
            return out

        q_config = load_config("quotation")
        calc = BomCostCalculator(q_config)

        # --- design ---
        design_specs = [
            {
                "user_input": "帮我设计一个800宽的活动柜，2个抽屉",
                "params": {
                    "series_code": "activity_cabinet",
                    "series_name": "活动柜",
                    "width": 800,
                    "depth": 600,
                    "height": 1200,
                    "drawer_count": 2,
                },
                "status": "draft",
            },
            {
                "user_input": "文件柜 900×450×1850，四抽屉",
                "params": {
                    "series_code": "file_cabinet",
                    "series_name": "文件柜",
                    "width": 900,
                    "depth": 450,
                    "height": 1850,
                    "drawer_count": 4,
                },
                "status": "confirmed",
                "packaging_method": "纸箱+护角",
            },
        ]
        design_n = len((await session.execute(select(DesignRecord.id))).scalars().all())
        if design_n < len(design_specs):
            if execute:
                for spec in design_specs[design_n:]:
                    session.add(
                        DesignRecord(
                            created_by="admin",
                            user_input=spec["user_input"],
                            ai_reply="（演示数据）已根据您的描述生成参数草案。",
                            params=spec["params"],
                            status=spec["status"],
                            packaging_method=spec.get("packaging_method"),
                        )
                    )
                    bump("design_records")
            else:
                bump("design_records", len(design_specs) - design_n)

        # --- orders ---
        orders_spec = [
            {
                "order_no": DEMO_ORDER_1,
                "customer_name": "南京维拓科技（演示）",
                "contact_person": "张经理",
                "contact_phone": "13800001111",
                "customer_address": "江苏省南京市江宁区演示路 88 号",
                "order_date": delivery,
                "total_amount": 1995.00,
                "status": "已确认",
                "remarks": "演示订单-活动柜",
                "items": [
                    {
                        "product_name": "活动柜",
                        "model": "LG-800",
                        "quantity": 10,
                        "unit_price": 199.50,
                    }
                ],
            },
            {
                "order_no": DEMO_ORDER_2,
                "customer_name": "华东仓储中心（演示）",
                "contact_person": "李主管",
                "contact_phone": "13900002222",
                "customer_address": "上海市浦东新区演示大道 1 号",
                "order_date": delivery + timedelta(days=7),
                "total_amount": 3580.00,
                "status": "待确认",
                "remarks": "演示订单-文件柜",
                "items": [
                    {
                        "product_name": "文件柜",
                        "model": "WJ-900",
                        "quantity": 5,
                        "unit_price": 716.00,
                    }
                ],
            },
        ]
        for o_spec in orders_spec:
            existing = (
                await session.execute(select(Order).where(Order.order_no == o_spec["order_no"]))
            ).scalar_one_or_none()
            if existing:
                continue
            if not execute:
                bump("orders")
                bump("order_items", len(o_spec["items"]))
                continue
            order = Order(
                order_no=o_spec["order_no"],
                customer_name=o_spec["customer_name"],
                contact_person=o_spec["contact_person"],
                contact_phone=o_spec["contact_phone"],
                customer_address=o_spec["customer_address"],
                order_date=o_spec["order_date"],
                total_amount=o_spec["total_amount"],
                status=o_spec["status"],
                remarks=o_spec["remarks"],
                created_by="demo_sales",
            )
            session.add(order)
            await session.flush()
            for line in o_spec["items"]:
                session.add(
                    OrderItem(
                        order_id=order.id,
                        product_type="line",
                        product_name=line["product_name"],
                        product_params={"model": line["model"]},
                        quantity=line["quantity"],
                        unit_price=line["unit_price"],
                    )
                )
                bump("order_items")
            bump("orders")

        # --- quotations ---
        qt_specs = [
            {
                "quotation_no": DEMO_QT_1,
                "product_name": "演示活动柜",
                "series_code": "activity_cabinet",
                "series_name": "活动柜",
                "quantity": 100,
            },
            {
                "quotation_no": DEMO_QT_2,
                "product_name": "演示文件柜",
                "series_code": "file_cabinet",
                "series_name": "文件柜",
                "quantity": 50,
            },
        ]
        for q_spec in qt_specs:
            existing_q = (
                await session.execute(
                    select(Quotation).where(Quotation.quotation_no == q_spec["quotation_no"])
                )
            ).scalar_one_or_none()
            if existing_q:
                continue
            bom = resolve_bom(demo_bom) if execute else demo_bom
            calc_result = calc.calculate(
                bom_items=bom if execute else demo_bom,
                quantity=q_spec["quantity"],
                **default_rates,
            )
            if not execute:
                bump("quotations")
                continue
            valid_until = datetime.now() + timedelta(days=30)
            session.add(
                Quotation(
                    quotation_no=q_spec["quotation_no"],
                    customer_name="演示客户",
                    product_name=q_spec["product_name"],
                    product_spec="演示规格",
                    quantity=q_spec["quantity"],
                    series_code=q_spec["series_code"],
                    series_name=q_spec["series_name"],
                    unit_price=calc_result.get("unit_price"),
                    bom_config=bom,
                    material_cost=calc_result["material_cost"],
                    waste_cost=calc_result["waste_cost"],
                    manufacture_cost=calc_result["manufacture_cost"],
                    management_cost=calc_result["management_cost"],
                    total_cost=calc_result["total_cost"],
                    profit_margin=calc_result["profit"]["margin"],
                    profit_amount=calc_result["profit"]["amount"],
                    tax_rate=calc_result["tax"]["rate"],
                    tax_amount=calc_result["tax"]["amount"],
                    total_amount=calc_result["total_amount"],
                    waste_rate=default_rates["waste_rate"],
                    manufacture_rate=default_rates["manufacture_rate"],
                    management_rate=default_rates["management_rate"],
                    valid_until=valid_until,
                    status="draft",
                    created_by="demo_sales",
                    notes="演示报价单",
                )
            )
            await session.flush()
            bump("quotations")

        # cost lock for first quotation
        q1 = (
            await session.execute(select(Quotation).where(Quotation.quotation_no == DEMO_QT_1))
        ).scalar_one_or_none()
        if q1:
            cl_exists = (
                await session.execute(select(CostLock).where(CostLock.quotation_id == q1.id))
            ).scalar_one_or_none()
            if not cl_exists:
                if execute:
                    session.add(
                        CostLock(
                            quotation_id=q1.id,
                            quotation_no=q1.quotation_no,
                            lock_data={
                                "locked_costs": [
                                    ["材料成本", float(q1.material_cost or 0), "—"],
                                    ["总成本", float(q1.total_cost or 0), "—"],
                                ],
                                "bom_details": q1.bom_config or [],
                            },
                            locked_by="admin",
                        )
                    )
                bump("cost_locks")

        # --- equipment ---
        equip_specs = [
            ("DEMO-EQ-001", "1号冲床", "JH21-110", "冲床", "下料"),
            ("DEMO-EQ-002", "1号剪板机", "QC12K-6x3200", "剪板机", "下料"),
            ("DEMO-EQ-003", "1号折弯机", "WC67K-100/3200", "折弯机", "折弯"),
            ("DEMO-EQ-004", "1号喷涂线", "PT-L800", "喷涂线", "喷涂"),
        ]
        equip_by_no: dict[str, Equipment] = {}
        for no, name, model, etype, process in equip_specs:
            row = (
                await session.execute(select(Equipment).where(Equipment.equipment_no == no))
            ).scalar_one_or_none()
            if row:
                equip_by_no[no] = row
                continue
            if execute:
                row = Equipment(
                    equipment_no=no,
                    name=name,
                    model=model,
                    equipment_type=etype,
                    process=process,
                    remark="演示设备",
                    is_deleted=False,
                )
                session.add(row)
                await session.flush()
                equip_by_no[no] = row
            bump("equipments")

        if execute:
            equip_by_no = {
                e.equipment_no: e
                for e in (await session.execute(select(Equipment).where(Equipment.is_deleted == False))).scalars().all()
            }

        # --- production plans & tasks ---
        pp_cfg = load_config("production_plan")
        processes = {p["code"]: p for p in pp_cfg.get("processes", [])}
        teams = {t["code"]: t for t in pp_cfg.get("teams", [])}

        plans_spec = [
            {
                "plan_no": DEMO_PLAN_1,
                "order_no": DEMO_ORDER_1,
                "product_name": "活动柜",
                "product_model": "LG-800",
                "plan_qty": 10,
                "completed_qty": 5,
                "status": "进行中",
                "task_prefix": "DEMO-TASK-1",
            },
            {
                "plan_no": DEMO_PLAN_2,
                "order_no": DEMO_ORDER_2,
                "product_name": "文件柜",
                "product_model": "WJ-900",
                "plan_qty": 5,
                "completed_qty": 0,
                "status": "进行中",
                "task_prefix": "DEMO-TASK-2",
            },
        ]

        task_defs = [
            ("cutting", "cutting-1"),
            ("bending", "bending-1"),
            ("spraying", "spraying-1"),
            ("packing", "packing-1"),
        ]

        first_cutting_task_id: int | None = None

        for p_spec in plans_spec:
            plan = (
                await session.execute(
                    select(ProductionPlan).where(ProductionPlan.plan_no == p_spec["plan_no"])
                )
            ).scalar_one_or_none()
            if not plan:
                if not execute:
                    bump("plans")
                    bump("plan_tasks", len(task_defs))
                    continue
                plan = ProductionPlan(
                    plan_no=p_spec["plan_no"],
                    order_no=p_spec["order_no"],
                    product_name=p_spec["product_name"],
                    product_model=p_spec["product_model"],
                    plan_date=plan_start,
                    plan_start_date=plan_start,
                    plan_end_date=plan_end,
                    plan_qty=p_spec["plan_qty"],
                    completed_qty=p_spec["completed_qty"],
                    status=p_spec["status"],
                )
                session.add(plan)
                await session.flush()
                bump("plans")

            for idx, (proc_code, team_code) in enumerate(task_defs, start=1):
                task_no = f"{p_spec['task_prefix']}-{idx:02d}"
                existing_task = (
                    await session.execute(select(PlanTask).where(PlanTask.task_no == task_no))
                ).scalar_one_or_none()
                if existing_task:
                    if proc_code == "cutting" and p_spec["plan_no"] == DEMO_PLAN_1:
                        first_cutting_task_id = existing_task.id
                    continue
                proc = processes.get(proc_code, {})
                team = teams.get(team_code, {})
                completed = 5 if proc_code == "cutting" and p_spec["plan_no"] == DEMO_PLAN_1 else 0
                qualified = 4 if completed else 0
                defective = 1 if completed else 0
                status = "生产中" if completed else "待生产"
                if not execute:
                    bump("plan_tasks")
                    if proc_code == "cutting" and p_spec["plan_no"] == DEMO_PLAN_1:
                        bump("work_reports")
                    continue
                task = PlanTask(
                    plan_id=plan.id,
                    task_no=task_no,
                    plan_no=plan.plan_no,
                    order_no=plan.order_no,
                    product_name=plan.product_name,
                    product_model=plan.product_model,
                    process_code=proc_code,
                    process_name=proc.get("name", proc_code),
                    plan_date=plan_start,
                    plan_start_date=plan_start,
                    plan_end_date=plan_end,
                    team_code=team_code,
                    team_name=team.get("displayName") or team.get("name", team_code),
                    plan_qty=plan.plan_qty,
                    completed_qty=completed,
                    qualified_qty=qualified,
                    defective_qty=defective,
                    status=status,
                )
                session.add(task)
                await session.flush()
                bump("plan_tasks")
                if proc_code == "cutting" and p_spec["plan_no"] == DEMO_PLAN_1:
                    first_cutting_task_id = task.id

        # --- work report (下料任务报工 5 件) ---
        if first_cutting_task_id:
            wr_exists = (
                await session.execute(
                    select(WorkReport).where(WorkReport.task_id == first_cutting_task_id)
                )
            ).scalar_one_or_none()
            if not wr_exists:
                task_row = (
                    await session.execute(select(PlanTask).where(PlanTask.id == first_cutting_task_id))
                ).scalar_one_or_none()
                if task_row and execute:
                    session.add(
                        WorkReport(
                            task_id=task_row.id,
                            task_no=task_row.task_no,
                            plan_no=task_row.plan_no,
                            order_no=task_row.order_no,
                            product_name=task_row.product_name,
                            product_model=task_row.product_model,
                            process_code=task_row.process_code,
                            process_name=task_row.process_name,
                            team_code=task_row.team_code,
                            team_name=task_row.team_name,
                            reported_qty=5,
                            qualified_qty=4,
                            rework_qty=1,
                            scrap_qty=0,
                            defective_qty=0,
                            report_date=today,
                            reported_by="demo_operator",
                        )
                    )
                bump("work_reports")

        # --- maintenance tasks (today) ---
        if execute:
            created_maint = await generate_due_tasks(session, today)
            if created_maint:
                bump("maintenance_tasks", created_maint)
        else:
            bump("maintenance_tasks")

        # --- maintenance work order ---
        eq = equip_by_no.get("DEMO-EQ-001")
        if eq:
            wo_exists = (
                await session.execute(select(WorkOrder).where(WorkOrder.work_order_no == DEMO_WO))
            ).scalar_one_or_none()
            if not wo_exists:
                if execute:
                    session.add(
                        WorkOrder(
                            work_order_no=DEMO_WO,
                            equipment_id=eq.id,
                            equipment_no=eq.equipment_no,
                            equipment_name=eq.name,
                            equipment_type=eq.equipment_type,
                            fault_description="演示：液压站压力偏低，需检查滤芯",
                            source="手动创建",
                            status="待处理",
                        )
                    )
                bump("work_orders")

        if execute:
            await session.commit()
        else:
            await session.rollback()

    print("=== 演示数据种子" + ("（已写入）" if execute else "（预览，未写入）") + " ===")
    for key in sorted(stats.keys()):
        print(f"  {key}: +{stats[key]}")
    if not execute:
        print()
        print("未加 --yes，未写入数据库。确认后请执行: --yes")


def main() -> None:
    parser = argparse.ArgumentParser(description="测试环境演示数据：seed（写入）/ clear（清空）")
    parser.add_argument("action", choices=("seed", "clear"), help="seed=写入演示数据, clear=清空业务表")
    parser.add_argument("--yes", action="store_true", help="确认执行（否则仅预览）")
    args = parser.parse_args()

    if args.action == "clear":
        asyncio.run(cmd_clear(execute=args.yes))
        return

    new_files = _ensure_bom_files()
    if new_files:
        print("已写入 BOM 样例文件：")
        for p in new_files:
            print(f"  - {p}")
    else:
        print(f"BOM 样例目录: {ROOT / 'docs' / 'bom_samples'}")
    print()
    asyncio.run(cmd_seed(execute=args.yes))


if __name__ == "__main__":
    main()
