"""配置加载器：统一从 config.yaml 读取。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict

import yaml

APP_DIR = Path(__file__).resolve().parent.parent


def load_config(module_name: str | None = None) -> Dict[str, Any]:
    """加载统一配置。

    Args:
        module_name: 模块名称（design/order/quotation/platform）。
    """
    config = _load_config_from_file()
    if module_name:
        return config.get(module_name, {})
    return config


def _load_config_from_file() -> Dict[str, Any]:
    """从 config.yaml 加载配置并解析环境变量占位符。"""
    config_file = APP_DIR / "config.yaml"
    if not config_file.exists():
        raise FileNotFoundError(f"配置文件不存在: {config_file}")

    with open(config_file, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f) or {}

    return _resolve_all_env_placeholders(config)


def reload_config() -> Dict[str, Any]:
    """强制重新加载配置。"""
    return _load_config_from_file()


def _resolve_all_env_placeholders(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _resolve_all_env_placeholders(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve_all_env_placeholders(item) for item in obj]
    if isinstance(obj, str):
        return resolve_env_placeholder(obj)
    return obj


def get_config_value(config: Dict[str, Any], key_path: str, default: Any = None) -> Any:
    keys = key_path.split(".")
    current: Any = config
    for key in keys:
        if isinstance(current, dict) and key in current:
            current = current[key]
        else:
            return default
    return current


def resolve_env_placeholder(value: Any) -> Any:
    if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        return os.getenv(value[2:-1], "")
    return value
