#!/usr/bin/env python3
"""
Local tray agent — WebSocket server on ws://127.0.0.1:18080
Receives CAD commands from the dashboard frontend and executes them locally.
"""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import websockets
import httpx

WS_HOST = "127.0.0.1"
WS_PORT = 18080
DOWNLOADS_DIR = Path.home() / "Downloads" / "weiyun-cad"


async def download_file(file_url: str, file_name: str) -> Path:
    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    dest = DOWNLOADS_DIR / file_name
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.get(file_url)
        resp.raise_for_status()
        dest.write_bytes(resp.content)
    return dest


def launch_freecad(file_path: Path) -> None:
    """Launch FreeCAD and open the given file."""
    if sys.platform == "darwin":
        # 使用直接二进制路径，避免 open -a 不传参问题
        subprocess.Popen(
            ["/Applications/FreeCAD.app/Contents/MacOS/FreeCAD", str(file_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    # Windows
    elif sys.platform == "win32":
        subprocess.Popen(
            ["FreeCAD.exe", str(file_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    # Linux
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

                await send(websocket, status="opening", message="FreeCAD 正在启动...")
                launch_freecad(dest)
                await send(websocket, status="opened", message=f"FreeCAD 已打开 {file_name}")
            except httpx.HTTPError as e:
                await send(websocket, status="error", message=f"下载失败：{e}")
            except Exception as e:
                await send(websocket, status="error", message=f"操作失败：{e}")
        else:
            await send(websocket, status="error", message=f"未知指令：{action}")


async def main():
    print(f"[AgentService] 启动 ws://{WS_HOST}:{WS_PORT}")
    async with websockets.serve(handle, WS_HOST, WS_PORT):
        await asyncio.Future()  # run forever


if __name__ == "__main__":
    asyncio.run(main())
