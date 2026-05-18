-- ============================================
-- 报价模块 - BOM 模型初始数据
-- ============================================
-- 执行: psql -U postgres -d steel_factory -f database/quotation_bom_init.sql

-- 1. 产品系列表
CREATE TABLE IF NOT EXISTS quotation.product_series (
    id SERIAL PRIMARY KEY,
    series_code VARCHAR(50) UNIQUE NOT NULL,
    series_name VARCHAR(100) NOT NULL,
    created_at TIMESTAMP DEFAULT NOW()
);

COMMENT ON TABLE quotation.product_series IS '产品系列表';
COMMENT ON COLUMN quotation.product_series.series_code IS '系列编码';
COMMENT ON COLUMN quotation.product_series.series_name IS '系列名称';

-- 2. BOM 模型表
CREATE TABLE IF NOT EXISTS quotation.bom_models (
    id SERIAL PRIMARY KEY,
    series_code VARCHAR(50) NOT NULL REFERENCES quotation.product_series(series_code) ON DELETE CASCADE,
    bom_code VARCHAR(50) UNIQUE NOT NULL,
    bom_name VARCHAR(200) NOT NULL,
    bom_content TEXT NOT NULL COMMENT '原始 BOM 内容（txt 格式）',
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

COMMENT ON TABLE quotation.bom_models IS 'BOM 模型表';
COMMENT ON COLUMN quotation.bom_models.bom_content IS '原始 BOM 内容，txt 格式：名称|规格|数量|材质';

-- 3. 插入产品系列（与 config.yaml 中的 design.product_series 对应）
INSERT INTO quotation.product_series (series_code, series_name) VALUES
    ('activity_cabinet', '活动柜'),
    ('wall_cabinet', '靠墙柜'),
    ('file_cabinet', '文件柜'),
    ('tool_cabinet', '工具柜'),
    ('locker_cabinet', '更衣柜')
ON CONFLICT (series_code) DO NOTHING;

-- 4. 插入 BOM 模型数据
-- 活动柜 - HDG-001
INSERT INTO quotation.bom_models (series_code, bom_code, bom_name, bom_content) VALUES
('activity_cabinet', 'HDG-001', 'HDG-001 京东款活动柜 800x600x800',
'侧板 | 600×1200×0.7 mm | 2 | SPCC 0.7mm
顶板 | 799×600×0.7 mm | 1 | SPCC 0.7mm
底板 | 799×600×0.7 mm | 1 | SPCC 0.7mm
背板 | 799×800×0.5 mm | 1 | SPCC 0.5mm
抽屉面板 | 750×220×0.7 mm | 3 | SPCC 0.7mm
抽屉侧板 | 550×200×0.6 mm | 6 | SPCC 0.6mm
抽屉背板 | 550×200×0.5 mm | 3 | SPCC 0.5mm
抽屉底板 | 550×420×0.5 mm | 3 | SPCC 0.5mm
滑轮组件 | Φ40mm | 4 | 钢制
门锁 | 凸轮锁 | 1 | 标准
铰链 | 普通钢 | 4 | 标准
粉末涂料 | 环氧聚酯 | 1.2 | kg
包装纸箱 | 三层瓦楞 | 1 | 个'),

('activity_cabinet', 'HDG-002', 'HDG-002 亚马逊款活动柜 600x500x700',
'侧板 | 500×1000×0.6 mm | 2 | SPCC 0.6mm
顶板 | 599×500×0.6 mm | 1 | SPCC 0.6mm
底板 | 599×500×0.6 mm | 1 | SPCC 0.6mm
背板 | 599×700×0.5 mm | 1 | SPCC 0.5mm
抽屉面板 | 550×180×0.6 mm | 2 | SPCC 0.6mm
抽屉侧板 | 450×160×0.5 mm | 4 | SPCC 0.5mm
抽屉背板 | 450×160×0.5 mm | 2 | SPCC 0.5mm
抽屉底板 | 450×320×0.5 mm | 2 | SPCC 0.5mm
滑轮组件 | Φ35mm | 4 | 简易
门锁 | 简易锁 | 1 | 标准
粉末涂料 | 环氧聚酯 | 0.8 | kg
包装纸箱 | 三层瓦楞 | 1 | 个'),

-- 靠墙柜
('wall_cabinet', 'HDG-003', 'HDG-003 企业款靠墙柜 1200x500x1800',
'侧板 | 500×1800×0.8 mm | 2 | SPCC 0.8mm
顶板 | 1199×500×0.8 mm | 1 | SPCC 0.8mm
底板 | 1199×500×0.8 mm | 1 | SPCC 0.8mm
背板 | 1199×1800×0.5 mm | 1 | SPCC 0.5mm
层板 | 1180×480×0.7 mm | 3 | SPCC 0.7mm
层板托 | 标准件 | 6 | 镀锌
门板 | 599×1780×0.7 mm | 2 | SPCC 0.7mm
门锁 | 普通锁 | 1 | 标准
铰链 | 普通钢 | 8 | 标准
调整脚 | M10 塑料 | 4 | 塑料
粉末涂料 | 环氧聚酯 | 2.5 | kg
包装护角 | 泡沫 | 1 | 套'),

-- 文件柜
('file_cabinet', 'HDG-004', 'HDG-004 标准文件柜 800x600x1800',
'侧板 | 600×1800×0.7 mm | 2 | SPCC 0.7mm
顶板 | 799×600×0.7 mm | 1 | SPCC 0.7mm
底板 | 799×600×0.7 mm | 1 | SPCC 0.7mm
背板 | 799×1800×0.5 mm | 1 | SPCC 0.5mm
挂斗 | 750×350×0.6 mm | 4 | SPCC 0.6mm
抽屉面板 | 750×180×0.7 mm | 4 | SPCC 0.7mm
抽屉侧板 | 550×160×0.6 mm | 8 | SPCC 0.6mm
抽屉背板 | 550×160×0.5 mm | 4 | SPCC 0.5mm
抽屉底板 | 550×320×0.5 mm | 4 | SPCC 0.5mm
导轨 | 二节 450mm | 4 | 钢制
门锁 | 联动锁 | 1 | 安全
铰链 | 普通钢 | 6 | 标准
粉末涂料 | 环氧聚酯 | 2.0 | kg
包装纸箱 | 五层瓦楞 | 1 | 个'),

-- 工具柜
('tool_cabinet', 'HDG-005', 'HDG-005 重型工具柜 900x600x1000',
'侧板 | 600×1000×1.0 mm | 2 | SPCC 1.0mm
顶板 | 899×600×1.0 mm | 1 | SPCC 1.0mm
底板 | 899×600×1.0 mm | 1 | SPCC 1.0mm
背板 | 899×1000×0.7 mm | 1 | SPCC 0.7mm
抽屉面板 | 850×200×1.0 mm | 3 | SPCC 1.0mm
抽屉侧板 | 550×180×0.8 mm | 6 | SPCC 0.8mm
抽屉背板 | 550×180×0.7 mm | 3 | SPCC 0.7mm
抽屉底板 | 550×420×0.8 mm | 3 | SPCC 0.8mm
导轨 | 三节重型 | 3 | 重型
门板 | 449×980×1.0 mm | 2 | SPCC 1.0mm
门锁 | 重型锁 | 1 | 安全
铰链 | 重型钢 | 4 | 重型
调整脚 | M12 钢制 | 4 | 钢制
粉末涂料 | 环氧聚酯 | 2.8 | kg
包装护角 | 泡沫 | 1 | 套'),

-- 更衣柜
('locker_cabinet', 'HDG-006', 'HDG-006 六门更衣柜 900x500x1800',
'侧板 | 500×1800×0.6 mm | 2 | SPCC 0.6mm
顶板 | 899×500×0.6 mm | 1 | SPCC 0.6mm
底板 | 899×500×0.6 mm | 1 | SPCC 0.6mm
背板 | 899×1800×0.5 mm | 1 | SPCC 0.5mm
隔板 | 880×480×0.6 mm | 5 | SPCC 0.6mm
门板 | 299×599×0.6 mm | 6 | SPCC 0.6mm
挂衣杆 | Φ25mm | 6 | 镀锌
衣架 | 标准件 | 6 | 镀锌
门锁 | 简易锁 | 6 | 标准
通风百叶 | 200×100mm | 6 | 钢制
铰链 | 普通钢 | 12 | 标准
调整脚 | M10 塑料 | 4 | 塑料
粉末涂料 | 环氧聚酯 | 2.2 | kg
包装护角 | 泡沫 | 1 | 套')
ON CONFLICT (bom_code) DO NOTHING;

-- 5. 创建索引
CREATE INDEX IF NOT EXISTS idx_bom_models_series ON quotation.bom_models(series_code);
CREATE INDEX IF NOT EXISTS idx_bom_models_code ON quotation.bom_models(bom_code);
