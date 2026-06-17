"""产品管理模块 - API 路由。"""
from __future__ import annotations

import copy
from typing import Optional

from sqlalchemy.orm.attributes import flag_modified
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy import or_, select, func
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
        .where(or_(Product.status.is_(None), Product.status != "archived"))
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


@router.put("/categories/{cat_id}", summary="重命名分类")
async def rename_category(
    cat_id: int,
    name: str = Form(...),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(ProductCategory).where(ProductCategory.id == cat_id))
    cat = result.scalar_one_or_none()
    if not cat:
        raise HTTPException(status_code=404, detail="分类不存在")
    cat.name = name.strip()
    await db.flush()
    logger.info("重命名分类：id=%s → %s", cat_id, name.strip())
    tree = await _build_category_tree(db)
    return {"success": True, "data": tree, "message": "分类已重命名"}


@router.delete("/categories/{cat_id}", summary="删除分类（安全校验）")
async def delete_category(
    cat_id: int,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(ProductCategory).where(ProductCategory.id == cat_id))
    cat = result.scalar_one_or_none()
    if not cat:
        raise HTTPException(status_code=404, detail="分类不存在")

    # 收集该分类及其所有子分类 ID
    cat_ids = [cat_id]
    child_result = await db.execute(select(ProductCategory.id).where(ProductCategory.parent_id == cat_id))
    cat_ids.extend(row[0] for row in child_result.all())

    # 检查是否有关联产品（排除已归档）
    count_result = await db.execute(
        select(func.count(Product.id)).where(
            Product.category_id.in_(cat_ids),
            or_(Product.status.is_(None), Product.status != "archived"),
        )
    )
    product_count = count_result.scalar()
    if product_count > 0:
        raise HTTPException(
            status_code=409,
            detail="该分类下存在已建产品，请先转移或作废关联产品后再操作。",
        )

    await db.delete(cat)
    await db.flush()
    logger.info("删除分类：id=%s (%s)", cat_id, cat.name)
    return {"success": True, "message": f"分类 '{cat.name}' 已删除"}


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
    query = select(Product).where(or_(Product.status.is_(None), Product.status != "archived"))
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


@router.put("/{product_id}", summary="编辑产品（可重新上传 .step）")
async def update_product(
    product_id: int,
    background_tasks: BackgroundTasks,
    name: str = Form(...),
    category_id: Optional[str] = Form(None),
    material: str = Form(""),
    version: str = Form("v1.0"),
    step_file: Optional[UploadFile] = File(None),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="产品不存在")

    product.name = name.strip()
    product.category_id = int(category_id) if category_id else None
    product.material = material.strip()
    product.version = version.strip() or "v1.0"

    if step_file and step_file.filename:
        file_data = await step_file.read()
        file_name = step_file.filename or ""
        product.step_file_data = file_data
        product.step_file_name = file_name
        product.thumbnail_data = None
        product.glb_file_data = None
        product.drawing_data = None
        product.exploded_drawing_data = None
        product.explosion_config = None
        await db.flush()
        background_tasks.add_task(_convert_and_save, product_id, file_data, file_name)
    else:
        await db.flush()

    logger.info("编辑产品：%s（id=%s）", name.strip(), product_id)
    has_step = bool(product.step_file_data)
    has_thumb = bool(product.thumbnail_data)
    has_glb = bool(product.glb_file_data)
    has_draw = bool(product.drawing_data)
    has_exploded = bool(product.exploded_drawing_data)
    return {
        "success": True,
        "message": "产品已更新",
        "data": {
            "id": str(product_id),
            "name": name.strip(),
            "category": category_id or "",
            "category_id": category_id or "",
            "material": material.strip(),
            "version": version.strip() or "v1.0",
            "file": product.step_file_name or "",
            "step_file_name": product.step_file_name or "",
            "has_step_file": has_step,
            "has_thumbnail": has_thumb,
            "has_glb": has_glb,
            "has_drawing": has_draw,
            "status": product.status or "active",
            "has_exploded_drawing": has_exploded,
            "explosion_config": product.explosion_config,
        },
    }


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


@router.get("/{product_id}/exploded-drawing", summary="下载 2D 爆炸图（PNG）")
async def get_exploded_drawing(product_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="产品不存在")
    if not product.exploded_drawing_data:
        raise HTTPException(status_code=404, detail="该产品暂无爆炸图")

    return Response(
        content=product.exploded_drawing_data,
        media_type="image/png",
        headers={"Content-Length": str(len(product.exploded_drawing_data))},
    )


@router.get("/{product_id}/exploded-glb", summary="下载 3D 爆炸图（GLB）")
async def get_exploded_glb(product_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="产品不存在")
    if not product.exploded_glb_data:
        raise HTTPException(status_code=404, detail="该产品暂无 3D 爆炸图")
    return Response(
        content=product.exploded_glb_data,
        media_type="model/gltf-binary",
        headers={"Content-Length": str(len(product.exploded_glb_data))},
    )


@router.put("/{product_id}/explosion", summary="保存爆炸视图配置与 2D 爆炸图")
async def save_explosion(
    product_id: int,
    config: dict = Body(...),
    image_base64: str = Body(""),
    db: AsyncSession = Depends(get_db),
):
    import base64
    result = await db.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="产品不存在")

    product.explosion_config = config
    if image_base64:
        raw = image_base64.split(",", 1)[-1]
        product.exploded_drawing_data = base64.b64decode(raw)

    await db.flush()
    logger.info("保存爆炸视图: product_id=%s", product_id)
    return {"success": True, "message": "爆炸视图已保存"}


@router.delete("/{product_id}", summary="删除产品（有下游数据时自动归档）")
async def delete_product(product_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="产品不存在")

    bom_count = (await db.execute(
        select(func.count(BomItem.id)).where(BomItem.product_id == product_id)
    )).scalar()
    process_count = (await db.execute(
        select(func.count(ProcessStep.id)).where(ProcessStep.product_id == product_id)
    )).scalar()

    if bom_count > 0 or process_count > 0:
        product.status = "archived"
        await db.flush()
        logger.info("归档产品：%d（BOM=%d, 工艺=%d）", product_id, bom_count, process_count)
        return {"success": True, "message": "产品已作废（存在关联生产数据）", "archived": True}

    await db.delete(product)
    await db.flush()
    logger.info("删除产品：%d", product_id)
    return {"success": True, "message": "产品已删除", "archived": False}


@router.post("/{product_id}/reconvert", summary="重新触发 STEP 转换（含装配体解析）")
async def reconvert_product(
    product_id: int,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    product = await db.get(Product, product_id)
    if not product:
        raise HTTPException(status_code=404, detail="产品不存在")
    if not product.step_file_data:
        raise HTTPException(status_code=400, detail="该产品没有 STEP 文件")
    background_tasks.add_task(
        _convert_and_save, product_id, product.step_file_data, product.step_file_name or ""
    )
    return {"success": True, "message": "已提交重新转换任务"}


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


@router.get("/bom-items/{bom_id}/thumbnail", summary="获取 BOM 零件缩略图")
async def get_bom_thumbnail(bom_id: int, db: AsyncSession = Depends(get_db)):
    bom = await db.get(BomItem, bom_id)
    if not bom or not bom.thumbnail_data:
        raise HTTPException(status_code=404, detail="零件缩略图不存在")
    return Response(content=bom.thumbnail_data, media_type="image/png")


@router.get("/bom-items/{bom_id}/glb", summary="获取 BOM 零件 GLB 3D 模型")
async def get_bom_glb(bom_id: int, db: AsyncSession = Depends(get_db)):
    bom = await db.get(BomItem, bom_id)
    if not bom or not bom.glb_file_data:
        raise HTTPException(status_code=404, detail="零件 GLB 模型不存在")
    return Response(content=bom.glb_file_data, media_type="model/gltf-binary")


@router.get("/bom-items/{bom_id}/drawing", summary="获取 BOM 零件 2D 工程图")
async def get_bom_drawing(bom_id: int, db: AsyncSession = Depends(get_db)):
    bom = await db.get(BomItem, bom_id)
    if not bom or not bom.drawing_data:
        raise HTTPException(status_code=404, detail="零件 2D 工程图不存在")
    return Response(content=bom.drawing_data, media_type="image/png")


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
    """后台任务：转换 STEP 并保存 GLB+缩略图+2D工程图到数据库，同时解析装配体生成零件级资产。"""
    from app.core.database import async_session_factory
    from .converter import convert_step_assembly

    try:
        logger.info("后台转换开始: product_id=%s", product_id)
        glb_data, thumb_data, drawing_data, exploded_glb, exploded_draw, parts_list = await convert_step_assembly(step_data, step_filename)

        async with async_session_factory() as session:
            result = await session.execute(select(Product).where(Product.id == product_id))
            product = result.scalar_one_or_none()
            if not product:
                logger.warning("后台转换: 产品 %s 已不存在", product_id)
                return

            product.thumbnail_data = thumb_data
            product.glb_file_data = glb_data
            product.drawing_data = drawing_data
            product.exploded_glb_data = exploded_glb
            product.exploded_drawing_data = exploded_draw

            if parts_list:
                from sqlalchemy import delete as sa_delete
                await session.execute(
                    sa_delete(BomItem).where(BomItem.product_id == product_id)
                )
                for idx, part in enumerate(parts_list):
                    bom = BomItem(
                        product_id=product_id,
                        parent_id=None,
                        part_no=f"P-{product_id:03d}-{idx + 1:02d}",
                        name=part["label"],
                        qty=part.get("qty", 1),
                        unit="件",
                        material=product.material or "",
                        source="make",
                        sort_order=idx,
                        thumbnail_data=part["thumbnail_data"],
                        glb_file_data=part["glb_data"],
                        drawing_data=part.get("drawing_data"),
                    )
                    session.add(bom)
                logger.info("自动创建 %d 个 BomItem（去重）: product_id=%s", len(parts_list), product_id)

            await session.commit()
            logger.info(
                "后台转换完成: product_id=%s, GLB=%d bytes, PNG=%d bytes, 2D=%d bytes, parts=%d",
                product_id, len(glb_data), len(thumb_data), len(drawing_data), len(parts_list),
            )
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
            {"seq": "10", "name": "激光下料", "equip": "6000W 大族激光切割机 HyperCut 6025", "time": "15 min/件", "status": "done",
             "sop_text": '{"equipment_model":"6000W 大族激光切割机 HyperCut 6025","params":[{"key":"氮气压力","value":"18bar","critical":false},{"key":"切割速度","value":"4500mm/min","critical":false},{"key":"焦点位置","value":"-1.5mm","critical":true},{"key":"喷嘴直径","value":"2.0mm","critical":false},{"key":"辅助气体","value":"N₂ 99.99%","critical":false}],"steps":[{"seq":1,"text":"检查板材表面油污与锈蚀，不合格退回仓库","critical":false},{"seq":2,"text":"校验喷嘴对中度，偏差 ≤0.05mm","critical":true},{"seq":3,"text":"首件切割后测量孔径公差 ±0.1mm，外形尺寸 ±0.3mm","critical":true},{"seq":4,"text":"每 200 件检查切割头保护镜片，有灼烧点立即更换","critical":false},{"seq":5,"text":"下料完成后按零件编号分拣码放，填写流转卡","critical":false}],"risk_level":"medium","safety_notes":"操作时佩戴防护眼镜，禁止直视激光束"}'},
            {"seq": "20", "name": "数控折弯", "equip": "AMADA 数控折弯机 HG-1003 (100T)", "time": "12 min/件", "status": "done",
             "sop_text": '{"equipment_model":"AMADA 数控折弯机 HG-1003 (100T)","params":[{"key":"V口宽度","value":"6×板厚","critical":true},{"key":"折弯角度","value":"90.0°","critical":true},{"key":"回弹补偿","value":"0.45°","critical":true},{"key":"定位精度","value":"±0.02mm","critical":false},{"key":"最大行程","value":"100mm","critical":false}],"steps":[{"seq":1,"text":"核对折弯顺序图与工艺卡，确认折弯方向和次序","critical":true},{"seq":2,"text":"严禁手部伸入模具区，必须使用脚踏开关","critical":true},{"seq":3,"text":"首件使用 R 角规检查折弯内 R，偏差 ≤0.2mm","critical":true},{"seq":4,"text":"使用万能角度尺验证折弯角度，允差 ±0.5°","critical":false},{"seq":5,"text":"折弯后检查表面无压痕、划伤，不合格件隔离","critical":false}],"risk_level":"high","safety_notes":"⚠ 严禁手部伸入模具区，双手必须离开工件后再踩脚踏"}'},
            {"seq": "30", "name": "机器人焊接", "equip": "FANUC R-2000iC 焊接机器人", "time": "25 min/套", "status": "done",
             "sop_text": '{"equipment_model":"FANUC R-2000iC 焊接机器人","params":[{"key":"焊接电流","value":"180A","critical":true},{"key":"焊接电压","value":"22V","critical":true},{"key":"摆动频率","value":"2Hz","critical":false},{"key":"焊丝型号","value":"ER50-6 Φ1.2","critical":false},{"key":"保护气体","value":"80%Ar+20%CO₂","critical":false},{"key":"送丝速度","value":"8m/min","critical":false}],"steps":[{"seq":1,"text":"夹具定位销必须全部锁紧到位，间隙 ≤0.3mm","critical":true},{"seq":2,"text":"每 50 件清理焊枪喷嘴，防止飞溅堆积","critical":false},{"seq":3,"text":"焊缝高度控制 3mm±0.5mm，宽度 5mm±1mm","critical":true},{"seq":4,"text":"焊接完成后目视检查无气孔、夹渣、裂纹","critical":true},{"seq":5,"text":"关键焊缝做标记，移交 IPQC 专检","critical":false}],"risk_level":"high","safety_notes":"⚠ 焊接区域佩戴防护面罩，禁止裸眼观看电弧"}'},
            {"seq": "40", "name": "静电喷涂", "equip": "Gema OptiFlex Pro 自动静电喷涂线", "time": "45 min/批", "status": "active",
             "sop_text": '{"equipment_model":"Gema OptiFlex Pro 自动静电喷涂线","params":[{"key":"静电电压","value":"80kV","critical":true},{"key":"烘烤温度","value":"200°C","critical":true},{"key":"烘烤时间","value":"15min","critical":true},{"key":"链速","value":"2.5m/min","critical":false},{"key":"粉末型号","value":"环氧聚酯 RAL7035","critical":false}],"steps":[{"seq":1,"text":"前处理脱脂必须彻底，水膜连续 30s 不断裂为合格","critical":true},{"seq":2,"text":"涂层膜厚控制 60-80μm，关键面 ≥70μm","critical":true},{"seq":3,"text":"颜色比对色差仪 ΔE ≤0.5，目视无色差","critical":true},{"seq":4,"text":"固化出炉后自然冷却至 40°C 以下方可堆叠","critical":false},{"seq":5,"text":"每班首件做百格测试，附着力须达 0 级","critical":true}],"risk_level":"medium","safety_notes":"喷涂区禁止明火，佩戴防尘口罩"}'},
            {"seq": "50", "name": "包装入库", "equip": "全自动热收缩包装机 BSE-5045A", "time": "8 min/台", "status": "pending",
             "sop_text": '{"equipment_model":"全自动热收缩包装机 BSE-5045A","params":[{"key":"打包拉力","value":"20kg","critical":false},{"key":"热缩温度","value":"160°C","critical":false},{"key":"封切时间","value":"2.5s","critical":false},{"key":"包装材料","value":"5层瓦楞纸箱+EPE","critical":false}],"steps":[{"seq":1,"text":"护角放置在 8 个顶角，EPE 泡棉衬垫铺满底部和四周","critical":false},{"seq":2,"text":"扫码核对物料单号与系统工单一致","critical":true},{"seq":3,"text":"粘贴产品合格证、装箱单、唛头标签","critical":true},{"seq":4,"text":"打包带十字交叉捆扎，拉力测试 ≥20kg","critical":false},{"seq":5,"text":"码放至指定库位，录入 WMS 系统","critical":false}],"risk_level":"low","safety_notes":"搬运重物使用叉车或液压车，禁止徒手抬举 >15kg 物品"}'},
        ],
        "quality": [
            {"name": "焊接质量控制", "tool": "焊缝量规 / 着色探伤剂 (PT) / 目视", "standard": "首件全检，过程按 AQL 1.5 抽样",
             "description": '[{"text":"焊缝外观检查：无气孔、夹渣、裂纹、未熔合","critical":true,"tolerance":"零容忍"},{"text":"焊缝高度 3mm±0.5mm，宽度 5mm±1mm，使用焊缝量规逐条检测","critical":true,"tolerance":"±0.5mm"},{"text":"焊接部位无明显热变形及咬边，变形量 ≤1mm/m","critical":false,"tolerance":"≤1mm/m"},{"text":"关键承重焊缝做着色探伤 (PT)，无线性显示为合格","critical":true,"tolerance":"零缺陷"}]',
             "upper_limit": "3.5mm", "lower_limit": "2.5mm", "unit": "mm"},
            {"name": "喷涂前试装检验", "tool": "游标卡尺 0-150mm / 塞尺 0.02-1.0mm / 通止规", "standard": "每批次抽检 3 套",
             "description": '[{"text":"柜体拼缝间隙 ≤1.5mm，使用塞尺逐缝检测","critical":true,"tolerance":"≤1.5mm"},{"text":"铰链孔位对齐度测试，上下偏差 ≤0.5mm","critical":true,"tolerance":"±0.5mm"},{"text":"门板开合顺畅度检查，无干涉死角，全行程无卡滞","critical":true,"tolerance":"功能性"},{"text":"抽屉导轨安装平行度偏差 ≤1mm，推拉力 ≤30N","critical":false,"tolerance":"≤30N"}]',
             "upper_limit": "1.5mm", "lower_limit": "0mm", "unit": "mm"},
            {"name": "喷涂质量检验", "tool": "涂层测厚仪 PosiTector 6000 / 百格刀 / 光泽度仪 / 色差仪", "standard": "AQL 0.65（加严检验）",
             "description": '[{"text":"百格测试附着力须达 0 级（无脱落），按 GB/T 9286 操作","critical":true,"tolerance":"0 级"},{"text":"漆面膜厚检测：平面 ≥70μm，边角 ≥50μm，每件取 5 点平均","critical":true,"tolerance":"≥70μm"},{"text":"表面无颗粒、橘皮、漏喷、流挂、缩孔等外观缺陷","critical":true,"tolerance":"零缺陷"},{"text":"光泽度 60°角测量 ≥85GU，色差 ΔE ≤0.5","critical":false,"tolerance":"≥85GU"}]',
             "upper_limit": "80μm", "lower_limit": "60μm", "unit": "μm"},
            {"name": "成品入库检验", "tool": "钢卷尺 5m / BOM 核对表 / 水平仪", "standard": "AQL 1.0（正常检验）",
             "description": '[{"text":"外观总体尺寸核对：长宽高公差 ±2mm，对角线差 ≤3mm","critical":false,"tolerance":"±2mm"},{"text":"五金配件核对：锁具、拉手、铰链、层板销数量及型号与 BOM 100% 匹配","critical":true,"tolerance":"100% 匹配"},{"text":"抽屉及门板防撞胶垫齐全，开关无异响","critical":false,"tolerance":"功能性"},{"text":"产品标识标签张贴正确，含型号、批次号、检验员编号","critical":false,"tolerance":"100% 正确"}]',
             "upper_limit": "+2mm", "lower_limit": "-2mm", "unit": "mm"},
            {"name": "成品发货检验", "tool": "PDA 扫码枪 / 目视检查 / 电子秤", "standard": "100% 全检",
             "description": '[{"text":"外箱唛头 (Shipping Mark) 与系统订单信息一致，扫码校验","critical":true,"tolerance":"100% 一致"},{"text":"包装打包带拉紧无松脱，防撞护角完整无破损","critical":false,"tolerance":"目视合格"},{"text":"随货说明书及三包凭证装箱，数量与发货单一致","critical":true,"tolerance":"100% 齐套"},{"text":"整箱称重与标准重量偏差 ≤5%，异常件拦截复查","critical":false,"tolerance":"≤5%"}]',
             "upper_limit": "—", "lower_limit": "—", "unit": "—"},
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
    """为指定产品插入模拟的 BOM、工艺路线、质量标准数据。

    BOM/工艺/质量分别独立检查，缺失哪部分就补种哪部分。
    """
    mock_data = _get_mock_data_for_product(product_name)

    # BOM：仅在无 BOM 数据时种子
    existing_bom = await db.execute(select(BomItem).where(BomItem.product_id == product_id).limit(1))
    if existing_bom.first() is None:
        logger.info("为产品 %s (id=%s) 生成模拟 BOM 数据", product_name, product_id)
        for bom_root in copy.deepcopy(mock_data["bom"]):
            await _recursive_insert_bom(db, product_id, [bom_root])

    # 工艺路线：仅在无工艺数据时种子
    existing_proc = await db.execute(select(ProcessStep).where(ProcessStep.product_id == product_id).limit(1))
    if existing_proc.first() is None:
        logger.info("为产品 %s (id=%s) 生成模拟工艺路线数据", product_name, product_id)
        for idx, proc in enumerate(mock_data["process"]):
            db.add(ProcessStep(
                product_id=product_id,
                seq=proc["seq"],
                name=proc["name"],
                equip=proc["equip"],
                time_est=proc["time"],
                status=proc["status"],
                context=proc.get("context", "baseline" if proc["status"] == "done" else "npi"),
                sop_text=proc.get("sop_text", ""),
            ))

    # 质量标准：仅在无质检数据时种子
    existing_qc = await db.execute(select(QualityInspection).where(QualityInspection.product_id == product_id).limit(1))
    if existing_qc.first() is None:
        logger.info("为产品 %s (id=%s) 生成模拟质量标准数据", product_name, product_id)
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
                sort_order=idx,
            ))

    await db.flush()
