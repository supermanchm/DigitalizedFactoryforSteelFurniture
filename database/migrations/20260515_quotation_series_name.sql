-- 报价单表补齐 series_name / unit_price（与 ORM 一致；init_db 启动时也会执行 IF NOT EXISTS）
ALTER TABLE quotation.quotations ADD COLUMN IF NOT EXISTS series_name VARCHAR(100);
ALTER TABLE quotation.quotations ADD COLUMN IF NOT EXISTS unit_price NUMERIC(10, 2);

COMMENT ON COLUMN quotation.quotations.series_name IS '产品系列名称快照(保存时从 series_rates 写入)';
COMMENT ON COLUMN quotation.quotations.unit_price IS '含税单价(元/件)';
