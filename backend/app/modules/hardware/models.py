"""五金件库模块 - 数据模型（schema=hardware）。"""
from sqlalchemy import ARRAY, Column, DateTime, Integer, Numeric, String, Text
from sqlalchemy.sql import func

from app.core.database import Base

SCHEMA = "hardware"


class HardwarePart(Base):
    """五金件表 - 支持视觉特征自然语言匹配。"""

    __tablename__ = "hardware_parts"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键 ID")
    part_code = Column(String(50), nullable=False, unique=True, comment="五金件编码")
    name = Column(String(200), nullable=False, comment="名称")
    category = Column(String(50), nullable=False, comment="分类：锁具/拉手/铰链滑轨/紧固件/附件")
    specification = Column(String(200), default="", comment="规格型号")
    material = Column(String(100), default="", comment="材质")
    price = Column(Numeric(10, 2), default=0, comment="参考单价（元）")
    image_url = Column(String(500), default="", comment="图片URL")
    visual_features = Column(ARRAY(String), default=[], comment="视觉特征数组：颜色、形状、纹理等自然语言描述词")

    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")

    def to_dict(self):
        return {
            "id": str(self.id),
            "part_code": self.part_code,
            "name": self.name,
            "category": self.category,
            "specification": self.specification,
            "material": self.material,
            "price": float(self.price) if self.price else 0,
            "image_url": self.image_url,
            "visual_features": self.visual_features or [],
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
