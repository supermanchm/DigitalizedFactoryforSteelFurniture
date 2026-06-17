"""五金件库数据播种脚本 —— 钢制家具常用五金件。

运行方式：
    cd backend
    python3 -m app.modules.hardware.seed
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from app.core.database import async_session_factory, init_db  # noqa: E402
from app.modules.hardware.models import HardwarePart  # noqa: E402
from sqlalchemy import select, delete  # noqa: E402

SEED_PARTS = [
    # ═══════════ 锁具 ═══════════
    {
        "part_code": "LCK-001",
        "name": "转舌锁",
        "category": "锁具",
        "specification": "22mm锁舌 不锈钢锁芯 配2把钥匙",
        "material": "锌合金+不锈钢",
        "price": 12.50,
        "image_url": "/dashboard/assets/hardware/lock-tongue.png",
        "visual_features": ["银色", "圆柱形", "亮面", "带钥匙", "锁舌", "金属光泽"],
    },
    {
        "part_code": "LCK-002",
        "name": "柜门联动锁",
        "category": "锁具",
        "specification": "三点联动 950mm连杆",
        "material": "冷轧钢板+锌合金",
        "price": 38.00,
        "image_url": "/dashboard/assets/hardware/lock-linkage.png",
        "visual_features": ["银色", "矩形面板", "长条形", "多锁点", "金属", "连杆"],
    },
    {
        "part_code": "LCK-003",
        "name": "抽屉锁",
        "category": "锁具",
        "specification": "16mm锁芯 配3把钥匙 防撬设计",
        "material": "全铜锁芯+锌合金面板",
        "price": 18.00,
        "image_url": "/dashboard/assets/hardware/lock-drawer.png",
        "visual_features": ["银色", "圆形锁芯", "哑光", "带钥匙", "小尺寸", "面板"],
    },
    # ═══════════ 拉手 ═══════════
    {
        "part_code": "HDL-001",
        "name": "铝合金一字拉手",
        "category": "拉手",
        "specification": "128mm孔距 阳极氧化表面",
        "material": "6063铝合金",
        "price": 8.00,
        "image_url": "/dashboard/assets/hardware/handle-bar.png",
        "visual_features": ["银色", "细长", "金属亚光", "圆管", "双孔安装", "拉丝纹理"],
    },
    {
        "part_code": "HDL-002",
        "name": "ABS内嵌拉手",
        "category": "拉手",
        "specification": "96x32mm 嵌入式安装",
        "material": "ABS工程塑料",
        "price": 3.50,
        "image_url": "/dashboard/assets/hardware/handle-embedded.png",
        "visual_features": ["黑色", "矩形", "塑料凹槽", "嵌入式", "磨砂表面", "轻薄"],
    },
    {
        "part_code": "HDL-003",
        "name": "桥式镀铬拉手",
        "category": "拉手",
        "specification": "160mm孔距 8mm管径",
        "material": "铁镀铬",
        "price": 11.00,
        "image_url": "/dashboard/assets/hardware/handle-bridge.png",
        "visual_features": ["银色", "弧形", "亮面", "双孔安装", "电镀光泽", "圆管"],
    },
    {
        "part_code": "HDL-004",
        "name": "L型铝合金拉手",
        "category": "拉手",
        "specification": "200mm长 截面20x15mm",
        "material": "6063铝合金",
        "price": 15.00,
        "image_url": "/dashboard/assets/hardware/handle-l.png",
        "visual_features": ["银色", "L型弯折", "金属亚光", "长条形", "拉丝纹理", "直角"],
    },
    # ═══════════ 铰链/滑轨 ═══════════
    {
        "part_code": "HNG-001",
        "name": "柜门暗铰链",
        "category": "铰链滑轨",
        "specification": "35mm杯径 110°开启角 三维可调",
        "material": "冷轧钢板镀镍",
        "price": 5.50,
        "image_url": "/dashboard/assets/hardware/hinge-concealed.png",
        "visual_features": ["银色", "圆形杯座", "弹簧", "可调", "金属", "暗装"],
    },
    {
        "part_code": "SLD-001",
        "name": "18寸三节静音滑轨",
        "category": "铰链滑轨",
        "specification": "450mm全长 45kg承重 滚珠式",
        "material": "冷轧钢板+钢珠",
        "price": 22.00,
        "image_url": "/dashboard/assets/hardware/slide-3section.png",
        "visual_features": ["长条形", "导轨", "银色钢制", "滚珠", "三节", "金属光泽"],
    },
    {
        "part_code": "SLD-002",
        "name": "重型抽屉滑轨",
        "category": "铰链滑轨",
        "specification": "500mm全长 80kg承重 加厚2.0mm",
        "material": "冷轧钢板",
        "price": 35.00,
        "image_url": "/dashboard/assets/hardware/slide-heavy.png",
        "visual_features": ["长条形", "加厚钢制", "双层导轨", "银色", "铆接", "金属原色"],
    },
    # ═══════════ 紧固件 ═══════════
    {
        "part_code": "SCR-001",
        "name": "M6x16盘头十字螺钉",
        "category": "紧固件",
        "specification": "M6螺纹 16mm长 4.8级",
        "material": "碳钢镀锌",
        "price": 0.08,
        "image_url": "/dashboard/assets/hardware/screw-panhead.png",
        "visual_features": ["十字槽", "圆头", "螺纹", "银色", "小尺寸", "金属"],
    },
    {
        "part_code": "SCR-002",
        "name": "M4x12沉头自攻螺丝",
        "category": "紧固件",
        "specification": "M4螺纹 12mm长 十字槽",
        "material": "碳钢发黑",
        "price": 0.05,
        "image_url": "/dashboard/assets/hardware/screw-countersunk.png",
        "visual_features": ["尖头", "螺纹", "黑色", "沉头", "十字槽", "细长"],
    },
    {
        "part_code": "SCR-003",
        "name": "M8x25内六角螺栓",
        "category": "紧固件",
        "specification": "M8螺纹 25mm长 8.8级 配螺母垫片",
        "material": "碳钢发黑",
        "price": 0.30,
        "image_url": "/dashboard/assets/hardware/bolt-hex.png",
        "visual_features": ["六角槽", "圆柱头", "螺纹", "黑色", "高强度", "配螺母"],
    },
    # ═══════════ 附件 ═══════════
    {
        "part_code": "ACC-001",
        "name": "M8尼龙调节底脚",
        "category": "附件",
        "specification": "M8螺杆 调节范围0-30mm 承重200kg",
        "material": "PA6尼龙+镀锌螺杆",
        "price": 2.50,
        "image_url": "/dashboard/assets/hardware/foot-leveling.png",
        "visual_features": ["黑色底座", "圆形", "螺杆", "防滑", "尼龙", "可调节"],
    },
    {
        "part_code": "ACC-002",
        "name": "橡胶柜门碰",
        "category": "附件",
        "specification": "直径25mm 自粘式安装",
        "material": "硅橡胶",
        "price": 1.00,
        "image_url": "/dashboard/assets/hardware/bumper-rubber.png",
        "visual_features": ["黑色", "圆形", "橡胶", "软质", "缓冲", "自粘"],
    },
    {
        "part_code": "ACC-003",
        "name": "柜门磁吸碰珠",
        "category": "附件",
        "specification": "磁吸+卡扣 单只装",
        "material": "ABS+磁铁",
        "price": 2.00,
        "image_url": "/dashboard/assets/hardware/catch-magnetic.png",
        "visual_features": ["白色", "矩形", "磁力", "卡扣", "塑料", "小巧"],
    },
    {
        "part_code": "ACC-004",
        "name": "圆形穿线孔盖",
        "category": "附件",
        "specification": "直径60mm 办公桌用",
        "material": "ABS工程塑料",
        "price": 3.00,
        "image_url": "/dashboard/assets/hardware/grommet-desk.png",
        "visual_features": ["圆形", "银色", "塑料", "穿线孔", "翻盖", "桌面"],
    },
]


async def seed():
    """播种五金件数据（每次运行先清空再插入，幂等）。"""
    await init_db()

    async with async_session_factory() as session:
        result = await session.execute(select(HardwarePart).limit(1))
        existing = result.scalars().first()
        if existing is not None:
            await session.execute(delete(HardwarePart))
            await session.commit()
            print("已清空旧五金件数据，准备重新播种。")

        for item in SEED_PARTS:
            part = HardwarePart(**item)
            session.add(part)

        await session.commit()
        print(f"已播种 {len(SEED_PARTS)} 条五金件数据。")


if __name__ == "__main__":
    asyncio.run(seed())
