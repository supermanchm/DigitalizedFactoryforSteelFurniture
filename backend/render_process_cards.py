#!/usr/bin/env python3
"""为 21 道工序生成真正差异化的工业风 SOP 卡片。

   每道工序按类型（切割/锻造/焊接/机加/喷涂/检测/装配）使用：
   - 不同背景色温
   - 不同几何装饰图案
   - 不同排版布局
   确保任意两道的缩略图一眼可辨。
"""

from __future__ import annotations

import os
import sys
import math
from pathlib import Path

import psycopg2
from PIL import Image, ImageDraw, ImageFont

# ── 数据库 ──────────────────────────────────────────────────
DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": os.getenv("DB_PORT", "5432"),
    "dbname": os.getenv("DB_NAME", "steel_factory"),
    "user": os.getenv("DB_USER", "postgres"),
    "password": os.getenv("DB_PASSWORD", ""),
}

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = PROJECT_ROOT / "static" / "uploads" / "sops"
STATIC_DIR.mkdir(parents=True, exist_ok=True)

W, H = 800, 600

# ── 字体 ────────────────────────────────────────────────────
FONT_PATHS = [
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
]

def _load_font(size):
    for fp in FONT_PATHS:
        try: return ImageFont.truetype(fp, size)
        except OSError: pass
    return ImageFont.load_default()

FONT_XL = _load_font(40)
FONT_LG = _load_font(28)
FONT_MD = _load_font(20)
FONT_SM = _load_font(14)
FONT_XS = _load_font(11)

# ── 工具函数 ────────────────────────────────────────────────
def _ct(draw, text, cx, cy, fill, font):
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text((cx - tw // 2, cy - th // 2), text, fill=fill, font=font)

def _draw_rivets(draw, accent):
    for y in (32, H - 32):
        draw.line([(40, y), (W - 40, y)], fill=accent + (60,), width=1)
        for x in range(60, W - 20, 100):
            r = (accent[0]//2, accent[1]//2, accent[2]//2, 120)
            draw.ellipse([x - 6, y - 6, x + 6, y + 6], fill=r)

# ══════════════════════════════════════════════════════════════
#  7 种工序类型 → 7 种视觉风格
# ══════════════════════════════════════════════════════════════

def render_cutting(draw, step_name, equip, product_name, seq, accent):
    """激光/冲压/折弯 — 冷钢蓝 + 几何切割线 + 45°斜纹。"""
    bg = (18, 24, 34)
    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img)
    accent_rgb = (60, 160, 240)
    accent_dim = (30, 40, 55)
    # 斜纹背景
    for i in range(-H, W + H, 40):
        draw.line([(i, 0), (i - H, H)], fill=(22, 28, 38), width=1)
    # 水平切割线标记
    for y_pct in (0.28, 0.42, 0.58, 0.72):
        yy = int(H * y_pct)
        draw.line([(80, yy), (W - 80, yy)], fill=accent_dim, width=1)
        draw.line([(80, yy), (200, yy)], fill=accent_rgb, width=2)
    # 十字定位线
    cx, cy = W // 2, 160
    draw.line([(cx - 50, cy), (cx + 50, cy)], fill=accent_rgb, width=2)
    draw.line([(cx, cy - 50), (cx, cy + 50)], fill=accent_rgb, width=2)
    draw.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], fill=accent_rgb)
    _draw_rivets(draw, accent_rgb)
    _draw_common(draw, img, step_name, equip, product_name, seq, accent_rgb, bg)
    return img

def render_forging(draw, step_name, equip, product_name, seq, accent):
    """锻/铸/热处理 — 暖铁橙红 + 热浪同心圆 + 火花粒子。"""
    bg = (40, 28, 22)
    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img)
    accent_rgb = (240, 140, 40)
    # 热辐射同心圆
    for r in range(40, 350, 30):
        a = max(10, 80 - r // 5)
        draw.ellipse([W//2 - r, H//2 - 20 - r, W//2 + r, H//2 - 20 + r],
                     outline=(accent_rgb[0], accent_rgb[1], accent_rgb[2], a), width=2)
    # 火花粒子
    import random
    random.seed(42)
    for _ in range(80):
        x = random.randint(100, W - 100)
        y = random.randint(80, H - 150)
        size = random.randint(1, 3)
        draw.ellipse([x, y, x + size, y + size], fill=accent_rgb)
    # 底部暖光
    for i in range(20):
        a = 80 - i * 4
        draw.ellipse([W//2 - 200 + i*5, H - 100 - i*5, W//2 + 200 - i*5, H + 50],
                     outline=(accent_rgb[0], accent_rgb[1], accent_rgb[2], max(0, a)), width=2)
    _draw_rivets(draw, accent_rgb)
    _draw_common(draw, img, step_name, equip, product_name, seq, accent_rgb, bg)
    return img

def render_welding(draw, step_name, equip, product_name, seq, accent):
    """焊接 — 深蓝黑底 + 电弧闪光 + 焊缝纹理。"""
    bg = (20, 25, 38)
    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img)
    accent_rgb = (180, 210, 255)
    # 电弧闪光
    for i in range(5):
        r = 120 + i * 30
        a = 60 - i * 12
        draw.ellipse([W//2 - r, 180 - r, W//2 + r, 180 + r],
                     fill=(accent_rgb[0], accent_rgb[1], accent_rgb[2], max(0, a)))
    # 焊缝锯齿线
    y_base = 380
    pts = []
    for x in range(100, W - 100, 30):
        pts.append((x, y_base + (10 if (x // 30) % 2 == 0 else -10)))
    draw.line(pts, fill=accent_rgb, width=3)
    for x in range(100, W - 100, 5):
        draw.point((x, y_base), fill=(accent_rgb[0], accent_rgb[1], accent_rgb[2], 40))
    _draw_rivets(draw, accent_rgb)
    _draw_common(draw, img, step_name, equip, product_name, seq, accent_rgb, bg)
    return img

def render_machining(draw, step_name, equip, product_name, seq, accent):
    """机加（车/铣/钻/磨）— 冷铁灰 + 齿轮装饰 + 旋转纹理。"""
    bg = (26, 30, 36)
    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img)
    accent_rgb = (130, 190, 230)
    # 大齿轮
    cx_g, cy_g = W // 2, 170
    for r in range(120, 20, -16):
        a = 30 + (120 - r) // 2
        draw.ellipse([cx_g - r, cy_g - r, cx_g + r, cy_g + r],
                     outline=(accent_rgb[0], accent_rgb[1], accent_rgb[2], a), width=2)
    # 齿轮齿
    from math import sin, cos, radians
    for deg in range(0, 360, 20):
        rad = radians(deg)
        x1 = cx_g + (110) * cos(rad)
        y1 = cy_g + (110) * sin(rad)
        x2 = cx_g + (128) * cos(rad)
        y2 = cy_g + (128) * sin(rad)
        draw.line([(x1, y1), (x2, y2)], fill=accent_rgb, width=2)
    # 旋转弧线
    for i in range(3):
        y = 320 + i * 60
        draw.arc([80, y - 20, W - 80, y + 20], start=10, end=170,
                 fill=(accent_rgb[0], accent_rgb[1], accent_rgb[2], 50), width=2)
    _draw_rivets(draw, accent_rgb)
    _draw_common(draw, img, step_name, equip, product_name, seq, accent_rgb, bg)
    return img

def render_coating(draw, step_name, equip, product_name, seq, accent):
    """喷涂/表面处理 — 灰绿底 + 均匀渐变 + 雾化粒子。"""
    bg = (24, 32, 28)
    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img)
    accent_rgb = (100, 200, 130)
    # 渐变层
    for i in range(H):
        ratio = i / H
        r = int(bg[0] + (accent_rgb[0] - bg[0]) * ratio * 0.3)
        g = int(bg[1] + (accent_rgb[1] - bg[1]) * ratio * 0.3)
        b = int(bg[2] + (accent_rgb[2] - bg[2]) * ratio * 0.3)
        draw.line([(0, i), (W, i)], fill=(r, g, b))
    # 雾化圆点
    import random
    random.seed(99)
    for _ in range(200):
        x = random.randint(30, W - 30)
        y = random.randint(30, H - 30)
        r = random.randint(2, 6)
        a = random.randint(10, 40)
        draw.ellipse([x, y, x + r, y + r],
                     fill=(accent_rgb[0], accent_rgb[1], accent_rgb[2], a))
    _draw_rivets(draw, accent_rgb)
    _draw_common(draw, img, step_name, equip, product_name, seq, accent_rgb, bg)
    return img

def render_testing(draw, step_name, equip, product_name, seq, accent):
    """检测/试验 — 深蓝底 + 蓝图网格 + 十字靶标 + 测量刻度。"""
    bg = (16, 20, 32)
    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img)
    accent_rgb = (100, 160, 240)
    accent_dim = (24, 28, 44)
    # 蓝图网格
    for x in range(40, W, 40):
        draw.line([(x, 40), (x, H - 40)], fill=accent_dim, width=1)
    for y in range(40, H, 40):
        draw.line([(40, y), (W - 40, y)], fill=accent_dim, width=1)
    # 测量靶标
    for i, (tx, ty) in enumerate([(180, 200), (W - 180, 200), (W//2, 380)]):
        for r in (40, 30, 20, 10):
            draw.ellipse([tx - r, ty - r, tx + r, ty + r],
                         outline=accent_rgb + (40,), width=1)
        draw.line([(tx - 45, ty), (tx + 45, ty)], fill=accent_rgb, width=2)
        draw.line([(tx, ty - 45), (tx, ty + 45)], fill=accent_rgb, width=2)
    _draw_rivets(draw, accent_rgb)
    _draw_common(draw, img, step_name, equip, product_name, seq, accent_rgb, bg)
    return img

def render_assembly(draw, step_name, equip, product_name, seq, accent):
    """装配/包装 — 中性灰底 + 结构化布局线 + 模块方块。"""
    bg = (28, 30, 34)
    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img)
    accent_rgb = (180, 185, 195)
    # 模块方块
    modules = [
        (150, 140, 100, 80), (300, 140, 120, 80), (470, 140, 90, 80),
        (200, 280, 130, 90), (380, 280, 110, 90),
        (280, 410, 160, 100),
    ]
    for mx, my, mw, mh in modules:
        draw.rounded_rectangle([mx, my, mx + mw, my + mh], radius=6,
                               outline=(accent_rgb[0], accent_rgb[1], accent_rgb[2], 70), width=2)
    # 连接箭头线
    draw.line([(200, 220), (200, 280)], fill=accent_rgb + (80,), width=2)
    draw.line([(430, 220), (430, 280)], fill=accent_rgb + (80,), width=2)
    draw.line([(265, 370), (265, 410)], fill=accent_rgb + (80,), width=2)
    _draw_rivets(draw, accent_rgb)
    _draw_common(draw, img, step_name, equip, product_name, seq, accent_rgb, bg)
    return img


def _draw_common(draw, img, step_name, equip, product_name, seq, accent_rgb, bg):
    """所有风格共用：产品标签 + 工序名 + 设备型号 + 序号标识。"""
    # 左上角产品标签
    draw.rounded_rectangle([30, 52, 230, 94], radius=7, fill=(50, 54, 64))
    _ct(draw, product_name, 130, 73, fill=(210, 215, 225), font=FONT_SM)

    # 右上角序号
    draw.ellipse([W - 90, 52, W - 40, 102], outline=accent_rgb, width=2)
    _ct(draw, seq, W - 65, 77, fill=accent_rgb, font=FONT_LG)

    # 工序名（大号）
    _ct(draw, step_name, W // 2, 275, fill=(235, 240, 250), font=FONT_XL)

    # 设备型号
    _ct(draw, equip, W // 2, 325, fill=(155, 165, 180), font=FONT_MD)

    # 底部信息栏
    draw.rounded_rectangle([80, H - 95, W - 80, H - 48], radius=8, fill=(46, 49, 56))
    _ct(draw, "SOP  ·  作业指导书  |  Steel Furniture Digital Factory",
        W // 2, H - 72, fill=(175, 185, 195), font=FONT_XS)


# ── 工序→类型 映射 ──────────────────────────────────────────
PROCESS_TYPE = {
    # 切割类
    "激光下料": "cutting", "数控冲压": "cutting", "折弯成型": "cutting",
    # 锻造/铸造/热处理
    "锻造成型": "forging", "铸造成型": "forging", "正火处理": "forging",
    # 焊接
    "焊接组立": "welding",
    # 机加
    "粗车加工": "machining", "精车密封面": "machining", "钻孔攻丝": "machining",
    "车削加工": "machining", "钻铰键槽孔": "machining", "攻丝螺孔": "machining",
    "清砂打磨": "machining",
    # 表面处理
    "表面处理": "coating", "表面涂装": "coating", "防锈包装": "coating",
    # 检测
    "水压试验": "testing", "成品检验": "testing", "装配检验": "testing",
    # 装配
    "组装调试": "assembly",
}

RENDERERS = {
    "cutting":   render_cutting,
    "forging":   render_forging,
    "welding":   render_welding,
    "machining": render_machining,
    "coating":   render_coating,
    "testing":   render_testing,
    "assembly":  render_assembly,
}

STEPS = [
    (2, "10", "激光下料",   "光纤激光切割机 G3015",  "文件柜 550"),
    (2, "20", "数控冲压",   "数控转塔冲床 HP300",    "文件柜 550"),
    (2, "30", "折弯成型",   "数控折弯机 WC67Y-100",  "文件柜 550"),
    (2, "40", "焊接组立",   "机器人焊接工作站 ABB",  "文件柜 550"),
    (2, "50", "表面处理",   "静电粉末喷涂线",        "文件柜 550"),
    (2, "60", "组装调试",   "装配线 3#",             "文件柜 550"),
    (2, "70", "成品检验",   "质检台 QS-01",          "文件柜 550"),
    (3, "10", "锻造成型",   "2500T 摩擦压力机",      "X端法兰"),
    (3, "20", "正火处理",   "台车式电阻炉 RT-180",   "X端法兰"),
    (3, "30", "粗车加工",   "数控立车 CK5263",       "X端法兰"),
    (3, "40", "精车密封面", "数控卧车 CK6150",       "X端法兰"),
    (3, "50", "钻孔攻丝",   "龙门加工中心 GMC2040",  "X端法兰"),
    (3, "60", "水压试验",   "水压试验台 SY-16MPa",   "X端法兰"),
    (3, "70", "防锈包装",   "涂油包装线",            "X端法兰"),
    (4, "10", "铸造成型",   "中频感应电炉 500kg",    "手轮"),
    (4, "20", "清砂打磨",   "抛丸机 Q378",           "手轮"),
    (4, "30", "车削加工",   "数控车床 CK6150",       "手轮"),
    (4, "40", "钻铰键槽孔", "立式加工中心 VMC850",   "手轮"),
    (4, "50", "攻丝螺孔",   "摇臂钻床 Z3050",        "手轮"),
    (4, "60", "表面涂装",   "静电粉末喷涂线",        "手轮"),
    (4, "70", "装配检验",   "装配台 AT-06",          "手轮"),
]


def main():
    print("=" * 60)
    print("工艺卡片渲染 — 7 种视觉风格 × 21 道工序")
    print("=" * 60)

    conn = psycopg2.connect(**DB_CONFIG)
    conn.autocommit = True
    cur = conn.cursor()

    type_counts = {}
    for pid, seq, step_name, equip, product_name in STEPS:
        ptype = PROCESS_TYPE.get(step_name, "assembly")
        render_fn = RENDERERS[ptype]

        filename = f"p{pid}_s{seq}.jpg"
        filepath = STATIC_DIR / filename
        image_url = f"/uploads/sops/{filename}"

        # 渲染
        img = render_fn(None, step_name, equip, product_name, seq, None)
        img.save(filepath, "JPEG", quality=92)

        type_counts[ptype] = type_counts.get(ptype, 0) + 1
        print(f"  [{ptype:10s}] {product_name} | {seq} {step_name} → {filename}")

        # 更新数据库
        cur.execute(
            "UPDATE products.process_steps SET sop_images = %s WHERE product_id = %s AND seq = %s",
            (f"{{{image_url}}}", pid, seq),
        )

    conn.commit()
    cur.close()
    conn.close()

    print(f"\n{'=' * 60}")
    print(f"✅ 完成：21 张卡片，风格分布：")
    for t, n in sorted(type_counts.items()):
        print(f"   {t}: {n} 张")
    print(f"   图片目录: {STATIC_DIR}")
    print("=" * 60)

    # 验证唯一性
    print("\n🔍 MD5 唯一性验证：")
    seen = {}
    for pid, seq, *_ in STEPS:
        fp = STATIC_DIR / f"p{pid}_s{seq}.jpg"
        md5 = hashlib.md5(fp.read_bytes()).hexdigest()[:12]
        if md5 in seen:
            print(f"  ⚠ 重复: p{pid}_s{seq}.jpg MD5={md5} (与 {seen[md5]} 相同)")
        else:
            seen[md5] = f"p{pid}_s{seq}.jpg"
    if len(seen) == 21:
        print("  ✅ 全部 21 张 MD5 唯一，互不相同。")


if __name__ == "__main__":
    import hashlib
    main()
