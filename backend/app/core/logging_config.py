"""日志系统配置。

格式：时间 [级别] [模块] 消息 {"key": "value", ...}
- 前半部分人眼可读，描述发生了什么
- 花括号内 JSON 格式细节，便于日志分析工具解析
"""
from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path


class JsonDetailFormatter(logging.Formatter):
    """日志格式化器：人可读文本 + JSON 细节。

    调用方式：
        logger.info("AI参数提取完成", extra={"details": {"latency_ms": 2300, "model": "qwen-turbo"}})
    输出：
        2026-04-30 14:30:01 [INFO] [design] AI参数提取完成 {"latency_ms": 2300, "model": "qwen-turbo"}
    """

    def format(self, record: logging.LogRecord) -> str:
        # 时间戳
        timestamp = datetime.fromtimestamp(record.created).strftime("%Y-%m-%d %H:%M:%S")

        # 级别
        level = record.levelname

        # 模块名（取最后一段）
        module = record.name.split(".")[-1]

        # 消息
        message = record.getMessage()

        # JSON 细节
        details = getattr(record, "details", None)
        if details:
            try:
                details_str = json.dumps(details, ensure_ascii=False, default=str)
            except (TypeError, ValueError):
                details_str = str(details)
            return f"{timestamp} [{level}] [{module}] {message} {details_str}"

        return f"{timestamp} [{level}] [{module}] {message}"


# ---------------------------------------------------------------------------
# 日志目录
# ---------------------------------------------------------------------------

LOG_DIR = Path(__file__).resolve().parent.parent.parent.parent / "logs"
LOG_DIR.mkdir(exist_ok=True)


def get_log_level() -> str:
    """从环境变量读取日志级别，默认 INFO。"""
    return os.getenv("LOG_LEVEL", "INFO").upper()


def setup_logging() -> None:
    """配置全局日志：控制台 + 文件（按天轮转，保留 30 天）。"""
    log_level = get_log_level()
    formatter = JsonDetailFormatter()

    # 根 logger：只输出 WARNING 及以上，避免 uvicorn 内部日志刷屏
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.WARNING)

    # app logger：我们的应用日志
    app_logger = logging.getLogger("app")
    app_logger.setLevel(getattr(logging, log_level, logging.INFO))
    app_logger.propagate = False  # 不传播到根 logger

    # 控制台 handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(getattr(logging, log_level, logging.INFO))
    console_handler.setFormatter(formatter)
    app_logger.addHandler(console_handler)

    # 文件 handler（按天轮转，保留 30 天）
    file_handler = TimedRotatingFileHandler(
        str(LOG_DIR / "app.log"),
        when="midnight",
        interval=1,
        backupCount=30,
        encoding="utf-8",
    )
    file_handler.setLevel(getattr(logging, log_level, logging.INFO))
    file_handler.setFormatter(formatter)
    file_handler.namer = lambda name: name + ".log"  # 轮转文件命名
    file_handler.rotator = lambda src, dst: os.rename(src, dst)
    app_logger.addHandler(file_handler)


def get_logger(name: str) -> logging.Logger:
    """获取子 logger，名称格式为 app.{name}。

    用法：
        logger = get_logger("design")
        logger.info("参数提取完成", extra={"details": {"latency_ms": 2300}})
    """
    return logging.getLogger(f"app.{name}")
