"""生产报工 - 数据模型（schema=production_report）。"""
from sqlalchemy import Column, DateTime, Date, Integer, String
from sqlalchemy.sql import func

from app.core.database import Base

SCHEMA = "production_report"


class WorkReport(Base):
    """报工记录表。"""

    __tablename__ = "work_reports"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(Integer, nullable=False)
    task_no = Column(String(50), nullable=False)
    plan_no = Column(String(50), nullable=False)
    order_no = Column(String(100))
    product_name = Column(String(200))
    product_model = Column(String(200))
    process_code = Column(String(50))
    process_name = Column(String(100))
    team_code = Column(String(50))
    team_name = Column(String(100))
    reported_qty = Column(Integer, nullable=False, default=0)
    qualified_qty = Column(Integer, nullable=False, default=0)
    rework_qty = Column(Integer, nullable=False, default=0)
    scrap_qty = Column(Integer, nullable=False, default=0)
    defective_qty = Column(Integer, nullable=False, default=0)
    report_date = Column(Date, nullable=False)
    reported_by = Column(String(100))
    created_at = Column(DateTime, server_default=func.now())

    def to_dict(self):
        return {
            "id": self.id,
            "task_id": self.task_id,
            "task_no": self.task_no,
            "plan_no": self.plan_no,
            "order_no": self.order_no,
            "product_name": self.product_name,
            "product_model": self.product_model,
            "process_code": self.process_code,
            "process_name": self.process_name,
            "team_code": self.team_code,
            "team_name": self.team_name,
            "reported_qty": self.reported_qty,
            "qualified_qty": self.qualified_qty,
            "rework_qty": self.rework_qty,
            "scrap_qty": self.scrap_qty,
            "defective_qty": self.defective_qty,
            "report_date": self.report_date.isoformat() if self.report_date else None,
            "reported_by": self.reported_by,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
