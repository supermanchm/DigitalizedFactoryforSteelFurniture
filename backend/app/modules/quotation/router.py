"""智能报价模块 - API 路由。"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db

from app.core.config import load_config

from .bom_parser import BomParser
from .calculator import BomCostCalculator
from .defaults import yaml_rate_defaults
from .models import CostLock, MaterialPrice, Quotation, SeriesRate
from .report_generator import ReportGenerator

router = APIRouter()

MODULE_NAME = "quotation"

_bom_parser = BomParser()
_report_generator = ReportGenerator()


def get_calculator() -> BomCostCalculator:
    """获取成本计算器（基于最新配置构建）。"""
    return BomCostCalculator(config=load_config(MODULE_NAME))

# ============================================
# Pydantic 模型
# ============================================


class QuotationCalculateRequest(BaseModel):
    product_name: str = Field(..., description="产品名称")
    quantity: int = Field(1, ge=1, description="生产数量")
    bom_items: list = Field(..., description="BOM 物料列表")
    series_code: Optional[str] = Field(None, description="产品系列编码")
    waste_rate: Optional[float] = Field(None, description="损耗费率")
    manufacture_rate: Optional[float] = Field(None, description="制造费率")
    management_rate: Optional[float] = Field(None, description="管理费率")
    profit_margin: Optional[float] = Field(None, description="利润率")
    tax_rate: Optional[float] = Field(None, description="税率")


class QuotationSaveRequest(BaseModel):
    customer_name: Optional[str] = None
    product_name: str
    quantity: int = 1
    bom_items: list
    series_code: Optional[str] = None
    calculation_result: dict
    # 可选：前端滑块调整后的费率，若传入则覆盖 calculation_result 中的同名快照
    waste_rate: Optional[float] = None
    manufacture_rate: Optional[float] = None
    management_rate: Optional[float] = None
    notes: Optional[str] = None
    created_by: Optional[str] = None


class QuotationUpdateRequest(BaseModel):
    status: Optional[str] = None
    notes: Optional[str] = None


class MaterialPriceUpsertRequest(BaseModel):
    material_name: str
    model: str
    unit: str
    purchase_price: float = Field(0, ge=0)


class SeriesRateUpsertRequest(BaseModel):
    series_name: Optional[str] = None
    waste_rate: float = Field(..., ge=0)
    manufacture_rate: float = Field(..., ge=0)
    management_rate: float = Field(..., ge=0)
    profit_margin: float = Field(..., ge=0)
    tax_rate: float = Field(..., ge=0)


# ============================================
# 辅助函数
# ============================================


def generate_quotation_no() -> str:
    config = load_config(MODULE_NAME)
    quotation_config = config.get("quotation_config", {})
    prefix = quotation_config.get("order_prefix", "QT")
    date_str = datetime.now().strftime("%Y%m%d")
    random_str = str(uuid.uuid4())[:6].upper()
    return f"{prefix}-{date_str}-{random_str}"


async def _get_series_rate_map(db: AsyncSession) -> dict[str, SeriesRate]:
    result = await db.execute(select(SeriesRate))
    return {row.series_code: row for row in result.scalars().all()}


async def _get_material_price_map(db: AsyncSession) -> dict[tuple[str, str, str], MaterialPrice]:
    result = await db.execute(select(MaterialPrice))
    return {
        (row.material_name.strip(), row.model.strip(), row.unit.strip()): row
        for row in result.scalars().all()
    }


async def _resolve_bom_prices(db: AsyncSession, raw_items: list[dict]) -> list[dict]:
    price_map = await _get_material_price_map(db)
    resolved = []
    zero_price_items = []
    for item in raw_items:
        name = (item.get("name") or item.get("item_name") or "").strip()
        spec = (item.get("spec") or "").strip()
        unit = (item.get("unit") or "").strip()
        current_price = float(item.get("unit_price", 0) or 0)
        price_row = price_map.get((name, spec, unit))
        if price_row is None:
            price_row = price_map.get((name, spec, "")) or price_map.get((name, "", unit)) or price_map.get((name, "", ""))
        unit_price = current_price if current_price > 0 else float(price_row.purchase_price) if price_row else 0
        quantity = float(item.get("quantity", 0) or 0)
        resolved.append({
            **item,
            "unit_price": round(unit_price, 2),
            "subtotal": round(unit_price * quantity, 2),
        })
        if unit_price == 0 and quantity > 0:
            zero_price_items.append({"name": name, "spec": spec, "unit": unit})

    if zero_price_items:
        import warnings
        item_names = ", ".join(f"{i['name']}({i['spec']})" for i in zero_price_items[:5])
        warnings.warn(f"以下 BOM 物料未匹配到单价，将按 0 元计算: {item_names}")

    return resolved


async def _get_effective_rates(
    db: AsyncSession,
    series_code: str | None,
    waste_rate: float | None,
    manufacture_rate: float | None,
    management_rate: float | None,
    profit_margin: float | None,
    tax_rate: float | None,
) -> dict:
    defaults = yaml_rate_defaults()
    rate_row = None
    if series_code:
        rate_row = (await _get_series_rate_map(db)).get(series_code)
    return {
        "waste_rate": waste_rate if waste_rate is not None else (rate_row.waste_rate if rate_row else defaults["waste_rate"]),
        "manufacture_rate": manufacture_rate if manufacture_rate is not None else (rate_row.manufacture_rate if rate_row else defaults["manufacture_rate"]),
        "management_rate": management_rate if management_rate is not None else (rate_row.management_rate if rate_row else defaults["management_rate"]),
        "profit_margin": profit_margin if profit_margin is not None else (rate_row.profit_margin if rate_row else defaults["profit_margin"]),
        "tax_rate": tax_rate if tax_rate is not None else (rate_row.tax_rate if rate_row else defaults["tax_rate"]),
    }


# ============================================
# API 路由
# ============================================


@router.post("/parse-bom", summary="解析 BOM 文件")
async def parse_bom(file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    supported_types = {
        "text/plain",
        "text/csv",
        "application/vnd.ms-excel",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }
    if file.content_type and file.content_type not in supported_types:
        ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename else ""
        if ext not in ("txt", "csv", "xlsx", "xls"):
            raise HTTPException(status_code=400, detail="不支持的文件格式，支持 txt/csv/xlsx/xls")

    content = await file.read()
    try:
        items = _bom_parser.parse(content, file.filename or "")
        bom_list = [item.to_dict() for item in items]
        bom_list = await _resolve_bom_prices(db, bom_list)
        return {"success": True, "data": bom_list, "count": len(bom_list)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"BOM 解析失败: {str(e)}")


@router.post("/calculate", summary="基于 BOM 计算报价")
async def calculate_quotation(request: QuotationCalculateRequest, db: AsyncSession = Depends(get_db)):
    calculator = get_calculator()
    resolved_items = await _resolve_bom_prices(db, request.bom_items)
    effective_rates = await _get_effective_rates(
        db=db,
        series_code=request.series_code,
        waste_rate=request.waste_rate,
        manufacture_rate=request.manufacture_rate,
        management_rate=request.management_rate,
        profit_margin=request.profit_margin,
        tax_rate=request.tax_rate,
    )

    bom_items = []
    for item in resolved_items:
        unit_price = float(item.get("unit_price", 0))
        quantity = float(item.get("quantity", 0))
        subtotal = round(unit_price * quantity, 2)
        bom_items.append({
            "name": item.get("name", ""),
            "spec": item.get("spec", ""),
            "material": item.get("material", ""),
            "quantity": quantity,
            "unit": item.get("unit", ""),
            "unit_price": unit_price,
            "subtotal": subtotal,
        })

    result = calculator.calculate(
        bom_items=bom_items,
        quantity=request.quantity,
        waste_rate=effective_rates["waste_rate"],
        manufacture_rate=effective_rates["manufacture_rate"],
        management_rate=effective_rates["management_rate"],
        profit_margin=effective_rates["profit_margin"],
        tax_rate=effective_rates["tax_rate"],
    )

    return {"success": True, "data": result}


@router.post("/save", summary="保存报价单")
async def save_quotation(request: QuotationSaveRequest, db: AsyncSession = Depends(get_db)):
    config = load_config(MODULE_NAME)
    quotation_config = config.get("quotation_config", {})
    calc = request.calculation_result
    resolved_items = await _resolve_bom_prices(db, request.bom_items)

    valid_until = datetime.now() + timedelta(days=quotation_config.get("validity_days", 30))
    quotation_no = generate_quotation_no()

    waste_snap = request.waste_rate if request.waste_rate is not None else calc.get("waste_rate", 0.03)
    manu_snap = request.manufacture_rate if request.manufacture_rate is not None else calc.get("manufacture_rate", 0.25)
    mgmt_snap = request.management_rate if request.management_rate is not None else calc.get("management_rate", 0.10)

    unit_price_val = calc.get("unit_price")
    if unit_price_val is None and request.quantity:
        ta = float(calc.get("total_amount") or 0)
        unit_price_val = round(ta / request.quantity, 2) if request.quantity else 0

    series_name_snapshot = None
    if request.series_code:
        sr = (await _get_series_rate_map(db)).get(request.series_code)
        if sr:
            series_name_snapshot = sr.series_name

    quotation = Quotation(
        quotation_no=quotation_no,
        customer_name=request.customer_name,
        product_name=request.product_name,
        quantity=request.quantity,
        bom_config=resolved_items,
        material_cost=calc.get("material_cost", 0),
        waste_cost=calc.get("waste_cost", 0),
        manufacture_cost=calc.get("manufacture_cost", 0),
        management_cost=calc.get("management_cost", 0),
        total_cost=calc.get("total_cost", 0),
        profit_margin=calc.get("profit", {}).get("margin", 0.20),
        profit_amount=calc.get("profit", {}).get("amount", 0),
        tax_rate=calc.get("tax", {}).get("rate", 0.13),
        tax_amount=calc.get("tax", {}).get("amount", 0),
        total_amount=calc.get("total_amount", 0),
        unit_price=unit_price_val,
        waste_rate=waste_snap,
        manufacture_rate=manu_snap,
        management_rate=mgmt_snap,
        valid_until=valid_until,
        series_code=request.series_code,
        series_name=series_name_snapshot,
        notes=request.notes,
        created_by=request.created_by,
        status="draft",
    )

    db.add(quotation)
    await db.flush()

    return {
        "success": True,
        "quotation_id": quotation.id,
        "quotation_no": quotation_no,
        "message": "报价单已保存",
    }


@router.post("/generate-approval-report/{quotation_id}", summary="生成报价审批表")
async def generate_approval_report(quotation_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Quotation).where(Quotation.id == quotation_id))
    quotation = result.scalar_one_or_none()
    if not quotation:
        raise HTTPException(status_code=404, detail="报价单不存在")

    calc_data = {
        "material_cost": float(quotation.material_cost or 0),
        "waste_cost": float(quotation.waste_cost or 0),
        "manufacture_cost": float(quotation.manufacture_cost or 0),
        "management_cost": float(quotation.management_cost or 0),
        "total_cost": float(quotation.total_cost or 0),
        "profit": {"margin": quotation.profit_margin, "amount": float(quotation.profit_amount or 0)},
        "tax": {"rate": quotation.tax_rate, "amount": float(quotation.tax_amount or 0)},
        "total_amount": float(quotation.total_amount or 0),
        "unit_price": float(quotation.unit_price)
        if quotation.unit_price is not None
        else (float(quotation.total_amount or 0) / quotation.quantity if quotation.quantity else 0),
        "waste_rate": quotation.waste_rate or 0.03,
        "manufacture_rate": quotation.manufacture_rate or 0.25,
        "management_rate": quotation.management_rate or 0.10,
    }

    bom_items = quotation.bom_config or []

    report = _report_generator.generate_approval_report(
        quotation_no=quotation.quotation_no,
        bom_name=quotation.product_name,
        quantity=quotation.quantity or 1,
        calculation=calc_data,
        bom_items=bom_items,
    )

    quotation.approval_report_data = report["report_data"]
    quotation.approval_report_path = report["file_path"]
    await db.flush()

    return {
        "success": True,
        "report_id": quotation.id,
        "report_data": report["report_data"],
        "file_path": report["file_path"],
    }


@router.post("/generate-cost-lock-report/{quotation_id}", summary="生成成本锁定表")
async def generate_cost_lock_report(quotation_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Quotation).where(Quotation.id == quotation_id))
    quotation = result.scalar_one_or_none()
    if not quotation:
        raise HTTPException(status_code=404, detail="报价单不存在")

    calc_data = {
        "material_cost": float(quotation.material_cost or 0),
        "waste_cost": float(quotation.waste_cost or 0),
        "manufacture_cost": float(quotation.manufacture_cost or 0),
        "management_cost": float(quotation.management_cost or 0),
        "total_cost": float(quotation.total_cost or 0),
        "profit": {"margin": quotation.profit_margin, "amount": float(quotation.profit_amount or 0)},
        "tax": {"rate": quotation.tax_rate, "amount": float(quotation.tax_amount or 0)},
        "total_amount": float(quotation.total_amount or 0),
        "unit_price": float(quotation.unit_price)
        if quotation.unit_price is not None
        else (float(quotation.total_amount or 0) / quotation.quantity if quotation.quantity else 0),
        "waste_rate": quotation.waste_rate or 0.03,
        "manufacture_rate": quotation.manufacture_rate or 0.25,
        "management_rate": quotation.management_rate or 0.10,
    }

    bom_items = quotation.bom_config or []

    report = _report_generator.generate_cost_lock_report(
        quotation_no=quotation.quotation_no,
        bom_name=quotation.product_name,
        quantity=quotation.quantity or 1,
        calculation=calc_data,
        bom_items=bom_items,
    )

    cost_lock = CostLock(
        quotation_id=quotation_id,
        quotation_no=quotation.quotation_no,
        lock_data=report["report_data"],
        file_path=report["file_path"],
        locked_by=quotation.created_by,
    )
    db.add(cost_lock)
    await db.flush()

    return {
        "success": True,
        "report_id": cost_lock.id,
        "report_data": report["report_data"],
        "file_path": report["file_path"],
    }


@router.get("/export-approval/{quotation_id}", summary="下载报价审批表（Excel）")
async def export_approval_report(quotation_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Quotation).where(Quotation.id == quotation_id))
    quotation = result.scalar_one_or_none()
    if not quotation or not quotation.approval_report_path:
        raise HTTPException(status_code=404, detail="审批表不存在，请先生成")

    if not os.path.exists(quotation.approval_report_path):
        raise HTTPException(status_code=404, detail="文件已丢失")

    return FileResponse(
        quotation.approval_report_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=os.path.basename(quotation.approval_report_path),
    )


@router.get("/export-cost-lock/{quotation_id}", summary="下载成本锁定表（Excel）")
async def export_cost_lock_report(quotation_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(CostLock)
        .where(CostLock.quotation_id == quotation_id)
        .order_by(CostLock.created_at.desc())
    )
    cost_lock = result.scalar_one_or_none()
    if not cost_lock or not cost_lock.file_path:
        raise HTTPException(status_code=404, detail="锁定表不存在，请先生成")

    if not os.path.exists(cost_lock.file_path):
        raise HTTPException(status_code=404, detail="文件已丢失")

    return FileResponse(
        cost_lock.file_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=os.path.basename(cost_lock.file_path),
    )


@router.get("/list", summary="获取报价单列表")
async def list_quotations(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: Optional[str] = None,
    customer_name: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import func
    query = select(Quotation)
    if status:
        query = query.where(Quotation.status == status)
    if customer_name:
        query = query.where(Quotation.customer_name.ilike(f"%{customer_name}%"))
    query = query.order_by(Quotation.created_at.desc())

    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar()

    offset = (page - 1) * page_size
    query = query.offset(offset).limit(page_size)

    result = await db.execute(query)
    records = result.scalars().all()

    return {
        "success": True,
        "data": [q.to_dict() for q in records],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/config", summary="获取配置信息")
async def get_config_info():
    d = yaml_rate_defaults()
    config = load_config(MODULE_NAME)
    quotation_config = config.get("quotation_config", {}) or {}
    return {
        "success": True,
        "waste_rate": d["waste_rate"],
        "manufacture_rate": d["manufacture_rate"],
        "management_rate": d["management_rate"],
        "profit_margin": d["profit_margin"],
        "tax_rate": d["tax_rate"],
        "validity_days": d["validity_days"],
        "currency": quotation_config.get("currency", "CNY"),
        "order_prefix": quotation_config.get("order_prefix", "QT"),
    }


@router.get("/product-series", summary="获取产品系列列表")
async def get_product_series(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(SeriesRate).order_by(SeriesRate.series_code))
    series = result.scalars().all()
    return {
        "success": True,
        "data": [s.to_dict() for s in series],
        "source": "series_rates",
    }


@router.get("/series-rates/{series_code}", summary="获取某个产品系列费率")
async def get_series_rate(series_code: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(SeriesRate).where(SeriesRate.series_code == series_code))
    row = result.scalar_one_or_none()
    if row:
        return {"success": True, "data": row.to_dict(), "source": "database"}
    d = yaml_rate_defaults()
    return {
        "success": True,
        "data": {
            "series_code": series_code,
            "series_name": series_code,
            "waste_rate": d["waste_rate"],
            "manufacture_rate": d["manufacture_rate"],
            "management_rate": d["management_rate"],
            "profit_margin": d["profit_margin"],
            "tax_rate": d["tax_rate"],
        },
        "source": "config_fallback",
    }


@router.delete("/series-rates/{series_code}", summary="删除产品系列费率")
async def delete_series_rate(series_code: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(SeriesRate).where(SeriesRate.series_code == series_code))
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="产品系列不存在")
    await db.delete(row)
    await db.flush()
    return {"success": True}


@router.put("/series-rates/{series_code}", summary="更新产品系列费率")
async def upsert_series_rate(series_code: str, request: SeriesRateUpsertRequest, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(SeriesRate).where(SeriesRate.series_code == series_code))
    row = result.scalar_one_or_none()
    if row is None:
        row = SeriesRate(series_code=series_code, series_name=request.series_name or series_code)
        db.add(row)
    elif request.series_name:
        row.series_name = request.series_name
    row.waste_rate = request.waste_rate
    row.manufacture_rate = request.manufacture_rate
    row.management_rate = request.management_rate
    row.profit_margin = request.profit_margin
    row.tax_rate = request.tax_rate
    await db.flush()
    await db.refresh(row)
    return {"success": True, "data": row.to_dict()}


@router.get("/material-prices", summary="获取物料单价列表")
async def list_material_prices(
    material_name: Optional[str] = Query(None),
    model: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    query = select(MaterialPrice).order_by(MaterialPrice.material_name, MaterialPrice.model)
    if material_name:
        query = query.where(MaterialPrice.material_name.ilike(f"%{material_name}%"))
    if model:
        query = query.where(MaterialPrice.model.ilike(f"%{model}%"))
    result = await db.execute(query)
    return {"success": True, "data": [row.to_dict() for row in result.scalars().all()]}


@router.delete("/material-prices/{material_id}", summary="删除物料单价")
async def delete_material_price(material_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(MaterialPrice).where(MaterialPrice.id == material_id))
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="物料不存在")
    await db.delete(row)
    await db.flush()
    return {"success": True}


@router.put("/material-prices", summary="新增或更新物料单价")
async def upsert_material_price(request: MaterialPriceUpsertRequest, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(MaterialPrice).where(MaterialPrice.material_name == request.material_name).where(MaterialPrice.model == request.model).where(MaterialPrice.unit == request.unit)
    )
    row = result.scalar_one_or_none()
    if row is None:
        row = MaterialPrice(
            material_name=request.material_name,
            model=request.model,
            unit=request.unit,
            purchase_price=request.purchase_price,
        )
        db.add(row)
    else:
        row.purchase_price = request.purchase_price
    await db.flush()
    await db.refresh(row)
    return {"success": True, "data": row.to_dict()}


@router.get("/bom-models", summary="BOM 型号模板列表（预留，当前返回空）")
async def list_bom_models():
    """数据库表 ``quotation.bom_models`` 可由迁移脚本初始化；ORM 未接时返回空列表。"""
    return {"success": True, "data": []}


@router.get("/{quotation_id}", summary="获取报价单详情")
async def get_quotation(quotation_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Quotation).where(Quotation.id == quotation_id))
    quotation = result.scalar_one_or_none()
    if not quotation:
        raise HTTPException(status_code=404, detail="报价单不存在")

    bom_items = quotation.bom_config or []

    data = quotation.to_dict()
    data["bom_items"] = bom_items
    return {"success": True, "data": data}


@router.put("/{quotation_id}", summary="更新报价单")
async def update_quotation(
    quotation_id: int,
    request: QuotationUpdateRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Quotation).where(Quotation.id == quotation_id))
    quotation = result.scalar_one_or_none()
    if not quotation:
        raise HTTPException(status_code=404, detail="报价单不存在")

    if request.status is not None:
        quotation.status = request.status
    if request.notes is not None:
        quotation.notes = request.notes

    await db.flush()
    return {"success": True, "data": quotation.to_dict()}


@router.delete("/{quotation_id}", summary="删除报价单")
async def delete_quotation(quotation_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Quotation).where(Quotation.id == quotation_id))
    quotation = result.scalar_one_or_none()
    if not quotation:
        raise HTTPException(status_code=404, detail="报价单不存在")

    cost_lock_result = await db.execute(select(CostLock).where(CostLock.quotation_id == quotation_id))
    for cost_lock in cost_lock_result.scalars().all():
        await db.delete(cost_lock)

    await db.delete(quotation)
    await db.flush()
    return {"success": True, "message": "报价单已删除"}





