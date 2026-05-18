"""Equipment 模块（设备管理）测试用例。

覆盖：
- 设备配置接口
- 设备档案 CRUD（增删改查）
- 设备履历查询
- 维保模板查询
- 设备列表筛选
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
# 1. 配置接口
# ===========================================================================

class TestEquipmentConfig:
    """测试设备配置接口。"""

    @pytest.mark.integration
    def test_get_config(self, client, admin_token):
        """测试 GET /api/equipment/config。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/equipment/config", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data

    @pytest.mark.integration
    def test_get_templates(self, client, admin_token):
        """测试 GET /api/equipment/templates。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/equipment/templates", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data


# ===========================================================================
# 2. 设备档案 CRUD
# ===========================================================================

class TestEquipmentCRUD:
    """测试设备档案 CRUD。"""

    @pytest.mark.integration
    def test_create_equipment(self, client, admin_token):
        """测试 POST /api/equipment/equipments - 创建设备。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        payload = {
            "name": "测试冲压机",
            "model": "YH-100",
            "equipment_type": "冲压设备",
            "process": "冲压",
            "remark": "测试设备",
        }
        response = client.post("/api/equipment/equipments", json=payload, headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "id" in data
        assert "equipment_no" in data
        return data["id"]

    @pytest.mark.integration
    def test_create_equipment_missing_fields(self, client, admin_token):
        """测试创建设备缺少必填字段。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        payload = {
            "name": "",  # 空名称
            "equipment_type": "冲压设备",
            "process": "冲压",
        }
        response = client.post("/api/equipment/equipments", json=payload, headers=headers)
        assert response.status_code == 422

    @pytest.mark.integration
    def test_list_equipments_empty(self, client, admin_token):
        """测试获取设备列表（空列表）。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/equipment/equipments", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data
        assert isinstance(data["data"], list)

    @pytest.mark.integration
    def test_list_equipments_with_filter(self, client, admin_token):
        """测试带筛选条件的设备列表。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        # 先创建一个设备
        create_resp = client.post(
            "/api/equipment/equipments",
            json={
                "name": "筛选测试设备",
                "equipment_type": "焊接设备",
                "process": "焊接",
            },
            headers=headers,
        )
        assert create_resp.status_code == 200

        # 按工序关键字模糊搜索
        response = client.get(
            "/api/equipment/equipments?search=焊接",
            headers=headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert any(r.get("process") == "焊接" for r in data["data"])

    @pytest.mark.integration
    def test_list_equipments_with_search(self, client, admin_token):
        """测试搜索设备列表。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get(
            "/api/equipment/equipments?search=测试",
            headers=headers,
        )
        assert response.status_code == 200

    @pytest.mark.integration
    def test_get_equipment_history_not_found(self, client, admin_token):
        """测试获取不存在的设备履历。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/equipment/equipments/999999/history", headers=headers)
        # 可能返回 404 或空数据
        assert response.status_code in (200, 404)

    @pytest.mark.integration
    def test_update_equipment(self, client, admin_token):
        """测试 PUT /api/equipment/equipments/{eid} - 更新设备。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        # 先创建
        create_resp = client.post(
            "/api/equipment/equipments",
            json={
                "name": "更新前",
                "equipment_type": "冲压设备",
                "process": "冲压",
            },
            headers=headers,
        )
        assert create_resp.status_code == 200
        equip_id = create_resp.json()["id"]

        # 更新
        update_resp = client.put(
            f"/api/equipment/equipments/{equip_id}",
            json={
                "name": "更新后",
                "model": "NEW-MODEL",
                "equipment_type": "冲压设备",
                "process": "冲压",
            },
            headers=headers,
        )
        assert update_resp.status_code == 200
        data = update_resp.json()
        assert data["success"] is True

    @pytest.mark.integration
    def test_update_equipment_not_found(self, client, admin_token):
        """测试更新不存在的设备。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.put(
            "/api/equipment/equipments/999999",
            json={
                "name": "测试",
                "equipment_type": "冲压设备",
                "process": "冲压",
            },
            headers=headers,
        )
        assert response.status_code == 404

    @pytest.mark.integration
    def test_delete_equipment(self, client, admin_token):
        """测试 DELETE /api/equipment/equipments/{eid} - 删除设备。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        # 先创建
        create_resp = client.post(
            "/api/equipment/equipments",
            json={
                "name": "待删除设备",
                "equipment_type": "冲压设备",
                "process": "冲压",
            },
            headers=headers,
        )
        assert create_resp.status_code == 200
        equip_id = create_resp.json()["id"]

        # 删除
        delete_resp = client.delete(
            f"/api/equipment/equipments/{equip_id}",
            headers=headers,
        )
        assert delete_resp.status_code == 200
        data = delete_resp.json()
        assert data["success"] is True

    @pytest.mark.integration
    def test_delete_equipment_not_found(self, client, admin_token):
        """测试删除不存在的设备。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.delete("/api/equipment/equipments/999999", headers=headers)
        assert response.status_code == 404


# ===========================================================================
# 3. 认证要求
# ===========================================================================

class TestEquipmentAuth:
    """测试设备模块认证要求。"""

    def test_list_requires_auth(self, client):
        """测试列表接口需要认证。"""
        response = client.get("/api/equipment/equipments")
        assert response.status_code == 401

    def test_create_requires_auth(self, client):
        """测试创建接口需要认证。"""
        response = client.post(
            "/api/equipment/equipments",
            json={"name": "测试", "equipment_type": "冲压", "process": "冲压"},
        )
        assert response.status_code == 401

    def test_config_requires_auth(self, client):
        """测试配置接口需要认证。"""
        response = client.get("/api/equipment/config")
        assert response.status_code == 401
