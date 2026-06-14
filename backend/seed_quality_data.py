"""为 3 个核心产品生成高质量质量标准数据并写入 PostgreSQL。

用法：
    cd backend && python seed_quality_data.py
"""

import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.core.database import async_session_factory, engine
from app.modules.product.models import QualityInspection
from sqlalchemy import select, delete

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

# ── Unsplash 工业现场真实图片 URL（source.unsplash.com 定向搜索） ──
# 测点指示图 / OK状态图 / NG缺陷图 三类各使用差异化搜索词

IMG = {
    # ── X端法兰 ──
    "flange_measure": "https://source.unsplash.com/800x600/?caliper,measurement,machining",
    "flange_ok":      "https://source.unsplash.com/800x600/?steel,flange,precision",
    "flange_ng":      "https://source.unsplash.com/800x600/?metal,scratch,defect",
    "flange_surface": "https://source.unsplash.com/800x600/?surface,roughness,gauge",
    "flange_seal_ok": "https://source.unsplash.com/800x600/?metal,sealing,smooth",
    "flange_seal_ng": "https://source.unsplash.com/800x600/?rust,corrosion,pitting",
    "flange_pressure": "https://source.unsplash.com/800x600/?pressure,gauge,hydraulic",
    "flange_leak_ok": "https://source.unsplash.com/800x600/?pipe,valve,industrial",
    "flange_leak_ng": "https://source.unsplash.com/800x600/?leak,water,drip",

    # ── 文件柜 550 ──
    "cabinet_bend_ms": "https://source.unsplash.com/800x600/?bending,sheet,metal,press",
    "cabinet_bend_ok": "https://source.unsplash.com/800x600/?metal,bracket,precision,bend",
    "cabinet_bend_ng": "https://source.unsplash.com/800x600/?metal,crack,deformation",
    "cabinet_paint_ms": "https://source.unsplash.com/800x600/?coating,thickness,gauge",
    "cabinet_paint_ok": "https://source.unsplash.com/800x600/?powder,coating,cabinet,smooth",
    "cabinet_paint_ng": "https://source.unsplash.com/800x600/?paint,peeling,scratch,metal",

    # ── 手轮（通用冲压支架适配） ──
    "stamp_hole_ms": "https://source.unsplash.com/800x600/?hole,punch,stamping,die",
    "stamp_hole_ok": "https://source.unsplash.com/800x600/?metal,part,stamped,clean",
    "stamp_hole_ng": "https://source.unsplash.com/800x600/?burr,sharp,edge,metal",
    "galvanize_ms": "https://source.unsplash.com/800x600/?galvanized,steel,surface",
    "galvanize_ok": "https://source.unsplash.com/800x600/?zinc,coating,bright,metal",
    "galvanize_ng": "https://source.unsplash.com/800x600/?white,rust,zinc,corrosion",
}

# ── 质量标准数据定义 ──
# product_id → list of quality inspection items

QUALITY_DATA = {
    # ═══════════════════════════════════════════════════════════
    # 产品 3：X端法兰（碳钢锻造件）
    # ═══════════════════════════════════════════════════════════
    3: [
        {
            "name": "外形尺寸及孔距检验",
            "tool": "数显游标卡尺 0-300mm / 深度尺 / 三坐标测量机",
            "standard": "JB/T 74-2015",
            "description": "以外径定位装夹，测量法兰外径φ220mm、密封面内径φ158mm、螺栓孔中心圆直径φ180mm。8个螺栓孔均布，孔间距偏差≤±0.10mm，邻孔弦长用三坐标复核，首件全检30项尺寸并记录SPC控制图。",
            "upper_limit": "+0.5 mm",
            "lower_limit": "-0.5 mm",
            "unit": "mm",
            "measure_image": IMG["flange_measure"],
            "ok_image": IMG["flange_ok"],
            "ng_image": IMG["flange_ng"],
        },
        {
            "name": "密封面粗糙度检验",
            "tool": "便携式粗糙度仪 Mitutoyo SJ-210 / 光学平晶",
            "standard": "HG/T 20592-2009",
            "description": "密封面不允许有径向划痕、气孔、夹渣及碰伤。沿圆周方向每90°取一点共4点，粗糙度Ra≤1.6μm。用光学平晶检查平面度，干涉带≤3条。堆焊层硬度≥HB 160，超声检测无分层。",
            "upper_limit": "Ra 1.6 μm",
            "lower_limit": "Ra 0.8 μm",
            "unit": "μm",
            "measure_image": IMG["flange_surface"],
            "ok_image": IMG["flange_seal_ok"],
            "ng_image": IMG["flange_seal_ng"],
        },
        {
            "name": "水压密封性试验",
            "tool": "电动试压泵 4DSY-16MPa / 精密压力表 0.4级",
            "standard": "GB/T 13927-2008",
            "description": "壳体强度试验：1.5倍公称压力(2.4MPa)保压10min，压力降≤1%。密封试验：1.1倍公称压力(1.76MPa)保压5min，密封面及焊颈处涂白垩粉检查，无湿润、无渗漏、无可见变形为合格。",
            "upper_limit": "2.4 MPa",
            "lower_limit": "—",
            "unit": "MPa",
            "measure_image": IMG["flange_pressure"],
            "ok_image": IMG["flange_leak_ok"],
            "ng_image": IMG["flange_leak_ng"],
        },
    ],

    # ═══════════════════════════════════════════════════════════
    # 产品 2：文件柜 550（SPCC 冷轧钢板 钣金件）
    # ═══════════════════════════════════════════════════════════
    2: [
        {
            "name": "折弯角度及回弹检验",
            "tool": "万能角度尺 0-320° / R角规 / 高度尺 / 直角尺",
            "standard": "GB/T 3325-2017",
            "description": "抽检柜体侧板90°折弯角，用万能角度尺测量折弯内角偏差≤±0.5°。折弯R角等于1.2倍板厚±0.2mm。回弹补偿角预加2°~3°，用直角尺检验板件垂直度偏差≤0.3mm/100mm。",
            "upper_limit": "+0.5°",
            "lower_limit": "-0.5°",
            "unit": "°",
            "measure_image": IMG["cabinet_bend_ms"],
            "ok_image": IMG["cabinet_bend_ok"],
            "ng_image": IMG["cabinet_bend_ng"],
        },
        {
            "name": "表面静电喷涂附着力检验",
            "tool": "百格刀划格器(11刃1mm间距) / 3M 600#胶带 / 涂层测厚仪",
            "standard": "GB/T 9286-2021 / ISO 2409:2020",
            "description": "表面除油磷化后静电喷涂环氧聚酯粉末，160°C固化15min。用百格刀垂直交叉划11×11格1mm方格，3M胶带粘压后以60°角快速撕离，评级0~1级(脱落≤5%)为合格。涂层厚度60~80μm。",
            "upper_limit": "80 μm",
            "lower_limit": "60 μm",
            "unit": "μm",
            "measure_image": IMG["cabinet_paint_ms"],
            "ok_image": IMG["cabinet_paint_ok"],
            "ng_image": IMG["cabinet_paint_ng"],
        },
    ],

    # ═══════════════════════════════════════════════════════════
    # 产品 4：手轮（灰铸铁 冲压/铸造通用件）
    # ═══════════════════════════════════════════════════════════
    4: [
        {
            "name": "冲压孔径与冲裁毛刺检验",
            "tool": "内径千分尺 25-50mm / 针规 / 毛刺测量显微镜",
            "standard": "JB/T 4129-2018",
            "description": "轮毂内孔φ60H7孔径用内径千分尺测量，圆度≤0.015mm。键槽宽8JS9公差带-0.018~+0.018mm。冲裁断面光亮带≥料厚60%，毛刺高度≤0.05mm，撕裂带宽度≤料厚30%。每件均检。",
            "upper_limit": "+0.03 mm",
            "lower_limit": "0 mm",
            "unit": "mm",
            "measure_image": IMG["stamp_hole_ms"],
            "ok_image": IMG["stamp_hole_ok"],
            "ng_image": IMG["stamp_hole_ng"],
        },
        {
            "name": "表面镀锌防锈检验",
            "tool": "涂层测厚仪 / 盐雾试验箱 / 放大镜10×",
            "standard": "GB/T 10125-2021 / ISO 9227:2017",
            "description": "镀锌层厚度≥8μm(局部≥6μm)，中性盐雾试验(NSS)持续48h后无红锈出现，白锈面积≤5%。外观色泽均匀光亮，无漏镀、无起泡、无局部粗糙。附着力测试(锉刀法)镀层不剥离。",
            "upper_limit": "12 μm",
            "lower_limit": "8 μm",
            "unit": "μm",
            "measure_image": IMG["galvanize_ms"],
            "ok_image": IMG["galvanize_ok"],
            "ng_image": IMG["galvanize_ng"],
        },
    ],
}


async def run():
    # 1. ALTER TABLE 兼容已有表
    logger.info("第1步：确保 quality_inspections 表包含图片字段")
    async with engine.begin() as conn:
        from sqlalchemy import text
        await conn.execute(text(
            "ALTER TABLE products.quality_inspections ADD COLUMN IF NOT EXISTS measure_image VARCHAR(500) DEFAULT ''"
        ))
        await conn.execute(text(
            "ALTER TABLE products.quality_inspections ADD COLUMN IF NOT EXISTS ok_image VARCHAR(500) DEFAULT ''"
        ))
        await conn.execute(text(
            "ALTER TABLE products.quality_inspections ADD COLUMN IF NOT EXISTS ng_image VARCHAR(500) DEFAULT ''"
        ))
    logger.info("字段兼容处理完成")

    # 2. 删除旧数据 + 插入新数据
    async with async_session_factory() as session:
        for product_id, items in QUALITY_DATA.items():
            # 2a. 清理旧的质检数据
            del_result = await session.execute(
                delete(QualityInspection).where(QualityInspection.product_id == product_id)
            )
            logger.info("产品 %s：已删除 %s 条旧检验记录", product_id, del_result.rowcount)

            # 2b. 插入新生成的高质量检验数据
            for idx, qc in enumerate(items):
                session.add(QualityInspection(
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
            logger.info("产品 %s：已插入 %s 条新检验记录", product_id, len(items))

        await session.commit()
        logger.info("所有数据已提交数据库")

    # 3. 验证：SELECT 打印已插入数据
    logger.info("\n" + "=" * 72)
    logger.info("第3步：验证写入结果")
    logger.info("=" * 72)

    async with async_session_factory() as session:
        for product_id in QUALITY_DATA:
            result = await session.execute(
                select(QualityInspection)
                .where(QualityInspection.product_id == product_id)
                .order_by(QualityInspection.sort_order)
            )
            rows = result.scalars().all()
            logger.info("\n产品 ID=%s 共有 %s 条检验记录：", product_id, len(rows))
            for r in rows:
                logger.info("  · %s  |  工具：%s  |  标准：%s", r.name, r.tool, r.standard)
                logger.info("    允差：%s ~ %s  %s", r.lower_limit or "—", r.upper_limit or "—", r.unit)
                logger.info("    测点图：%s", r.measure_image or "(无)")
                logger.info("    OK图：%s  |  NG图：%s", r.ok_image or "(无)", r.ng_image or "(无)")

    logger.info("\n质量标准数据注入完成，请刷新前端页面查看效果。")


if __name__ == "__main__":
    asyncio.run(run())
