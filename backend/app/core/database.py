"""数据库连接与会话管理（单库多 schema）。"""
from __future__ import annotations

import logging
import os

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base
from sqlalchemy.pool import NullPool

logger = logging.getLogger("app.database")

# 所有模块共享的 schema 列表；新增模块时在这里登记
SCHEMAS: tuple[str, ...] = ("platform", "design", "quotation", "order", "production_plan", "production_report", "equipment", "maintenance", "products", "hardware")


def _build_database_url() -> str:
    """优先使用 ``DATABASE_URL``，否则从 DB_* 环境变量拼装。"""
    from urllib.parse import quote_plus

    explicit = os.getenv("DATABASE_URL")
    if explicit:
        return explicit

    db_host = os.getenv("DB_HOST", "localhost")
    db_port = os.getenv("DB_PORT", "5432")
    db_name = os.getenv("DB_NAME", "steel_factory")
    db_user = os.getenv("DB_USER", "postgres")
    db_password = os.getenv("DB_PASSWORD", "")
    # 密码可能含特殊字符，需要 URL 编码
    encoded_password = quote_plus(db_password)
    return f"postgresql+asyncpg://{db_user}:{encoded_password}@{db_host}:{db_port}/{db_name}"


DATABASE_URL = _build_database_url()

_under_pytest = os.environ.get("UNDER_PYTEST", "").lower() in ("1", "true", "yes")

_engine_kw: dict = {
    "echo": os.getenv("DEBUG", "false").lower() == "true",
}
if _under_pytest:
    # pytest + Starlette TestClient 下避免连接复用与 asyncpg 的并发限制冲突
    _engine_kw["poolclass"] = NullPool
else:
    _engine_kw["pool_size"] = int(os.getenv("DB_POOL_SIZE", "10"))
    _engine_kw["max_overflow"] = int(os.getenv("DB_MAX_OVERFLOW", "20"))
    _engine_kw["pool_timeout"] = 30
    _engine_kw["pool_recycle"] = 3600

engine = create_async_engine(DATABASE_URL, **_engine_kw)

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

Base = declarative_base()


async def get_db() -> AsyncSession:
    """FastAPI 依赖：获取数据库会话，正常结束时提交，异常时回滚。"""
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def init_db() -> None:
    """启动时初始化：建 schema → 按 ORM 模型建表（缺则建，已存在表不自动改列）。

    新环境以 ORM 为结构唯一来源；已有库若与模型不一致需自行处理或后续再接迁移工具。
    """
    # 显式导入所有模型，确保 Base.metadata 包含所有表定义
    from app.modules.platform.models import User  # noqa: F401
    from app.modules.design.models import DesignRecord  # noqa: F401
    from app.modules.quotation.models import (  # noqa: F401
        Quotation, CostLock, MaterialPrice, SeriesRate,
    )
    from app.modules.order.models import Order, OrderItem  # noqa: F401
    from app.modules.production_plan.models import ProductionPlan, PlanTask  # noqa: F401
    from app.modules.production_report.models import WorkReport  # noqa: F401
    from app.modules.equipment.models import Equipment  # noqa: F401
    from app.modules.maintenance.models import MaintenanceTask, WorkOrder  # noqa: F401
    from app.modules.product.models import Product, ProductCategory, BomItem, ProcessStep, QualityInspection  # noqa: F401
    from app.modules.hardware.models import HardwarePart  # noqa: F401

    logger.info("开始初始化数据库 schema: %s", ", ".join(SCHEMAS))
    async with engine.begin() as conn:
        # 1. 创建所有 schema
        for schema in SCHEMAS:
            await conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))

        # 2. 基于 ORM 模型建表（缺则建，已存在不动）
        await conn.run_sync(Base.metadata.create_all)
        logger.info("数据库表初始化完成")

        # 3. 兼容既有部署：create_all 不会给已存在的旧表补新增列，这里补齐产品型号字段。
        await conn.execute(text("ALTER TABLE production_plan.plans ADD COLUMN IF NOT EXISTS product_model VARCHAR(200)"))
        await conn.execute(text("ALTER TABLE production_plan.plan_tasks ADD COLUMN IF NOT EXISTS product_model VARCHAR(200)"))
        await conn.execute(text("ALTER TABLE production_report.work_reports ADD COLUMN IF NOT EXISTS product_model VARCHAR(200)"))
        await conn.execute(text(
            """
            UPDATE production_plan.plan_tasks AS t
            SET product_model = p.product_model
            FROM production_plan.plans AS p
            WHERE t.plan_id = p.id
              AND t.product_model IS NULL
              AND p.product_model IS NOT NULL
            """
        ))
        await conn.execute(text(
            "ALTER TABLE quotation.quotations ADD COLUMN IF NOT EXISTS series_name VARCHAR(100)"
        ))
        await conn.execute(text(
            "ALTER TABLE quotation.quotations ADD COLUMN IF NOT EXISTS unit_price NUMERIC(10, 2)"
        ))
        # 产品模块：缩略图与 GLB 3D 模型
        await conn.execute(text("ALTER TABLE products.products ADD COLUMN IF NOT EXISTS thumbnail_data BYTEA"))
        await conn.execute(text("ALTER TABLE products.products ADD COLUMN IF NOT EXISTS glb_file_data BYTEA"))
        await conn.execute(text("ALTER TABLE products.products ADD COLUMN IF NOT EXISTS drawing_data BYTEA"))
        await conn.execute(text("ALTER TABLE products.products ADD COLUMN IF NOT EXISTS status VARCHAR(20) DEFAULT 'active'"))
        await conn.execute(text("ALTER TABLE products.products ADD COLUMN IF NOT EXISTS exploded_drawing_data BYTEA"))
        await conn.execute(text("ALTER TABLE products.products ADD COLUMN IF NOT EXISTS exploded_glb_data BYTEA"))
        await conn.execute(text("ALTER TABLE products.products ADD COLUMN IF NOT EXISTS explosion_config JSONB"))
        # 质量标准：检验图片 URL
        await conn.execute(text("ALTER TABLE products.quality_inspections ADD COLUMN IF NOT EXISTS measure_image VARCHAR(500) DEFAULT ''"))
        await conn.execute(text("ALTER TABLE products.quality_inspections ADD COLUMN IF NOT EXISTS ok_image VARCHAR(500) DEFAULT ''"))
        await conn.execute(text("ALTER TABLE products.quality_inspections ADD COLUMN IF NOT EXISTS ng_image VARCHAR(500) DEFAULT ''"))
        # 工艺路线：业务场景标签
        await conn.execute(text("ALTER TABLE products.process_steps ADD COLUMN IF NOT EXISTS context VARCHAR(30) DEFAULT ''"))
        # BOM：来源字段（make/buy）
        await conn.execute(text("ALTER TABLE products.boms ADD COLUMN IF NOT EXISTS source VARCHAR(20) DEFAULT 'make'"))
        # BOM：零件级 3D/2D 资产（装配体解析）
        await conn.execute(text("ALTER TABLE products.boms ADD COLUMN IF NOT EXISTS thumbnail_data BYTEA"))
        await conn.execute(text("ALTER TABLE products.boms ADD COLUMN IF NOT EXISTS glb_file_data BYTEA"))
        await conn.execute(text("ALTER TABLE products.boms ADD COLUMN IF NOT EXISTS drawing_data BYTEA"))
        # 工艺路线：SOP 文档和图片（向前兼容）
        await conn.execute(text("ALTER TABLE products.process_steps ADD COLUMN IF NOT EXISTS sop_text TEXT DEFAULT ''"))
        await conn.execute(text("ALTER TABLE products.process_steps ADD COLUMN IF NOT EXISTS sop_images TEXT[] DEFAULT '{}'"))
        await conn.execute(text("ALTER TABLE products.process_steps ADD COLUMN IF NOT EXISTS sop_file VARCHAR(500) DEFAULT ''"))
        logger.info("数据库字段兼容处理完成", extra={"details": {"schemas": list(SCHEMAS)}})

        # 4. 预置产品默认分类（表为空时填充）
        await _seed_default_product_categories(conn)

    # 5. 为已有 STEP 文件的产品自动生成 BOM/工艺/质量模拟数据（在 session 中执行）
    await _seed_product_mock_data()


async def _seed_default_product_categories(conn) -> None:
    """预置产品默认分类（仅当 product_categories 表为空时执行）。"""
    from sqlalchemy import text as sa_text

    result = await conn.execute(sa_text('SELECT 1 FROM products.product_categories LIMIT 1'))
    if result.first() is not None:
        return

    await conn.execute(sa_text("""
        INSERT INTO products.product_categories (id, name, parent_id, sort_order) VALUES
        (1,  '标准件',   NULL, 1),
        (2,  '定制件',   NULL, 2),
        (3,  '螺栓',     1,    1),
        (4,  '齿轮',     1,    2),
        (5,  '垫圈',     1,    3),
        (6,  '螺母',     1,    4),
        (7,  '销轴',     1,    5),
        (8,  '结构支架', 2,    1),
        (9,  '连接板',   2,    2),
        (10, '壳体',     2,    3),
        (11, '转轴',     2,    4)
    """))
    await conn.execute(sa_text("SELECT setval('products.product_categories_id_seq', 12, false)"))
    logger.info("预置产品默认分类完成，共 11 条")


async def _seed_product_mock_data() -> None:
    """为所有已有 STEP 文件的产品自动填充 BOM/工艺/质量模拟数据（各部分独立检查）。"""
    from app.modules.product.models import Product
    from app.modules.product.router import seed_product_mock_data

    async with async_session_factory() as session:
        result = await session.execute(
            select(Product).where(Product.step_file_data.isnot(None))
        )
        products = result.scalars().all()

        for product in products:
            await seed_product_mock_data(product.id, product.name, session)

        await session.commit()


async def seed_demo_data() -> None:
    """启动时填充演示数据（仅当表为空时执行）。"""
    async with async_session_factory() as session:
        from sqlalchemy import select
        from app.modules.quotation.defaults import yaml_rate_defaults
        from app.modules.quotation.models import MaterialPrice, SeriesRate

        series_list = [
            {"series_code": "activity_cabinet", "series_name": "活动柜"},
            {"series_code": "wall_cabinet", "series_name": "靠墙柜"},
            {"series_code": "file_cabinet", "series_name": "文件柜"},
            {"series_code": "tool_cabinet", "series_name": "工具柜"},
            {"series_code": "locker_cabinet", "series_name": "更衣柜"},
        ]
        d = yaml_rate_defaults()
        default_rates = {
            "waste_rate": d["waste_rate"],
            "manufacture_rate": d["manufacture_rate"],
            "management_rate": d["management_rate"],
            "profit_margin": d["profit_margin"],
            "tax_rate": d["tax_rate"],
        }
        existing_rates = {
            row.series_code: row
            for row in (await session.execute(select(SeriesRate))).scalars().all()
        }
        for s in series_list:
            if s["series_code"] not in existing_rates:
                session.add(SeriesRate(
                    series_code=s["series_code"],
                    series_name=s["series_name"],
                    **default_rates,
                ))
        await session.flush()

        price_rows = {
            (row.material_name, row.model, row.unit): row
            for row in (await session.execute(select(MaterialPrice))).scalars().all()
        }

        default_material_rows = [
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
        inserted_keys = set()
        for material_name, model, unit, purchase_price in default_material_rows:
            key = (material_name, model, unit)
            if key not in price_rows and key not in inserted_keys:
                session.add(MaterialPrice(
                    material_name=material_name,
                    model=model,
                    unit=unit,
                    purchase_price=purchase_price,
                ))
                inserted_keys.add(key)

        await session.commit()
