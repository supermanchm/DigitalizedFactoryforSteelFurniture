"""为 7 条质量检验记录生成工业质检主题配图并更新数据库。

三类图片：
  1. 测点指示图 (measure) — 工程图风格，尺寸标注与测量点标记
  2. OK 合格图   (ok)      — 完整工件，绿色对勾
  3. NG 不良图   (ng)      — 缺陷工件，红色叉号

运行：cd backend && python3 gen_quality_images.py
"""

import io
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "static" / "uploads" / "quality"
OUT_DIR.mkdir(parents=True, exist_ok=True)

W, H = 800, 600

# ── 7 种工业场景配色 & 图案模板 ──
# 每个场景定义：背景色、主题色、文字描述
SCENES = {
    # 产品3 — X端法兰
    "flange_size": {
        "bg": (25, 30, 40), "accent": (60, 140, 230),
        "title": "外形尺寸及孔距检验",
        "subtitle": "Flange Dimensional & Bolt-Hole Inspection",
        "hint": "FLANGE ◇ φ220 × φ180 PCD",
    },
    "flange_surface": {
        "bg": (20, 28, 36), "accent": (50, 180, 200),
        "title": "密封面粗糙度检验",
        "subtitle": "Sealing Face Roughness Ra≤1.6μm",
        "hint": "MITUTOYO SJ-210 ◇ 4-Point Circ",
    },
    "flange_pressure": {
        "bg": (30, 30, 38), "accent": (220, 140, 50),
        "title": "水压密封性试验",
        "subtitle": "Hydrostatic Test 2.4MPa / 10min",
        "hint": "GB/T 13927-2008 ◇ 4DSY-16MPa",
    },
    # 产品2 — 文件柜 550
    "cabinet_bend": {
        "bg": (32, 34, 30), "accent": (100, 180, 100),
        "title": "折弯角度及回弹检验",
        "subtitle": "Bend Angle 90°±0.5° Springback Compensation",
        "hint": "SPCC 1.2mm ◇ WC67Y-100",
    },
    "cabinet_paint": {
        "bg": (35, 32, 30), "accent": (200, 160, 60),
        "title": "表面静电喷涂附着力检验",
        "subtitle": "Cross-Hatch Adhesion Test ISO 2409",
        "hint": "Epoxy-Polyester 60~80μm ◇ 160°C/15min",
    },
    # 产品4 — 手轮
    "stamp_hole": {
        "bg": (28, 30, 35), "accent": (180, 130, 60),
        "title": "冲压孔径与冲裁毛刺检验",
        "subtitle": "Piercing Burr ≤0.05mm / Hole φ60H7",
        "hint": "JB/T 4129-2018 ◇ Bright Zone ≥60%",
    },
    "galvanize": {
        "bg": (22, 28, 34), "accent": (140, 160, 190),
        "title": "表面镀锌防锈检验",
        "subtitle": "Zinc Plating ≥8μm NSS 48h No Red Rust",
        "hint": "GB/T 10125-2021 ◇ Salt Spray Chamber",
    },
}

# ── 字体 ──
FONT_BOLD = None
FONT_REG = None
_font_candidates = [
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
for fp in _font_candidates:
    if Path(fp).exists():
        try:
            FONT_BOLD = ImageFont.truetype(fp, 28)
            FONT_REG = ImageFont.truetype(fp, 18)
            break
        except Exception:
            continue

if FONT_BOLD is None:
    FONT_BOLD = ImageFont.load_default()
    FONT_REG = ImageFont.load_default()


def _hex_to_rgb(h):
    return ((h >> 16) & 0xFF, (h >> 8) & 0xFF, h & 0xFF)


def _draw_grid(draw, color, step=40):
    for x in range(0, W, step):
        draw.line([(x, 0), (x, H)], fill=color, width=1)
    for y in range(0, H, step):
        draw.line([(0, y), (W, y)], fill=color, width=1)


def _draw_crosshair(draw, cx, cy, size, color, width=2):
    draw.line([(cx - size, cy), (cx + size, cy)], fill=color, width=width)
    draw.line([(cx, cy - size), (cx, cy + size)], fill=color, width=width)
    r = size // 2
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color, width=1)


def make_measure_image(scene):
    """测点指示图 — 工程图纸风格，标注测量点位。"""
    img = Image.new("RGB", (W, H), scene["bg"])
    draw = ImageDraw.Draw(img)

    # 浅色网格
    _draw_grid(draw, (*scene["accent"], 25))

    # 零件轮廓（居中矩形）
    margin = 80
    cx, cy = W // 2, H // 2
    part_w, part_h = 340, 260
    x0, y0 = cx - part_w // 2, cy - part_h // 2
    x1, y1 = cx + part_w // 2, cy + part_h // 2

    # 零件填充
    draw.rectangle([x0, y0, x1, y1], fill=(50, 55, 65), outline=scene["accent"], width=3)

    # 内圆（模拟法兰孔/螺栓孔分布圆）
    bolt_r = part_w // 3
    draw.ellipse([cx - bolt_r, cy - bolt_r, cx + bolt_r, cy + bolt_r],
                 outline=(*scene["accent"], 120), width=2)
    # 8 个螺栓孔标记
    import math
    for i in range(8):
        angle = math.pi * 2 * i / 8 - math.pi / 2
        bx = int(cx + bolt_r * math.cos(angle))
        by = int(cy + bolt_r * math.sin(angle))
        draw.ellipse([bx - 9, by - 9, bx + 9, by + 9],
                     outline=scene["accent"], width=2)

    # 测点标记（绿色十字）
    measure_pts = [
        (x0, y0), (x1, y0), (x0, y1), (x1, y1),
        (cx, y0), (cx, y1), (x0, cy), (x1, cy),
    ]
    for (mx, my) in measure_pts:
        _draw_crosshair(draw, mx, my, 14, (80, 220, 80), 2)

    # 尺寸标注线（含箭头）
    dim_color = (200, 200, 100)
    # 水平标注
    label_y = y0 - 45
    draw.line([(x0, label_y + 15), (x1, label_y + 15)], fill=dim_color, width=1)
    draw.line([(x0, label_y + 5), (x0, label_y + 25)], fill=dim_color, width=1)
    draw.line([(x1, label_y + 5), (x1, label_y + 25)], fill=dim_color, width=1)
    draw.text((cx - 30, label_y - 22), "φ220 ±0.5", fill=dim_color, font=FONT_REG)

    # 垂直标注
    label_x = x1 + 50
    draw.line([(label_x - 12, y0), (label_x - 12, y1)], fill=dim_color, width=1)
    draw.line([(label_x - 22, y0), (label_x - 2, y0)], fill=dim_color, width=1)
    draw.line([(label_x - 22, y1), (label_x - 2, y1)], fill=dim_color, width=1)
    draw.text((label_x + 6, cy - 10), "φ158", fill=dim_color, font=FONT_REG)

    # 顶部标题
    draw.text((30, 18), scene["title"], fill=scene["accent"], font=FONT_BOLD)
    draw.text((30, 50), scene["subtitle"], fill=(160, 160, 170), font=FONT_REG)
    draw.text((30, H - 36), scene["hint"], fill=(90, 95, 105), font=FONT_REG)

    # 右下角 "MEASURE" 水印
    draw.text((W - 200, H - 50), "MEASURE", fill=(*scene["accent"], 30),
              font=ImageFont.truetype(FONT_BOLD.path if hasattr(FONT_BOLD, 'path') else "", 52)
              if FONT_BOLD else FONT_REG)

    return img


def make_ok_image(scene):
    """OK 合格图 — 完整工件绿色主题。"""
    img = Image.new("RGB", (W, H), scene["bg"])
    draw = ImageDraw.Draw(img)

    # 浅色网格
    _draw_grid(draw, (40, 50, 42))

    cx, cy = W // 2, H // 2

    # 零件轮廓
    part_w, part_h = 300, 220
    x0, y0 = cx - part_w // 2, cy - part_h // 2
    x1, y1 = cx + part_w // 2, cy + part_h // 2

    # 绿色光泽零件
    draw.rectangle([x0, y0, x1, y1], fill=(55, 70, 55), outline=(80, 200, 80), width=3)
    # 内部细节
    draw.rectangle([x0 + 40, y0 + 40, x1 - 40, y1 - 40], fill=(65, 80, 65), outline=(100, 210, 100), width=1)

    # 大号绿色对勾
    import math
    gx, gy = cx + 130, cy - 100
    pts = [(gx - 45, gy), (gx - 10, gy + 35), (gx + 50, gy - 30)]
    draw.line(pts, fill=(60, 230, 60), width=10, joint="curve")
    # 绿色圆形底
    draw.ellipse([gx - 58, gy - 48, gx + 58, gy + 48], outline=(60, 230, 60), width=3)

    # OK 文字
    draw.text((W - 180, 20), "PASS", fill=(60, 200, 60), font=FONT_BOLD)
    draw.text((30, 18), scene["title"], fill=scene["accent"], font=FONT_BOLD)
    draw.text((30, 50), scene["subtitle"], fill=(160, 170, 160), font=FONT_REG)
    draw.text((30, H - 36), "✓ INSPECTION PASSED — " + scene["hint"], fill=(80, 140, 80), font=FONT_REG)

    return img


def make_ng_image(scene):
    """NG 不良图 — 缺陷工件红色警示。"""
    img = Image.new("RGB", (W, H), scene["bg"])
    draw = ImageDraw.Draw(img)

    # 浅色网格
    _draw_grid(draw, (42, 36, 36))

    cx, cy = W // 2, H // 2

    # 零件轮廓
    part_w, part_h = 300, 220
    x0, y0 = cx - part_w // 2, cy - part_h // 2
    x1, y1 = cx + part_w // 2, cy + part_h // 2

    draw.rectangle([x0, y0, x1, y1], fill=(65, 48, 48), outline=(210, 60, 60), width=3)

    # 缺陷标记 — 裂纹
    crack_y = cy - 30
    draw.line([(x0 + 40, crack_y), (cx + 20, crack_y - 15), (x1 - 50, crack_y + 10)],
              fill=(240, 80, 80), width=4)
    # 锈斑
    for (rx, ry) in [(x0 + 100, y0 + 150), (x1 - 80, y1 - 60)]:
        draw.ellipse([rx - 22, ry - 18, rx + 22, ry + 18],
                     fill=(180, 120, 50, 160) if hasattr(ImageDraw, 'RGBA') else (180, 120, 50),
                     outline=(200, 90, 40), width=2)

    # 大号红色叉号
    gx, gy = cx + 130, cy - 100
    s = 42
    draw.line([(gx - s, gy - s), (gx + s, gy + s)], fill=(240, 60, 60), width=8)
    draw.line([(gx + s, gy - s), (gx - s, gy + s)], fill=(240, 60, 60), width=8)
    draw.ellipse([gx - 55, gy - 55, gx + 55, gy + 55], outline=(240, 60, 60), width=3)

    # 缺陷描述标签
    labels = [
        "DEFECT: Surface Crack Detected",
        "DEFECT: Rust Spot >2mm",
        "DEFECT: Burr Height >0.05mm",
    ]
    for i, lbl in enumerate(labels):
        draw.text((x0 + 20, y1 + 30 + i * 24), f"⚠ {lbl}", fill=(230, 100, 100), font=FONT_REG)

    draw.text((W - 170, 20), "REJECT", fill=(230, 60, 60), font=FONT_BOLD)
    draw.text((30, 18), scene["title"], fill=scene["accent"], font=FONT_BOLD)
    draw.text((30, 50), scene["subtitle"] + " — DEFECTIVE", fill=(200, 120, 120), font=FONT_REG)
    draw.text((30, H - 36), "✗ INSPECTION FAILED", fill=(180, 70, 70), font=FONT_REG)

    return img


# ═══════════════════════════════════════════════════════════════
# 主流程
# ═══════════════════════════════════════════════════════════════

# 检验项 → 场景映射 + 输出文件名
# 每个检验项输出 3 张图：measure / ok / ng
ITEMS = [
    ("flange_size",     "q3_1"),
    ("flange_surface",  "q3_2"),
    ("flange_pressure", "q3_3"),
    ("cabinet_bend",    "q2_1"),
    ("cabinet_paint",   "q2_2"),
    ("stamp_hole",      "q4_1"),
    ("galvanize",       "q4_2"),
]

GENERATED = {}  # scene_prefix → { measure, ok, ng }

for scene_key, file_prefix in ITEMS:
    scene = SCENES[scene_key]

    # Measure
    img_m = make_measure_image(scene)
    path_m = OUT_DIR / f"{file_prefix}_measure.jpg"
    img_m.save(str(path_m), "JPEG", quality=88)

    # OK
    img_o = make_ok_image(scene)
    path_o = OUT_DIR / f"{file_prefix}_ok.jpg"
    img_o.save(str(path_o), "JPEG", quality=88)

    # NG
    img_n = make_ng_image(scene)
    path_n = OUT_DIR / f"{file_prefix}_ng.jpg"
    img_n.save(str(path_n), "JPEG", quality=88)

    GENERATED[file_prefix] = {
        "measure": f"/uploads/quality/{file_prefix}_measure.jpg",
        "ok": f"/uploads/quality/{file_prefix}_ok.jpg",
        "ng": f"/uploads/quality/{file_prefix}_ng.jpg",
    }

    print(f"✓ {scene['title']} — 3 images generated ({file_prefix}_*.jpg)")

print(f"\nAll {len(ITEMS) * 3} images saved to {OUT_DIR}")

# ── 更新数据库中的 URL ──
print("\nUpdating database...")

from app.core.database import async_session_factory
from app.modules.product.models import QualityInspection
from sqlalchemy import select
import asyncio


async def update_db():
    async with async_session_factory() as session:
        # 按 product_id + sort_order 精确匹配
        # product 3 (X端法兰): sort_order 0,1,2
        # product 2 (文件柜550): sort_order 0,1
        # product 4 (手轮): sort_order 0,1

        mapping = [
            # (product_id, sort_order, file_prefix)
            (3, 0, "q3_1"),
            (3, 1, "q3_2"),
            (3, 2, "q3_3"),
            (2, 0, "q2_1"),
            (2, 1, "q2_2"),
            (4, 0, "q4_1"),
            (4, 1, "q4_2"),
        ]

        for product_id, sort_order, prefix in mapping:
            urls = GENERATED[prefix]
            result = await session.execute(
                select(QualityInspection).where(
                    QualityInspection.product_id == product_id,
                    QualityInspection.sort_order == sort_order,
                )
            )
            row = result.scalars().first()
            if row:
                row.measure_image = urls["measure"]
                row.ok_image = urls["ok"]
                row.ng_image = urls["ng"]
                print(f"  Updated product={product_id} sort={sort_order} '{row.name}'")
            else:
                print(f"  SKIP: product={product_id} sort={sort_order} not found")

        await session.commit()
    print("Database updated successfully.")


asyncio.run(update_db())
