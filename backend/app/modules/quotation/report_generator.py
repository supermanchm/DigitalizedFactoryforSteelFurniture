"""报价模块 - 报表生成与 Excel 导出。"""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

# 报表目录固定为项目根目录下的 uploads/quotation_reports
_UPLOADS_DIR = Path(__file__).resolve().parent.parent.parent.parent / "uploads" / "quotation_reports"


class ReportGenerator:
    """报价报表生成器 - 生成审批表和成本锁定表。"""

    def __init__(self, output_dir: str | None = None):
        self.output_dir = output_dir or str(_UPLOADS_DIR)
        os.makedirs(self.output_dir, exist_ok=True)

    def generate_approval_report(
        self,
        quotation_no: str,
        bom_name: str,
        quantity: int,
        calculation: Dict[str, Any],
        bom_items: list,
    ) -> Dict[str, Any]:
        """生成报价审批表。

        Returns:
            {report_data: dict, file_path: str}
        """
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        report_data = {
            "title": "报价审批表",
            "basic_info": {
                "报价单号": quotation_no,
                "BOM名称": bom_name,
                "报价日期": now,
                "生产数量": f"{quantity} 件",
            },
            "cost_details": [
                ("材料成本", calculation["material_cost"]),
                (f"损耗成本 ({calculation['waste_rate'] * 100:.1f}%)", calculation["waste_cost"]),
                (f"制造成本 ({calculation['manufacture_rate'] * 100:.1f}%)", calculation["manufacture_cost"]),
                (f"管理成本 ({calculation['management_rate'] * 100:.1f}%)", calculation["management_cost"]),
                ("总成本", calculation["total_cost"]),
            ],
            "price_composition": [
                ("总成本", calculation["total_cost"]),
                (f"利润 ({calculation['profit']['margin'] * 100:.1f}%)", calculation["profit"]["amount"]),
                ("税前价格", round(calculation["total_cost"] + calculation["profit"]["amount"], 2)),
                (f"增值税 ({calculation['tax']['rate'] * 100:.1f}%)", calculation["tax"]["amount"]),
                ("含税单价", calculation["unit_price"]),
            ],
            "total_price": calculation["total_amount"],
        }

        file_path = self._export_approval_excel(report_data, bom_items, quotation_no)
        return {"report_data": report_data, "file_path": file_path}

    def generate_cost_lock_report(
        self,
        quotation_no: str,
        bom_name: str,
        quantity: int,
        calculation: Dict[str, Any],
        bom_items: list,
    ) -> Dict[str, Any]:
        """生成成本锁定表。

        Returns:
            {report_data: dict, file_path: str}
        """
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        lock_cost = calculation["material_cost"] + calculation["waste_cost"] + calculation["manufacture_cost"]
        total_cost = calculation["total_cost"]

        cost_lock_items = []
        for item in bom_items:
            cost_lock_items.append({
                "物料名称": item.get("name", "-"),
                "规格": item.get("spec", "-"),
                "单位": item.get("unit", "-"),
                "用量": item.get("quantity", 0),
                "单价": float(item.get("unit_price", 0)),
                "小计": float(item.get("subtotal", 0)),
            })

        report_data = {
            "title": "成本锁定表",
            "basic_info": {
                "报价单号": quotation_no,
                "BOM名称": bom_name,
                "锁定日期": now,
                "生产数量": f"{quantity} 件",
            },
            "locked_costs": [
                ("材料成本", calculation["material_cost"],
                 f"{(calculation['material_cost'] / total_cost * 100):.1f}%" if total_cost > 0 else "-"),
                ("损耗成本", calculation["waste_cost"],
                 f"{(calculation['waste_cost'] / total_cost * 100):.1f}%" if total_cost > 0 else "-"),
                ("制造成本", calculation["manufacture_cost"],
                 f"{(calculation['manufacture_cost'] / total_cost * 100):.1f}%" if total_cost > 0 else "-"),
                ("锁定成本合计", lock_cost, "-"),
            ],
            "bom_details": cost_lock_items,
            "unit_lock_cost": round(lock_cost / quantity, 2) if quantity > 0 else 0,
        }

        file_path = self._export_cost_lock_excel(report_data, quotation_no)
        return {"report_data": report_data, "file_path": file_path}

    def _get_common_styles(self):
        thin_border = Border(
            left=Side(style="thin"),
            right=Side(style="thin"),
            top=Side(style="thin"),
            bottom=Side(style="thin"),
        )
        header_font = Font(bold=True, size=12)
        header_fill = PatternFill(start_color="E8F4FD", end_color="D0E8FF", fill_type="solid")
        title_font = Font(bold=True, size=16)
        center_align = Alignment(horizontal="center", vertical="center")
        return thin_border, header_font, header_fill, title_font, center_align

    def _export_approval_excel(
        self, report_data: Dict, bom_items: list, quotation_no: str
    ) -> str:
        wb = Workbook()
        ws = wb.active
        ws.title = "报价审批表"

        thin_border, header_font, header_fill, title_font, center_align = self._get_common_styles()

        row = 1
        ws.merge_cells(f"A1:F1")
        title_cell = ws.cell(row=row, column=1, value=report_data["title"])
        title_cell.font = title_font
        title_cell.alignment = Alignment(horizontal="center")
        row += 2

        ws.merge_cells(f"A{row}:B{row}")
        ws.cell(row=row, column=1, value="基本信息").font = Font(bold=True, size=13)
        row += 1

        for key, value in report_data["basic_info"].items():
            ws.cell(row=row, column=1, value=key).border = thin_border
            ws.cell(row=row, column=2, value=value).border = thin_border
            row += 1

        row += 1
        ws.merge_cells(f"A{row}:B{row}")
        ws.cell(row=row, column=1, value="成本明细").font = Font(bold=True, size=13)
        row += 1

        for item in report_data["cost_details"]:
            ws.cell(row=row, column=1, value=item[0]).border = thin_border
            cell = ws.cell(row=row, column=2, value=f"¥{item[1]:.2f}")
            cell.border = thin_border
            cell.alignment = Alignment(horizontal="right")
            if item[0] == "总成本":
                cell.font = Font(bold=True)
            row += 1

        row += 1
        ws.merge_cells(f"A{row}:B{row}")
        ws.cell(row=row, column=1, value="价格构成").font = Font(bold=True, size=13)
        row += 1

        for item in report_data["price_composition"]:
            ws.cell(row=row, column=1, value=item[0]).border = thin_border
            cell = ws.cell(row=row, column=2, value=f"¥{item[1]:.2f}")
            cell.border = thin_border
            cell.alignment = Alignment(horizontal="right")
            if item[0] == "含税单价":
                cell.font = Font(bold=True)
            row += 1

        row += 1
        ws.merge_cells(f"A{row}:B{row}")
        ws.cell(row=row, column=1, value=f"批量总价: ¥{report_data['total_price']:.2f}")
        ws.cell(row=row, column=1).font = Font(bold=True, size=14)

        for col in range(1, 3):
            ws.column_dimensions[get_column_letter(col)].width = 30

        filename = f"报价审批表_{quotation_no}.xlsx"
        filepath = os.path.join(self.output_dir, filename)
        wb.save(filepath)
        return filepath

    def _export_cost_lock_excel(
        self, report_data: Dict, quotation_no: str
    ) -> str:
        wb = Workbook()
        ws = wb.active
        ws.title = "成本锁定表"

        thin_border, header_font, header_fill, title_font, center_align = self._get_common_styles()

        row = 1
        ws.merge_cells(f"A1:E1")
        title_cell = ws.cell(row=row, column=1, value=report_data["title"])
        title_cell.font = title_font
        title_cell.alignment = Alignment(horizontal="center")
        row += 2

        ws.merge_cells(f"A{row}:B{row}")
        ws.cell(row=row, column=1, value="基本信息").font = Font(bold=True, size=13)
        row += 1

        for key, value in report_data["basic_info"].items():
            ws.cell(row=row, column=1, value=key).border = thin_border
            ws.cell(row=row, column=2, value=value).border = thin_border
            row += 1

        row += 1
        ws.merge_cells(f"A{row}:C{row}")
        ws.cell(row=row, column=1, value="锁定成本").font = Font(bold=True, size=13)
        row += 1

        headers = ["成本项目", "金额 (元)", "占比"]
        for col, h in enumerate(headers, 1):
            cell = ws.cell(row=row, column=col, value=h)
            cell.font = header_font
            cell.fill = header_fill
            cell.border = thin_border
            cell.alignment = center_align
        row += 1

        for item in report_data["locked_costs"]:
            ws.cell(row=row, column=1, value=item[0]).border = thin_border
            cell = ws.cell(row=row, column=2, value=f"¥{item[1]:.2f}")
            cell.border = thin_border
            cell.alignment = Alignment(horizontal="right")
            ws.cell(row=row, column=3, value=item[2]).border = thin_border
            if item[0] == "锁定成本合计":
                ws.cell(row=row, column=1).font = Font(bold=True)
                cell.font = Font(bold=True)
                ws.cell(row=row, column=3).font = Font(bold=True)
            row += 1

        row += 1
        ws.merge_cells(f"A{row}:E{row}")
        ws.cell(row=row, column=1, value="BOM 物料明细").font = Font(bold=True, size=13)
        row += 1

        bom_headers = ["物料名称", "规格", "单位", "用量", "单价", "小计"]
        for col, h in enumerate(bom_headers, 1):
            cell = ws.cell(row=row, column=col, value=h)
            cell.font = header_font
            cell.fill = header_fill
            cell.border = thin_border
            cell.alignment = center_align
        row += 1

        for item in report_data["bom_details"]:
            ws.cell(row=row, column=1, value=item["物料名称"]).border = thin_border
            ws.cell(row=row, column=2, value=item["规格"]).border = thin_border
            ws.cell(row=row, column=3, value=item["单位"]).border = thin_border
            ws.cell(row=row, column=4, value=item["用量"]).border = thin_border
            cell = ws.cell(row=row, column=5, value=f"¥{item['单价']:.2f}")
            cell.border = thin_border
            cell.alignment = Alignment(horizontal="right")
            cell = ws.cell(row=row, column=6, value=f"¥{item['小计']:.2f}")
            cell.border = thin_border
            cell.alignment = Alignment(horizontal="right")
            row += 1

        row += 1
        ws.merge_cells(f"A{row}:E{row}")
        ws.cell(row=row, column=1, value=f"单件锁定成本: ¥{report_data['unit_lock_cost']:.2f}")
        ws.cell(row=row, column=1).font = Font(bold=True, size=13)

        for col in range(1, 7):
            ws.column_dimensions[get_column_letter(col)].width = 20

        filename = f"成本锁定表_{quotation_no}.xlsx"
        filepath = os.path.join(self.output_dir, filename)
        wb.save(filepath)
        return filepath
