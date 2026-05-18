"""Design 模块（AI 智能设计）测试用例。

覆盖：
- 参数提取请求构建
- 设计记录 CRUD
- 配置接口
"""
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
# 1. 参数提取
# ===========================================================================

class TestExtractParams:
    """测试 AI 参数提取端点。"""

    @pytest.mark.integration
    def test_extract_params_text_only(self, client, admin_token):
        """测试纯文本参数提取。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.post(
            "/api/design/extract-params",
            json={"user_input": "我要一个800宽600深的活动柜，带3个抽屉"},
            headers=headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "params" in data

    @pytest.mark.integration
    def test_extract_params_empty_input(self, client, admin_token):
        """测试空输入应返回 400。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.post(
            "/api/design/extract-params",
            json={"user_input": ""},
            headers=headers,
        )
        assert response.status_code == 400


# ===========================================================================
# 2. 设计记录 CRUD
# ===========================================================================

class TestDesignCRUD:
    """测试设计记录 CRUD。"""

    @pytest.mark.integration
    def test_save_design_minimal(self, client, admin_token):
        """测试保存最小设计记录。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        payload = {
            "user_input": "测试设计",
            "params": {"cabinet_type": "活动柜", "width": 800},
        }
        response = client.post("/api/design/save", json=payload, headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "design_id" in data
        return data["design_id"]

    @pytest.mark.integration
    def test_list_designs(self, client, admin_token):
        """测试获取设计列表。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/design/list", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data
        assert "total" in data

    @pytest.mark.integration
    def test_get_design_detail(self, client, admin_token):
        """测试获取设计详情。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        # 先创建一个
        save_resp = client.post(
            "/api/design/save",
            json={"user_input": "测试", "params": {"width": 800}},
            headers=headers,
        )
        design_id = save_resp.json()["design_id"]

        response = client.get(f"/api/design/{design_id}", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data

    @pytest.mark.integration
    def test_update_design(self, client, admin_token):
        """测试更新设计记录。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        save_resp = client.post(
            "/api/design/save",
            json={"user_input": "测试", "params": {"width": 800}},
            headers=headers,
        )
        design_id = save_resp.json()["design_id"]

        response = client.put(
            f"/api/design/{design_id}",
            json={"params": {"width": 900, "depth": 600}},
            headers=headers,
        )
        assert response.status_code == 200

    @pytest.mark.integration
    def test_delete_design(self, client, admin_token):
        """测试删除设计记录。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        save_resp = client.post(
            "/api/design/save",
            json={"user_input": "测试", "params": {}},
            headers=headers,
        )
        design_id = save_resp.json()["design_id"]

        response = client.delete(f"/api/design/{design_id}", headers=headers)
        assert response.status_code == 200


# ===========================================================================
# 3. 配置接口
# ===========================================================================

class TestDesignConfig:
    """测试设计配置接口。"""

    @pytest.mark.integration
    def test_get_config(self, client, admin_token):
        """测试 GET /api/design/config。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/design/config", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "product_series" in data

    @pytest.mark.integration
    def test_get_field_config(self, client, admin_token):
        """测试 GET /api/design/field-config。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/design/field-config", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "fields" in data
