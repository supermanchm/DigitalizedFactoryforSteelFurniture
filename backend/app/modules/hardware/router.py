"""五金件库模块 - API 路由（支持自然语言视觉特征匹配）。"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.logging_config import get_logger

from .models import HardwarePart

router = APIRouter()
logger = get_logger("hardware")


# ── 模拟 AI 匹配：将查询词拆分为 token，与各字段及 visual_features 做相似度打分 ──
def _match_parts(parts: list[HardwarePart], query: str) -> list[dict]:
    """对五金件列表执行模拟语义匹配，返回带评分和命中标签的结果。"""
    # 按逗号或空格分词
    import re
    tokens = [t.strip().lower() for t in re.split(r"[，,、\s]+", query) if t.strip()]
    if not tokens:
        tokens = [query.strip().lower()]

    scored = []
    for part in parts:
        score = 0.0
        matched_features: list[str] = []

        name_lower = part.name.lower()
        cat_lower = part.category.lower()
        spec_lower = part.specification.lower()
        mat_lower = part.material.lower()
        features_lower = [f.lower() for f in (part.visual_features or [])]

        for token in tokens:
            # 名称精确匹配权重最高
            if token in name_lower:
                score += 3.0
            # 分类匹配
            if token in cat_lower:
                score += 2.5
            # 视觉特征匹配 —— 每命中一个特征 +2 分，记录命中标签
            for feat in features_lower:
                if token in feat or feat in token:
                    score += 2.0
                    orig = part.visual_features[features_lower.index(feat)]
                    if orig not in matched_features:
                        matched_features.append(orig)
            # 材质部分匹配
            if token in mat_lower:
                score += 1.5
            # 规格部分匹配
            if token in spec_lower:
                score += 1.0

        if score > 0:
            scored.append((score, part, matched_features))

    # 按评分降序排列
    scored.sort(key=lambda x: x[0], reverse=True)
    return [
        {**part.to_dict(), "match_score": round(score, 1), "matched_features": features}
        for score, part, features in scored
    ]


@router.get("/parts", summary="查询五金件列表")
async def list_parts(
    category: Optional[str] = Query(None, description="按分类筛选：锁具/拉手/铰链滑轨/紧固件/附件"),
    db: AsyncSession = Depends(get_db),
):
    query = select(HardwarePart)
    if category:
        query = query.where(HardwarePart.category == category)
    query = query.order_by(HardwarePart.category, HardwarePart.id)

    result = await db.execute(query)
    parts = result.scalars().all()
    return {"success": True, "data": [p.to_dict() for p in parts]}


@router.post("/parts", summary="新增五金件")
async def create_part(
    part_code: str = Body(...),
    name: str = Body(...),
    category: str = Body(...),
    specification: str = Body(""),
    material: str = Body(""),
    price: float = Body(0),
    image_url: str = Body(""),
    visual_features: list[str] = Body([]),
    db: AsyncSession = Depends(get_db),
):
    existing = await db.execute(select(HardwarePart).where(HardwarePart.part_code == part_code))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail=f"编码 {part_code} 已存在")
    part = HardwarePart(
        part_code=part_code.strip(),
        name=name.strip(),
        category=category.strip(),
        specification=specification.strip(),
        material=material.strip(),
        price=price,
        image_url=image_url.strip(),
        visual_features=visual_features,
    )
    db.add(part)
    await db.flush()
    logger.info("新增五金件: %s (%s)", part.name, part.part_code)
    return {"success": True, "data": part.to_dict(), "message": "五金件新增成功"}


@router.put("/parts/{part_id}", summary="编辑五金件")
async def update_part(
    part_id: int,
    part_code: str = Body(...),
    name: str = Body(...),
    category: str = Body(...),
    specification: str = Body(""),
    material: str = Body(""),
    price: float = Body(0),
    image_url: str = Body(""),
    visual_features: list[str] = Body([]),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(HardwarePart).where(HardwarePart.id == part_id))
    part = result.scalar_one_or_none()
    if not part:
        raise HTTPException(status_code=404, detail="五金件不存在")
    # 检查编码唯一性（排除自身）
    dup = await db.execute(select(HardwarePart).where(HardwarePart.part_code == part_code, HardwarePart.id != part_id))
    if dup.scalar_one_or_none():
        raise HTTPException(status_code=400, detail=f"编码 {part_code} 已存在")
    part.part_code = part_code.strip()
    part.name = name.strip()
    part.category = category.strip()
    part.specification = specification.strip()
    part.material = material.strip()
    part.price = price
    part.image_url = image_url.strip()
    part.visual_features = visual_features
    await db.flush()
    logger.info("编辑五金件: %s (%s)", part.name, part.part_code)
    return {"success": True, "data": part.to_dict(), "message": "五金件已更新"}


@router.delete("/parts/{part_id}", summary="删除五金件")
async def delete_part(part_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(HardwarePart).where(HardwarePart.id == part_id))
    part = result.scalar_one_or_none()
    if not part:
        raise HTTPException(status_code=404, detail="五金件不存在")
    await db.delete(part)
    await db.flush()
    logger.info("删除五金件: %s", part_id)
    return {"success": True, "message": "五金件已删除"}


@router.get("/parts/search", summary="自然语言搜索五金件（视觉特征匹配）")
async def search_parts(
    q: str = Query(..., description="自然语言查询，如'银色的细长金属拉手'、'黑色圆形橡胶'"),
    category: Optional[str] = Query(None, description="可选：限定分类"),
    db: AsyncSession = Depends(get_db),
):
    query = select(HardwarePart)
    if category:
        query = query.where(HardwarePart.category == category)
    query = query.order_by(HardwarePart.category, HardwarePart.id)

    result = await db.execute(query)
    parts = result.scalars().all()

    matched = _match_parts(list(parts), q.strip())
    logger.info("五金件搜索: q='%s' → %d 条结果", q, len(matched))
    return {"success": True, "data": matched, "query": q, "total": len(matched)}


@router.get("/parts/{part_id}", summary="获取单个五金件详情")
async def get_part(part_id: int, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(HardwarePart).where(HardwarePart.id == part_id))
    part = result.scalar_one_or_none()
    if not part:
        raise HTTPException(status_code=404, detail="五金件不存在")
    return {"success": True, "data": part.to_dict()}


@router.get("/categories", summary="获取五金件分类列表")
async def list_categories(db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(HardwarePart.category, func.count(HardwarePart.id))
        .group_by(HardwarePart.category)
        .order_by(HardwarePart.category)
    )
    rows = result.all()
    return {"success": True, "data": [{"name": r[0], "count": r[1]} for r in rows]}


@router.post("/categories", summary="新建分类")
async def create_category(
    name: str = Body(..., description="分类名称"),
    db: AsyncSession = Depends(get_db),
):
    """创建一个空分类（即不关联任何物料，仅在列表中显示）。"""
    name = name.strip()
    # 检查是否已存在
    existing = await db.execute(
        select(func.count(HardwarePart.id)).where(HardwarePart.category == name)
    )
    if existing.scalar() > 0:
        raise HTTPException(status_code=400, detail=f"分类 '{name}' 已存在")
    # 通过插入一个 dummy 记录后再删除的方式在 group_by 中显示，或直接返回成功
    # 这里只做校验，前端通过本地 state 管理空分类
    return {"success": True, "data": {"name": name, "count": 0}}


@router.put("/categories/{name}", summary="重命名分类")
async def rename_category(
    name: str,
    new_name: str = Body(..., embed=True, description="新分类名称"),
    db: AsyncSession = Depends(get_db),
):
    """将指定分类下所有五金件批量更新为新分类名。"""
    new_name = new_name.strip()
    if name == new_name:
        return {"success": True, "data": {"name": new_name}}
    # 检查新名称是否与已有分类冲突
    dup = await db.execute(select(func.count(HardwarePart.id)).where(HardwarePart.category == new_name))
    if dup.scalar() > 0:
        # 合并：把旧分类下的零件移到新分类
        from sqlalchemy import update
        await db.execute(
            update(HardwarePart).where(HardwarePart.category == name).values(category=new_name)
        )
        await db.flush()
        logger.info("合并分类: '%s' → '%s'", name, new_name)
    else:
        from sqlalchemy import update
        await db.execute(
            update(HardwarePart).where(HardwarePart.category == name).values(category=new_name)
        )
        await db.flush()
        logger.info("重命名分类: '%s' → '%s'", name, new_name)
    return {"success": True, "data": {"name": new_name}}


@router.delete("/categories/{name}", summary="删除分类")
async def delete_category(
    name: str,
    db: AsyncSession = Depends(get_db),
):
    """将属于该分类的五金件 category 置空。"""
    from sqlalchemy import update
    await db.execute(
        update(HardwarePart).where(HardwarePart.category == name).values(category="未分类")
    )
    await db.flush()
    logger.info("删除分类: '%s'，关联物料移至未分类", name)
    return {"success": True, "message": f"分类 '{name}' 已删除"}
