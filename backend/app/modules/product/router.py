"""产品管理模块 - API 路由。"""
from __future__ import annotations

import copy
from typing import Optional

from sqlalchemy.orm.attributes import flag_modified
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.logging_config import get_logger

from .models import Product, ProductCategory, BomItem, ProcessStep, QualityInspection

router = APIRouter()
logger = get_logger("product")


# ============================================================
# 工具函数：分类树构建
# ============================================================

async def _build_category_tree(db: AsyncSession) -> list[dict]:
    """从扁平分类表构建嵌套树结构。"""
    result = await db.execute(
        select(ProductCategory).order_by(ProductCategory.sort_order, ProductCategory.id)
    )
    all_cats = result.scalars().all()

    cat_product_counts = {}
    count_result = await db.execute(
        select(Product.category_id, func.count(Product.id))
        .where(Product.category_id.isnot(None))
        .group_by(Product.category_id)
    )
    for row in count_result.all():
        cat_product_counts[str(row[0])] = row[1]

    cat_dict = {}
    for c in all_cats:
        d = c.to_dict()
        d["count"] = cat_product_counts.get(str(c.id), 0)
        cat_dict[str(c.id)] = d

    tree = []
    for c in all_cats:
        d = cat_dict[str(c.id)]
        if c.parent_id is None:
            tree.append(d)
        else:
            parent = cat_dict.get(str(c.parent_id))
            if parent:
                parent["children"].append(d)
    return tree


def _build_bom_tree(items: list[BomItem]) -> list[dict]:
    """将扁平的 BOM 列表构建为嵌套树结构。"""
    item_dict = {}
    for item in items:
        item_dict[str(item.id)] = item.to_dict()

    tree = []
    for item in items:
        d = item_dict[str(item.id)]
        if item.parent_id is None:
            tree.append(d)
        else:
            parent = item_dict.get(str(item.parent_id))
            if parent:
                parent["children"].append(d)
    return tree


# ============================================================
# 分类接口
# ============================================================

@router.get("/categories", summary="获取分类树")
async def get_categories(db: AsyncSession = Depends(get_db)):
    tree = await _build_category_tree(db)
    return {"success": True, "data": tree}


@router.post("/categories", summary="新增分类")
async def create_category(
    name: str = Form(...),
    parent_id: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
):
    cat = ProductCategory(
        name=name.strip(),
        parent_id=int(parent_id) if parent_id and parent_id != "root" else None,
    )
    db.add(cat)
    await db.flush()
    logger.info("新增分类：%s（parent_id=%s）", cat.name, parent_id)
    return {"success": True, "data": cat.to_dict(), "message": "分类新增成功"}


# ============================================================
# 产品接口
# ============================================================

@router.get("", summary="查询产品列表")
async def list_products(
    category_id: Optional[str] = None,
    page: int = 1,
    page_size: int = 500,
    db: AsyncSession = Depends(get_db),
):
    query = select(Product)
    if category_id:
        query = query.where(Product.category_id == int(category_id))

    count_q = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_q)).scalar()

    query = query.order_by(Product.created_at.desc())
    query = query.offset((page - 1) * page_size).limit(page_size)

    result = await db.execute(query)
    products = result.scalars().all()

    return {
        "success": True,
        "data": [p.to_dict() for p in products],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("", summary="新增产品（上传 .step + 自动转换 GLB/缩略图/工程图）")
async def create_product(
    background_tasks: BackgroundTasks,
    name: str = Form(...),
    category_id: Optional[str] = Form(None),
    material: str = Form(""),
    version: str = Form("v1.0"),
    step_file: Optional[UploadFile] = File(None),
    db: AsyncSession = Depends(get_db),
):
    file_data: bytes | None = None
    file_name: str = ""

    if step_file:
        file_data = await step_file.read()
        file_name = step_file.filename or ""

    product = Product(
        name=name.strip(),
        category_id=int(category_id) if category_id else None,
        material=material.strip(),
        version=version.strip() or "v1.0",
        step_file_data=file_data,
        step_file_name=file_name,
    )
    db.add(product)
    await db.flush()
    product_id = product.id
    logger.info("新增产品：%s（id=%s, file=%s）", product.name, product_id, file_name)

    if file_data:
        background_tasks.add_task(_convert_and_save, product_id, file_data, file_name)

    return {"success": True, "data": product.to_dict(), "message": "产品新增成功"}


@router.get("/{product_id}", summary="获取产品详情")
async def get_product(product_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="产品不存在")
    return {"success": True, "data": product.to_dict()}


@router.get("/{product_id}/step-file", summary="下载 .step 图纸文件")
async def download_step_file(product_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="产品不存在")
    if not product.step_file_data:
        raise HTTPException(status_code=404, detail="该产品未上传图纸文件")

    filename = (product.step_file_name or f"{product.name}.step")
    encoded = quote(filename, safe='')
    return Response(
        content=product.step_file_data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded}",
            "Content-Length": str(len(product.step_file_data)),
        },
    )


@router.get("/{product_id}/thumbnail", summary="下载产品缩略图（PNG）")
async def get_thumbnail(product_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="产品不存在")
    if not product.thumbnail_data:
        raise HTTPException(status_code=404, detail="该产品暂无缩略图（可能正在转换中）")

    return Response(
        content=product.thumbnail_data,
        media_type="image/png",
        headers={"Content-Length": str(len(product.thumbnail_data))},
    )


@router.get("/{product_id}/glb", summary="下载产品 3D 模型（GLB）")
async def get_glb_model(product_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="产品不存在")
    if not product.glb_file_data:
        raise HTTPException(status_code=404, detail="该产品暂无 GLB 模型（可能正在转换中）")

    filename = (product.step_file_name or product.name)
    for ext in ('.step', '.stp', '.STEP', '.STP'):
        filename = filename.replace(ext, '')
    filename = filename + '.glb'
    encoded = quote(filename, safe='')
    return Response(
        content=product.glb_file_data,
        media_type="model/gltf-binary",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded}",
            "Content-Length": str(len(product.glb_file_data)),
        },
    )


@router.get("/{product_id}/drawing", summary="下载产品 2D 工程图（PNG）")
async def get_drawing(product_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="产品不存在")
    if not product.drawing_data:
        raise HTTPException(status_code=404, detail="该产品暂无 2D 工程图（可能正在转换中）")

    return Response(
        content=product.drawing_data,
        media_type="image/png",
        headers={"Content-Length": str(len(product.drawing_data))},
    )


@router.delete("/{product_id}", summary="删除产品")
async def delete_product(product_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="产品不存在")

    await db.delete(product)
    await db.flush()
    logger.info("删除产品：%d", product_id)
    return {"success": True, "message": "产品已删除"}


# ============================================================
# BOM 结构接口
# ============================================================

@router.get("/{product_id}/bom", summary="获取产品 BOM 结构树")
async def get_bom(product_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(BomItem)
        .where(BomItem.product_id == product_id)
        .order_by(BomItem.sort_order, BomItem.id)
    )
    items = result.scalars().all()
    tree = _build_bom_tree(items)
    return {"success": True, "data": tree}


# ============================================================
# 工艺路线接口
# ============================================================

@router.get("/{product_id}/process", summary="获取产品工艺路线")
async def get_process(product_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(ProcessStep)
        .where(ProcessStep.product_id == product_id)
        .order_by(ProcessStep.seq, ProcessStep.id)
    )
    items = result.scalars().all()
    return {"success": True, "data": [item.to_dict() for item in items]}


@router.post("/{product_id}/process/{step_id}/sop-image", summary="上传工序 SOP 图片")
async def upload_sop_image(
    product_id: int,
    step_id: int,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """为指定工序上传一张 SOP 现场图片，存入 static/uploads/sops/ 并更新数据库。"""
    import uuid
    from pathlib import Path

    # 校验工序存在
    step = await db.get(ProcessStep, step_id)
    if not step or step.product_id != product_id:
        raise HTTPException(status_code=404, detail="工序不存在")

    # 保存文件
    _ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
    _upload_dir = _ROOT / "static" / "uploads" / "sops"
    _upload_dir.mkdir(parents=True, exist_ok=True)

    ext = Path(file.filename).suffix if file.filename else ".jpg"
    safe_name = f"p{product_id}_s{step.seq}_{uuid.uuid4().hex[:8]}{ext}"
    file_path = _upload_dir / safe_name

    content = await file.read()
    file_path.write_bytes(content)

    # 更新数据库：追加到 sop_images 数组
    image_url = f"/uploads/sops/{safe_name}"
    existing = list(step.sop_images or [])
    existing.append(image_url)
    step.sop_images = existing
    flag_modified(step, "sop_images")
    await db.commit()

    logger.info("SOP 图片已上传: %s (%d bytes)", safe_name, len(content))
    return {"success": True, "data": {"url": image_url, "filename": safe_name}}


@router.delete("/{product_id}/process/{step_id}/sop-image", summary="删除工序 SOP 图片")
async def delete_sop_image(
    product_id: int,
    step_id: int,
    image_url: str = Body(..., embed=True),
    db: AsyncSession = Depends(get_db),
):
    """从工序的 sop_images 数组中移除指定图片，并尝试删除文件。"""
    from pathlib import Path

    step = await db.get(ProcessStep, step_id)
    if not step or step.product_id != product_id:
        raise HTTPException(status_code=404, detail="工序不存在")

    existing = list(step.sop_images or [])
    if image_url not in existing:
        raise HTTPException(status_code=404, detail="图片不在该工序中")

    existing.remove(image_url)
    step.sop_images = existing
    flag_modified(step, "sop_images")

    # 尝试删除物理文件
    _ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
    file_path = _ROOT / "static" / image_url.lstrip("/")
    if file_path.exists():
        file_path.unlink()

    await db.commit()
    logger.info("SOP 图片已删除: %s", image_url)
    return {"success": True, "data": {"removed": image_url}}


@router.put("/{product_id}/process/{step_id}/sop", summary="上传/更新工序 SOP 文档")
async def upload_sop_doc(
    product_id: int,
    step_id: int,
    sop_text: str = Form(""),
    file: Optional[UploadFile] = File(None),
    db: AsyncSession = Depends(get_db),
):
    """上传或更新工序的 SOP 作业指导文本与文档文件。"""
    import uuid
    from pathlib import Path

    step = await db.get(ProcessStep, step_id)
    if not step or step.product_id != product_id:
        raise HTTPException(status_code=404, detail="工序不存在")

    # 更新文本
    step.sop_text = sop_text.strip()

    # 更新文件
    if file and file.filename:
        _ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
        _upload_dir = _ROOT / "static" / "uploads" / "sops"
        _upload_dir.mkdir(parents=True, exist_ok=True)

        ext = Path(file.filename).suffix
        safe_name = f"p{product_id}_s{step.seq}_doc_{uuid.uuid4().hex[:8]}{ext}"
        file_path = _upload_dir / safe_name

        # 删除旧文件
        if step.sop_file:
            old_path = _ROOT / "static" / step.sop_file.lstrip("/")
            if old_path.exists():
                old_path.unlink()

        content = await file.read()
        file_path.write_bytes(content)
        step.sop_file = f"/uploads/sops/{safe_name}"

    await db.commit()
    logger.info("SOP 文档已更新: step=%s text_len=%d file=%s", step_id, len(step.sop_text), step.sop_file or "(无)")
    return {"success": True, "data": {"sop_text": step.sop_text, "sop_file": step.sop_file}}


@router.delete("/{product_id}/process/{step_id}/sop", summary="清空工序 SOP 文档")
async def delete_sop_doc(
    product_id: int,
    step_id: int,
    db: AsyncSession = Depends(get_db),
):
    """清空工序的 SOP 文本和文档文件。"""
    from pathlib import Path

    step = await db.get(ProcessStep, step_id)
    if not step or step.product_id != product_id:
        raise HTTPException(status_code=404, detail="工序不存在")

    # 删除物理文件
    if step.sop_file:
        _ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
        old_path = _ROOT / "static" / step.sop_file.lstrip("/")
        if old_path.exists():
            old_path.unlink()

    step.sop_text = ""
    step.sop_file = ""
    await db.commit()
    logger.info("SOP 文档已清空: step=%s", step_id)
    return {"success": True}


# ============================================================
# 质量标准接口
# ============================================================

@router.get("/{product_id}/quality", summary="获取产品质量标准列表")
async def get_quality(product_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(QualityInspection)
        .where(QualityInspection.product_id == product_id)
        .order_by(QualityInspection.sort_order, QualityInspection.id)
    )
    items = result.scalars().all()
    return {"success": True, "data": [item.to_dict() for item in items]}


@router.put("/{product_id}/quality/{inspection_id}/image", summary="上传/替换质检图片")
async def upload_quality_image(
    product_id: int,
    inspection_id: int,
    image_type: str = Body(..., embed=True),  # "measure" | "ok" | "ng"
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """上传或替换质检项的测点图/OK图/NG图。"""
    import uuid
    from pathlib import Path

    if image_type not in ("measure", "ok", "ng"):
        raise HTTPException(status_code=400, detail="image_type 必须是 measure / ok / ng")

    inspection = await db.get(QualityInspection, inspection_id)
    if not inspection or inspection.product_id != product_id:
        raise HTTPException(status_code=404, detail="检验项不存在")

    _ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
    _upload_dir = _ROOT / "static" / "uploads" / "quality"
    _upload_dir.mkdir(parents=True, exist_ok=True)

    ext = Path(file.filename).suffix if file.filename else ".jpg"
    safe_name = f"q{inspection_id}_{image_type}_{uuid.uuid4().hex[:8]}{ext}"
    file_path = _upload_dir / safe_name

    # 删除旧文件
    old_url = getattr(inspection, f"{image_type}_image", "")
    if old_url:
        old_path = _ROOT / "static" / old_url.lstrip("/")
        if old_path.exists():
            old_path.unlink()

    content = await file.read()
    file_path.write_bytes(content)

    image_url = f"/uploads/quality/{safe_name}"
    setattr(inspection, f"{image_type}_image", image_url)
    await db.commit()

    logger.info("质检图片已上传: %s → %s", image_type, safe_name)
    return {"success": True, "data": {"image_type": image_type, "url": image_url}}


# ============================================================
# 后台转换任务
# ============================================================

async def _convert_and_save(product_id: int, step_data: bytes, step_filename: str):
    """后台任务：转换 STEP 并保存 GLB+缩略图+2D工程图到数据库。"""
    from app.core.database import async_session_factory
    from .converter import convert_step_to_glb_and_thumbnail

    try:
        logger.info("后台转换开始: product_id=%s", product_id)
        glb_data, thumb_data, drawing_data = await convert_step_to_glb_and_thumbnail(step_data, step_filename)

        async with async_session_factory() as session:
            result = await session.execute(select(Product).where(Product.id == product_id))
            product = result.scalar_one_or_none()
            if product:
                product.thumbnail_data = thumb_data
                product.glb_file_data = glb_data
                product.drawing_data = drawing_data
                await session.commit()
                logger.info(
                    "后台转换完成: product_id=%s, GLB=%d bytes, PNG=%d bytes, 2D=%d bytes",
                    product_id, len(glb_data), len(thumb_data), len(drawing_data),
                )
            else:
                logger.warning("后台转换: 产品 %s 已不存在", product_id)
    except Exception:
        logger.exception("后台转换失败: product_id=%s", product_id)


# ============================================================
# 模拟数据种子（BOM / 工艺路线 / 质量标准）
# 按产品名称关键词匹配，不同产品类型生成不同结构的模拟数据
# ============================================================

def _get_mock_data_for_product(product_name: str) -> dict:
    """根据产品名称返回对应的模拟 BOM/工艺/质量数据。"""
    name_lower = product_name.lower()

    # ── 法兰类产品 ──
    if any(kw in name_lower for kw in ("法兰", "flange")):
        return {
            "bom": [{
                "part_no": "FL-001", "name": f"{product_name}总成", "qty": 1, "unit": "件", "source": "make",
                "children": [
                    {"part_no": "FL-001-01", "name": "法兰盘体", "qty": 1, "unit": "件", "material": "20#锻钢", "spec": "DN100 PN16", "source": "make",
                     "children": []},
                    {"part_no": "FL-001-02", "name": "密封面堆焊层", "qty": 1, "unit": "层", "material": "ER308L", "source": "make",
                     "children": []},
                    {"part_no": "FL-001-03", "name": "螺栓组件", "qty": 8, "unit": "套", "source": "buy", "children": [
                        {"part_no": "FL-001-03-01", "name": "双头螺栓 M20×110", "qty": 1, "unit": "个", "material": "35CrMoA", "spec": "M20×110", "source": "buy"},
                        {"part_no": "FL-001-03-02", "name": "螺母 M20", "qty": 2, "unit": "个", "material": "35CrMoA", "spec": "M20", "source": "buy"},
                        {"part_no": "FL-001-03-03", "name": "弹簧垫圈 φ20", "qty": 1, "unit": "个", "material": "65Mn", "spec": "φ20", "source": "buy"},
                    ]},
                    {"part_no": "FL-001-04", "name": "密封垫片", "qty": 1, "unit": "件", "material": "柔性石墨+304增强", "spec": "DN100", "source": "buy"},
                ],
            }],
            "process": [
                {"seq": "10", "name": "锻造成型", "equip": "2500T 摩擦压力机", "time": "8 min/件", "status": "done"},
                {"seq": "20", "name": "正火处理", "equip": "台车式电阻炉 RT-180", "time": "120 min/批", "status": "done"},
                {"seq": "30", "name": "粗车加工", "equip": "数控立车 CK5263", "time": "25 min/件", "status": "done"},
                {"seq": "40", "name": "精车密封面", "equip": "数控卧车 CK6150", "time": "18 min/件", "status": "done"},
                {"seq": "50", "name": "钻孔攻丝", "equip": "龙门加工中心 GMC2040", "time": "30 min/件", "status": "active"},
                {"seq": "60", "name": "水压试验", "equip": "水压试验台 SY-16MPa", "time": "15 min/件", "status": "pending"},
                {"seq": "70", "name": "防锈包装", "equip": "涂油包装线", "time": "5 min/件", "status": "pending"},
            ],
            "quality": [
                {"name": "外形尺寸及孔距检验", "tool": "数显游标卡尺 0-300mm / 深度尺 / 三坐标测量机", "standard": "JB/T 74-2015",
                 "description": "以外径定位装夹，测量法兰外径φ220mm、密封面内径φ158mm、螺栓孔中心圆直径φ180mm。8个螺栓孔均布，孔间距偏差≤±0.10mm，邻孔弦长用三坐标复核，首件全检30项尺寸并记录SPC控制图。",
                 "upper_limit": "+0.5 mm", "lower_limit": "-0.5 mm", "unit": "mm",
                 "measure_image": "https://source.unsplash.com/800x600/?caliper,measurement,machining",
                 "ok_image": "https://source.unsplash.com/800x600/?steel,flange,precision",
                 "ng_image": "https://source.unsplash.com/800x600/?metal,scratch,defect"},
                {"name": "密封面粗糙度检验", "tool": "便携式粗糙度仪 Mitutoyo SJ-210 / 光学平晶", "standard": "HG/T 20592-2009",
                 "description": "密封面不允许有径向划痕、气孔、夹渣及碰伤。沿圆周方向每90°取一点共4点，粗糙度Ra≤1.6μm。用光学平晶检查平面度，干涉带≤3条。堆焊层硬度≥HB 160，超声检测无分层。",
                 "upper_limit": "Ra 1.6 μm", "lower_limit": "Ra 0.8 μm", "unit": "μm",
                 "measure_image": "https://source.unsplash.com/800x600/?surface,roughness,gauge",
                 "ok_image": "https://source.unsplash.com/800x600/?metal,sealing,smooth",
                 "ng_image": "https://source.unsplash.com/800x600/?rust,corrosion,pitting"},
                {"name": "水压密封性试验", "tool": "电动试压泵 4DSY-16MPa / 精密压力表 0.4级", "standard": "GB/T 13927-2008",
                 "description": "壳体强度试验：1.5倍公称压力(2.4MPa)保压10min，压力降≤1%。密封试验：1.1倍公称压力(1.76MPa)保压5min，密封面及焊颈处涂白垩粉检查，无湿润、无渗漏、无可见变形为合格。",
                 "upper_limit": "2.4 MPa", "lower_limit": "—", "unit": "MPa",
                 "measure_image": "https://source.unsplash.com/800x600/?pressure,gauge,hydraulic",
                 "ok_image": "https://source.unsplash.com/800x600/?pipe,valve,industrial",
                 "ng_image": "https://source.unsplash.com/800x600/?leak,water,drip"},
            ],
        }

    # ── 手轮类产品 ──
    if any(kw in name_lower for kw in ("手轮", "handwheel")):
        return {
            "bom": [{
                "part_no": "HW-001", "name": f"{product_name}总成", "qty": 1, "unit": "件", "source": "make",
                "children": [
                    {"part_no": "HW-001-01", "name": "轮毂", "qty": 1, "unit": "件", "material": "HT200", "spec": "φ60×45", "source": "make",
                     "children": []},
                    {"part_no": "HW-001-02", "name": "轮辐组件", "qty": 1, "unit": "套", "source": "make", "children": [
                        {"part_no": "HW-001-02-01", "name": "轮辐臂", "qty": 3, "unit": "件", "material": "ZG35", "spec": "R180", "source": "make"},
                        {"part_no": "HW-001-02-02", "name": "外轮圈", "qty": 1, "unit": "件", "material": "ZG35", "spec": "φ380×25", "source": "make"},
                    ]},
                    {"part_no": "HW-001-03", "name": "手柄组件", "qty": 1, "unit": "套", "source": "make", "children": [
                        {"part_no": "HW-001-03-01", "name": "手柄套", "qty": 1, "unit": "件", "material": "酚醛塑料 PF2A2", "spec": "φ40×60", "source": "buy"},
                        {"part_no": "HW-001-03-02", "name": "手柄芯轴", "qty": 1, "unit": "件", "material": "45#钢", "spec": "φ20×75", "source": "make"},
                    ]},
                    {"part_no": "HW-001-04", "name": "紧固件组", "qty": 1, "unit": "套", "source": "buy", "children": [
                        {"part_no": "HW-001-04-01", "name": "紧定螺钉 M8×16", "qty": 1, "unit": "个", "material": "45#钢", "spec": "M8×16", "source": "buy"},
                        {"part_no": "HW-001-04-02", "name": "键 8×7×30", "qty": 1, "unit": "个", "material": "45#钢", "spec": "8×7×30", "source": "buy"},
                    ]},
                ],
            }],
            "process": [
                {"seq": "10", "name": "铸造成型", "equip": "中频感应电炉 500kg", "time": "15 min/件", "status": "done"},
                {"seq": "20", "name": "清砂打磨", "equip": "抛丸机 Q378", "time": "8 min/件", "status": "done"},
                {"seq": "30", "name": "车削加工", "equip": "数控车床 CK6150", "time": "20 min/件", "status": "done"},
                {"seq": "40", "name": "钻铰键槽孔", "equip": "立式加工中心 VMC850", "time": "12 min/件", "status": "done"},
                {"seq": "50", "name": "攻丝螺孔", "equip": "摇臂钻床 Z3050", "time": "5 min/件", "status": "active"},
                {"seq": "60", "name": "表面涂装", "equip": "静电粉末喷涂线", "time": "30 min/批", "status": "pending"},
                {"seq": "70", "name": "装配检验", "equip": "装配台 AT-06", "time": "10 min/件", "status": "pending"},
            ],
            "quality": [
                {"name": "铸件质量检验", "tool": "目视 / 卡尺 / 超声波探伤仪", "standard": "GB/T 9439-2010",
                 "description": "铸件表面无裂纹、缩孔、冷隔、夹砂等缺陷。轮毂与外轮圈同轴度≤0.3mm，壁厚均匀，石墨形态A型≥80%。",
                 "upper_limit": "+0.3 mm", "lower_limit": "-0.3 mm", "unit": "mm",
                 "measure_image": "https://source.unsplash.com/800x600/?casting,inspection,foundry",
                 "ok_image": "https://source.unsplash.com/800x600/?metal,casting,smooth",
                 "ng_image": "https://source.unsplash.com/800x600/?casting,defect,crack"},
                {"name": "加工尺寸检验", "tool": "内径千分尺 25-50mm / 三坐标测量机", "standard": "JB/T 7273.1-2014",
                 "description": "轮毂内孔尺寸φ60H7，键槽宽度8JS9公差带-0.018~+0.018mm，孔与键槽对称度≤0.05mm。",
                 "upper_limit": "+0.03 mm", "lower_limit": "0 mm", "unit": "mm",
                 "measure_image": "https://source.unsplash.com/800x600/?micrometer,measurement,precision",
                 "ok_image": "https://source.unsplash.com/800x600/?machined,part,metal",
                 "ng_image": "https://source.unsplash.com/800x600/?scratch,metal,surface"},
                {"name": "表面涂装质量检验", "tool": "涂层测厚仪 / 划格器 / 光泽度仪", "standard": "GB/T 9286-2021",
                 "description": "静电粉末喷涂，涂层厚度60~80μm，附着力0~1级。色泽均匀无流挂、无橘皮、无颗粒，光泽度≥85GU。",
                 "upper_limit": "80 μm", "lower_limit": "60 μm", "unit": "μm",
                 "measure_image": "https://source.unsplash.com/800x600/?coating,thickness,gauge",
                 "ok_image": "https://source.unsplash.com/800x600/?powder,coated,metal,smooth",
                 "ng_image": "https://source.unsplash.com/800x600/?paint,peeling,defect"},
            ],
        }

    # ── 文件柜/柜类产品（默认） ──
    return {
        "bom": [{
            "part_no": "WJG-001", "name": f"{product_name}总成", "qty": 1, "unit": "台", "source": "make",
            "children": [
                {"part_no": "WJG-001-01", "name": "柜体焊接组件", "qty": 1, "unit": "套", "source": "make", "children": [
                    {"part_no": "WJG-001-01-01", "name": "左侧板", "qty": 1, "unit": "件", "material": "Q235", "spec": "1800×400×1.2", "source": "make"},
                    {"part_no": "WJG-001-01-02", "name": "右侧板", "qty": 1, "unit": "件", "material": "Q235", "spec": "1800×400×1.2", "source": "make"},
                    {"part_no": "WJG-001-01-03", "name": "顶板", "qty": 1, "unit": "件", "material": "Q235", "spec": "850×400×1.2", "source": "make"},
                    {"part_no": "WJG-001-01-04", "name": "底板", "qty": 1, "unit": "件", "material": "Q235", "spec": "850×400×1.5", "source": "make"},
                    {"part_no": "WJG-001-01-05", "name": "背板", "qty": 1, "unit": "件", "material": "Q235", "spec": "1800×850×0.8", "source": "make"},
                ]},
                {"part_no": "WJG-001-02", "name": "门板组件", "qty": 2, "unit": "套", "source": "make", "children": [
                    {"part_no": "WJG-001-02-01", "name": "门板", "qty": 1, "unit": "件", "material": "Q235", "spec": "1800×425×1.0", "source": "make"},
                    {"part_no": "WJG-001-02-02", "name": "门板加强筋", "qty": 3, "unit": "件", "material": "Q235", "spec": "400×30×1.5", "source": "make"},
                ]},
                {"part_no": "WJG-001-03", "name": "层板组件", "qty": 4, "unit": "套", "source": "make", "children": [
                    {"part_no": "WJG-001-03-01", "name": "活动层板", "qty": 1, "unit": "件", "material": "Q235", "spec": "830×380×1.0", "source": "make"},
                ]},
                {"part_no": "WJG-001-04", "name": "五金配件包", "qty": 1, "unit": "套", "source": "buy", "children": [
                    {"part_no": "WJG-001-04-01", "name": "门铰链", "qty": 4, "unit": "个", "material": "304不锈钢", "source": "buy"},
                    {"part_no": "WJG-001-04-02", "name": "门锁", "qty": 1, "unit": "个", "material": "锌合金", "source": "buy"},
                    {"part_no": "WJG-001-04-03", "name": "层板托", "qty": 16, "unit": "个", "material": "ABS", "source": "buy"},
                    {"part_no": "WJG-001-04-04", "name": "调节脚垫", "qty": 4, "unit": "个", "material": "橡胶+钢", "source": "buy"},
                ]},
            ],
        }],
        "process": [
            {"seq": "10", "name": "激光下料", "equip": "光纤激光切割机 G3015", "time": "15 min/件", "status": "done"},
            {"seq": "20", "name": "数控冲压", "equip": "数控转塔冲床 HP300", "time": "8 min/件", "status": "done"},
            {"seq": "30", "name": "折弯成型", "equip": "数控折弯机 WC67Y-100", "time": "12 min/件", "status": "done"},
            {"seq": "40", "name": "焊接组立", "equip": "机器人焊接工作站 ABB-1600", "time": "25 min/套", "status": "done"},
            {"seq": "50", "name": "表面处理", "equip": "静电粉末喷涂线", "time": "45 min/批", "status": "active"},
            {"seq": "60", "name": "组装调试", "equip": "装配线 3#", "time": "30 min/台", "status": "pending"},
            {"seq": "70", "name": "成品检验", "equip": "质检台 QS-01", "time": "20 min/台", "status": "pending"},
        ],
        "quality": [
            {"name": "折弯角度及回弹检验", "tool": "万能角度尺 0-320° / R角规 / 高度尺 / 直角尺", "standard": "GB/T 3325-2017",
             "description": "抽检柜体侧板90°折弯角，用万能角度尺测量折弯内角偏差≤±0.5°。折弯R角等于1.2倍板厚±0.2mm。回弹补偿角预加2°~3°，用直角尺检验板件垂直度偏差≤0.3mm/100mm。",
             "upper_limit": "+0.5°", "lower_limit": "-0.5°", "unit": "°",
             "measure_image": "https://source.unsplash.com/800x600/?bending,sheet,metal,press",
             "ok_image": "https://source.unsplash.com/800x600/?metal,bracket,precision,bend",
             "ng_image": "https://source.unsplash.com/800x600/?metal,crack,deformation"},
            {"name": "表面静电喷涂附着力检验", "tool": "百格刀划格器(11刃1mm间距) / 3M 600#胶带 / 涂层测厚仪", "standard": "GB/T 9286-2021",
             "description": "表面除油磷化后静电喷涂环氧聚酯粉末，160°C固化15min。用百格刀垂直交叉划11×11格1mm方格，3M胶带粘压后以60°角快速撕离，评级0~1级(脱落≤5%)为合格。涂层厚度60~80μm。",
             "upper_limit": "80 μm", "lower_limit": "60 μm", "unit": "μm",
             "measure_image": "https://source.unsplash.com/800x600/?coating,thickness,gauge",
             "ok_image": "https://source.unsplash.com/800x600/?powder,coating,cabinet,smooth",
             "ng_image": "https://source.unsplash.com/800x600/?paint,peeling,scratch,metal"},
        ],
    }


async def _recursive_insert_bom(db: AsyncSession, product_id: int, nodes: list[dict], parent_id: int | None = None, sort_start: int = 0):
    """递归插入 BOM 树节点。"""
    for idx, node in enumerate(nodes):
        children = node.pop("children", [])
        item = BomItem(
            product_id=product_id,
            parent_id=parent_id,
            part_no=node["part_no"],
            name=node["name"],
            qty=node.get("qty", 1),
            unit=node.get("unit", "件"),
            material=node.get("material", ""),
            spec=node.get("spec", ""),
            source=node.get("source", "make"),
            sort_order=sort_start + idx,
        )
        db.add(item)
        await db.flush()
        if children:
            await _recursive_insert_bom(db, product_id, children, item.id)


async def seed_product_mock_data(product_id: int, product_name: str, db: AsyncSession) -> None:
    """为指定产品插入模拟的 BOM、工艺路线、质量标准数据。"""
    # 检查是否已有数据
    existing = await db.execute(select(BomItem).where(BomItem.product_id == product_id).limit(1))
    if existing.first() is not None:
        return

    logger.info("为产品 %s (id=%s) 生成模拟 BOM/工艺/质量数据", product_name, product_id)

    mock_data = _get_mock_data_for_product(product_name)

    for bom_root in copy.deepcopy(mock_data["bom"]):
        await _recursive_insert_bom(db, product_id, [bom_root])

    for idx, proc in enumerate(mock_data["process"]):
        db.add(ProcessStep(
            product_id=product_id,
            seq=proc["seq"],
            name=proc["name"],
            equip=proc["equip"],
            time_est=proc["time"],
            status=proc["status"],
            context=proc.get("context", "baseline" if proc["status"] == "done" else "npi"),
        ))

    for idx, qc in enumerate(mock_data["quality"]):
        db.add(QualityInspection(
            product_id=product_id,
            name=qc["name"],
            tool=qc["tool"],
            standard=qc["standard"],
            description=qc["description"],
            upper_limit=qc["upper_limit"],
            lower_limit=qc["lower_limit"],
            unit=qc.get("unit", "mm"),
            measure_image=qc.get("measure_image", ""),
            ok_image=qc.get("ok_image", ""),
            ng_image=qc.get("ng_image", ""),
            sort_order=idx,
        ))

    await db.flush()
