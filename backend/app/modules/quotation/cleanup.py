"""报价 Excel 报表过期清理。

删除超过 ``QUOTATION_REPORT_RETENTION_DAYS`` 天的：
- ``cost_locks`` 记录及其磁盘文件（按 ``created_at``）
- 报价单上的审批表文件（按文件 mtime），并清空 ``approval_report_path`` / ``approval_report_data``

由 ``app.main.lifespan`` 启动后台协程；进程退出时取消。
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta

from sqlalchemy import inspect, select

from app.core.database import async_session_factory
from app.modules.quotation.models import CostLock, Quotation

logger = logging.getLogger("app.quotation.cleanup")

_FIRST_RUN_DELAY_SECONDS = 30
_LOOP_INTERVAL_SECONDS = 24 * 60 * 60


def _retention_days() -> int:
    try:
        return int(os.getenv("QUOTATION_REPORT_RETENTION_DAYS", "90"))
    except ValueError:
        return 90


def _cutoff_utc() -> datetime:
    return datetime.utcnow()


async def cleanup_expired_reports() -> None:
    retention_days = _retention_days()
    if retention_days <= 0:
        return

    # 检查表是否存在，避免首次启动时表未创建就报错
    async with async_session_factory() as session:
        def _check_tables(conn):
            insp = inspect(conn)
            return insp.has_table("cost_locks", schema="quotation") and insp.has_table("quotations", schema="quotation")
        tables_exist = await session.run_sync(_check_tables)
        if not tables_exist:
            logger.debug("报价报表清理跳过：quotation 表未创建")
            return

        cutoff = _cutoff_utc() - timedelta(days=retention_days)
        cutoff_ts = cutoff.timestamp()

        deleted_files = 0
        deleted_cost_locks = 0
        cleared_approvals = 0

        # 1) 成本锁定：按锁定时间过期
        cl_result = await session.execute(select(CostLock).where(CostLock.created_at < cutoff))
        for lock in cl_result.scalars().all():
            if lock.file_path and os.path.isfile(lock.file_path):
                try:
                    os.remove(lock.file_path)
                    deleted_files += 1
                except OSError as exc:
                    logger.warning(
                        "删除成本锁定文件失败",
                        extra={"details": {"path": lock.file_path, "error": str(exc)}},
                    )
            await session.delete(lock)
            deleted_cost_locks += 1

        # 2) 报价审批表：无单独时间戳，按文件修改时间判断
        q_result = await session.execute(
            select(Quotation).where(Quotation.approval_report_path.is_not(None))
        )
        for q in q_result.scalars().all():
            path = q.approval_report_path
            if not path or not os.path.isfile(path):
                continue
            try:
                if os.path.getmtime(path) >= cutoff_ts:
                    continue
                os.remove(path)
                deleted_files += 1
            except OSError as exc:
                logger.warning(
                    "处理审批表文件失败",
                    extra={"details": {"path": path, "error": str(exc)}},
                )
                continue
            q.approval_report_path = None
            q.approval_report_data = None
            cleared_approvals += 1

        await session.commit()

    if deleted_cost_locks or cleared_approvals:
        logger.info(
            "报价报表清理完成",
            extra={
                "details": {
                    "retention_days": retention_days,
                    "deleted_cost_lock_rows": deleted_cost_locks,
                    "cleared_approval_quotations": cleared_approvals,
                    "deleted_files": deleted_files,
                }
            },
        )


async def cleanup_loop() -> None:
    try:
        await asyncio.sleep(_FIRST_RUN_DELAY_SECONDS)
        while True:
            try:
                await cleanup_expired_reports()
            except Exception as e:
                # 表不存在或数据库未就绪时静默跳过，不污染日志
                if "does not exist" in str(e).lower() or "relation" in str(e).lower():
                    logger.debug("报价报表清理跳过（表未就绪）: %s", e)
                else:
                    logger.exception("报价报表清理任务异常")
            await asyncio.sleep(_LOOP_INTERVAL_SECONDS)
    except asyncio.CancelledError:
        logger.info("报价报表清理任务已取消")
        raise
