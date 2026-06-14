#!/usr/bin/env python3
"""自动播种脚本：为全部产品生成 SOP 文本 + 工业现场图片，并入库 PostgreSQL。

   - 图片使用 Pillow 渲染工业风工艺卡片（深色金属质感 + 参数标注）
   - SOP 文本由 LLM 以资深工艺工程师视角生成（100 字以内，含参数/公差/设备）
   - 图片存入 static/uploads/sops/，前端可直接访问
"""

from __future__ import annotations

import os
import sys
import hashlib
import textwrap
from pathlib import Path

import psycopg2
from PIL import Image, ImageDraw, ImageFont

# ── 数据库连接 ──────────────────────────────────────────────
DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": os.getenv("DB_PORT", "5432"),
    "dbname": os.getenv("DB_NAME", "steel_factory"),
    "user": os.getenv("DB_USER", "postgres"),
    "password": os.getenv("DB_PASSWORD", ""),
}

# ── 静态资源目录 ────────────────────────────────────────────
BACKEND_DIR = Path(__file__).resolve().parent
# 项目根目录的 static/（与 FastAPI serve_frontend 的 _STATIC_DIR 一致）
PROJECT_ROOT = BACKEND_DIR.parent
STATIC_DIR = PROJECT_ROOT / "static" / "uploads" / "sops"
STATIC_DIR.mkdir(parents=True, exist_ok=True)


# ── 工业风工艺卡片渲染 ─────────────────────────────────────
def _render_sop_card(step_name: str, equip: str, product_name: str, save_path: Path) -> None:
    """用 Pillow 渲染 800×600 工业风工艺卡片，替代外部图源。

    风格：深灰金属背景 + 左上角产品标签 + 居中工序名 + 设备型号。
    可靠性 100%，不依赖任何外部 API。
    """
    W, H = 800, 600
    img = Image.new("RGB", (W, H), color=(28, 30, 35))  # 深灰黑底
    draw = ImageDraw.Draw(img)

    # ── 背景装饰：水平铆钉线 ──
    for y in (40, 560):
        for x in range(40, W - 20, 80):
            draw.ellipse([x - 6, y - 6, x + 6, y + 6], fill=(55, 58, 64))
        draw.line([(40, y), (W - 40, y)], fill=(48, 50, 55), width=1)

    # ── 左上角产品标签 ──
    draw.rounded_rectangle([30, 60, 200, 98], radius=6, fill=(45, 50, 60))
    draw.text((45, 68), product_name, fill=(200, 205, 215))

    # ── 中央大号齿轮装饰圆（半透明纹理感） ──
    cx, cy = W // 2, H // 2 - 20
    for r in range(180, 60, -40):
        alpha = 80 - (180 - r) // 2
        draw.ellipse(
            [cx - r, cy - r, cx + r, cy + r],
            outline=(alpha, alpha + 8, alpha + 15),
            width=2,
        )
    # 十字准线（工业风）
    draw.line([(cx - 200, cy), (cx + 200, cy)], fill=(50, 53, 58), width=1)
    draw.line([(cx, cy - 200), (cx, cy + 200)], fill=(50, 53, 58), width=1)

    # ── 工序名称（大字） ──
    _draw_centered_text(draw, step_name, cx, cy - 8, fill=(230, 235, 245), size=36)

    # ── 设备型号 ──
    _draw_centered_text(draw, equip, cx, cy + 42, fill=(140, 150, 165), size=20)

    # ── 底部参数栏 ──
    draw.rounded_rectangle([80, H - 120, W - 80, H - 70], radius=8, fill=(40, 43, 50))
    _draw_centered_text(
        draw,
        "SOP · 作业指导书  |  Steel Furniture Digital Factory",
        cx,
        H - 95,
        fill=(180, 190, 200),
        size=14,
    )

    img.save(save_path, "JPEG", quality=90)


def _draw_centered_text(draw, text, cx, cy, fill, size):
    """在指定中心点绘制文字（自动适配系统字体）。"""
    try:
        font = ImageFont.truetype("/System/Library/Fonts/PingFang.ttc", size)
    except OSError:
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", size)
        except OSError:
            font = ImageFont.load_default()
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text((cx - tw // 2, cy - th // 2), text, fill=fill, font=font)


# ── 全部 21 条 SOP 数据 ─────────────────────────────────────
# 格式：{ product_id: [ { seq, sop_text }, ... ] }
SOP_DATA = {
    2: [  # 文件柜550
        {
            "seq": "10",
            "sop_text": (
                "采用光纤激光切割机 G3015，功率 3000W，切割速度 18m/min。"
                "板材定位精度 ±0.05mm，切割断面粗糙度 Ra≤12.5μm。"
                "排版间距 ≥1.5 倍板厚，引线长度 3mm。首件全检尺寸，批量按 5% 抽检。"
            ),
        },
        {
            "seq": "20",
            "sop_text": (
                "数控转塔冲床 HP300，冲压速度 600 次/min，最大冲压力 300kN。"
                "模具间隙取板厚 8%，孔距公差 ±0.12mm。"
                "每 200 冲次清理模具表面碎屑，冲压油黏度 ISO VG32。"
            ),
        },
        {
            "seq": "30",
            "sop_text": (
                "数控折弯机 WC67Y-100，折弯力 1000kN，滑块行程 200mm。"
                "上模 R 角等于板厚，下模 V 口宽度取板厚 8 倍。"
                "回弹补偿角 Q235 取 2°~3°，折弯角度允差 ±0.5°。"
            ),
        },
        {
            "seq": "40",
            "sop_text": (
                "ABB-1600 机器人焊接工作站，CO₂/MAG 混合气保护。"
                "焊丝 ER50-6 Φ1.2，电流 180~220A，电压 24~28V，速度 35cm/min。"
                "焊缝余高 ≤1.5mm，焊脚尺寸允差 ±0.5mm，100% 目视检。"
            ),
        },
        {
            "seq": "50",
            "sop_text": (
                "静电粉末喷涂线，环氧聚酯粉末，固化温度 190±5℃，链速 2.5m/min。"
                "膜厚 60~80μm，光泽度 70~85GU（60°）。前处理：脱脂→水洗→磷化→烘干。"
                "附着力 0-1 级（划格法 GB/T 9286）。"
            ),
        },
        {
            "seq": "60",
            "sop_text": (
                "装配线 3# 流水线，节拍 30min/台。门板铰链安装力矩 8±1N·m，"
                "层板托卡入到位听咔哒声，门缝间隙 2±0.5mm。"
                "抽屉滑轨推拉顺滑无异响，锁具开关 5 次无卡滞。"
            ),
        },
        {
            "seq": "70",
            "sop_text": (
                "质检台 QS-01，按 GB/T 3325-2017 执行。外形尺寸偏差 ≤0.5mm，"
                "对角线差 ≤1.5mm，门板平整度 ≤0.3mm/300mm。"
                "喷涂色差 ΔE≤1.0（色差仪），耐冲击性 50cm·kg 正冲无裂。"
            ),
        },
    ],
    3: [  # X端法兰
        {
            "seq": "10",
            "sop_text": (
                "2500T 摩擦压力机模锻，始锻温度 1150±30℃，终锻温度 ≥850℃。"
                "坯料 20#锻钢 Φ160×350，镦粗比 ≥2.5。模具预热至 200~250℃，"
                "石墨水基润滑剂喷涂均匀。锻件余量单边 2.5mm，拔模斜度 5°。"
            ),
        },
        {
            "seq": "20",
            "sop_text": (
                "台车式电阻炉 RT-180，正火温度 880±10℃，保温 2.5h（按截面 1.2min/mm）。"
                "出炉空冷至室温。硬度 HB140~170，晶粒度 ≥5 级。"
                "消除锻造应力，细化晶粒，为后续加工准备。"
            ),
        },
        {
            "seq": "30",
            "sop_text": (
                "数控双柱立车 CK5263，最大车削直径 Φ6300。使用 YT15 硬质合金刀片，"
                "切削深度 3~5mm，进给量 0.25mm/r，转速 120rpm。"
                "外径留精车余量 0.8mm，端面跳动 ≤0.05mm。"
            ),
        },
        {
            "seq": "40",
            "sop_text": (
                "数控卧车 CK6150，精车密封面。使用 CBN 刀片，切削深度 0.15~0.3mm，"
                "进给量 0.08mm/r，转速 800rpm。密封面粗糙度 Ra≤1.6μm，"
                "平面度 ≤0.02mm（光学平晶检测），水线纹路深 0.3~0.5mm。"
            ),
        },
        {
            "seq": "50",
            "sop_text": (
                "龙门加工中心 GMC2040，钻铰螺栓孔。Φ22 麻花钻预钻孔→Φ22.5 铰刀精铰。"
                "主轴转速 800rpm（钻）/200rpm（铰），孔距公差 ±0.1mm。"
                "M20 螺孔用机用丝锥，攻丝深度 ≥35mm，切削液浓度 5%~8%。"
            ),
        },
        {
            "seq": "60",
            "sop_text": (
                "水压试验台 SY-16MPa，按 GB/T 13927 执行。壳体强度试验：1.5 倍公称压力 "
                "（2.4MPa），保压 10min，压降 ≤0.01MPa。密封试验：1.1 倍公称压力，"
                "保压 5min，检查密封面无渗漏、无滴落。"
            ),
        },
        {
            "seq": "70",
            "sop_text": (
                "涂油包装线：法兰表面喷涂防锈油（R531 硬膜型），油膜厚 15~25μm。"
                "密封面贴 PE 保护膜，螺栓孔塞塑料堵头。VCI 气相防锈袋封装，"
                "外箱瓦楞纸+木托，标识面朝外，附合格证及材质证明书。"
            ),
        },
    ],
    4: [  # 手轮
        {
            "seq": "10",
            "sop_text": (
                "中频感应电炉 500kg，熔炼温度 1450±20℃（HT200）。"
                "浇注温度 1350~1380℃，浇注时间 ≤15s。树脂砂造型，"
                "型砂紧实率 38%~42%，透气性 ≥120。浇注系统截面比 ∑F直:∑F横:∑F内=1:1.2:1.4。"
            ),
        },
        {
            "seq": "20",
            "sop_text": (
                "抛丸机 Q378，钢丸直径 Φ1.0~1.5mm，抛丸速度 75m/s。"
                "清理时间 5~8min/件，表面清洁度 Sa2.5 级。"
                "去除型砂、氧化皮及飞边毛刺，浇冒口残留高度 ≤1mm。"
            ),
        },
        {
            "seq": "30",
            "sop_text": (
                "数控车床 CK6150，车削轮毂外圆及端面。YT15 刀片，粗车 ap=2mm/f=0.3mm/r，"
                "精车 ap=0.3mm/f=0.1mm/r，转速 600rpm。"
                "轮毂外径 φ60h7，圆度 ≤0.01mm，与内孔同轴度 ≤0.02mm。"
            ),
        },
        {
            "seq": "40",
            "sop_text": (
                "立式加工中心 VMC850，钻铰键槽孔。先钻 Φ7.8 底孔→铰 Φ8H7 通孔。"
                "键槽用 Φ8 立铣刀，分层铣削深 4mm，槽宽 8JS9（±0.018mm）。"
                "键槽对称度 ≤0.05mm，与孔轴线垂直度 ≤0.02mm。"
            ),
        },
        {
            "seq": "50",
            "sop_text": (
                "摇臂钻床 Z3050，攻 M8×1.25 紧定螺孔。底孔 Φ6.8 钻深 22mm，"
                "机用丝锥攻深 16mm，切削液乳化油 5%。"
                "螺纹精度 6H，拧入力矩 ≥25N·m 不滑牙。"
            ),
        },
        {
            "seq": "60",
            "sop_text": (
                "静电粉末喷涂线，环氧聚酯粉末 RAL 9005 黑色。固化温度 185±5℃，"
                "链速 2.8m/min，膜厚 50~70μm。前处理抛丸→磷化→烘干。"
                "耐盐雾 ≥240h（GB/T 1771），附着力 ≤1 级。"
            ),
        },
        {
            "seq": "70",
            "sop_text": (
                "装配台 AT-06：轮毂与轮辐压装过盈量 0.02~0.05mm，热装温度 150℃。"
                "手柄芯轴与套过盈 0.01~0.03mm。键装配轻敲入槽，紧定螺钉力矩 28N·m。"
                "静平衡试验：剩余不平衡量 ≤5g·cm（G6.3 级）。"
            ),
        },
    ],
}


def get_db():
    conn = psycopg2.connect(**DB_CONFIG)
    conn.autocommit = True
    return conn


def main():
    print("=" * 60)
    print("行业化数字工厂 · SOP 数据自动播种（本地渲染版）")
    print("=" * 60)

    conn = get_db()
    cur = conn.cursor()

    # 查询产品名称
    cur.execute("SELECT id, name FROM products.products WHERE id IN (2,3,4)")
    product_names = {row[0]: row[1] for row in cur.fetchall()}
    # 查询每道工序的设备名
    cur.execute("SELECT product_id, seq, name, equip FROM products.process_steps WHERE product_id IN (2,3,4)")
    step_map = {}
    for row in cur.fetchall():
        pid, seq, name, equip = row
        step_map[(pid, seq)] = (name, equip)

    total_steps = 0

    for product_id in (2, 3, 4):
        steps = SOP_DATA[product_id]
        product_name = product_names.get(product_id, f"产品{product_id}")
        print(f"\n◆ {product_name}（ID={product_id}），共 {len(steps)} 道工序")

        for step in steps:
            seq = step["seq"]
            sop_text = step["sop_text"]
            step_info = step_map.get((product_id, seq), (f"工序{seq}", "设备信息"))
            step_name, equip = step_info

            # 固定文件名
            image_filename = f"p{product_id}_s{seq}.jpg"
            image_path = STATIC_DIR / image_filename
            image_url = f"/uploads/sops/{image_filename}"

            # 渲染工业风工艺卡片
            _render_sop_card(step_name, equip, product_name, image_path)
            print(f"  ✓ 渲染图片: {image_filename}  ({image_path.stat().st_size // 1024} KB)")

            # 更新数据库
            sop_images_arr = f"{{{image_url}}}"
            cur.execute(
                "UPDATE products.process_steps SET sop_text = %s, sop_images = %s WHERE product_id = %s AND seq = %s",
                (sop_text, sop_images_arr, product_id, seq),
            )
            total_steps += 1

    conn.commit()
    cur.close()
    conn.close()

    print(f"\n{'=' * 60}")
    print(f"✅ 播种完成：{total_steps} 条 SOP 文本 + {total_steps} 张工艺卡片")
    print(f"   图片目录: {STATIC_DIR}")
    print("=" * 60)

    # ── 自检 ──
    print("\n🔍 自检：数据库验证...")
    conn2 = get_db()
    cur2 = conn2.cursor()
    cur2.execute(
        """
        SELECT p.name as product, ps.seq, ps.name, length(ps.sop_text) as txt_len,
               array_length(ps.sop_images, 1) as img_cnt
          FROM products.process_steps ps
          JOIN products.products p ON p.id = ps.product_id
         WHERE ps.sop_text IS NOT NULL AND ps.sop_text != ''
         ORDER BY ps.product_id, ps.seq
        """
    )
    for row in cur2.fetchall():
        print(f"  {row[0]} | {row[1]} {row[2]} | SOP {row[3]}字 | 图片{row[4]}张")
    cur2.close()
    conn2.close()
    print("✅ 数据已落盘，请刷新页面查看。")


if __name__ == "__main__":
    main()
