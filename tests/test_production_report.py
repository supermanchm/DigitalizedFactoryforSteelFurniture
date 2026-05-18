"""Production Report 模块（生产报工）测试用例。"""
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


class TestProductionReportAPI:
    """生产报工接口测试。"""

    @pytest.mark.integration
    def test_list_work_report_tasks(self, client, admin_token):
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/production_report/work-report/tasks", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data

    @pytest.mark.integration
    def test_list_work_report_records(self, client, admin_token):
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/production_report/work-report/records", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data
        assert "total" in data

    @pytest.mark.integration
    def test_submit_work_report_nonexistent_task(self, client, admin_token):
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.post(
            "/api/production_report/work-report/report",
            json={
                "task_id": 999999,
                "completed_qty": 1,
                "qualified_qty": 1,
                "report_date": "2026-05-12",
            },
            headers=headers,
        )
        assert response.status_code == 404
        assert response.json()["detail"] == "任务不存在"

    @pytest.mark.integration
    def test_submit_work_report_invalid_date(self, client, admin_token):
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.post(
            "/api/production_report/work-report/report",
            json={
                "task_id": 1,
                "completed_qty": 1,
                "qualified_qty": 1,
                "report_date": "2026/05/12",
            },
            headers=headers,
        )
        assert response.status_code in (400, 404)
        if response.status_code == 400:
            assert response.json()["detail"] == "日期格式不正确"

    @pytest.mark.integration
    def test_submit_work_report_rework_scrap_validation(self, client, admin_token):
        """测试合格+返工+报废=完工的校验逻辑。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        # 查询现有任务
        tasks_resp = client.get("/api/production_report/work-report/tasks", headers=headers)
        if tasks_resp.status_code != 200 or not tasks_resp.json().get("data"):
            pytest.skip("无可用测试任务")

        task_id = tasks_resp.json()["data"][0]["id"]

        # 合格+返工+报废 ≠ 完工，应拒绝
        response = client.post(
            "/api/production_report/work-report/report",
            json={
                "task_id": task_id,
                "completed_qty": 10,
                "qualified_qty": 5,
                "rework_qty": 2,
                "scrap_qty": 1,
            },
            headers=headers,
        )
        assert response.status_code == 400
        assert "合格数量 + 返工数量 + 报废数量" in response.json()["detail"]

    @pytest.mark.integration
    def test_submit_work_report_rework_scrap_ok(self, client, admin_token):
        """测试合格+返工+报废=完工时通过校验。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        tasks_resp = client.get("/api/production_report/work-report/tasks", headers=headers)
        if tasks_resp.status_code != 200 or not tasks_resp.json().get("data"):
            pytest.skip("无可用测试任务")

        task_id = tasks_resp.json()["data"][0]["id"]

        response = client.post(
            "/api/production_report/work-report/report",
            json={
                "task_id": task_id,
                "completed_qty": 10,
                "qualified_qty": 7,
                "rework_qty": 2,
                "scrap_qty": 1,
            },
            headers=headers,
        )
        # 通过了等式校验，不应返回"合格+返工+报废"校验失败的错误
        assert response.status_code != 400 or "合格数量 + 返工数量 + 报废数量" not in response.json().get("detail", "")
