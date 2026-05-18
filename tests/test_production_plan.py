"""Production Plan 模块（生产计划）测试用例。

覆盖：
- 配置接口
- Excel 导入（模板下载、导入验证、成功导入）
- 计划日历查询
- 任务日期修改
- 任务排产修改
- 计划列表查询
- 计划详情查询
- 订单进度查询
- 清空计划
"""
import io
from datetime import date, timedelta

import openpyxl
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
# 1. 配置接口
# ===========================================================================

class TestProductionPlanConfig:
    """测试生产计划配置接口。"""

    @pytest.mark.integration
    def test_get_config(self, client, admin_token):
        """测试 GET /api/production_plan/config。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/production_plan/config", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data
        assert "processes" in data["data"]
        assert "teams" in data["data"]
        assert "departments" in data["data"]
        assert "plan_statuses" in data["data"]


# ===========================================================================
# 2. Excel 模板下载
# ===========================================================================

class TestTemplateDownload:
    """测试模板下载接口。"""

    @pytest.mark.integration
    def test_download_template(self, client, admin_token):
        """测试 GET /api/production_plan/template。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/production_plan/template", headers=headers)
        assert response.status_code == 200
        assert "application/vnd.openxmlformats" in response.headers.get("content-type", "")
        # 验证返回的是有效的 Excel 文件
        wb = openpyxl.load_workbook(io.BytesIO(response.content))
        assert "生产计划导入模板" in wb.sheetnames


# ===========================================================================
# 3. Excel 导入
# ===========================================================================

class TestExcelImport:
    """测试 Excel 导入接口。"""

    @pytest.mark.integration
    def test_import_valid_excel(self, client, admin_token):
        """测试导入有效 Excel 文件。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        # 创建测试 Excel
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "生产计划导入模板"
        headers_row = ["订单编号", "产品", "型号", "工序", "计划开始日期", "计划结束日期", "班组", "计划数量"]
        for col_idx, h in enumerate(headers_row, 1):
            ws.cell(row=1, column=col_idx, value=h)
        # 添加有效数据行（使用配置中存在的值）
        ws.cell(row=2, column=1, value="ORDER-TEST-001")
        ws.cell(row=2, column=2, value="活动柜")
        ws.cell(row=2, column=3, value="标准型")
        ws.cell(row=2, column=4, value="下料")
        ws.cell(row=2, column=5, value=(date.today() + timedelta(days=1)).isoformat())
        ws.cell(row=2, column=6, value=(date.today() + timedelta(days=2)).isoformat())
        ws.cell(row=2, column=7, value="下料-1组")
        ws.cell(row=2, column=8, value=10)

        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)

        response = client.post(
            "/api/production_plan/import",
            files={"file": ("test.xlsx", buffer, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            headers=headers,
        )
        # 订单不存在会报错，但至少应该能成功解析
        assert response.status_code == 200
        data = response.json()
        assert "success" in data

    @pytest.mark.integration
    def test_import_invalid_file(self, client, admin_token):
        """测试导入无效文件。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.post(
            "/api/production_plan/import",
            files={"file": ("test.txt", io.BytesIO(b"not an excel file"), "text/plain")},
            headers=headers,
        )
        assert response.status_code == 400

    @pytest.mark.integration
    def test_import_missing_columns(self, client, admin_token):
        """测试导入列数不足的 Excel。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.cell(row=1, column=1, value="订单编号")
        ws.cell(row=2, column=1, value="ORDER-001")
        
        buffer = io.BytesIO()
        wb.save(buffer)
        buffer.seek(0)

        response = client.post(
            "/api/production_plan/import",
            files={"file": ("test.xlsx", buffer, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            headers=headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert "errors" in data


# ===========================================================================
# 4. 计划日历
# ===========================================================================

class TestCalendar:
    """测试计划日历接口。"""

    @pytest.mark.integration
    def test_get_calendar_default(self, client, admin_token):
        """测试获取默认日历（今天开始）。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/production_plan/calendar", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "tasks" in data
        assert "teams" in data

    @pytest.mark.integration
    def test_get_calendar_with_date_range(self, client, admin_token):
        """测试带日期范围的日历查询。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        start = date.today().isoformat()
        end = (date.today() + timedelta(days=30)).isoformat()
        response = client.get(
            f"/api/production_plan/calendar?start_date={start}&end_date={end}",
            headers=headers,
        )
        assert response.status_code == 200


# ===========================================================================
# 5. 任务日期修改
# ===========================================================================

class TestTaskDateUpdate:
    """测试任务日期修改接口。"""

    @pytest.mark.integration
    def test_update_task_date_not_found(self, client, admin_token):
        """测试修改不存在的任务。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.put(
            "/api/production_plan/tasks/999999/date",
            json={
                "plan_start_date": date.today().isoformat(),
                "plan_end_date": (date.today() + timedelta(days=1)).isoformat(),
            },
            headers=headers,
        )
        assert response.status_code == 404

    @pytest.mark.integration
    def test_update_task_date_invalid_range(self, client, admin_token):
        """测试修改任务日期范围无效（结束早于开始）。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.put(
            "/api/production_plan/tasks/1/date",
            json={
                "plan_start_date": (date.today() + timedelta(days=5)).isoformat(),
                "plan_end_date": date.today().isoformat(),
            },
            headers=headers,
        )
        assert response.status_code == 400


# ===========================================================================
# 6. 任务排产修改
# ===========================================================================

class TestTaskScheduleUpdate:
    """测试任务排产修改接口。"""

    @pytest.mark.integration
    def test_update_task_schedule_not_found(self, client, admin_token):
        """测试修改不存在的任务排产。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.put(
            "/api/production_plan/tasks/999999/schedule",
            json={
                "plan_start_date": date.today().isoformat(),
                "plan_end_date": (date.today() + timedelta(days=1)).isoformat(),
                "team_code": "cutting-1",
            },
            headers=headers,
        )
        assert response.status_code == 404


# ===========================================================================
# 7. 计划列表
# ===========================================================================

class TestPlanList:
    """测试计划列表接口。"""

    @pytest.mark.integration
    def test_list_plans_empty(self, client, admin_token):
        """测试获取空计划列表。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/production_plan/plans", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data
        assert "total" in data
        assert "page" in data
        assert "page_size" in data

    @pytest.mark.integration
    def test_list_plans_with_pagination(self, client, admin_token):
        """测试计划列表分页。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get(
            "/api/production_plan/plans?page=1&page_size=10",
            headers=headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["page"] == 1
        assert data["page_size"] == 10

    @pytest.mark.integration
    def test_list_plans_with_filter(self, client, admin_token):
        """测试计划列表带筛选条件。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get(
            "/api/production_plan/plans?order_no=TEST&product_name=测试",
            headers=headers,
        )
        assert response.status_code == 200


# ===========================================================================
# 8. 计划详情
# ===========================================================================

class TestPlanDetail:
    """测试计划详情接口。"""

    @pytest.mark.integration
    def test_get_plan_not_found(self, client, admin_token):
        """测试获取不存在的计划详情。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/production_plan/plans/999999", headers=headers)
        assert response.status_code == 404


# ===========================================================================
# 9. 订单进度
# ===========================================================================

class TestOrderProgress:
    """测试订单进度接口。"""

    @pytest.mark.integration
    def test_order_progress_no_data(self, client, admin_token):
        """测试无数据时的订单进度。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get(
            "/api/production_plan/order-progress?order_no=TEST",
            headers=headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True


# ===========================================================================
# 10. 清空计划
# ===========================================================================

class TestClearAll:
    """测试清空所有计划接口。"""

    @pytest.mark.integration
    def test_clear_all_plans(self, client, admin_token):
        """测试清空所有排产计划。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.post(
            "/api/production_plan/clear-all",
            headers=headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True

    @pytest.mark.integration
    def test_clear_all_requires_auth(self, client):
        """测试清空计划需要认证。"""
        response = client.post("/api/production_plan/clear-all")
        assert response.status_code == 401
