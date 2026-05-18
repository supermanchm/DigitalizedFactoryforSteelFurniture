-- 升级已有库：订单表增加「订单金额」列（新部署由 ORM create_all 即可，无需手工执行）
ALTER TABLE "order"."orders"
  ADD COLUMN IF NOT EXISTS total_amount NUMERIC(12, 2) NOT NULL DEFAULT 0;

COMMENT ON COLUMN "order"."orders".total_amount IS '订单金额';
COMMENT ON COLUMN "order"."orders".order_date IS '计划交付日期（YYYY-MM-DD）';
