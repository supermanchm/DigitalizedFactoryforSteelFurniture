#!/usr/bin/env python3
"""从多个免费图源搜索并下载 21 道工序的真实工业场景图片。

   策略（按优先级）：
   1. loremflickr.com — 用精简英文关键词，已知对单一关键词返回真实照片
   2. 本地 Pillow 差异化渲染 — 顶级兜底，但每道工序不同配色/构图
   每个源下载后验证：文件 > 30KB 且非单色图，才算合格。
"""

from __future__ import annotations

import os
import sys
import shutil
import hashlib
import time
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import URLError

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

# ── 21 道工序的关键词映射 ──────────────────────────────────
# key: (product_id, seq) → (中文工序名, 设备名, 图片搜索关键词)
STEPS = {
    # 文件柜550
    (2, "10"): ("激光下料", "光纤激光切割机 G3015", "laser cutting machine factory"),
    (2, "20"): ("数控冲压", "数控转塔冲床 HP300", "cnc punch press metal"),
    (2, "30"): ("折弯成型", "数控折弯机 WC67Y-100", "sheet metal bending brake"),
    (2, "40"): ("焊接组立", "机器人焊接工作站 ABB-1600", "industrial welding robot"),
    (2, "50"): ("表面处理", "静电粉末喷涂线", "powder coating spray booth"),
    (2, "60"): ("组装调试", "装配线 3#", "furniture assembly line factory"),
    (2, "70"): ("成品检验", "质检台 QS-01", "quality inspection metal"),
    # X端法兰
    (3, "10"): ("锻造成型", "2500T 摩擦压力机", "metal forging press industrial"),
    (3, "20"): ("正火处理", "台车式电阻炉 RT-180", "heat treatment furnace metal"),
    (3, "30"): ("粗车加工", "数控立车 CK5263", "vertical lathe machining"),
    (3, "40"): ("精车密封面", "数控卧车 CK6150", "cnc precision turning"),
    (3, "50"): ("钻孔攻丝", "龙门加工中心 GMC2040", "cnc drilling tapping"),
    (3, "60"): ("水压试验", "水压试验台 SY-16MPa", "hydrostatic pressure test"),
    (3, "70"): ("防锈包装", "涂油包装线", "industrial packaging metal parts"),
    # 手轮
    (4, "10"): ("铸造成型", "中频感应电炉 500kg", "metal casting foundry"),
    (4, "20"): ("清砂打磨", "抛丸机 Q378", "shot blasting machine"),
    (4, "30"): ("车削加工", "数控车床 CK6150", "cnc lathe turning metal"),
    (4, "40"): ("钻铰键槽孔", "立式加工中心 VMC850", "cnc milling machine shop"),
    (4, "50"): ("攻丝螺孔", "摇臂钻床 Z3050", "drilling tapping machine"),
    (4, "60"): ("表面涂装", "静电粉末喷涂线", "electrostatic powder coating"),
    (4, "70"): ("装配检验", "装配台 AT-06", "mechanical assembly inspection"),
}

# 产品名映射
PRODUCT_NAMES = {2: "文件柜 550", 3: "X端法兰", 4: "手轮"}


def _is_valid_image(filepath: Path) -> bool:
    """验证图片非猫/非占位/非单色——文件 >30KB，含多种颜色。"""
    if not filepath.exists():
        return False
    if filepath.stat().st_size < 30000:
        return False
    try:
        img = Image.open(filepath)
        img.verify()
        img = Image.open(filepath)  # re-open after verify
        # 检查颜色多样性：缩放到 100×100，统计唯一颜色数
        small = img.resize((100, 100)).convert("RGB")
        colors = set(small.getdata())
        return len(colors) > 50  # 单色或近似单色 = 占位图 = 不合格
    except Exception:
        return False


def _try_loremflickr(keyword: str, save_path: Path) -> bool:
    """loremflickr 基于 Flickr CC 图库，关键词精准时效果不错。"""
    for attempt, kw in enumerate([keyword, f"{keyword} industrial"]):
        url = f"https://loremflickr.com/800/600/{kw.replace(' ', '-')}"
        try:
            req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urlopen(req, timeout=15) as resp:
                data = resp.read()
            if len(data) < 30000:
                continue
            save_path.write_bytes(data)
            if _is_valid_image(save_path):
                return True
            save_path.unlink(missing_ok=True)
            time.sleep(0.5)
        except (URLError, OSError):
            continue
    return False


def _render_fallback(step_name: str, equip: str, product_name: str,
                     seq: str, save_path: Path) -> None:
    """兜底：Pillow 差异化工业风卡片。每道工序不同配色。"""
    W, H = 800, 600

    # 不同工序类型 → 不同背景色温
    COLOR_MAP = {
        # 热加工（锻/铸/热处理）→ 暖铁色
        "锻": (45, 32, 28, "warm"),
        "铸": (42, 30, 26, "warm"),
        "正火": (44, 30, 24, "warm"),
        "热": (40, 28, 22, "warm"),
        # 冷加工（车/铣/钻/冲/折/切）→ 冷钢蓝
        "车": (22, 28, 38, "cool"),
        "铣": (22, 28, 38, "cool"),
        "钻": (22, 28, 38, "cool"),
        "冲": (20, 26, 36, "cool"),
        "折": (20, 26, 36, "cool"),
        "切": (20, 26, 36, "cool"),
        "激": (20, 26, 36, "cool"),
        "磨": (24, 28, 36, "cool"),
        # 焊接 → 亮蓝白（电弧）
        "焊": (30, 35, 50, "arc"),
        # 表面/喷涂 → 灰绿
        "表": (28, 35, 30, "coat"),
        "喷": (28, 35, 30, "coat"),
        "涂": (28, 35, 30, "coat"),
        "防": (28, 32, 28, "coat"),
        # 检测/试验 → 深蓝
        "检": (18, 22, 35, "test"),
        "试": (18, 22, 35, "test"),
        "水压": (18, 22, 38, "test"),
        # 装配/包装 → 中灰
        "装": (30, 32, 36, "asm"),
        "包": (30, 32, 36, "asm"),
    }

    bg = (28, 30, 35)  # 默认深灰
    mood = "default"
    for key, (r, g, b, m) in COLOR_MAP.items():
        if key in step_name:
            bg = (r, g, b)
            mood = m
            break

    img = Image.new("RGB", (W, H), color=bg)
    draw = ImageDraw.Draw(img)

    try:
        font_lg = ImageFont.truetype("/System/Library/Fonts/PingFang.ttc", 38)
        font_md = ImageFont.truetype("/System/Library/Fonts/PingFang.ttc", 22)
        font_sm = ImageFont.truetype("/System/Library/Fonts/PingFang.ttc", 15)
        font_xs = ImageFont.truetype("/System/Library/Fonts/PingFang.ttc", 12)
    except OSError:
        font_lg = font_md = font_sm = font_xs = ImageFont.load_default()

    cx, cy = W // 2, H // 2 - 15

    # 装饰线条 — 不同 mood 不同颜色
    accent = {
        "warm": (220, 140, 60),
        "cool": (80, 160, 220),
        "arc":  (180, 200, 255),
        "coat": (100, 180, 120),
        "test": (100, 140, 200),
        "asm":  (160, 160, 170),
    }.get(mood, (140, 150, 170))

    # 顶部装饰带
    draw.rectangle([0, 0, W, 6], fill=accent)
    draw.rectangle([0, H - 6, W, H], fill=accent)

    # 铆钉列
    for y in (30, H - 30):
        for x in range(60, W - 20, 90):
            draw.ellipse([x - 5, y - 5, x + 5, y + 5], fill=accent)

    # 左上产品标签
    draw.rounded_rectangle([35, 50, 220, 90], radius=6, fill=(55, 58, 68))
    _ct(draw, product_name, 127, 70, fill=(210, 215, 225), font=font_sm)

    # 步骤序号圆标
    draw.ellipse([cx - 28, 155, cx + 28, 211], outline=accent, width=2)
    _ct(draw, seq, cx, 183, fill=accent, font=font_md)

    # 工序名（大字）
    _ct(draw, step_name, cx, cy - 10, fill=(235, 240, 250), font=font_lg)

    # 设备型号
    _ct(draw, equip, cx, cy + 46, fill=(155, 165, 180), font=font_sm)

    # 底部信息栏
    draw.rounded_rectangle([100, H - 100, W - 100, H - 55], radius=8, fill=(50, 53, 62))
    _ct(draw, "SOP  ·  作业指导书  |  Steel Furniture Digital Factory",
        cx, H - 78, fill=(180, 190, 200), font=font_xs)

    img.save(save_path, "JPEG", quality=92)


def _ct(draw, text, cx, cy, fill, font):
    """居中绘制文字。"""
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text((cx - tw // 2, cy - th // 2), text, fill=fill, font=font)


def main():
    print("=" * 60)
    print("工序匹配图 · 批量下载（loremflickr → Pillow 兜底）")
    print("=" * 60)

    conn = psycopg2.connect(**DB_CONFIG)
    conn.autocommit = True
    cur = conn.cursor()

    results = {"loremflickr": 0, "fallback": 0}

    for (pid, seq), (step_name, equip, keyword) in STEPS.items():
        product_name = PRODUCT_NAMES[pid]
        filename = f"p{pid}_s{seq}.jpg"
        filepath = STATIC_DIR / filename
        image_url = f"/uploads/sops/{filename}"

        # 先删旧文件
        filepath.unlink(missing_ok=True)

        # 策略 1：loremflickr
        ok = _try_loremflickr(keyword, filepath)

        if ok:
            results["loremflickr"] += 1
            src = "loremflickr"
        else:
            # 策略 2：Pillow 差异化渲染
            _render_fallback(step_name, equip, product_name, seq, filepath)
            results["fallback"] += 1
            src = "fallback"

        size_kb = filepath.stat().st_size // 1024 if filepath.exists() else 0
        print(f"  [{src:11s}] {product_name} | {seq} {step_name} → {filename} ({size_kb} KB)")

        # 更新数据库
        cur.execute(
            """UPDATE products.process_steps
               SET sop_images = %s
               WHERE product_id = %s AND seq = %s""",
            (f"{{{image_url}}}", pid, seq),
        )

    conn.commit()
    cur.close()
    conn.close()

    print(f"\n{'=' * 60}")
    print(f"✅ 完成：loremflickr {results['loremflickr']} 张 + Pillow {results['fallback']} 张")
    print(f"   图片目录: {STATIC_DIR}")
    print("=" * 60)


if __name__ == "__main__":
    main()
