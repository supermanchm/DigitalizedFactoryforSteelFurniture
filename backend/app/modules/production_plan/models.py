"""生产计划 - 数据模型（schema=production_plan）。"""
from sqlalchemy import Column, DateTime, Date, Integer, String
from sqlalchemy.sql import func

from app.core.database import Base

SCHEMA = "production_plan"


class ProductionPlan(Base):
    """生产计划主表。"""

    __tablename__ = "plans"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True)
    plan_no = Column(String(50), unique=True, nullable=False)
    order_no = Column(String(100), nullable=False)
    product_name = Column(String(200), nullable=False)
    product_model = Column(String(200), comment="产品型号")
    plan_date = Column(Date, nullable=False, comment="计划日期(兼容旧库，通常与 plan_start_date 一致)")
    plan_start_date = Column(Date, nullable=False)
    plan_end_date = Column(Date, nullable=False)
    plan_qty = Column(Integer, default=0)
    completed_qty = Column(Integer, default=0)
    qr_code_path = Column(String(500))
    status = Column(String(50), default="进行中")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    def to_dict(self):
        return {
            "id": self.id,
            "plan_no": self.plan_no,
            "order_no": self.order_no,
            "product_name": self.product_name,
            "product_model": self.product_model,
            "plan_date": self.plan_date.isoformat() if self.plan_date else None,
            "plan_start_date": self.plan_start_date.isoformat() if self.plan_start_date else None,
            "plan_end_date": self.plan_end_date.isoformat() if self.plan_end_date else None,
            "plan_qty": self.plan_qty,
            "completed_qty": self.completed_qty,
            "qr_code_path": self.qr_code_path,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class PlanTask(Base):
    """生产任务明细表。"""

    __tablename__ = "plan_tasks"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True)
    plan_id = Column(Integer, nullable=False)
    task_no = Column(String(50), unique=True, nullable=False)
    plan_no = Column(String(50), nullable=False)
    order_no = Column(String(100), nullable=False)
    product_name = Column(String(200), nullable=False)
    product_model = Column(String(200), comment="产品型号")
    process_code = Column(String(50), nullable=False)
    process_name = Column(String(100))
    plan_date = Column(Date, nullable=False, comment="计划日期(兼容旧库，通常与 plan_start_date 一致)")
    plan_start_date = Column(Date, nullable=False)
    plan_end_date = Column(Date, nullable=False)
    team_code = Column(String(50), nullable=False)
    team_name = Column(String(100))
    plan_qty = Column(Integer, nullable=False, default=0)
    completed_qty = Column(Integer, default=0)
    qualified_qty = Column(Integer, default=0)
    defective_qty = Column(Integer, default=0)
    status = Column(String(50), default="待生产")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    def to_dict(self):
        return {
            "id": self.id,
            "plan_id": self.plan_id,
            "task_no": self.task_no,
            "plan_no": self.plan_no,
            "order_no": self.order_no,
            "product_name": self.product_name,
            "product_model": self.product_model,
            "process_code": self.process_code,
            "process_name": self.process_name,
            "plan_date": self.plan_date.isoformat() if self.plan_date else None,
            "plan_start_date": self.plan_start_date.isoformat() if self.plan_start_date else None,
            "plan_end_date": self.plan_end_date.isoformat() if self.plan_end_date else None,
            "team_code": self.team_code,
            "team_name": self.team_name,
            "plan_qty": self.plan_qty,
            "completed_qty": self.completed_qty,
            "qualified_qty": self.qualified_qty,
            "defective_qty": self.defective_qty,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
