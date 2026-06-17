# 生产环境数据库全量同步操作指南

> 本地 → 175.27.159.30 一比一平移

## 0. 本地数据基线（迁移后校验用）

| 表名 | 记录数 |
|---|---|
| products.products | 6 |
| products.product_categories | 4 |
| products.boms | 58 |
| products.process_steps | 36 |
| products.quality_inspections | 22 |
| hardware.hardware_parts | 18 |
| platform.users | 1 |
| quotation.series_rates | 5 |

- 数据库总大小: **13 MB**
- 静态资产: **63 个文件, 8.4 MB** (`static/uploads/`)

---

## 1. 前置检查：SSH 连通性

```bash
# 先确认能 SSH 登录（按提示输入密码）
ssh root@175.27.159.30 "whoami && cat /etc/os-release | head -2"

# 如果 root 密码登录被禁，需先在服务器控制台启用：
#   1. 编辑 /etc/ssh/sshd_config → PermitRootLogin yes
#   2. systemctl restart sshd
```

## 2. 远端 PostgreSQL 环境准备

```bash
# SSH 登录远端后执行（如已有 PostgreSQL 可跳过安装）
ssh root@175.27.159.30 << 'REMOTE_SETUP'

# ── 检查 PostgreSQL 是否已安装 ──
psql --version || {
  echo "安装 PostgreSQL..."
  apt update && apt install -y postgresql postgresql-contrib
  systemctl enable --now postgresql
}

# ── 创建业务数据库 + 设置密码 ──
sudo -u postgres psql << 'SQL'
  ALTER USER postgres WITH PASSWORD 'NewStrongPass!123';
  CREATE DATABASE steel_factory OWNER postgres;
SQL

echo "远端 PostgreSQL 准备完成"
REMOTE_SETUP
```

## 3. Task 1：数据库全量管道迁移

**单行命令 — 本地直接管道到远端，零中间文件：**

```bash
# 在本地终端执行
PGPASSWORD='NewStrongPass!123' pg_dump \
  -U postgres -h 127.0.0.1 -p 5432 \
  -d steel_factory \
  --no-owner --no-privileges \
  --clean --if-exists \
  --create \
  -F c -Z 5 \
  | ssh root@175.27.159.30 \
  "PGPASSWORD='NewStrongPass!123' pg_restore \
    -U postgres -h 127.0.0.1 \
    -d steel_factory \
    --no-owner --no-privileges \
    --clean --if-exists \
    -j 4"
```

**如果远端 pg_restore 不支持管道输入（部分版本限制），用两步法：**

```bash
# Step A: 本地 dump + 压缩 → 传到远端
PGPASSWORD='NewStrongPass!123' pg_dump \
  -U postgres -h 127.0.0.1 -p 5432 \
  -d steel_factory \
  --no-owner --no-privileges \
  | gzip -c \
  | ssh root@175.27.159.30 "cat > /tmp/steel_factory.sql.gz"

# Step B: 在远端解压还原
ssh root@175.27.159.30 "
  gunzip -c /tmp/steel_factory.sql.gz \
  | PGPASSWORD='NewStrongPass!123' psql -U postgres -h 127.0.0.1 -d steel_factory
  rm -f /tmp/steel_factory.sql.gz
"
```

> 推荐 **两步法**（纯 SQL 格式），兼容性最好，13MB 的库几秒完成。

## 4. Task 2：静态资产增量推送

```bash
# 在本地终端执行（保留权限、时间戳、开压缩）
rsync -avz --progress \
  /Users/chenming/deliverables/DigitalizedFactoryforSteelFurniture/static/uploads/ \
  root@175.27.159.30:/opt/steel-factory/static/uploads/

# 如果远端项目路径不同，替换 /opt/steel-factory/ 为实际部署路径
# 查看远端项目路径：
#   ssh root@175.27.159.30 "find / -name 'main.py' -path '*/app/*' 2>/dev/null"
```

## 5. Task 3：远端 .env 配置

```bash
# SSH 到远端，编辑项目 .env
ssh root@175.27.159.30

# 编辑 .env（路径按实际部署目录调整）
cat > /opt/steel-factory/.env << 'EOF'
DATABASE_URL=postgresql+asyncpg://postgres:NewStrongPass!123@127.0.0.1:5432/steel_factory
DB_HOST=127.0.0.1
DB_PORT=5432
DB_NAME=steel_factory
DB_USER=postgres
DB_PASSWORD=NewStrongPass!123
DB_POOL_SIZE=10
DB_MAX_OVERFLOW=20
EOF
```

## 6. 迁移后验证

```bash
# 在远端执行 — 对比记录数是否与基线一致
ssh root@175.27.159.30 "PGPASSWORD='NewStrongPass!123' psql -U postgres -d steel_factory -c \"
SELECT 'products.products' AS tbl, count(*) FROM products.products
UNION ALL SELECT 'products.boms', count(*) FROM products.boms
UNION ALL SELECT 'products.process_steps', count(*) FROM products.process_steps
UNION ALL SELECT 'products.quality_inspections', count(*) FROM products.quality_inspections
UNION ALL SELECT 'hardware.hardware_parts', count(*) FROM hardware.hardware_parts
UNION ALL SELECT 'platform.users', count(*) FROM platform.users
UNION ALL SELECT 'quotation.series_rates', count(*) FROM quotation.series_rates
ORDER BY 1;
\""
```

预期输出应与上方基线表完全一致。

## 7. 重启应用服务

```bash
ssh root@175.27.159.30 "
  cd /opt/steel-factory
  # 如果用 systemd
  systemctl restart steel-factory
  # 或者用 docker
  # docker compose down && docker compose up -d
  # 或者直接 uvicorn
  # nohup python -m uvicorn app.main:app --host 0.0.0.0 --port 8001 &
"
```

---

## 快速执行清单（按顺序复制执行）

```bash
# ① 确认 SSH 连通
ssh root@175.27.159.30 "echo OK"

# ② 远端建库
ssh root@175.27.159.30 "sudo -u postgres psql -c \"CREATE DATABASE steel_factory OWNER postgres;\" 2>/dev/null; echo done"

# ③ 管道迁移数据库
PGPASSWORD='NewStrongPass!123' pg_dump -U postgres -h 127.0.0.1 -d steel_factory --no-owner --no-privileges | gzip -c | ssh root@175.27.159.30 "gunzip -c | PGPASSWORD='NewStrongPass!123' psql -U postgres -h 127.0.0.1 -d steel_factory"

# ④ 推送静态资产
rsync -avz --progress /Users/chenming/deliverables/DigitalizedFactoryforSteelFurniture/static/uploads/ root@175.27.159.30:/opt/steel-factory/static/uploads/

# ⑤ 远端验证记录数
ssh root@175.27.159.30 "PGPASSWORD='NewStrongPass!123' psql -U postgres -d steel_factory -c \"SELECT 'products' AS s, count(*) FROM products.products UNION ALL SELECT 'boms', count(*) FROM products.boms UNION ALL SELECT 'hardware', count(*) FROM hardware.hardware_parts;\""
```
