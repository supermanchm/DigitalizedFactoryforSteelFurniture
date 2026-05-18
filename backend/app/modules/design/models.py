"""AI 智能设计模块 - 数据模型（schema=design）。

全 JSON 存储方案：所有设计参数存在 params JSONB 字段。
"""
from sqlalchemy import Column, DateTime, Integer, JSON, String, Text
from sqlalchemy.sql import func

from app.core.database import Base

SCHEMA = "design"


class DesignRecord(Base):
    """设计记录表（全 JSON 存储）。"""

    __tablename__ = "design_records"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键 ID")

    # ========== 所有设计参数存 JSON ==========
    # params 字段包含：series_code, series_name, width, depth, height, drawer_count 等所有参数
    params = Column(JSON, default=dict, comment="设计参数（JSON）")

    # ========== 审计字段 ==========
    created_by = Column(String(100), comment="创建人用户名")
    user_input = Column(Text, comment="用户原始输入")
    ai_reply = Column(Text, comment="AI 回复")
    status = Column(String(50), default="draft", comment="状态：draft/confirmed")

    # ========== 选配图片与包装（列级存储，便于检索与导出）==========
    lock_image = Column(Text, comment="锁具示意图 data URL 或路径")
    hinge_image = Column(Text, comment="铰链示意图 data URL 或路径")
    packaging_method = Column(String(200), comment="包装方式")

    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")

    def to_dict(self):
        """转换为字典，展开 params 到根级别。"""
        base = {
            "id": self.id,
            "created_by": self.created_by,
            "user_input": self.user_input,
            "ai_reply": self.ai_reply,
            "status": self.status,
            "lock_image": self.lock_image,
            "hinge_image": self.hinge_image,
            "packaging_method": self.packaging_method,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        # 展开 params 到根级别，方便前端使用
        if self.params:
            base.update(self.params)
        return base
