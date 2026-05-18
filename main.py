"""Project root launcher.

Usage:
  python main.py                  # start backend + frontend
  python main.py --mode backend   # backend only
  python main.py --mode frontend  # frontend only
  uvicorn main:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"

if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

load_dotenv(ROOT / ".env")

from app.main import app  # noqa: E402


def _build_frontend_cmd() -> str:
    """开发环境用 Nginx 提供静态文件，行为与生产一致。

    生产部署配置参考 deploy/nginx.conf.example。
    """
    return (
        f'nginx -c "{ROOT / "nginx-dev.conf"}" '
        f'-p "{ROOT}"'
    )


def _kill_pid(pid: int, *, timeout_s: float = 2.0) -> bool:
    """Best-effort: SIGTERM then SIGKILL."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False

    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        time.sleep(0.1)

    try:
        os.kill(pid, signal.SIGKILL)
        return True
    except ProcessLookupError:
        return True
    except PermissionError:
        return False


def _pids_listening_on_tcp_port(port: int) -> set[int]:
    """Return PIDs for LISTEN sockets on a TCP port (Linux via ss)."""
    try:
        r = subprocess.run(
            ["ss", "-ltnp", f"sport = :{port}"],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        return set()

    out = (r.stdout or "") + "\n" + (r.stderr or "")
    pids: set[int] = set()
    for token in out.split("pid=")[1:]:
        n = ""
        for ch in token:
            if ch.isdigit():
                n += ch
            else:
                break
        if n:
            pids.add(int(n))
    return pids


def _cleanup_residual_processes(mode: str) -> None:
    backend_port = int(os.getenv("APP_PORT", "8000"))
    ports: set[int] = set()
    if mode in ("full", "backend"):
        ports.add(backend_port)
    if mode in ("full", "frontend"):
        ports.add(3000)

    # Prefer nginx pid file when present (nginx-dev.conf uses it).
    nginx_pid_file = Path("/tmp/nginx-dev.pid")
    if 3000 in ports and nginx_pid_file.exists():
        try:
            pid = int(nginx_pid_file.read_text(encoding="utf-8").strip() or "0")
        except Exception:
            pid = 0
        if pid > 0:
            _kill_pid(pid, timeout_s=2.0)
        try:
            nginx_pid_file.unlink(missing_ok=True)
        except Exception:
            pass

    # Fallback: kill any process still listening on the ports.
    for port in sorted(ports):
        for pid in sorted(_pids_listening_on_tcp_port(port)):
            _kill_pid(pid, timeout_s=2.0)


def _start_backend() -> subprocess.Popen:
    host = os.getenv("APP_HOST", "0.0.0.0")
    port = os.getenv("APP_PORT", "8000")
    debug = os.getenv("DEBUG", "false").lower() == "true"

    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "main:app",
        "--host",
        host,
        "--port",
        str(port),
    ]
    if debug:
        cmd.append("--reload")

    return subprocess.Popen(cmd, cwd=str(ROOT))


def _start_frontend() -> subprocess.Popen:
    cmd = _build_frontend_cmd()
    # shell=True to support user-defined full command strings.
    return subprocess.Popen(cmd, cwd=str(ROOT), shell=True)


def _terminate_process(proc: subprocess.Popen | None, name: str) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=8)
    except Exception:
        proc.kill()


def _run(mode: str) -> int:
    backend_proc: subprocess.Popen | None = None
    frontend_proc: subprocess.Popen | None = None

    try:
        _cleanup_residual_processes(mode)

        if mode in ("full", "backend"):
            backend_proc = _start_backend()
            print(f"[launcher] backend started (pid={backend_proc.pid})")

        if mode in ("full", "frontend"):
            frontend_proc = _start_frontend()
            print(f"[launcher] frontend started (pid={frontend_proc.pid})")

        if mode == "full":
            print(f"[launcher] Backend  API → http://0.0.0.0:8000")
            print(f"[launcher] Frontend    → http://127.0.0.1:3000")

        while True:
            if backend_proc and backend_proc.poll() is not None:
                print(f"[launcher] backend exited with code {backend_proc.returncode}")
                return backend_proc.returncode or 0
            if frontend_proc and frontend_proc.poll() is not None:
                print(f"[launcher] frontend exited with code {frontend_proc.returncode}")
                return frontend_proc.returncode or 0
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n[launcher] stopping services...")
        return 0
    finally:
        _terminate_process(frontend_proc, "frontend")
        _terminate_process(backend_proc, "backend")


def main() -> int:
    parser = argparse.ArgumentParser(description="Unified launcher for backend/frontend services")
    parser.add_argument(
        "--mode",
        choices=["full", "backend", "frontend"],
        default="full",
        help="Start mode (default: full)",
    )
    args = parser.parse_args()
    return _run(args.mode)


if __name__ == "__main__":
    raise SystemExit(main())
