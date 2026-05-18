# 测试报告

本目录包含数字化钢制家具工厂系统的单元测试和集成测试。

## 测试模块

### 1. Design 模块 (`test_design.py`)
- AI 参数提取（支持文本、图片、多轮对话）
- 设计记录 CRUD
- 配置加载（柜体类型、字段配置）
- 参数校验

### 2. Quotation 模块 (`test_quotation.py`)
- BomParser 四种格式解析（txt/csv/xlsx/xls）
- BomCostCalculator 成本计算引擎
- 报价单 CRUD
- 报表生成与导出
- 主数据管理（产品系列、费率、物料单价）

### 3. Order 模块 (`test_order.py`)
- AI 订单信息提取
- 文件解析（多格式）
- 订单 CRUD
- Excel 导出
- 订单编号生成
- 状态流转

### 4. Platform 模块 (`test_platform.py`)
- 用户登录认证
- Token 生成/验证/过期
- 用户 CRUD
- 菜单权限控制
- 密码哈希
- 预设管理员初始化

### 5. Production Report 模块 (`test_production_report.py`)
- 报工任务查询
- 报工提交
- 报工记录查询

## 运行测试

### 运行所有单元测试
```bash
pytest tests/ -v
```

### 运行特定模块测试
```bash
pytest tests/test_design.py -v
pytest tests/test_quotation.py -v
pytest tests/test_order.py -v
pytest tests/test_platform.py -v
pytest tests/test_production_report.py -v
```

### 运行集成测试（需要数据库）
```bash
pytest tests/ -v -m integration
```

### 生成测试覆盖率报告
```bash
pytest tests/ --cov=backend/app --cov-report=html
```

## 测试标记

- `@pytest.mark.integration`: 集成测试，需要数据库连接
- `@pytest.mark.slow`: 慢速测试

## 测试固件

每个测试模块都包含以下 fixture：
- `client`: FastAPI TestClient 实例
- `mock_llm_*`: Mock LLM 调用（避免真实 API 调用）

## 注意事项

1. `integration` 标记用于需要数据库的测试
2. LLM 相关测试已 mock，不需要真实 API key
3. 文件上传测试需要真实的文件路径
