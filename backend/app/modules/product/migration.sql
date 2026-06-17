-- ============================================================
-- 产品管理模块 - 数据库初始化脚本
--
-- PostgreSQL 版本（项目标准）
--
-- 注意：.step 图纸作为二进制数据存入 BYTEA 字段。
-- 如迁移到 MySQL，请将 BYTEA 替换为 LONGBLOB，
-- 并将 bytea_output 相关注释替换为 max_allowed_packet 设置说明。
-- ============================================================

BEGIN;

-- 1. Schema
CREATE SCHEMA IF NOT EXISTS products;

-- 2. 产品分类表（自引用树形结构）
CREATE TABLE IF NOT EXISTS products.product_categories (
    id              SERIAL PRIMARY KEY,
    name            VARCHAR(100)    NOT NULL,
    parent_id       INTEGER         REFERENCES products.product_categories(id) ON DELETE SET NULL,
    sort_order      INTEGER         DEFAULT 0,
    created_at      TIMESTAMP       NOT NULL DEFAULT now(),
    updated_at      TIMESTAMP       NOT NULL DEFAULT now()
);

-- 根节点索引，加速树查询
CREATE INDEX IF NOT EXISTS idx_categories_parent ON products.product_categories(parent_id);

-- 3. 产品表
CREATE TABLE IF NOT EXISTS products.products (
    id              SERIAL PRIMARY KEY,
    name            VARCHAR(200)    NOT NULL,
    category_id     INTEGER         REFERENCES products.product_categories(id) ON DELETE SET NULL,
    material        VARCHAR(100)    DEFAULT '',
    version         VARCHAR(50)     DEFAULT 'v1.0',
    -- 图纸二进制数据（.step 文件）
    -- PostgreSQL BYTEA 单字段最大 1 GB（实际受服务器内存限制）。
    -- 若迁移至 MySQL，需替换为 LONGBLOB（最大 4 GB），
    -- 并确保 my.cnf 中 max_allowed_packet >= 文件大小（建议 256M 起）。
    step_file_data  BYTEA,
    step_file_name  VARCHAR(255)    DEFAULT '',
    created_at      TIMESTAMP       NOT NULL DEFAULT now(),
    updated_at      TIMESTAMP       NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_products_category ON products.products(category_id);

-- 4. 预置默认分类
INSERT INTO products.product_categories (id, name, parent_id, sort_order) VALUES
    (1, '标准件',   NULL, 1),
    (2, '定制件',   NULL, 2),
    (3, '螺栓',     1,    1),
    (4, '齿轮',     1,    2),
    (5, '垫圈',     1,    3),
    (6, '螺母',     1,    4),
    (7, '销轴',     1,    5),
    (8, '结构支架', 2,    1),
    (9, '连接板',   2,    2),
    (10,'壳体',     2,    3),
    (11,'转轴',     2,    4)
ON CONFLICT DO NOTHING;

-- 序列从 12 继续（避免与预置数据冲突）
SELECT setval('products.product_categories_id_seq', 12, false);

-- 5. 产品表新增字段（增量迁移）
ALTER TABLE products.products ADD COLUMN IF NOT EXISTS status VARCHAR(20) DEFAULT 'active';
ALTER TABLE products.products ADD COLUMN IF NOT EXISTS exploded_drawing_data BYTEA;
ALTER TABLE products.products ADD COLUMN IF NOT EXISTS explosion_config JSONB;

COMMIT;
