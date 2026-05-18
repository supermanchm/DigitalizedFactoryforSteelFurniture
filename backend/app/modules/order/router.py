"""智能订单模块 - API 路由。

router 不带 prefix，由 app/main.py 统一挂载为 /api/order。
支持多产品订单：AI 一次性识别多个产品，动态字段配置。
"""
from __future__ import annotations

import base64
import io
import zipfile
import uuid
from datetime import date, datetime
from xml.etree import ElementTree as ET
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import load_config
from app.core.database import get_db
from app.core.llm_client import DashScopeClient, build_client_from_config
from app.core.logging_config import get_logger

from .models import Order, OrderItem

router = APIRouter()


def _parse_plan_date(value: str) -> date:
    """计划交付日期字符串 → date（与库表 DATE 列一致）。"""
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="日期格式不正确") from exc

MODULE_NAME = "order"
logger = get_logger("order")


def get_llm_client() -> DashScopeClient:
    full_config = load_config()
    return build_client_from_config(full_config, full_config.get("llm"))


def _decode_text_bytes(content_bytes: bytes) -> str:
    for encoding in ("utf-8", "gbk"):
        try:
            return content_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content_bytes.decode("utf-8", errors="ignore")


async def _extract_text_from_image(file_bytes: bytes, ext: str, filename: str) -> str:
    mime_map = {
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "gif": "image/gif",
        "bmp": "image/bmp",
        "webp": "image/webp",
    }
    mime = mime_map.get(ext)
    if not mime:
        raise HTTPException(status_code=400, detail="不支持的图片格式")

    image_b64 = base64.b64encode(file_bytes).decode("ascii")
    data_url = f"data:{mime};base64,{image_b64}"
    llm = get_llm_client()
    result = await llm.chat([
        {"role": "system", "content": "你是OCR助手。只输出图片中的可读文字，不要解释。"},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": f"请提取图片文字，文件名：{filename}"},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        },
    ])
    text = (result.get("reply") or "").strip()
    if not result.get("success") or not text:
        raise HTTPException(status_code=500, detail="图片文字识别失败")
    return text


def _extract_text_from_pdf(file_bytes: bytes) -> str:
    try:
        from pypdf import PdfReader
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"缺少PDF解析依赖: {exc}")

    try:
        reader = PdfReader(io.BytesIO(file_bytes))
        texts = [(page.extract_text() or "").strip() for page in reader.pages]
        return "\n".join([t for t in texts if t]).strip()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"PDF解析失败: {exc}")


def _extract_text_from_docx(file_bytes: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
            xml_data = zf.read("word/document.xml")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"DOCX解析失败: {exc}")

    try:
        root = ET.fromstring(xml_data)
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        texts = [node.text for node in root.findall(".//w:t", ns) if node.text]
        return "\n".join(texts).strip()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"DOCX内容读取失败: {exc}")


def _extract_text_from_doc(file_bytes: bytes) -> str:
    text = _decode_text_bytes(file_bytes)
    cleaned = "".join(ch for ch in text if ch.isprintable() or ch in "\n\r\t").strip()
    return cleaned


# ============================================
# Pydantic 模型
# ============================================


class OrderExtractRequest(BaseModel):
    user_input: str = Field(..., description="用户输入", min_length=1)


class ProductItemRequest(BaseModel):
    """单行产品：产品名称、型号、数量、单价（product_type 默认 line）。"""

    product_type: str = Field(default="line", description="产品行类型，默认 line")
    product_name: str = Field(..., min_length=1, description="产品名称")
    product_model: str = Field(..., min_length=1, description="型号")
    quantity: int = Field(..., ge=1, description="数量")
    unit_price: float = Field(..., gt=0, description="单价")


class OrderCreateRequest(BaseModel):
    user_input: Optional[str] = None
    customer_name: str = Field(..., min_length=1)
    planned_delivery_date: str = Field(..., min_length=1, description="计划交付日期 YYYY-MM-DD")
    total_amount: float = Field(..., gt=0, description="订单金额")
    contact_person: Optional[str] = None
    contact_phone: Optional[str] = None
    customer_address: Optional[str] = None
    remarks: Optional[str] = None
    products: list[ProductItemRequest] = Field(..., min_length=1, description="产品列表")


class OrderUpdateRequest(BaseModel):
    status: Optional[str] = None
    planned_delivery_date: Optional[str] = None
    total_amount: Optional[float] = Field(None, gt=0)
    remarks: Optional[str] = None
    contact_person: Optional[str] = None
    contact_phone: Optional[str] = None
    customer_address: Optional[str] = None
    customer_name: Optional[str] = None
    products: Optional[list[ProductItemRequest]] = None


# ============================================
# API 路由
# ============================================


def generate_order_no() -> str:
    config = load_config(MODULE_NAME)
    prefix = config.get("order_prefix", "ORD")
    date_str = datetime.now().strftime("%Y%m%d")
    random_str = str(uuid.uuid4())[:6].upper()
    return f"{prefix}-{date_str}-{random_str}"


@router.post("/extract", summary="AI 提取订单信息（支持多产品）")
async def extract_order_info(request: OrderExtractRequest):
    config = load_config(MODULE_NAME)
    prompt_template = config.get("prompts", {}).get("order_extraction")
    if not prompt_template:
        raise HTTPException(status_code=500, detail="提示词模板未配置")

    llm = get_llm_client()
    result = await llm.extract_params(request.user_input, prompt_template)
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"LLM 调用失败：{result['error']}")

    return {
        "success": True,
        "extracted_data": result["params"],
        "ai_reply": result["raw_response"],
        "usage": result.get("usage"),
    }


@router.get("/product-types", summary="获取产品类型配置")
async def get_product_types():
    config = load_config(MODULE_NAME)
    product_types = config.get("product_types", [])
    return {
        "success": True,
        "data": product_types,
    }


@router.post("/save", summary="保存订单（支持多产品）")
async def save_order(request: OrderCreateRequest, db: AsyncSession = Depends(get_db)):
    order_no = generate_order_no()

    order = Order(
        order_no=order_no,
        customer_name=request.customer_name,
        contact_person=request.contact_person,
        contact_phone=request.contact_phone,
        customer_address=request.customer_address,
        order_date=_parse_plan_date(request.planned_delivery_date),
        total_amount=request.total_amount,
        remarks=request.remarks,
        status="待确认",
    )
    db.add(order)
    await db.flush()

    # 保存产品明细
    for p in request.products:
        item = OrderItem(
            order_id=order.id,
            product_type=p.product_type or "line",
            product_name=p.product_name,
            product_params={"model": p.product_model},
            quantity=p.quantity,
            unit_price=p.unit_price,
        )
        db.add(item)

    await db.flush()

    logger.info(
        "保存订单：%s（客户 %s，%d 个产品）",
        order_no,
        request.customer_name,
        len(request.products),
        extra={"details": {"order_id": order.id, "order_no": order_no, "customer_name": request.customer_name, "product_count": len(request.products)}},
    )
    return {
        "success": True,
        "order_id": order.id,
        "order_no": order_no,
        "message": "订单已保存",
    }


@router.get("/list", summary="获取订单列表")
async def list_orders(
    page: int = 1,
    page_size: int = 20,
    customer_name: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import func

    query = select(Order)
    if customer_name:
        query = query.where(Order.customer_name.ilike(f"%{customer_name}%"))

    # 总数查询
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar()

    query = query.order_by(Order.created_at.desc())
    offset = (page - 1) * page_size
    query = query.offset(offset).limit(page_size)

    result = await db.execute(query)
    records = result.scalars().all()

    order_ids = [o.id for o in records]
    products_by_order: dict[int, list] = {}
    if order_ids:
        ir = await db.execute(select(OrderItem).where(OrderItem.order_id.in_(order_ids)).order_by(OrderItem.id))
        for it in ir.scalars().all():
            products_by_order.setdefault(it.order_id, []).append(it.to_dict())

    data = []
    for o in records:
        d = o.to_dict()
        d["products"] = products_by_order.get(o.id, [])
        data.append(d)

    return {
        "success": True,
        "data": data,
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/config", summary="获取配置")
async def get_config_info():
    config = load_config(MODULE_NAME)
    return {
        "success": True,
        "statuses": config.get("statuses", []),
        "payment_methods": config.get("payment_methods", []),
        "customer_types": config.get("customer", {}).get("types", []),
        "payment_terms": config.get("customer", {}).get("payment_terms", []),
        "default_delivery_days": config.get("default_delivery_days", 15),
        "product_types": config.get("product_types", []),
    }


@router.get("/{order_id}", summary="获取订单详情（含产品明细）")
async def get_order(order_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")

    items_result = await db.execute(
        select(OrderItem).where(OrderItem.order_id == order_id).order_by(OrderItem.id)
    )
    items = items_result.scalars().all()

    data = order.to_dict()
    data["products"] = [item.to_dict() for item in items]
    return {"success": True, "data": data}


@router.put("/{order_id}", summary="更新订单（含产品明细）")
async def update_order(
    order_id: int,
    request: OrderUpdateRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")

    if request.status is not None:
        order.status = request.status
    if request.planned_delivery_date is not None:
        order.order_date = _parse_plan_date(request.planned_delivery_date)
    if request.total_amount is not None:
        order.total_amount = request.total_amount
    if request.remarks is not None:
        order.remarks = request.remarks
    if request.contact_person is not None:
        order.contact_person = request.contact_person
    if request.contact_phone is not None:
        order.contact_phone = request.contact_phone
    if request.customer_address is not None:
        order.customer_address = request.customer_address
    if request.customer_name is not None:
        order.customer_name = request.customer_name

    # 更新产品明细：先删后增
    if request.products is not None:
        existing_items = await db.execute(
            select(OrderItem).where(OrderItem.order_id == order_id)
        )
        for item in existing_items.scalars().all():
            await db.delete(item)

        for p in request.products:
            item = OrderItem(
                order_id=order_id,
                product_type=p.product_type or "line",
                product_name=p.product_name,
                product_params={"model": p.product_model},
                quantity=p.quantity,
                unit_price=p.unit_price,
            )
            db.add(item)

    await db.flush()
    await db.refresh(order)

    # 返回更新后的数据
    items_result = await db.execute(
        select(OrderItem).where(OrderItem.order_id == order_id).order_by(OrderItem.id)
    )
    items = items_result.scalars().all()
    data = order.to_dict()
    data["products"] = [item.to_dict() for item in items]
    logger.info(
        "更新订单：%d",
        order_id,
        extra={"details": {"order_id": order_id, "order_no": order.order_no}},
    )
    return {"success": True, "data": data}


@router.delete("/{order_id}", summary="删除订单")
async def delete_order(order_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")

    # 先删除明细
    items_result = await db.execute(
        select(OrderItem).where(OrderItem.order_id == order_id)
    )
    for item in items_result.scalars().all():
        await db.delete(item)

    await db.delete(order)
    await db.flush()
    logger.info(
        "删除订单：%d",
        order_id,
        extra={"details": {"order_id": order_id, "order_no": order.order_no}},
    )
    return {"success": True, "message": "订单已删除"}


class OrderExtractFileRequest(BaseModel):
    file_content: str = Field(..., description="文件文本内容")


@router.post("/parse-file", summary="上传文件并AI解析订单信息")
async def parse_order_file(
    file: UploadFile = File(...),
    user_input: str = Form(default=""),
):
    content_bytes = await file.read()
    filename = file.filename or ""
    ext = filename.lower().split(".")[-1] if "." in filename else ""

    if not filename:
        raise HTTPException(status_code=400, detail="文件名不能为空")

    if ext in ("txt", "csv"):
        recognized_text = _decode_text_bytes(content_bytes).strip()
    elif ext in ("png", "jpg", "jpeg", "gif", "bmp", "webp"):
        recognized_text = await _extract_text_from_image(content_bytes, ext, filename)
    elif ext == "pdf":
        recognized_text = _extract_text_from_pdf(content_bytes)
    elif ext == "docx":
        recognized_text = _extract_text_from_docx(content_bytes)
    elif ext == "doc":
        recognized_text = _extract_text_from_doc(content_bytes)
    else:
        raise HTTPException(status_code=400, detail=f"不支持的文件类型: .{ext}")

    if not recognized_text:
        raise HTTPException(status_code=400, detail="未从文件中提取到可用文字内容")

    combined_input = "\n\n".join([part for part in [user_input.strip(), recognized_text] if part])

    config = load_config(MODULE_NAME)
    prompt_template = config.get("prompts", {}).get("order_extraction")
    if not prompt_template:
        raise HTTPException(status_code=500, detail="提示词模板未配置")

    llm = get_llm_client()
    result = await llm.extract_params(combined_input, prompt_template)
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"LLM 调用失败: {result['error']}")

    return {
        "success": True,
        "extracted_data": result["params"],
        "filename": filename,
        "user_input": user_input,
        "recognized_text": recognized_text,
        "combined_input": combined_input,
        "ai_reply": result["raw_response"],
        "usage": result.get("usage"),
    }


@router.post("/parse-text", summary="根据文本内容AI解析订单信息")
async def parse_order_text(request: OrderExtractFileRequest):
    config = load_config(MODULE_NAME)
    prompt_template = config.get("prompts", {}).get("order_extraction")
    if not prompt_template:
        raise HTTPException(status_code=500, detail="提示词模板未配置")

    llm = get_llm_client()
    result = await llm.extract_params(request.file_content, prompt_template)
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"LLM 调用失败：{result['error']}")

    return {
        "success": True,
        "extracted_data": result["params"],
        "ai_reply": result["raw_response"],
        "usage": result.get("usage"),
    }


@router.get("/export/{order_id}", summary="导出订单Excel")
async def export_order(order_id: int, db: AsyncSession = Depends(get_db)):
    try:
        import openpyxl
        from openpyxl.styles import Font, Alignment, Border, Side
    except ImportError:
        raise HTTPException(status_code=500, detail="openpyxl 未安装")

    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="订单不存在")

    items_result = await db.execute(
        select(OrderItem).where(OrderItem.order_id == order_id).order_by(OrderItem.id)
    )
    items = items_result.scalars().all()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "销售订单"

    header_font = Font(name="微软雅黑", size=14, bold=True)
    label_font = Font(name="微软雅黑", size=11, bold=True)
    value_font = Font(name="微软雅黑", size=11)
    thin_border = Border(
        left=Side(style="thin"), right=Side(style="thin"),
        top=Side(style="thin"), bottom=Side(style="thin"),
    )

    ws.merge_cells("A1:B1")
    ws["A1"] = "销 售 订 单"
    ws["A1"].font = header_font
    ws["A1"].alignment = Alignment(horizontal="center")
    ws.row_dimensions[1].height = 35

    row = 3
    data = [
        ("订单编号", order.order_no, "计划交付日期", order.order_date.isoformat() if isinstance(order.order_date, date) else (order.order_date or "")),
        ("订单金额", f"{float(order.total_amount or 0):.2f}", "状态", order.status or ""),
        ("客户名称", order.customer_name or "", "联系人", order.contact_person or ""),
        ("联系电话", order.contact_phone or "", "客户地址", order.customer_address or ""),
        ("备注", (order.remarks or "").replace("\n", " "), "", ""),
    ]
    for label1, value1, label2, value2 in data:
        ws[f"A{row}"].value = label1
        ws[f"A{row}"].font = label_font
        ws[f"B{row}"].value = value1
        ws[f"B{row}"].font = value_font
        ws[f"B{row}"].border = thin_border
        ws[f"C{row}"].value = label2
        ws[f"C{row}"].font = label_font
        ws[f"D{row}"].value = value2
        ws[f"D{row}"].font = value_font
        ws[f"D{row}"].border = thin_border
        ws.row_dimensions[row].height = 28
        row += 1

    # 产品明细表头
    ws[f"A{row}"].value = "产品明细"
    ws[f"A{row}"].font = label_font
    row += 1

    product_headers = ["序号", "产品名称", "型号", "数量", "单价", "小计"]
    for col_idx, header in enumerate(product_headers, 1):
        cell = ws.cell(row=row, column=col_idx, value=header)
        cell.font = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
        cell.fill = openpyxl.styles.PatternFill(start_color="667eea", end_color="667eea", fill_type="solid")
        cell.border = thin_border
    row += 1

    for idx, item in enumerate(items, 1):
        params = item.product_params or {}
        model = params.get("model") or ""
        qty = int(item.quantity or 0)
        up = float(item.unit_price or 0)
        sub = qty * up
        values = [
            idx,
            item.product_name or "-",
            model,
            qty,
            f"{up:.2f}",
            f"{sub:.2f}",
        ]
        for col_idx, val in enumerate(values, 1):
            cell = ws.cell(row=row, column=col_idx, value=val)
            cell.font = value_font
            cell.border = thin_border
        row += 1

    ws.column_dimensions["A"].width = 15
    ws.column_dimensions["B"].width = 25
    ws.column_dimensions["C"].width = 25
    ws.column_dimensions["D"].width = 10
    ws.column_dimensions["E"].width = 12
    ws.column_dimensions["F"].width = 40

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={order.order_no}.xlsx"},
    )
