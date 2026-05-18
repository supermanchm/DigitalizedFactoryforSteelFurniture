"""设备管理 - 数据模型（schema=equipment）。"""
from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text
from sqlalchemy.sql import func

from app.core.database import Base

SCHEMA = "equipment"


class Equipment(Base):
    __tablename__ = "equipments"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True)
    equipment_no = Column(String(50), unique=True, nullable=False)
    name = Column(String(200), nullable=False)
    model = Column(String(200))
    equipment_type = Column(String(100), nullable=False)
    process = Column(String(100), nullable=False)
    remark = Column(Text)
    is_deleted = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    def to_dict(self):
        return {
            "id": self.id, "equipment_no": self.equipment_no, "name": self.name,
            "model": self.model, "equipment_type": self.equipment_type,
            "process": self.process, "remark": self.remark,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
