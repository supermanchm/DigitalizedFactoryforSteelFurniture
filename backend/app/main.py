from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta
from pathlib import Path

import subprocess
import sys

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_ROOT_DIR = _BACKEND_DIR.parent
load_dotenv(_ROOT_DIR / ".env")
load_dotenv(_BACKEND_DIR / ".env")

# 初始化日志系统（必须在其他模块导入之前）
from app.core.logging_config import get_logger, setup_logging  # noqa: E402
setup_logging()

logger = get_logger("main")

from app.core.database import async_session_factory, init_db, seed_demo_data  # noqa: E402
from app.core.llm_client import close_shared_http_client, init_shared_http_client  # noqa: E402
from app.modules.design.router import router as design_router  # noqa: E402
from app.modules.order.router import router as order_router  # noqa: E402
from app.modules.platform.router import router as platform_router  # noqa: E402
from app.modules.quotation.cleanup import cleanup_loop  # noqa: E402
from app.modules.quotation.router import router as quotation_router  # noqa: E402
from app.modules.production_plan.router import router as production_plan_router  # noqa: E402
from app.modules.production_report.router import router as production_report_router  # noqa: E402
from app.modules.equipment.router import router as equipment_router  # noqa: E402
from app.modules.maintenance.router import generate_due_tasks, router as maintenance_router  # noqa: E402
from app.modules.product.router import router as product_router  # noqa: E402
from app.modules.hardware.router import router as hardware_router  # noqa: E402


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("服务启动中")
    await init_shared_http_client()
    await init_db()
    # 演示数据仅在显式开启时填充；生产部署默认关闭，客户拿到的是空数据库 + 默认 admin。
    if os.getenv("SEED_DEMO_DATA", "false").lower() == "true":
        logger.info("启用演示数据填充")
        await seed_demo_data()

    # pytest + TestClient 与后台任务共享事件循环时，asyncpg 易出现 "another operation is in progress"
    _under_pytest = os.environ.get("UNDER_PYTEST", "").lower() in ("1", "true", "yes")
    cleanup_task: asyncio.Task | None = None
    maintenance_task: asyncio.Task | None = None
    agent_proc: subprocess.Popen | None = None
    if not _under_pytest:
        cleanup_task = asyncio.create_task(cleanup_loop())
        maintenance_task = asyncio.create_task(maintenance_generation_loop())
        # 启动本地 CAD 助手（WebSocket 端口 18080）
        try:
            agent_script = _BACKEND_DIR / "AgentService.py"
            agent_proc = subprocess.Popen(
                [sys.executable, str(agent_script)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            logger.info("AgentService 已启动（PID=%s，端口 18080）", agent_proc.pid)
        except Exception:
            logger.warning("AgentService 启动失败，CAD 助手不可用", exc_info=True)

    logger.info("服务启动完成")
    try:
        yield
    finally:
        if cleanup_task is not None:
            cleanup_task.cancel()
            with suppress(asyncio.CancelledError):
                await cleanup_task
        if maintenance_task is not None:
            maintenance_task.cancel()
            with suppress(asyncio.CancelledError):
                await maintenance_task
        if agent_proc is not None:
            agent_proc.terminate()
            try:
                agent_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                agent_proc.kill()
            logger.info("AgentService 已停止（PID=%s）", agent_proc.pid)
        await close_shared_http_client()
        logger.info("服务已关闭")


async def maintenance_generation_loop():
    """设备点检/保养任务自动生成循环。

    MVP 环境不依赖额外调度器：服务启动后先补生成当天应生成任务，之后每天 00:00
    左右再次扫描模板。生成逻辑自身幂等，重复执行不会产生重复任务。
    """
    while True:
        try:
            async with async_session_factory() as session:
                created = await generate_due_tasks(session)
                await session.commit()
                if created:
                    logger.info("设备维保任务自动生成完成：%s 条", created)
        except Exception as exc:
            logger.error("设备维保任务自动生成失败：%s", exc, exc_info=True)

        now = datetime.now()
        next_run = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        await asyncio.sleep(max((next_run - now).total_seconds(), 60))


app = FastAPI(
    title="行业化数字工厂",
    description="统一后端服务：平台基础能力 + AI智能设计 + 智能报价 + 智能下单",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)


def _parse_cors_origins() -> list[str]:
    frontend_url = os.getenv("FRONTEND_URL", "").strip()
    if frontend_url:
        return [frontend_url]

    raw = os.getenv("CORS_ORIGINS", "*").strip()
    if raw in ("", "*"):
        return ["*"]
    return [item.strip() for item in raw.split(",") if item.strip()]


app.add_middleware(
    CORSMiddleware,
    allow_origins=_parse_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

# 请求日志（logger 与路径映射须在纯 ASGI 日志中间件之前定义）
req_logger = get_logger("request")

_PATH_DESCRIPTIONS = {
    # 平台模块
    "POST /api/platform/auth/login": "用户登录",
    "GET /api/platform/me": "获取当前用户信息",
    "GET /api/platform/users": "查询用户列表",
    "POST /api/platform/users": "创建用户",
    "PUT /api/platform/users": "更新用户",
    "DELETE /api/platform/users": "删除用户",
    # 设计模块
    "GET /api/design/list": "查询设计记录列表",
    "POST /api/design/chat": "AI 智能设计对话",
    "GET /api/design/{record_id}": "查看设计记录详情",
    "DELETE /api/design/{record_id}": "删除设计记录",
    # 报价模块
    "GET /api/quotation/config": "获取报价配置",
    "GET /api/quotation/product-series": "查询产品系列",
    "POST /api/quotation/calculate": "计算报价",
    "GET /api/quotation/list": "查询报价列表",
    "GET /api/quotation/{quotation_id}": "查看报价详情",
    "DELETE /api/quotation/{quotation_id}": "删除报价",
    # 订单模块
    "GET /api/order/config": "获取订单配置",
    "POST /api/order/extract": "AI 解析订单",
    "POST /api/order/save": "创建订单",
    "GET /api/order/list": "查询订单列表",
    "GET /api/order/{order_id}": "查看订单详情",
    "DELETE /api/order/{order_id}": "删除订单",
    # 生产计划模块
    "GET /api/production_plan/config": "获取生产计划配置",
    "GET /api/production_plan/template": "下载导入模板",
    "POST /api/production_plan/import": "导入生产计划",
    "GET /api/production_plan/calendar": "查询计划日历",
    "PUT /api/production_plan/tasks/{id}/date": "修改任务日期",
    "GET /api/production_plan/plans": "查询计划列表",
    "GET /api/production_plan/plans/export": "导出计划列表",
    "GET /api/production_plan/plans/{id}": "查看计划详情",
    "GET /api/production_plan/order-progress": "订单排产进度",
    # 生产报工模块
    "GET /api/production_report/work-report/tasks": "查询报工任务",
    "POST /api/production_report/work-report/report": "提交报工",
    "GET /api/production_report/work-report/records": "查询报工记录",
    # 设备管理模块
    "GET /api/equipment/equipments": "查询设备档案",
    "POST /api/equipment/equipments": "新增设备",
    "GET /api/equipment/templates": "查询维保模板",
    # 维保任务执行模块
    "GET /api/maintenance/tasks": "查询维保任务",
    "POST /api/maintenance/tasks/generate": "生成维保任务",
    "GET /api/maintenance/work-orders": "查询维修工单",
    # 产品管理模块
    "GET /api/products/categories": "查询分类树",
    "POST /api/products/categories": "新增分类",
    "GET /api/products": "查询产品列表",
    "POST /api/products": "新增产品（含图纸上传）",
    "GET /api/products/{id}": "查看产品详情",
    "GET /api/products/{id}/step-file": "下载 .step 图纸文件",
    "DELETE /api/products/{id}": "删除产品",
    # 五金件库模块
    "GET /api/hardware/parts": "查询五金件列表",
    "GET /api/hardware/parts/search": "自然语言搜索五金件",
    "GET /api/hardware/categories": "获取五金件分类",
}


def _get_request_description(method: str, path: str) -> str:
    """根据请求方法和路径生成中文操作描述。"""
    key = f"{method} {path}"
    if desc := _PATH_DESCRIPTIONS.get(key):
        return desc

    for pattern, desc in _PATH_DESCRIPTIONS.items():
        p_method, p_path = pattern.split(" ", 1)
        if p_method == method:
            import re

            normalized = re.sub(r"/[a-f0-9-]+", "/{id}", path)
            if normalized == p_path:
                return desc

    return f"API 请求 {method} {path}"


class LogRequestsASGIMiddleware:
    """请求日志（纯 ASGI）。

    勿使用 ``@app.middleware("http")``：Starlette 会包装为 ``BaseHTTPMiddleware``，
    在内层路由与 asyncpg 并发时易触发 "another operation is in progress"（见 Starlette 文档）。
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "") or ""
        path_only = path.split("?", 1)[0]
        if path_only in ("/health", "/", "/docs", "/redoc", "/favicon.ico"):
            await self.app(scope, receive, send)
            return

        start_time = time.time()
        status_holder = {"code": 0}

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["code"] = int(message.get("status") or 0)
            await send(message)

        await self.app(scope, receive, send_wrapper)

        duration_ms = round((time.time() - start_time) * 1000, 1)
        code = status_holder["code"]
        level = logging.WARNING if code >= 500 else logging.INFO
        method = scope.get("method", "") or ""
        description = _get_request_description(method, path_only)
        details = {
            "method": method,
            "path": path,
            "status_code": code,
            "duration_ms": duration_ms,
        }
        if req_logger.isEnabledFor(level):
            req_logger.log(
                level,
                f"[{description}] 耗时 {duration_ms}ms，状态 {code}",
                extra={"details": details},
            )


app.add_middleware(LogRequestsASGIMiddleware)

# ========== 全局异常处理器：确保所有错误都返回JSON格式 ==========
from fastapi import HTTPException
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

DEBUG_MODE = os.getenv("DEBUG", "false").lower() == "true"

@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request, exc):
    """处理HTTP异常，确保返回JSON格式"""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "error": True},
    )

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc):
    """处理请求验证异常"""
    return JSONResponse(
        status_code=422,
        content={"detail": exc.errors(), "error": True},
    )

@app.exception_handler(Exception)
async def general_exception_handler(request, exc):
    """处理所有未捕获的异常"""
    details = {
        "method": request.method,
        "path": str(request.url.path),
        "exception_type": type(exc).__name__,
    }
    logger.error(
        "未捕获的异常: %s",
        str(exc),
        exc_info=True,
        extra={"details": details},
    )
    payload = {"detail": "服务器内部错误", "error": True}
    if DEBUG_MODE:
        payload["message"] = str(exc)
    return JSONResponse(
        status_code=500,
        content=payload,
    )

app.include_router(platform_router, prefix="/api/platform", tags=["平台基础"])
app.include_router(design_router, prefix="/api/design", tags=["AI智能设计"])
app.include_router(quotation_router, prefix="/api/quotation", tags=["智能报价"])
app.include_router(order_router, prefix="/api/order", tags=["智能下单"])
app.include_router(production_plan_router, prefix="/api/production_plan", tags=["生产计划"])
app.include_router(production_report_router, prefix="/api/production_report", tags=["生产报工"])
app.include_router(equipment_router, prefix="/api/equipment", tags=["设备管理"])
app.include_router(maintenance_router, prefix="/api/maintenance", tags=["维保任务执行"])
app.include_router(product_router, prefix="/api/products", tags=["产品管理"])
app.include_router(hardware_router, prefix="/api/hardware", tags=["五金件库"])


@app.get("/", tags=["健康检查"])
async def root():
    return RedirectResponse(url="/common/login.html")


@app.get("/health", tags=["健康检查"])
async def health():
    return {"status": "ok"}


# 静态文件 catch-all 路由：放在最后，确保 API 路由优先匹配。
# 行为与 nginx 一致：/foo/bar → foo/bar.html → foo/bar/index.html
_STATIC_DIR = _ROOT_DIR / "static"
_INDEX_PAGES = {"", "/"}


@app.get("/{path:path}", tags=["前端静态文件"])
async def serve_frontend(path: str, request: Request):
    # 跳过 API 路径（虽然路由顺序保证了不会到这里，但双重保险）
    if path.startswith("api/"):
        raise HTTPException(status_code=404, detail="Not Found")

    file_path = _STATIC_DIR / path
    # 1) 精确文件命中
    if file_path.is_file():
        return FileResponse(str(file_path))
    # 2) 补 .html 后缀（模拟 nginx try_files）
    html_path = _STATIC_DIR / (path + ".html")
    if html_path.is_file():
        return FileResponse(str(html_path))
    # 3) 目录 → index.html
    if file_path.is_dir():
        index = file_path / "index.html"
        if index.is_file():
            return FileResponse(str(index))
    # 4) 根路径
    if path in _INDEX_PAGES:
        login = _STATIC_DIR / "common" / "login.html"
        if login.is_file():
            return FileResponse(str(login))

    raise HTTPException(status_code=404, detail="Not Found")


if __name__ == "__main__":
    import uvicorn

    host = os.getenv("APP_HOST", "0.0.0.0")
    port = int(os.getenv("APP_PORT", "8000"))
    debug = os.getenv("DEBUG", "false").lower() == "true"

    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        reload=debug,
    )
