"""报价模块：从 config.yaml 读取的费率默认值（库中无系列行时使用）。"""
from __future__ import annotations

from typing import Any, Dict

from app.core.config import load_config

MODULE_NAME = "quotation"


def yaml_rate_defaults() -> Dict[str, Any]:
    """与 _get_effective_rates、计算器兜底、GET /config 使用同一套读法。"""
    config = load_config(MODULE_NAME)
    qc = config.get("quotation_config", {}) or {}
    profit = qc.get("profit_margin")
    if profit is None:
        profit = config.get("profit_margin", 0.20)
    return {
        "waste_rate": qc.get("waste_rate", 0.03),
        "manufacture_rate": qc.get("manufacture_rate", 0.25),
        "management_rate": qc.get("management_rate", 0.10),
        "profit_margin": float(profit),
        "tax_rate": qc.get("tax_rate", 0.13),
        "validity_days": qc.get("validity_days", 30),
    }
