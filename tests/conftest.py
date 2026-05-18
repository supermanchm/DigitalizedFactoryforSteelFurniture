"""测试配置，统一处理导入路径。"""
import os
import sys
from pathlib import Path

# 告知 app.main：pytest 下勿启动与 TestClient 争用 DB 连接的后台协程（asyncpg 并发限制）
os.environ.setdefault("UNDER_PYTEST", "1")

# 让 import app.* 指向 backend/app
BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
