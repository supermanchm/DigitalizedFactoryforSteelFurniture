"""维保任务执行模块 - 数据模型（schema=maintenance）。"""
from sqlalchemy import Boolean, Column, Date, DateTime, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.sql import func

from app.core.database import Base

SCHEMA = "maintenance"


class MaintenanceTask(Base):
    """点检/保养任务"""
    __tablename__ = "maintenance_tasks"
    __table_args__ = (
        UniqueConstraint("task_type", "equipment_id", "template_id", "plan_date", name="uq_task_once"),
        {"schema": SCHEMA},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_no = Column(String(50), unique=True, nullable=False, comment="任务编号")
    task_type = Column(String(20), nullable=False, comment="点检/保养")
    equipment_id = Column(Integer, nullable=False, comment="设备ID")
    equipment_no = Column(String(50), nullable=False, comment="设备编号")
    equipment_name = Column(String(200), nullable=False, comment="设备名称")
    equipment_type = Column(String(100), nullable=False, comment="设备类型")
    process = Column(String(100), nullable=False, comment="所属工序")
    template_id = Column(String(50), nullable=False, comment="模板ID")
    template_name = Column(String(200), nullable=False, comment="模板名称")
    cycle = Column(String(20), nullable=False, comment="周期")
    plan_date = Column(Date, nullable=False, comment="计划日期")
    status = Column(String(30), nullable=False, comment="状态")
    executor = Column(String(100), comment="执行人")
    started_at = Column(DateTime, comment="开始时间")
    completed_at = Column(DateTime, comment="完成时间")
    results = Column(JSON, comment="维保项目结果")
    remark = Column(Text, comment="备注")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    def to_dict(self):
        return {
            "id": self.id, "task_no": self.task_no, "task_type": self.task_type,
            "equipment_id": self.equipment_id, "equipment_no": self.equipment_no,
            "equipment_name": self.equipment_name, "equipment_type": self.equipment_type,
            "process": self.process, "template_id": self.template_id, "template_name": self.template_name,
            "cycle": self.cycle, "plan_date": self.plan_date.isoformat() if self.plan_date else None,
            "status": self.status, "executor": self.executor,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "results": self.results or [], "remark": self.remark,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class WorkOrder(Base):
    """维修工单"""
    __tablename__ = "work_orders"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True)
    work_order_no = Column(String(50), unique=True, nullable=False, comment="工单编号")
    equipment_id = Column(Integer, nullable=False, comment="设备ID")
    equipment_no = Column(String(50), nullable=False, comment="设备编号")
    equipment_name = Column(String(200), nullable=False, comment="设备名称")
    equipment_type = Column(String(100), nullable=False, comment="设备类型")
    fault_description = Column(Text, nullable=False, comment="故障描述")
    source = Column(String(50), nullable=False, comment="来源")
    source_task_no = Column(String(50), comment="来源任务编号")
    status = Column(String(30), default="待处理", nullable=False, comment="状态")
    handler = Column(String(100), comment="处理人")
    started_at = Column(DateTime, comment="开始时间")
    completed_at = Column(DateTime, comment="完成时间")
    repair_record = Column(Text, comment="维修记录")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    def to_dict(self):
        return {
            "id": self.id, "work_order_no": self.work_order_no,
            "equipment_id": self.equipment_id, "equipment_no": self.equipment_no,
            "equipment_name": self.equipment_name, "equipment_type": self.equipment_type,
            "fault_description": self.fault_description, "source": self.source,
            "source_task_no": self.source_task_no, "status": self.status,
            "handler": self.handler, "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "repair_record": self.repair_record, "created_at": self.created_at.isoformat() if self.created_at else None,
        }
