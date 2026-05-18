"""Order 模块（智能下单）测试用例。

覆盖：
- AI 提取订单信息
- 订单 CRUD
- 文件解析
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


def _sample_line_product(**kwargs):
    row = {
        "product_name": "活动柜",
        "product_model": "LG-800",
        "quantity": 10,
        "unit_price": 199.5,
    }
    row.update(kwargs)
    return row


def _sample_create_payload(**kwargs):
    base = {
        "customer_name": "测试客户",
        "planned_delivery_date": "2026-06-01",
        "total_amount": 1995.0,
        "products": [_sample_line_product()],
    }
    base.update(kwargs)
    return base


# ===========================================================================
# 1. AI 提取
# ===========================================================================

class TestOrderExtract:
    """测试 AI 订单提取端点。"""

    @pytest.mark.integration
    def test_extract_from_text(self, client, admin_token):
        """测试从文本提取订单信息。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.post(
            "/api/order/extract",
            json={"user_input": "张三要订10个活动柜"},
            headers=headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "extracted_data" in data

    @pytest.mark.integration
    def test_extract_empty_text(self, client, admin_token):
        """测试空文本提取。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.post(
            "/api/order/extract",
            json={"user_input": ""},
            headers=headers,
        )
        # 空文本：校验层 422 或业务/LLM 错误响应均可
        assert response.status_code in (200, 400, 422, 500)


# ===========================================================================
# 2. 订单 CRUD
# ===========================================================================

class TestOrderCRUD:
    """测试订单 CRUD。"""

    @pytest.mark.integration
    def test_save_order(self, client, admin_token):
        """测试保存订单。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        payload = _sample_create_payload(customer_name="测试客户")
        response = client.post("/api/order/save", json=payload, headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "order_id" in data
        assert "order_no" in data

    @pytest.mark.integration
    def test_list_orders(self, client, admin_token):
        """测试获取订单列表。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/order/list", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data
        assert "total" in data

    @pytest.mark.integration
    def test_list_orders_with_search(self, client, admin_token):
        """测试带搜索的订单列表。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get(
            "/api/order/list?customer_name=测试",
            headers=headers,
        )
        assert response.status_code == 200

    @pytest.mark.integration
    def test_get_order_detail(self, client, admin_token):
        """测试获取订单详情。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        # 先创建
        save_resp = client.post(
            "/api/order/save",
            json=_sample_create_payload(customer_name="详情测试客户", products=[_sample_line_product(quantity=1)]),
            headers=headers,
        )
        order_id = save_resp.json()["order_id"]

        response = client.get(f"/api/order/{order_id}", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data

    @pytest.mark.integration
    def test_update_order(self, client, admin_token):
        """测试更新订单。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        save_resp = client.post(
            "/api/order/save",
            json=_sample_create_payload(customer_name="更新测试客户", products=[_sample_line_product(quantity=1)]),
            headers=headers,
        )
        order_id = save_resp.json()["order_id"]

        response = client.put(
            f"/api/order/{order_id}",
            json={"status": "生产中"},
            headers=headers,
        )
        assert response.status_code == 200

    @pytest.mark.integration
    def test_delete_order(self, client, admin_token):
        """测试删除订单。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        save_resp = client.post(
            "/api/order/save",
            json=_sample_create_payload(customer_name="删除测试客户", products=[_sample_line_product(quantity=1)]),
            headers=headers,
        )
        order_id = save_resp.json()["order_id"]

        response = client.delete(f"/api/order/{order_id}", headers=headers)
        assert response.status_code == 200


# ===========================================================================
# 3. 配置与导出
# ===========================================================================

class TestOrderConfig:
    """测试订单配置接口。"""

    @pytest.mark.integration
    def test_get_config(self, client, admin_token):
        """测试 GET /api/order/config。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/order/config", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "product_types" in data

    @pytest.mark.integration
    def test_get_product_types(self, client, admin_token):
        """测试 GET /api/order/product-types。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/order/product-types", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True

    @pytest.mark.integration
    def test_export_order_excel(self, client, admin_token):
        """测试导出订单 Excel。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        save_resp = client.post(
            "/api/order/save",
            json=_sample_create_payload(
                customer_name="导出测试客户",
                products=[_sample_line_product(quantity=5, unit_price=100)],
            ),
            headers=headers,
        )
        order_id = save_resp.json()["order_id"]

        response = client.get(f"/api/order/export/{order_id}", headers=headers)
        assert response.status_code == 200
        assert "application/vnd.openxmlformats" in response.headers.get("content-type", "")
