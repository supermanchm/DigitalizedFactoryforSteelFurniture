"""智能订单模块 - 数据模型（schema=order）。

支持一个订单包含多个产品。
产品参数全 JSON 存储，字段由 config.yaml 动态配置。
"""
from datetime import date

from sqlalchemy import Column, Date, DateTime, Float, Integer, JSON, Numeric, String, Text, text
from sqlalchemy.sql import func

from app.core.database import Base

SCHEMA = "order"


class Order(Base):
    """订单主表。"""

    __tablename__ = "orders"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键 ID")

    order_no = Column(String(50), unique=True, nullable=False, comment="订单号")

    # 客户信息
    customer_name = Column(String(200), nullable=False, comment="客户名称")
    contact_person = Column(String(100), comment="联系人")
    contact_phone = Column(String(50), comment="联系电话")
    customer_address = Column(Text, comment="客户地址")

    # 计划交付日期（与 PostgreSQL DATE 一致；API 仍用 YYYY-MM-DD 字符串）
    order_date = Column(Date, comment="计划交付日期")
    total_amount = Column(Numeric(12, 2), nullable=False, server_default=text("0"), comment="订单金额")
    status = Column(String(50), default="待确认", comment="状态")
    remarks = Column(Text, comment="备注信息")

    # 审计字段
    created_by = Column(String(100), comment="创建人用户名")
    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")

    def to_dict(self):
        ta = float(self.total_amount) if self.total_amount is not None else 0.0
        od = self.order_date.isoformat() if isinstance(self.order_date, date) else self.order_date
        return {
            "id": self.id,
            "order_no": self.order_no,
            "customer_name": self.customer_name,
            "contact_person": self.contact_person,
            "contact_phone": self.contact_phone,
            "customer_address": self.customer_address,
            "order_date": od,
            "planned_delivery_date": od,
            "total_amount": ta,
            "status": self.status,
            "remarks": self.remarks,
            "created_by": self.created_by,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class OrderItem(Base):
    """订单明细表。"""

    __tablename__ = "order_items"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键 ID")
    order_id = Column(Integer, nullable=False, comment="关联订单 ID")

    # 产品信息
    product_type = Column(String(50), nullable=False, comment="产品行类型（固定 line 或历史 cabinet 等）")
    product_name = Column(String(200), comment="产品名称")
    product_params = Column(JSON, default=dict, comment="产品扩展 JSON（当前仅存型号 model）")

    # 数量与价格
    quantity = Column(Integer, default=1, comment="数量")
    unit_price = Column(Numeric(10, 2), comment="单价")

    # AI 解析原始数据
    ai_extracted = Column(JSON, comment="AI 提取的原始参数")

    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")

    def to_dict(self):
        params = self.product_params or {}
        return {
            "id": self.id,
            "order_id": self.order_id,
            "product_type": self.product_type,
            "product_name": self.product_name,
            "product_params": params,
            "model": params.get("model") or "",
            "quantity": self.quantity,
            "unit_price": float(self.unit_price) if self.unit_price else 0,
            "ai_extracted": self.ai_extracted,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
