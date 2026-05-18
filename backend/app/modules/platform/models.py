"""平台基础能力 - 数据模型（schema=platform）。

用户账号与菜单权限管理。
每个用户直接存储 menu_permissions JSON，无需角色概念。
"""
from sqlalchemy import Column, DateTime, Integer, JSON, String, Text
from sqlalchemy.sql import func

from app.core.database import Base

SCHEMA = "platform"


class User(Base):
    """用户账号。"""

    __tablename__ = "users"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键 ID")
    username = Column(String(100), unique=True, nullable=False, comment="登录名")
    display_name = Column(String(200), comment="显示名")
    password_hash = Column(String(255), comment="密码哈希")
    menu_permissions = Column(JSON, comment="菜单权限配置（JSON 对象）")
    email = Column(String(200), comment="邮箱")
    phone = Column(String(50), comment="手机号")
    department = Column(String(100), comment="部门")
    team = Column(String(50), comment="班组")
    job_title = Column(String(100), comment="岗位")
    remark = Column(Text, comment="备注")
    status = Column(String(20), default="active", comment="状态：active/disabled")
    last_login_at = Column(DateTime, comment="最后登录时间")

    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")
