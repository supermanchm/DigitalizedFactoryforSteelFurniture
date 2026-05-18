"""BOM 文件解析器 - 支持 txt/csv/xlsx/xls 格式。"""
from __future__ import annotations

import csv
import io
from typing import Any, Dict, List

import xlrd
from openpyxl import load_workbook

from app.core.logging_config import get_logger

logger = get_logger("bom_parser")


class BomItem:
    """BOM 物料条目。"""

    __slots__ = ("name", "spec", "material", "quantity", "unit")

    def __init__(self, name: str = "", spec: str = "", material: str = "",
                 quantity: float = 0.0, unit: str = "件"):
        self.name = name
        self.spec = spec
        self.material = material
        self.quantity = quantity
        self.unit = unit

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "spec": self.spec,
            "material": self.material,
            "quantity": self.quantity,
            "unit": self.unit,
        }


class BomParser:
    """BOM 文件解析器。"""

    _KNOWN_UNITS = frozenset({
        "个", "件", "套", "张", "块", "根", "片", "条", "只", "把", "副",
        "kg", "KG", "千克", "公斤", "g", "克",
        "m", "米", "mm", "cm",
    })

    def _looks_like_unit(self, value: str) -> bool:
        """判断第 4 列是单位还是材质（兼容两种 4 列管道格式）。"""
        s = (value or "").strip()
        if not s:
            return False
        if s in self._KNOWN_UNITS:
            return True
        if len(s) <= 4 and s.isascii() and s.replace(".", "").isalpha():
            return s.lower() in {"kg", "g", "m", "mm", "cm", "pc", "pcs"}
        return False

    def parse(self, content: bytes, filename: str) -> List[BomItem]:
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

        parsers = {
            "txt": self._parse_txt,
            "csv": self._parse_csv,
            "xlsx": self._parse_xlsx,
            "xls": self._parse_xls,
        }

        parser = parsers.get(ext)
        if not parser:
            raise ValueError(f"不支持的文件格式: .{ext}，支持 txt/csv/xlsx/xls")

        items = parser(content, filename)
        logger.info(
            "BOM 解析完成",
            extra={"details": {"filename": filename, "format": ext, "item_count": len(items)}},
        )
        return items

    def _infer_unit(self, name: str) -> str:
        """根据物料名称推断单位。"""
        if "涂料" in name:
            return "kg"
        if "护角" in name:
            return "套"
        return "个"

    def _parse_txt(self, content: bytes, filename: str) -> List[BomItem]:
        text = content.decode("utf-8", errors="replace")
        items: List[BomItem] = []

        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("/") or line.startswith("BOM") or line.startswith("总计") or line.startswith("="):
                continue

            if "|" in line:
                parts = [p.strip() for p in line.split("|")]
                if len(parts) >= 3:
                    name = parts[0]
                    if name.startswith(("【", "[")):
                        continue
                    spec = parts[1] if len(parts) > 1 else "-"
                    # 4 列：名称 | 规格 | 数量 | 单位 或 名称 | 规格 | 数量 | 材质
                    # 3 列：名称 | 规格 | 数量（单位按名称推断）
                    qty_str = parts[2]
                    col4 = parts[3] if len(parts) >= 4 else ""
                    material = ""
                    unit = ""
                    if col4:
                        if self._looks_like_unit(col4):
                            unit = col4
                        else:
                            material = col4
                    import re
                    qty_match = re.search(r"(\d+(?:\.\d+)?)", qty_str)
                    qty = float(qty_match.group(1)) if qty_match else 0.0
                    if not unit:
                        unit = self._infer_unit(name)
                    items.append(BomItem(name=name, spec=spec, material=material, quantity=qty, unit=unit))

        return items

    def _parse_csv(self, content: bytes, filename: str) -> List[BomItem]:
        text = content.decode("utf-8", errors="replace")
        reader = csv.reader(io.StringIO(text))
        items: List[BomItem] = []
        header = None

        for row in reader:
            if not row or all(cell.strip() == "" for cell in row):
                continue

            if header is None:
                header = [self._normalize_col(c) for c in row]
                continue

            item = self._row_to_item(header, row)
            if item:
                items.append(item)

        return items

    def _parse_xlsx(self, content: bytes, filename: str) -> List[BomItem]:
        wb = load_workbook(filename=io.BytesIO(content), read_only=True)
        ws = wb.active
        items: List[BomItem] = []
        header = None

        for row in ws.iter_rows(values_only=True):
            if not row or all(cell is None or str(cell).strip() == "" for cell in row):
                continue

            if header is None:
                header = [self._normalize_col(str(c) if c else "") for c in row]
                continue

            row_str = [str(c) if c is not None else "" for c in row]
            item = self._row_to_item(header, row_str)
            if item:
                items.append(item)

        wb.close()
        return items

    def _parse_xls(self, content: bytes, filename: str) -> List[BomItem]:
        book = xlrd.open_workbook(file_contents=content)
        sheet = book.sheet_by_index(0)
        items: List[BomItem] = []
        header = None

        for row_idx in range(sheet.nrows):
            row = sheet.row_values(row_idx)
            if not row or all(str(cell).strip() == "" for cell in row):
                continue

            if header is None:
                header = [self._normalize_col(str(c)) for c in row]
                continue

            row_str = [str(c) for c in row]
            item = self._row_to_item(header, row_str)
            if item:
                items.append(item)

        return items

    def _normalize_col(self, col: str) -> str:
        mapping = {
            "物料名称": "name", "零件名称": "name", "名称": "name", "item_name": "name",
            "规格": "spec", "规格尺寸": "spec", "spec": "spec",
            "材质": "material", "材质/材料": "material", "material": "material",
            "数量": "quantity", "qty": "quantity", "quantity": "quantity",
            "单位": "unit", "unit": "unit",
        }
        return mapping.get(col.strip(), col.strip().lower())

    def _row_to_item(self, header: List[str], row: List[str]) -> BomItem | None:
        row_map = {}
        for i, h in enumerate(header):
            if i < len(row):
                row_map[h] = row[i].strip() if row[i] else ""

        name = row_map.get("name", "")
        if not name:
            return None

        spec = row_map.get("spec", "")
        material = row_map.get("material", "")
        qty_str = row_map.get("quantity", "0")
        unit = row_map.get("unit", "个")

        try:
            qty = float(qty_str)
        except (ValueError, TypeError):
            qty = 0.0

        if not material and spec:
            material = spec

        return BomItem(name=name, spec=spec, material=material, quantity=qty, unit=unit)
