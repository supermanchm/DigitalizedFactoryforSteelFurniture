# 重新部署（最短步骤）

## 0) 进入目录运行脚本（通用）

脚本都在解压后的项目目录里，例如：

```bash
ssh user@server
cd /opt/steel-factory-v1.0.1
```

如果需要运行 `scripts/` 目录下的脚本：

```bash
cd /opt/steel-factory-v1.0.1
cd scripts
ls
./clear_all_app_data.sh
./seed_demo_quotation_data.sh
```

## 1) 本机重新打包

在项目根目录：

```bash
./scripts/package.sh v1.0.1
```

产物：`deploy/steel-factory-v1.0.1.tar.gz`

## 2) 上传到测试机并解压

```bash
scp deploy/steel-factory-v1.0.1.tar.gz user@server:/opt/

ssh user@server
cd /opt
tar xzf steel-factory-v1.0.1.tar.gz
cd steel-factory-v1.0.1
```

## 3) 测试机停旧版本（去旧目录执行）

```bash
cd /opt/steel-factory-vOLD
docker-compose down
```

> 说明：`down` 只停服务，不删数据库数据。

## 4) （可选）测试机删除数据库数据（清库重装才需要）

```bash
cd /opt/steel-factory-vOLD
docker-compose down -v
```

> 警告：`-v` 会删除 Postgres 数据卷（数据库数据清空）。

## 5) 测试机启动新版本（去新目录执行）

```bash
cd /opt/steel-factory-v1.0.1
./install.sh
```

如果你要“清库重装”，直接：

```bash
cd /opt/steel-factory-v1.0.1
FORCE_RESET_DB_VOLUME=1 ./install.sh
```

