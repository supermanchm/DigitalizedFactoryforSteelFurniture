"""五金件实物图生成脚本 —— 使用 Pillow 绘制专业产品图并保存到前端静态资源目录。

运行方式：
    cd backend
    python3 scripts/generate_hardware_images.py
"""
from __future__ import annotations

import math
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent.parent.parent
OUT_DIR = ROOT / "weiyun-dashboard" / "public" / "assets" / "hardware"

# ── 分类配色 ──
CAT_COLORS = {
    "锁具":     ("#fef3c7", "#d97706", "#f59e0b"),
    "拉手":     ("#dbeafe", "#2563eb", "#3b82f6"),
    "铰链滑轨": ("#d1fae5", "#059669", "#10b981"),
    "紧固件":   ("#f1f5f9", "#475569", "#64748b"),
    "附件":     ("#ede9fe", "#7c3aed", "#8b5cf6"),
}
DEFAULT_COLORS = ("#f1f5f9", "#475569", "#64748b")


def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _draw_lock(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, fill: str):
    """锁具图标 —— 挂锁形状。"""
    body_h = r * 1.2
    body_w = r * 0.8
    shackle_w = r * 0.5
    # 锁环 (U型)
    shackle_rect = [cx - shackle_w // 2, cy - body_h // 2 - r * 0.6, cx + shackle_w // 2, cy - body_h // 2]
    draw.arc(shackle_rect, 180, 0, fill=fill, width=max(3, r // 8))
    # 锁体
    body_rect = [cx - body_w // 2, cy - body_h // 2, cx + body_w // 2, cy + body_h // 2]
    draw.rounded_rectangle(body_rect, radius=r // 5, fill=fill)
    # 锁孔
    keyhole_r = r // 6
    draw.ellipse([cx - keyhole_r, cy - keyhole_r // 2, cx + keyhole_r, cy + keyhole_r * 1.2], fill="#fff")


def _draw_handle(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, fill: str):
    """拉手图标 —— 条形拉手。"""
    bar_w = r * 2.2
    bar_h = r // 3
    # 主体横杆
    draw.rounded_rectangle([cx - bar_w // 2, cy - bar_h // 2, cx + bar_w // 2, cy + bar_h // 2], radius=bar_h // 2, fill=fill)
    # 两端安装柱
    post_r = bar_h // 1.5
    for ox in (-bar_w // 2 + post_r, bar_w // 2 - post_r):
        draw.ellipse([cx + ox - post_r, cy - post_r, cx + ox + post_r, cy + post_r], fill=fill)


def _draw_hinge(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, fill: str):
    """铰链图标 —— 两个连接板。"""
    leaf_w = r * 0.6
    leaf_h = r * 1.4
    gap = r // 6
    for ox in (-leaf_w - gap, gap):
        draw.rounded_rectangle(
            [cx + ox, cy - leaf_h // 2, cx + ox + leaf_w * 2, cy + leaf_h // 2],
            radius=r // 6, fill=fill,
        )
    # 中间圆柱
    draw.ellipse([cx - r // 6, cy - r // 3, cx + r // 6, cy + r // 3], fill="#fff")


def _draw_slide(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, fill: str):
    """滑轨图标 —— 三层嵌套矩形。"""
    total_w = r * 2.5
    total_h = r * 1.2
    layers = 3
    for i in range(layers):
        w = total_w - i * r * 0.4
        h = total_h // layers
        y = cy - total_h // 2 + i * (total_h // layers + 2)
        draw.rounded_rectangle([cx - w // 2, y, cx + w // 2, y + h], radius=h // 3, fill=fill)


def _draw_screw(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, fill: str):
    """螺丝图标 —— 螺钉头 + 十字槽。"""
    head_r = r * 0.7
    # 头部
    draw.ellipse([cx - head_r, cy - head_r * 0.7, cx + head_r, cy + head_r * 0.7], fill=fill)
    # 螺纹段
    thread_h = r * 0.8
    draw.rounded_rectangle([cx - head_r * 0.35, cy + head_r * 0.3, cx + head_r * 0.35, cy + head_r * 0.3 + thread_h],
                           radius=2, fill=fill)
    # 十字槽
    cross_s = r // 5
    draw.line([(cx - cross_s, cy), (cx + cross_s, cy)], fill="#fff", width=2)
    draw.line([(cx, cy - cross_s), (cx, cy + cross_s)], fill="#fff", width=2)


def _draw_accessory(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, fill: str):
    """附件图标 —— 圆形脚垫/缓冲。"""
    # 圆形主体
    draw.ellipse([cx - r, cy - r * 0.6, cx + r, cy + r * 0.6], fill=fill)
    # 内圈细节
    inner_r = r * 0.5
    draw.ellipse([cx - inner_r, cy - inner_r * 0.4, cx + inner_r, cy + inner_r * 0.4], fill="#fff", outline=fill, width=2)
    # 底部螺杆
    bolt_h = r * 0.5
    draw.rectangle([cx - r // 5, cy + r * 0.3, cx + r // 5, cy + r * 0.3 + bolt_h], fill=fill)


def _draw_generic(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, fill: str, category: str):
    """默认图标 —— 分类首字。"""
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill)
    # 无法使用中文文本，画一个简化圆点代表
    inner_r = r * 0.4
    draw.ellipse([cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r], fill="#fff")


CATEGORY_ICONS = {
    "锁具":     _draw_lock,
    "拉手":     _draw_handle,
    "铰链滑轨": lambda d, cx, cy, r, f: _draw_hinge(d, cx + r * 0.1, cy, r, f) if hash(f) % 2 else _draw_slide(d, cx, cy, r, f),
    "紧固件":   _draw_screw,
    "附件":     _draw_accessory,
}

# ── 各五金件对应的文件名与标签 ──
PARTS_CONFIG = [
    ("LCK-001", "转舌锁",     "锁具",     "lock-tongue"),
    ("LCK-002", "柜门联动锁", "锁具",     "lock-linkage"),
    ("LCK-003", "抽屉锁",     "锁具",     "lock-drawer"),
    ("HDL-001", "铝合金一字拉手", "拉手", "handle-bar"),
    ("HDL-002", "ABS内嵌拉手",   "拉手", "handle-embedded"),
    ("HDL-003", "桥式镀铬拉手", "拉手", "handle-bridge"),
    ("HDL-004", "L型铝合金拉手", "拉手", "handle-l"),
    ("HNG-001", "柜门暗铰链",   "铰链滑轨", "hinge-concealed"),
    ("SLD-001", "18寸三节静音滑轨", "铰链滑轨", "slide-3section"),
    ("SLD-002", "重型抽屉滑轨", "铰链滑轨", "slide-heavy"),
    ("SCR-001", "M6x16盘头十字螺钉", "紧固件", "screw-panhead"),
    ("SCR-002", "M4x12沉头自攻螺丝", "紧固件", "screw-countersunk"),
    ("SCR-003", "M8x25内六角螺栓",   "紧固件", "bolt-hex"),
    ("ACC-001", "M8尼龙调节底脚", "附件", "foot-leveling"),
    ("ACC-002", "橡胶柜门碰",     "附件", "bumper-rubber"),
    ("ACC-003", "柜门磁吸碰珠",   "附件", "catch-magnetic"),
    ("ACC-004", "圆形穿线孔盖",   "附件", "grommet-desk"),
]


def generate_image(part_code: str, name: str, category: str, slug: str) -> str:
    """生成 400x300 的 PNG 产品图，返回输出路径。"""
    W, H = 400, 300
    bg_hex, _, fg_hex = CAT_COLORS.get(category, DEFAULT_COLORS)
    bg_rgb = _hex_to_rgb(bg_hex)
    fg_rgb = _hex_to_rgb(fg_hex)

    img = Image.new("RGB", (W, H), bg_rgb)
    draw = ImageDraw.Draw(img)

    # ── 装饰网格线（技术图纸风格） ──
    grid_color = tuple(int(c * 0.85) for c in bg_rgb)
    for x in range(0, W, 20):
        draw.line([(x, 0), (x, H)], fill=grid_color, width=1)
    for y in range(0, H, 20):
        draw.line([(0, y), (W, y)], fill=grid_color, width=1)

    # ── 中心图标 ──
    cx, cy = W // 2, H // 2 - 12
    icon_r = 48
    icon_fn = CATEGORY_ICONS.get(category, _draw_generic)
    try:
        icon_fn(draw, cx, cy, icon_r, fg_hex)
    except Exception:
        _draw_generic(draw, cx, cy, icon_r, fg_hex, category)

    # ── 文字标签 ──
    # Pillow 默认字体可能不支持中文，使用英文/拼音回退
    text_y = cy + icon_r + 16
    try:
        font_name = ImageFont.truetype("/System/Library/Fonts/PingFang.ttc", 18)
        font_small = ImageFont.truetype("/System/Library/Fonts/PingFang.ttc", 12)
    except (OSError, IOError):
        try:
            font_name = ImageFont.truetype("/System/Library/Fonts/STHeiti Light.ttc", 18)
            font_small = ImageFont.truetype("/System/Library/Fonts/STHeiti Light.ttc", 12)
        except (OSError, IOError):
            font_name = ImageFont.load_default()
            font_small = ImageFont.load_default()

    # 名称
    name_bbox = draw.textbbox((0, 0), name, font=font_name)
    name_w = name_bbox[2] - name_bbox[0]
    draw.text(((W - name_w) // 2, text_y), name, fill=fg_rgb, font=font_name)

    # 编码
    code_text = f"CODE: {part_code}"
    code_bbox = draw.textbbox((0, 0), code_text, font=font_small)
    code_w = code_bbox[2] - code_bbox[0]
    draw.text(((W - code_w) // 2, text_y + 26), code_text, fill=fg_rgb, font=font_small)

    # ── 底部色条 ──
    bar_h = 4
    draw.rectangle([0, H - bar_h, W, H], fill=fg_rgb)

    # ── 圆角遮罩（模拟圆角卡片效果） ──
    radius = 12
    mask = Image.new("L", (W, H), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle([0, 0, W, H], radius=radius, fill=255)
    img.putalpha(mask)

    out_path = OUT_DIR / f"{slug}.png"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out_path), "PNG")
    return f"/dashboard/assets/hardware/{slug}.png"


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"输出目录: {OUT_DIR}")
    results = []
    for part_code, name, category, slug in PARTS_CONFIG:
        url = generate_image(part_code, name, category, slug)
        results.append((part_code, url))
        print(f"  ✓ {part_code} {name} → {url}")
    print(f"\n共生成 {len(results)} 张产品图。")
    # 输出 URL 映射供 seed 脚本参考
    print("\n-- image_url 映射 --")
    for code, url in results:
        print(f"  {code}: {url}")


if __name__ == "__main__":
    main()
