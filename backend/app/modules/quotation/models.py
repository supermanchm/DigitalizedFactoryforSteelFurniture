"""智能报价模块 - 数据模型（schema=quotation）。

报价模块收敛为 4 类核心数据：
1. MaterialPrice：物料单价
2. SeriesRate：产品系列费率
3. CostLock：成本锁定表
4. Quotation：报价表（BOM 明细以 JSON 快照保存在 bom_config 中）
"""
from sqlalchemy import Column, DateTime, Float, Integer, JSON, Numeric, String, Text, UniqueConstraint
from sqlalchemy.sql import func

from app.core.database import Base

SCHEMA = "quotation"


class Quotation(Base):
    """报价表。"""

    __tablename__ = "quotations"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键ID")
    quotation_no = Column(String(50), unique=True, nullable=False, comment="报价单号")

    customer_name = Column(String(200), comment="客户名称")
    customer_contact = Column(String(100), comment="联系方式")

    product_name = Column(String(200), nullable=False, comment="产品名称")
    product_spec = Column(Text, comment="产品规格描述")
    quantity = Column(Integer, default=1, comment="数量")
    series_code = Column(String(50), comment="产品系列编码")
    series_name = Column(String(100), comment="产品系列名称快照(保存时从 series_rates 写入)")
    unit_price = Column(Numeric(10, 2), comment="含税单价(元/件，与计算结果一致)")

    bom_config = Column(JSON, comment="BOM物料明细快照(JSON)")

    material_cost = Column(Numeric(10, 2), default=0, comment="材料成本")
    waste_cost = Column(Numeric(10, 2), default=0, comment="损耗成本")
    manufacture_cost = Column(Numeric(10, 2), default=0, comment="制造成本")
    management_cost = Column(Numeric(10, 2), default=0, comment="管理成本")
    labor_cost = Column(Numeric(10, 2), default=0, comment="人工成本")
    overhead_cost = Column(Numeric(10, 2), default=0, comment="制造费用")
    total_cost = Column(Numeric(10, 2), default=0, comment="总成本")

    profit_margin = Column(Float, default=0.20, comment="利润率")
    profit_amount = Column(Numeric(10, 2), default=0, comment="利润金额")
    tax_rate = Column(Float, default=0.13, comment="税率")
    tax_amount = Column(Numeric(10, 2), default=0, comment="税额")
    total_amount = Column(Numeric(10, 2), default=0, comment="报价总额")

    waste_rate = Column(Float, default=0.03, comment="损耗费率")
    manufacture_rate = Column(Float, default=0.25, comment="制造费率")
    management_rate = Column(Float, default=0.10, comment="管理费率")

    approval_report_data = Column(JSON, comment="报价审批表数据快照(JSON)")
    approval_report_path = Column(String(500), comment="报价审批表Excel路径")

    status = Column(String(50), default="draft", comment="状态: draft/sent/confirmed/rejected")
    validity_days = Column(Integer, default=30, comment="报价有效期(天)")
    valid_until = Column(DateTime, comment="有效期至")
    notes = Column(Text, comment="备注")
    created_by = Column(String(100), comment="创建人")
    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")

    def to_dict(self):
        return {
            "id": self.id,
            "quotation_no": self.quotation_no,
            "customer_name": self.customer_name,
            "customer_contact": self.customer_contact,
            "product_name": self.product_name,
            "product_spec": self.product_spec,
            "quantity": self.quantity,
            "series_code": self.series_code,
            "series_name": self.series_name,
            "unit_price": float(self.unit_price) if self.unit_price is not None else None,
            "bom_config": self.bom_config or [],
            "material_cost": float(self.material_cost or 0),
            "waste_cost": float(self.waste_cost or 0),
            "manufacture_cost": float(self.manufacture_cost or 0),
            "management_cost": float(self.management_cost or 0),
            "labor_cost": float(self.labor_cost or 0),
            "overhead_cost": float(self.overhead_cost or 0),
            "total_cost": float(self.total_cost or 0),
            "profit_margin": self.profit_margin,
            "profit_amount": float(self.profit_amount or 0),
            "tax_rate": self.tax_rate,
            "tax_amount": float(self.tax_amount or 0),
            "total_amount": float(self.total_amount or 0),
            "waste_rate": self.waste_rate,
            "manufacture_rate": self.manufacture_rate,
            "management_rate": self.management_rate,
            "approval_report_data": self.approval_report_data,
            "approval_report_path": self.approval_report_path,
            "status": self.status,
            "validity_days": self.validity_days,
            "valid_until": self.valid_until.isoformat() if self.valid_until else None,
            "notes": self.notes,
            "created_by": self.created_by,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class MaterialPrice(Base):
    """物料采购单价主数据表。"""

    __tablename__ = "material_prices"
    __table_args__ = (
        UniqueConstraint("material_name", "model", "unit", name="uq_material_prices_name_model_unit"),
        {"schema": SCHEMA},
    )

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键ID")
    material_name = Column(String(200), nullable=False, comment="物料名称")
    model = Column(String(200), nullable=False, comment="型号/规格")
    unit = Column(String(20), nullable=False, comment="单位")
    purchase_price = Column(Numeric(10, 2), default=0, comment="采购单价")
    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")

    def to_dict(self):
        return {
            "id": self.id,
            "material_name": self.material_name,
            "model": self.model,
            "unit": self.unit,
            "purchase_price": float(self.purchase_price or 0),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class SeriesRate(Base):
    """产品系列费率主数据表。"""

    __tablename__ = "series_rates"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键ID")
    series_code = Column(String(50), unique=True, nullable=False, comment="系列编码")
    series_name = Column(String(100), nullable=False, comment="系列名称")
    waste_rate = Column(Float, default=0.03, comment="损耗费率")
    manufacture_rate = Column(Float, default=0.25, comment="制造费率")
    management_rate = Column(Float, default=0.10, comment="管理费率")
    profit_margin = Column(Float, default=0.20, comment="利润率")
    tax_rate = Column(Float, default=0.13, comment="税率")
    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")

    def to_dict(self):
        return {
            "id": self.id,
            "series_code": self.series_code,
            "series_name": self.series_name,
            "waste_rate": self.waste_rate,
            "manufacture_rate": self.manufacture_rate,
            "management_rate": self.management_rate,
            "profit_margin": self.profit_margin,
            "tax_rate": self.tax_rate,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class CostLock(Base):
    """成本锁定表。"""

    __tablename__ = "cost_locks"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键ID")
    quotation_id = Column(Integer, nullable=False, comment="关联报价单ID")
    quotation_no = Column(String(50), nullable=False, comment="报价单号")
    lock_data = Column(JSON, comment="成本锁定数据(JSON)")
    file_path = Column(String(500), comment="成本锁定表Excel路径")
    locked_by = Column(String(100), comment="锁定人")
    created_at = Column(DateTime, server_default=func.now(), comment="锁定时间")

    def to_dict(self):
        return {
            "id": self.id,
            "quotation_id": self.quotation_id,
            "quotation_no": self.quotation_no,
            "lock_data": self.lock_data,
            "file_path": self.file_path,
            "locked_by": self.locked_by,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
