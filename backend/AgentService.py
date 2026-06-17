#!/usr/bin/env python3
"""
Local tray agent — WebSocket server on ws://127.0.0.1:18080
Receives CAD commands from the dashboard frontend and executes them locally.
"""
import asyncio
import json
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import websockets
import httpx

for _name in ("websockets", "websockets.server", "websockets.client"):
    logging.getLogger(_name).setLevel(logging.CRITICAL)

WS_HOST = "0.0.0.0"
WS_PORT = 18080
_env_dir = os.getenv("AGENT_DOWNLOADS_DIR", "")
DOWNLOADS_DIR = Path(_env_dir) if _env_dir else (
    Path("/tmp/weiyun-cad") if os.path.exists("/.dockerenv") else Path.home() / "Downloads" / "weiyun-cad"
)


async def download_file(file_url: str, file_name: str) -> Path:
    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    dest = DOWNLOADS_DIR / file_name
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.get(file_url)
        resp.raise_for_status()
        dest.write_bytes(resp.content)
    return dest


_IN_DOCKER = os.path.exists("/.dockerenv")


def launch_freecad(file_path: Path) -> None:
    """Launch FreeCAD and open the given file (only works outside Docker)."""
    if _IN_DOCKER:
        return
    if sys.platform == "darwin":
        subprocess.Popen(
            ["/Applications/FreeCAD.app/Contents/MacOS/FreeCAD", str(file_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    elif sys.platform == "win32":
        subprocess.Popen(
            ["FreeCAD.exe", str(file_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        subprocess.Popen(
            ["freecad", str(file_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


async def send(ws, **kwargs):
    await ws.send(json.dumps(kwargs, ensure_ascii=False))


async def handle(websocket):
    async for raw in websocket:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            await send(websocket, status="error", message="无效的 JSON 指令")
            continue

        action = msg.get("action", "")
        file_name = msg.get("file_name", "output.step")
        file_url = msg.get("file_url", "")

        if action == "open_cad":
            try:
                await send(websocket, status="downloading", message=f"正在下载 {file_name} ...")
                dest = await download_file(file_url, file_name)
                await send(websocket, status="downloaded", message=f"{file_name} 下载完成")

                if _IN_DOCKER:
                    await send(websocket, status="opened", message=f"图纸 {file_name} 已就绪（服务端模式，无法唤起本地 CAD）")
                else:
                    await send(websocket, status="opening", message="WitCAD 正在启动...")
                    launch_freecad(dest)
                    await send(websocket, status="opened", message=f"WitCAD 已打开 {file_name}")
            except httpx.HTTPError as e:
                await send(websocket, status="error", message=f"下载失败：{e}")
            except Exception as e:
                await send(websocket, status="error", message=f"操作失败：{e}")
        else:
            await send(websocket, status="error", message=f"未知指令：{action}")


def _suppress_ws_exceptions(loop, context):
    exc = context.get("exception")
    if exc:
        mod = type(exc).__module__ or ""
        if mod.startswith("websockets") or isinstance(exc, (EOFError, ConnectionError)):
            return
    loop.default_exception_handler(context)


async def main():
    print(f"[WitCAD-Agent] 助手已启动，监听 ws://{WS_HOST}:{WS_PORT}")
    print(f"[WitCAD-Agent] 请保持此窗口运行，回到浏览器使用")
    loop = asyncio.get_running_loop()
    loop.set_exception_handler(_suppress_ws_exceptions)
    async with websockets.serve(handle, WS_HOST, WS_PORT):
        await asyncio.Future()


if __name__ == "__main__":
    if sys.stdout is None:
        sys.stdout = open(os.devnull, 'w')
    if sys.stderr is None:
        sys.stderr = open(os.devnull, 'w')
    asyncio.run(main())
