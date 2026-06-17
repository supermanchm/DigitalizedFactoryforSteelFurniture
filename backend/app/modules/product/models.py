"""产品管理模块 - 数据模型（schema=products）。"""
from sqlalchemy import ARRAY, Column, DateTime, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.dialects.postgresql import JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.database import Base

SCHEMA = "products"


class ProductCategory(Base):
    """产品分类表（自引用树形结构）。"""

    __tablename__ = "product_categories"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键 ID")
    name = Column(String(100), nullable=False, comment="分类名称")
    parent_id = Column(Integer, ForeignKey(f"{SCHEMA}.product_categories.id", ondelete="SET NULL"), comment="父分类 ID")
    sort_order = Column(Integer, default=0, comment="排序权重")

    children = relationship("ProductCategory", backref="parent", remote_side="ProductCategory.id", lazy="selectin")

    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")

    def to_dict(self):
        return {
            "id": str(self.id),
            "name": self.name,
            "parent_id": str(self.parent_id) if self.parent_id else None,
            "sort_order": self.sort_order,
            "children": [],
            "count": 0,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class Product(Base):
    """产品表。"""

    __tablename__ = "products"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键 ID")
    name = Column(String(200), nullable=False, comment="产品名称")
    category_id = Column(Integer, ForeignKey(f"{SCHEMA}.product_categories.id", ondelete="SET NULL"), comment="所属分类 ID")
    material = Column(String(100), default="", comment="规格/材质")
    version = Column(String(50), default="v1.0", comment="版本号")
    step_file_data = Column(LargeBinary, comment=".step 图纸二进制数据")
    step_file_name = Column(String(255), default="", comment=".step 原始文件名")
    thumbnail_data = Column(LargeBinary, comment="PNG 缩略图二进制数据")
    glb_file_data = Column(LargeBinary, comment=".glb 3D 模型二进制数据")
    drawing_data = Column(LargeBinary, comment="2D 工程图 PNG 二进制数据")
    status = Column(String(20), default="active", comment="状态：active/archived")
    exploded_glb_data = Column(LargeBinary, comment="3D 爆炸图 GLB 二进制数据")
    exploded_drawing_data = Column(LargeBinary, comment="2D 爆炸图 PNG 二进制数据")
    explosion_config = Column(JSON, comment="爆炸视图配置参数 JSON")

    category = relationship("ProductCategory", backref="products", lazy="selectin")

    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now(), comment="更新时间")

    def to_dict(self, include_file_data=False):
        result = {
            "id": str(self.id),
            "name": self.name,
            "category": str(self.category_id) if self.category_id else "",
            "category_id": str(self.category_id) if self.category_id else "",
            "material": self.material or "",
            "version": self.version or "v1.0",
            "file": self.step_file_name or "",
            "step_file_name": self.step_file_name or "",
            "has_step_file": bool(self.step_file_data),
            "has_thumbnail": bool(self.thumbnail_data),
            "has_glb": bool(self.glb_file_data),
            "has_drawing": bool(self.drawing_data),
            "status": self.status or "active",
            "has_exploded_glb": bool(self.exploded_glb_data),
            "has_exploded_drawing": bool(self.exploded_drawing_data),
            "explosion_config": self.explosion_config,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        return result


# ============================================================
# BOM 结构
# ============================================================

class BomItem(Base):
    """产品 BOM 物料清单（树形结构）。"""

    __tablename__ = "boms"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键 ID")
    product_id = Column(Integer, ForeignKey(f"{SCHEMA}.products.id", ondelete="CASCADE"), nullable=False, comment="所属产品")
    parent_id = Column(Integer, ForeignKey(f"{SCHEMA}.boms.id", ondelete="CASCADE"), comment="父节点 ID")
    part_no = Column(String(100), nullable=False, comment="件号")
    name = Column(String(200), nullable=False, comment="名称")
    qty = Column(Integer, default=1, comment="数量")
    unit = Column(String(20), default="件", comment="单位")
    material = Column(String(100), default="", comment="材质")
    spec = Column(String(200), default="", comment="规格")
    source = Column(String(20), default="make", comment="来源：make=自制 / buy=外购")
    sort_order = Column(Integer, default=0, comment="排序权重")
    thumbnail_data = Column(LargeBinary, comment="零件缩略图 PNG")
    glb_file_data = Column(LargeBinary, comment="零件 GLB 3D 模型")
    drawing_data = Column(LargeBinary, comment="零件 2D 工程图 PNG")

    children = relationship("BomItem", backref="parent", remote_side="BomItem.id", lazy="selectin")

    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")

    def to_dict(self):
        return {
            "id": str(self.id),
            "product_id": str(self.product_id),
            "parent_id": str(self.parent_id) if self.parent_id else None,
            "part_no": self.part_no,
            "name": self.name,
            "qty": self.qty,
            "unit": self.unit,
            "material": self.material or "",
            "spec": self.spec or "",
            "source": self.source or "make",
            "sort_order": self.sort_order,
            "has_thumbnail": bool(self.thumbnail_data),
            "has_glb": bool(self.glb_file_data),
            "has_drawing": bool(self.drawing_data),
            "children": [],
        }


# ============================================================
# 工艺路线
# ============================================================

class ProcessStep(Base):
    """产品工艺路线 - 工序步骤。"""

    __tablename__ = "process_steps"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键 ID")
    product_id = Column(Integer, ForeignKey(f"{SCHEMA}.products.id", ondelete="CASCADE"), nullable=False, comment="所属产品")
    seq = Column(String(10), nullable=False, comment="工序序号")
    name = Column(String(100), nullable=False, comment="工序名称")
    equip = Column(String(200), default="", comment="使用设备")
    time_est = Column(String(50), default="", comment="预估工时")
    status = Column(String(20), default="pending", comment="状态：done/active/pending")
    context = Column(String(30), default="", comment="业务场景：npi(试产追踪) / baseline(量产基线)")
    sop_text = Column(Text, default="", comment="SOP 作业指导文本")
    sop_images = Column(ARRAY(String), default=[], comment="SOP 图片路径数组")
    sop_file = Column(String(500), default="", comment="SOP 作业指导书文件 URL")

    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")

    def to_dict(self):
        return {
            "id": str(self.id),
            "product_id": str(self.product_id),
            "seq": self.seq,
            "name": self.name,
            "equip": self.equip or "",
            "time": self.time_est or "",
            "status": self.status or "pending",
            "context": self.context or "",
            "sop_text": self.sop_text or "",
            "sop_images": self.sop_images or [],
            "sop_file": self.sop_file or "",
        }


# ============================================================
# 质量标准
# ============================================================

class QualityInspection(Base):
    """产品质量检验项。"""

    __tablename__ = "quality_inspections"
    __table_args__ = {"schema": SCHEMA}

    id = Column(Integer, primary_key=True, autoincrement=True, comment="主键 ID")
    product_id = Column(Integer, ForeignKey(f"{SCHEMA}.products.id", ondelete="CASCADE"), nullable=False, comment="所属产品")
    name = Column(String(100), nullable=False, comment="检验项名称")
    tool = Column(String(200), default="", comment="检验工具")
    standard = Column(String(200), default="", comment="标准号")
    description = Column(Text, default="", comment="检验说明")
    upper_limit = Column(String(50), default="", comment="上偏差")
    lower_limit = Column(String(50), default="", comment="下偏差")
    unit = Column(String(20), default="mm", comment="单位")
    measure_image = Column(String(500), default="", comment="测点指示图 URL")
    ok_image = Column(String(500), default="", comment="合格状态图片 URL")
    ng_image = Column(String(500), default="", comment="不合格状态图片 URL")
    sort_order = Column(Integer, default=0, comment="排序权重")

    created_at = Column(DateTime, server_default=func.now(), comment="创建时间")

    def to_dict(self):
        return {
            "id": str(self.id),
            "product_id": str(self.product_id),
            "name": self.name,
            "tool": self.tool or "",
            "standard": self.standard or "",
            "description": self.description or "",
            "upperLimit": self.upper_limit or "",
            "lowerLimit": self.lower_limit or "",
            "unit": self.unit or "mm",
            "measureImage": self.measure_image or "",
            "okImage": self.ok_image or "",
            "ngImage": self.ng_image or "",
        }
