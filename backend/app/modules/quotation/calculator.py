"""报价模块 - BOM 驱动的成本计算引擎。"""
from __future__ import annotations

from typing import Any, Dict, List

from app.core.logging_config import get_logger

logger = get_logger("calculator")


class BomCostCalculator:
    """基于 BOM 明细和费率配置计算综合成本。"""

    def __init__(self, config: Dict[str, Any] | None = None):
        self.config = config or {}

    def calculate(
        self,
        bom_items: List[Dict[str, Any]],
        quantity: int = 1,
        waste_rate: float | None = None,
        manufacture_rate: float | None = None,
        management_rate: float | None = None,
        profit_margin: float | None = None,
        tax_rate: float | None = None,
    ) -> Dict[str, Any]:
        """基于 BOM 明细计算综合成本。

        Args:
            bom_items: BOM 物料列表，每项包含 {name, spec, material, quantity, unit, unit_price, subtotal}
            quantity: 生产数量
            waste_rate: 损耗费率（默认从配置读取，默认 0.03）
            manufacture_rate: 制造费率（默认从配置读取，默认 0.25）
            management_rate: 管理费率（默认从配置读取，默认 0.10）
            profit_margin: 利润率（默认从配置读取，默认 0.20）
            tax_rate: 税率（默认从配置读取，默认 0.13）

        Returns:
            计算结果字典，包含各项成本明细和总价
        """
        quotation_config = self.config.get("quotation_config", {})

        if waste_rate is None:
            waste_rate = quotation_config.get("waste_rate", 0.03)
        if manufacture_rate is None:
            manufacture_rate = quotation_config.get("manufacture_rate", 0.25)
        if management_rate is None:
            management_rate = quotation_config.get("management_rate", 0.10)
        if profit_margin is None:
            profit_margin = quotation_config.get("profit_margin")
            if profit_margin is None:
                profit_margin = self.config.get("profit_margin", 0.20)
        if tax_rate is None:
            tax_rate = quotation_config.get("tax_rate", 0.13)

        material_cost = sum(float(item.get("subtotal", 0)) for item in bom_items) * quantity
        waste_cost = material_cost * waste_rate
        manufacture_cost = (material_cost + waste_cost) * manufacture_rate
        management_cost = (material_cost + waste_cost + manufacture_cost) * management_rate
        total_cost = material_cost + waste_cost + manufacture_cost + management_cost
        profit_amount = total_cost * profit_margin
        pre_tax_price = total_cost + profit_amount
        tax_amount = pre_tax_price * tax_rate
        total_amount = pre_tax_price + tax_amount
        unit_price = total_amount / quantity if quantity > 0 else 0

        result = {
            "bom_items": bom_items,
            "quantity": quantity,
            "material_cost": round(material_cost, 2),
            "waste_cost": round(waste_cost, 2),
            "manufacture_cost": round(manufacture_cost, 2),
            "management_cost": round(management_cost, 2),
            "total_cost": round(total_cost, 2),
            "profit": {
                "margin": profit_margin,
                "amount": round(profit_amount, 2),
            },
            "tax": {
                "rate": tax_rate,
                "amount": round(tax_amount, 2),
            },
            "total_amount": round(total_amount, 2),
            "unit_price": round(unit_price, 2),
            "waste_rate": waste_rate,
            "manufacture_rate": manufacture_rate,
            "management_rate": management_rate,
        }

        logger.info(
            "报价计算完成",
            extra={"details": {
                "quantity": quantity,
                "item_count": len(bom_items),
                "total_amount": round(total_amount, 2),
                "unit_price": round(unit_price, 2),
            }},
        )
        return result
