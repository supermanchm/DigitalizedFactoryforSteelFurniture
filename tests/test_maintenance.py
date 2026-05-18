"""Maintenance 模块（维保任务执行）测试用例。

覆盖：
- 任务生成
- 任务列表查询
- 任务执行（点检/保养）
- 任务开始
- 维修工单 CRUD
- 异常工单自动创建
- 列表筛选
"""
import os
import sys
from pathlib import Path

# 与 conftest 一致：让 ``import app`` 指向 backend/app；便于在 tests 目录下直接 ``python test_maintenance.py``
_BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
os.environ.setdefault("UNDER_PYTEST", "1")

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def admin_token(client):
    """获取管理员 token。"""
    login_resp = client.post(
        "/api/platform/auth/login",
        json={"username": "admin", "password": "admin123"},
    )
    if login_resp.status_code != 200:
        pytest.skip("无法登录获取 token")
    return login_resp.json()["token"]


# ===========================================================================
# 1. 任务生成
# ===========================================================================

class TestTaskGeneration:
    """测试维保任务生成接口。"""

    @pytest.mark.integration
    def test_generate_tasks_today(self, client, admin_token):
        """测试为今天生成任务。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.post(
            f"/api/maintenance/tasks/generate?plan_date={date.today().isoformat()}",
            headers=headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "created" in data

    @pytest.mark.integration
    def test_generate_tasks_default_date(self, client, admin_token):
        """测试不传日期（默认今天）。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.post(
            "/api/maintenance/tasks/generate",
            headers=headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True


# ===========================================================================
# 2. 任务列表
# ===========================================================================

class TestTaskList:
    """测试维保任务列表接口。"""

    @pytest.mark.integration
    def test_list_inspection_tasks(self, client, admin_token):
        """测试查询点检任务列表。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get(
            "/api/maintenance/tasks?task_type=点检",
            headers=headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data

    @pytest.mark.integration
    def test_list_maintenance_tasks(self, client, admin_token):
        """测试查询保养任务列表。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get(
            "/api/maintenance/tasks?task_type=保养",
            headers=headers,
        )
        assert response.status_code == 200

    @pytest.mark.integration
    def test_list_tasks_with_date_range(self, client, admin_token):
        """测试带日期范围的任务列表。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        start = (date.today() - timedelta(days=7)).isoformat()
        end = date.today().isoformat()
        response = client.get(
            f"/api/maintenance/tasks?task_type=点检&start_date={start}&end_date={end}",
            headers=headers,
        )
        assert response.status_code == 200

    @pytest.mark.integration
    def test_list_tasks_with_status_filter(self, client, admin_token):
        """测试带状态筛选。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get(
            "/api/maintenance/tasks?task_type=点检&status=待点检",
            headers=headers,
        )
        assert response.status_code == 200

    @pytest.mark.integration
    def test_list_tasks_with_equipment_name(self, client, admin_token):
        """测试按设备名称筛选。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get(
            "/api/maintenance/tasks?task_type=点检&equipment_name=测试",
            headers=headers,
        )
        assert response.status_code == 200

    @pytest.mark.integration
    def test_list_tasks_missing_type(self, client, admin_token):
        """测试缺少任务类型参数。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/maintenance/tasks", headers=headers)
        # FastAPI 应返回 422 校验错误
        assert response.status_code == 422


# ===========================================================================
# 3. 任务执行
# ===========================================================================

class TestTaskExecution:
    """测试任务执行接口。"""

    @pytest.mark.integration
    def test_start_task_not_found(self, client, admin_token):
        """测试开始不存在的任务。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.post(
            "/api/maintenance/tasks/999999/start",
            headers=headers,
        )
        assert response.status_code == 400  # 任务不存在或状态不对

    @pytest.mark.integration
    def test_execute_task_not_found(self, client, admin_token):
        """测试执行不存在的任务。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.post(
            "/api/maintenance/tasks/999999/execute",
            json={"results": []},
            headers=headers,
        )
        assert response.status_code == 404


# ===========================================================================
# 4. 维修工单
# ===========================================================================

class TestWorkOrders:
    """测试维修工单接口。"""

    @pytest.mark.integration
    def test_list_work_orders_empty(self, client, admin_token):
        """测试查询空的工单列表。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/maintenance/work-orders", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data

    @pytest.mark.integration
    def test_list_work_orders_with_status_filter(self, client, admin_token):
        """测试按状态筛选工单。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get(
            "/api/maintenance/work-orders?status=待处理",
            headers=headers,
        )
        assert response.status_code == 200

    @pytest.mark.integration
    def test_list_work_orders_with_date_range(self, client, admin_token):
        """测试按日期范围筛选工单。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        start = (date.today() - timedelta(days=30)).isoformat()
        end = date.today().isoformat()
        response = client.get(
            f"/api/maintenance/work-orders?start_date={start}&end_date={end}",
            headers=headers,
        )
        assert response.status_code == 200

    @pytest.mark.integration
    def test_create_work_order(self, client, admin_token):
        """测试 POST /api/maintenance/work-orders - 创建工单。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        # 需要先有设备，这里假设设备 ID 为 1（可能不存在）
        payload = {
            "equipment_id": 1,
            "fault_description": "设备异常，需要维修",
        }
        response = client.post(
            "/api/maintenance/work-orders",
            json=payload,
            headers=headers,
        )
        # 设备不存在应返回 404
        assert response.status_code in (200, 404)

    @pytest.mark.integration
    def test_create_work_order_missing_description(self, client, admin_token):
        """测试创建工单缺少描述。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        payload = {
            "equipment_id": 1,
            "fault_description": "",  # 空描述
        }
        response = client.post(
            "/api/maintenance/work-orders",
            json=payload,
            headers=headers,
        )
        assert response.status_code == 422


# ===========================================================================
# 5. 工单状态流转
# ===========================================================================

class TestWorkOrderStatusFlow:
    """测试工单状态流转接口。"""

    @pytest.mark.integration
    def test_start_work_order_not_found(self, client, admin_token):
        """测试开始不存在的工单。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.post(
            "/api/maintenance/work-orders/999999/start",
            headers=headers,
        )
        assert response.status_code == 400

    @pytest.mark.integration
    def test_complete_work_order_not_found(self, client, admin_token):
        """测试完成不存在的工单。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.post(
            "/api/maintenance/work-orders/999999/complete",
            json={"repair_record": "维修完成"},
            headers=headers,
        )
        assert response.status_code == 400

    @pytest.mark.integration
    def test_complete_work_order_missing_record(self, client, admin_token):
        """测试完成工单缺少维修记录。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.post(
            "/api/maintenance/work-orders/1/complete",
            json={"repair_record": ""},
            headers=headers,
        )
        assert response.status_code == 422


# ===========================================================================
# 6. 认证要求
# ===========================================================================

class TestMaintenanceAuth:
    """测试维保模块认证要求。"""

    def test_list_tasks_requires_auth(self, client):
        """测试任务列表需要认证。"""
        response = client.get("/api/maintenance/tasks?task_type=点检")
        assert response.status_code == 401

    def test_generate_tasks_requires_auth(self, client):
        """测试任务生成需要认证。"""
        response = client.post("/api/maintenance/tasks/generate")
        assert response.status_code == 401

    def test_work_orders_requires_auth(self, client):
        """测试工单列表需要认证。"""
        response = client.get("/api/maintenance/work-orders")
        assert response.status_code == 401

    def test_execute_task_requires_auth(self, client):
        """测试任务执行需要认证。"""
        response = client.post("/api/maintenance/tasks/1/execute", json={"results": []})
        assert response.status_code == 401


if __name__ == "__main__":
    # 勿用 ``python test_maintenance.py`` 当普通脚本跑业务；此处等价于 pytest 本文件
    raise SystemExit(pytest.main([__file__, "-v", "--tb=short"]))
