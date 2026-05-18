"""Quotation 模块（智能报价）测试用例。

覆盖：
- BOM 解析（txt/csv）
- 成本计算
- 报价 CRUD
- 主数据管理（产品系列/费率/物料）
"""
import io

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.quotation.bom_parser import BomParser
from app.modules.quotation.calculator import BomCostCalculator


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
# 1. BOM 解析（纯单元测试）
# ===========================================================================

class TestBomParserTxt:
    """测试 TXT 格式 BOM 解析。"""

    def test_parse_standard_4column(self):
        """解析标准 4 列管道分隔 BOM。"""
        content = "侧板 | 600x1200x0.7 mm | 2 | SPCC 0.7mm\n顶板 | 799x600x0.7 mm | 1 | SPCC 0.7mm\n".encode("utf-8")
        items = BomParser().parse(content, "test.txt")
        assert len(items) == 2
        assert items[0].name == "侧板"
        assert items[0].quantity == 2.0
        assert items[0].material == "SPCC 0.7mm"

    def test_parse_skips_header_lines(self):
        """解析时应跳过以 #、BOM、总计开头的行。"""
        content = "# 这是一个注释\nBOM 清单\n侧板 | 600x600 | 1 | 钢板\n总计: 1\n".encode("utf-8")
        items = BomParser().parse(content, "test.txt")
        assert len(items) == 1
        assert items[0].name == "侧板"

    def test_parse_3column_format(self):
        """解析 3 列格式（无材质列），材质应为空。"""
        content = "侧板 | 600x600 | 1\n".encode("utf-8")
        items = BomParser().parse(content, "test.txt")
        assert len(items) == 1
        assert items[0].name == "侧板"
        assert items[0].quantity == 1.0
        assert items[0].material == ""


class TestBomParserCsv:
    """测试 CSV 格式 BOM 解析。"""

    def test_parse_csv_with_headers(self):
        """解析带表头的 CSV BOM。"""
        content = "物料名称,规格,数量,材质\n侧板,600x600,2,SPCC\n".encode("utf-8")
        items = BomParser().parse(content, "test.csv")
        assert len(items) >= 1


class TestBomParserUnitInference:
    """测试单位推断。"""

    def test_infer_unit_for_paint(self):
        """粉末涂料应推断为 kg。"""
        parser = BomParser()
        assert parser._infer_unit("粉末涂料") == "kg"

    def test_infer_unit_for_corner_guard(self):
        """护角应推断为套。"""
        parser = BomParser()
        assert parser._infer_unit("包装护角") == "套"

    def test_infer_unit_default(self):
        """其他物料默认单位为个。"""
        parser = BomParser()
        assert parser._infer_unit("门锁") == "个"


# ===========================================================================
# 2. 成本计算（纯单元测试）
# ===========================================================================

class TestBomCostCalculator:
    """测试成本计算引擎。"""

    def _make_calculator(self):
        return BomCostCalculator(config={
            "quotation_config": {
                "waste_rate": 0.03,
                "manufacture_rate": 0.25,
                "management_rate": 0.10,
            },
            "profit_margin": 0.20,
            "tax_rate": 0.13,
        })

    def test_calculate_basic(self):
        """测试基本成本计算。"""
        calc = self._make_calculator()
        bom_items = [
            {"name": "钢板", "spec": "1mm", "material": "SPCC", "quantity": 10, "unit": "个", "unit_price": 50, "subtotal": 500},
        ]
        result = calc.calculate(bom_items=bom_items, quantity=1)
        assert "material_cost" in result
        assert result["material_cost"] == 500
        assert "total_amount" in result

    def test_calculate_default_rates(self):
        """测试未指定费率时使用默认值。"""
        calc = self._make_calculator()
        bom_items = [
            {"name": "钢板", "spec": "1mm", "material": "SPCC", "quantity": 5, "unit": "个", "unit_price": 100, "subtotal": 500},
        ]
        result = calc.calculate(bom_items=bom_items, quantity=2)
        assert result["waste_rate"] == 0.03
        assert result["tax"]["rate"] == 0.13
        assert "profit" in result
        assert "amount" in result["profit"]

    def test_calculate_zero_quantity(self):
        """测试生产数量为 0 时的计算。"""
        calc = self._make_calculator()
        bom_items = [
            {"name": "钢板", "quantity": 1, "unit_price": 100, "subtotal": 100},
        ]
        result = calc.calculate(bom_items=bom_items, quantity=0)
        assert result["material_cost"] == 0


# ===========================================================================
# 3. 报价 API（集成测试）
# ===========================================================================

class TestQuotationAPI:
    """测试报价 API 端点。"""

    @pytest.mark.integration
    def test_parse_bom_endpoint(self, client, admin_token):
        """测试 POST /api/quotation/parse-bom。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        content = "侧板 | 600x600 | 2 | SPCC\n顶板 | 800x600 | 1 | SPCC\n".encode("utf-8")
        response = client.post(
            "/api/quotation/parse-bom",
            files={"file": ("test.txt", io.BytesIO(content), "text/plain")},
            headers=headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data

    @pytest.mark.integration
    def test_calculate_endpoint(self, client, admin_token):
        """测试 POST /api/quotation/calculate。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        payload = {
            "product_name": "活动柜",
            "quantity": 10,
            "bom_items": [
                {"name": "侧板", "spec": "600x600", "quantity": 2, "unit": "个", "unit_price": 50},
            ],
        }
        response = client.post("/api/quotation/calculate", json=payload, headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data

    @pytest.mark.integration
    def test_save_quotation(self, client, admin_token):
        """测试 POST /api/quotation/save。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        payload = {
            "product_name": "活动柜",
            "quantity": 5,
            "customer_name": "测试客户",
            "bom_items": [
                {"name": "侧板", "spec": "600x600", "quantity": 2, "unit": "个", "unit_price": 50},
            ],
            "calculation_result": {
                "material_cost": 100,
                "waste_cost": 3,
                "manufacture_cost": 25.75,
                "management_cost": 12.88,
                "total_cost": 141.63,
                "profit": {"margin": 0.20, "amount": 28.33},
                "tax": {"rate": 0.13, "amount": 21.99},
                "total_amount": 191.95,
            },
        }
        response = client.post("/api/quotation/save", json=payload, headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "quotation_id" in data

    @pytest.mark.integration
    def test_list_quotations(self, client, admin_token):
        """测试 GET /api/quotation/list。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/quotation/list", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data
        assert "total" in data

    @pytest.mark.integration
    def test_get_config(self, client, admin_token):
        """测试 GET /api/quotation/config。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/quotation/config", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True


class TestMasterDataAPI:
    """测试主数据管理 API。"""

    @pytest.mark.integration
    def test_get_product_series(self, client, admin_token):
        """测试获取产品系列列表。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/quotation/product-series", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True

    @pytest.mark.integration
    def test_get_series_rate(self, client, admin_token):
        """测试获取系列费率。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/quotation/series-rates/activity_cabinet", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True

    @pytest.mark.integration
    def test_list_material_prices(self, client, admin_token):
        """测试获取物料单价列表。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/quotation/material-prices", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True

    @pytest.mark.integration
    def test_upsert_material_price(self, client, admin_token):
        """测试新增物料单价。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        payload = {
            "material_name": "测试钢板",
            "model": "1mm",
            "unit": "个",
            "purchase_price": 55.0,
        }
        response = client.put("/api/quotation/material-prices", json=payload, headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True

    @pytest.mark.integration
    def test_get_bom_models(self, client, admin_token):
        """测试获取 BOM 型号列表。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        response = client.get("/api/quotation/bom-models", headers=headers)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True


class TestReportExportAPI:
    """测试报表导出 API。"""

    @pytest.mark.integration
    def test_generate_approval_report(self, client, admin_token):
        """测试生成报价审批表。"""
        # 先保存一个报价单
        headers = {"Authorization": f"Bearer {admin_token}"}
        save_payload = {
            "product_name": "活动柜",
            "quantity": 10,
            "bom_items": [
                {"name": "侧板", "spec": "600x600", "quantity": 2, "unit": "个", "unit_price": 50},
            ],
            "calculation_result": {
                "material_cost": 1000,
                "waste_cost": 30,
                "manufacture_cost": 257.5,
                "management_cost": 128.75,
                "total_cost": 1416.25,
                "profit": {"margin": 0.20, "amount": 283.25},
                "tax": {"rate": 0.13, "amount": 219.93},
                "total_amount": 1919.43,
            },
        }
        save_resp = client.post("/api/quotation/save", json=save_payload, headers=headers)
        if save_resp.status_code != 200:
            pytest.skip("无法保存报价单")
        quotation_id = save_resp.json()["quotation_id"]

        # 生成审批表
        resp = client.post(
            f"/api/quotation/generate-approval-report/{quotation_id}",
            headers=headers,
        )
        assert resp.status_code == 200

    @pytest.mark.integration
    def test_generate_cost_lock_report(self, client, admin_token):
        """测试生成成本锁定表。"""
        headers = {"Authorization": f"Bearer {admin_token}"}
        save_payload = {
            "product_name": "活动柜",
            "quantity": 5,
            "bom_items": [
                {"name": "侧板", "quantity": 2, "unit_price": 50},
            ],
            "calculation_result": {
                "material_cost": 500,
                "waste_cost": 15,
                "manufacture_cost": 128.75,
                "management_cost": 64.38,
                "total_cost": 708.13,
                "profit": {"margin": 0.20, "amount": 141.63},
                "tax": {"rate": 0.13, "amount": 110.49},
                "total_amount": 960.25,
            },
        }
        save_resp = client.post("/api/quotation/save", json=save_payload, headers=headers)
        if save_resp.status_code != 200:
            pytest.skip("无法保存报价单")
        quotation_id = save_resp.json()["quotation_id"]

        resp = client.post(
            f"/api/quotation/generate-cost-lock-report/{quotation_id}",
            headers=headers,
        )
        assert resp.status_code == 200
