"""Platform 模块（平台基础能力）测试用例。

覆盖：
- 用户登录认证
- Token 生成/过期
- 用户 CRUD
- 权限控制
- 密码哈希
"""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.platform.router import (
    _hash_password,
    _new_token,
    TOKEN_TTL_HOURS,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def client():
    return TestClient(app)


# ===========================================================================
# 1. 平台基础信息
# ===========================================================================

class TestPlatformInfo:
    """测试平台信息端点。"""

    def test_get_platform_info(self, client):
        """测试 GET /api/platform/info。"""
        response = client.get("/api/platform/info")
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "capabilities" in data


# ===========================================================================
# 2. 认证与登录
# ===========================================================================

class TestAuthLogin:
    """测试登录与认证。"""

    @pytest.mark.integration
    def test_login_success(self, client):
        """测试成功登录（默认管理员）。"""
        payload = {"username": "admin", "password": "admin123"}
        response = client.post("/api/platform/auth/login", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "token" in data
        assert "user" in data

    @pytest.mark.integration
    def test_login_wrong_password(self, client):
        """测试密码错误。"""
        payload = {"username": "admin", "password": "wrong_password"}
        response = client.post("/api/platform/auth/login", json=payload)
        assert response.status_code == 401

    @pytest.mark.integration
    def test_login_nonexistent_user(self, client):
        """测试不存在的用户。"""
        payload = {"username": "nonexistent", "password": "test123"}
        response = client.post("/api/platform/auth/login", json=payload)
        assert response.status_code == 401

    def test_login_empty_credentials(self, client):
        """测试空凭证（Pydantic 校验应拒绝）。"""
        payload = {"username": "", "password": ""}
        response = client.post("/api/platform/auth/login", json=payload)
        assert response.status_code == 422


# ===========================================================================
# 3. 密码哈希
# ===========================================================================

class TestPasswordHash:
    """测试密码哈希逻辑。"""

    def test_hash_deterministic(self):
        """相同密码每次哈希结果相同（SHA-256）。"""
        password = "test123"
        assert _hash_password(password) == _hash_password(password)

    def test_hash_different_passwords(self):
        """不同密码哈希结果不同。"""
        assert _hash_password("password1") != _hash_password("password2")

    def test_hash_not_plain_text(self):
        """哈希值不应等于原文。"""
        password = "secret"
        assert _hash_password(password) != password

    def test_hash_length(self):
        """SHA-256 哈希长度固定 64 字符（十六进制）。"""
        assert len(_hash_password("test")) == 64


# ===========================================================================
# 4. Token 管理
# ===========================================================================

class TestTokenManagement:
    """测试 Token 生成与过期。"""

    def test_generate_token(self):
        """生成 Token 并返回字符串。"""
        token = _new_token("testuser")
        assert isinstance(token, str)
        assert len(token) > 0

    def test_token_ttl(self):
        """Token TTL 应为 12 小时。"""
        assert TOKEN_TTL_HOURS == 12


# ===========================================================================
# 5. 用户 CRUD
# ===========================================================================

class TestUserCRUD:
    """测试用户管理端点（集成测试）。"""

    @pytest.fixture
    def admin_token(self, client):
        """获取管理员 token。"""
        login_resp = client.post(
            "/api/platform/auth/login",
            json={"username": "admin", "password": "admin123"},
        )
        if login_resp.status_code != 200:
            pytest.skip("无法登录获取 token")
        return login_resp.json()["token"]

    @pytest.mark.integration
    def test_list_users(self, client, admin_token):
        """测试 GET /api/platform/users。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/platform/users", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data
        assert isinstance(data["data"], list)

    @pytest.mark.integration
    def test_create_user(self, client, admin_token):
        """测试 POST /api/platform/users。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        import uuid
        payload = {
            "username": f"testuser_{uuid.uuid4().hex[:6]}",
            "password": "test123456",
        }
        response = client.post("/api/platform/users", json=payload, headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "id" in data

    @pytest.mark.integration
    def test_create_user_duplicate_username(self, client, admin_token):
        """测试创建重复用户名的用户（应拒绝）。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        payload = {"username": "admin", "password": "test123456"}
        response = client.post("/api/platform/users", json=payload, headers=headers)
        assert response.status_code == 400

    @pytest.mark.integration
    def test_create_user_weak_password(self, client, admin_token):
        """测试创建弱密码用户（应拒绝，密码长度 < 6）。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        import uuid
        payload = {
            "username": f"weakuser_{uuid.uuid4().hex[:4]}",
            "password": "123",
        }
        response = client.post("/api/platform/users", json=payload, headers=headers)
        assert response.status_code == 422

    @pytest.mark.integration
    def test_disable_and_enable_user(self, client, admin_token):
        """测试禁用/启用用户。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        # 先创建一个测试用户
        import uuid
        create_payload = {
            "username": f"toggleuser_{uuid.uuid4().hex[:6]}",
            "password": "test123456",
        }
        create_resp = client.post("/api/platform/users", json=create_payload, headers=headers)
        assert create_resp.status_code == 200
        user_id = create_resp.json()["id"]

        # 禁用
        disable_resp = client.post(f"/api/platform/users/{user_id}/disable", headers=headers)
        assert disable_resp.status_code == 200

        # 启用
        enable_resp = client.post(f"/api/platform/users/{user_id}/enable", headers=headers)
        assert enable_resp.status_code == 200

    @pytest.mark.integration
    def test_update_user(self, client, admin_token):
        """测试 PUT /api/platform/users/{user_id}。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        # 先创建用户
        import uuid
        create_resp = client.post(
            "/api/platform/users",
            json={"username": f"updateuser_{uuid.uuid4().hex[:6]}", "password": "test123456"},
            headers=headers,
        )
        user_id = create_resp.json()["id"]

        update_resp = client.put(
            f"/api/platform/users/{user_id}",
            json={"display_name": "测试用户"},
            headers=headers,
        )
        assert update_resp.status_code == 200

    @pytest.mark.integration
    def test_delete_user(self, client, admin_token):
        """测试 DELETE /api/platform/users/{user_id}。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        import uuid
        # 先创建用户
        create_resp = client.post(
            "/api/platform/users",
            json={"username": f"deluser_{uuid.uuid4().hex[:6]}", "password": "test123456"},
            headers=headers,
        )
        assert create_resp.status_code == 200
        user_id = create_resp.json()["id"]

        # 删除
        delete_resp = client.delete(f"/api/platform/users/{user_id}", headers=headers)
        assert delete_resp.status_code == 200
        assert delete_resp.json()["success"] is True

        # 验证已删除
        list_resp = client.get("/api/platform/users", headers=headers)
        ids = [u["id"] for u in list_resp.json()["data"]]
        assert user_id not in ids

    @pytest.mark.integration
    def test_delete_admin_forbidden(self, client, admin_token):
        """测试删除 admin 账号应被拒绝。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        # 获取 admin id
        list_resp = client.get("/api/platform/users", headers=headers)
        admin_id = next(u["id"] for u in list_resp.json()["data"] if u["username"] == "admin")

        delete_resp = client.delete(f"/api/platform/users/{admin_id}", headers=headers)
        assert delete_resp.status_code == 400

    @pytest.mark.integration
    def test_delete_user_non_admin(self, client, admin_token):
        """测试非 admin 用户尝试删除应被拒绝（403）。"""
        headers_admin = {"Authorization": f"Bearer {admin_token}"}
        import uuid
        username = f"deleter_{uuid.uuid4().hex[:6]}"

        # 创建普通用户
        create_resp = client.post(
            "/api/platform/users",
            json={"username": username, "password": "test123456"},
            headers=headers_admin,
        )
        assert create_resp.status_code == 200

        # 登录获取该用户 token
        login_resp = client.post(
            "/api/platform/auth/login",
            json={"username": username, "password": "test123456"},
        )
        assert login_resp.status_code == 200
        user_token = login_resp.json()["token"]
        user_id = login_resp.json()["user"]["id"]
        headers_user = {"Authorization": f"Bearer {user_token}"}

        # 该用户尝试删除自己，应被拒绝
        delete_resp = client.delete(f"/api/platform/users/{user_id}", headers=headers_user)
        assert delete_resp.status_code == 403

        # 管理员清理
        client.delete(f"/api/platform/users/{user_id}", headers=headers_admin)


# ===========================================================================
# 6. 权限控制
# ===========================================================================

class TestPermissionControl:
    """测试权限控制。"""

    def test_endpoint_requires_token(self, client):
        """需要认证的接口在无 token 时应返回 401。"""
        response = client.get("/api/platform/users")
        assert response.status_code == 401

    def test_public_endpoint_no_token(self, client):
        """公开接口无需 token。"""
        response = client.get("/api/platform/info")
        assert response.status_code == 200

    @pytest.mark.integration
    def test_me_endpoint_requires_token(self, client):
        """GET /api/platform/me 需要认证。"""
        response = client.get("/api/platform/me")
        assert response.status_code == 401

    @pytest.mark.integration
    def test_me_returns_current_user(self, client, admin_token):
        """GET /api/platform/me 应返回当前用户信息。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/platform/me", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "user" in data
        assert data["user"]["username"] == "admin"
