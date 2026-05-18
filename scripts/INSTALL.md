# 部署说明（给测试机/服务器）

`scripts/package.sh` 会生成一个交付包：`deploy/steel-factory-<version>.tar.gz`。

## 测试机部署（推荐）

前置要求：

- Linux x86_64
- 已安装 Docker + Docker Compose（`docker compose` 或 `docker-compose`）

在打包机上拿到 `deploy/steel-factory-<version>.tar.gz` 后，上传到测试机并执行：

```bash
scp deploy/steel-factory-<version>.tar.gz user@server:/opt/

ssh user@server
cd /opt
tar xzf steel-factory-<version>.tar.gz
cd steel-factory-<version>

./install.sh
```

`install.sh` 会自动完成：

- `docker load` 加载离线镜像（`images/*.tar`）
- 生成 `.env`（从 `.env.example` 复制）并自动生成 `DB_PASSWORD`（若是占位符）
- 创建数据目录 `data/`（属主为当前登录用户，避免容器写入后变成 `root:root`）
- 将 `APP_UID` / `APP_GID` 写入 `.env`，与宿主机部署用户一致
- 启动服务：`docker compose up -d`

部署完成后访问：

- `http://<server-ip>:<WEB_PORT>`（默认 `WEB_PORT=80`）
- 默认账号：`admin / admin123`（首次登录后请尽快修改密码）

## 常见问题：app 报错 `password authentication failed for user "postgres"`

说明 **`.env` 里的 `DB_PASSWORD` 与已有 Postgres 数据卷里保存的密码不一致**（例如删过 `.env` 重装、或手动改过数据库密码）。

- **测试环境可清空库**，在解压目录执行后重跑 `./install.sh`：

```bash
docker-compose down -v   # 无 sudo 时请用管理员或加入 docker 组
./install.sh
```

- 或临时强制重装（等价于上面有 down -v）：`FORCE_RESET_DB_VOLUME=1 ./install.sh`

> 初次由脚本从占位符生成随机 `DB_PASSWORD` 时，`install.sh` 会自动做一次 `compose down -v`，避免与旧卷密码冲突。

## 常见问题：`data/` 下文件属主是 `root:root`

旧版本容器以 root 写挂载目录会导致此问题。升级到新镜像后执行：

```bash
# 在部署目录，用部署账号 fyq 执行（不要用 sudo 跑 install）
chown -R "$(id -u):$(id -g)" data
docker compose up -d --force-recreate app
```

新包 `install.sh` 会自动设置 `APP_UID`/`APP_GID`，容器启动时会修正挂载目录属主并以该用户运行应用。

## 常用修改

- 修改端口/密钥：编辑 `.env`，然后执行 `docker compose up -d`
- 修改业务配置：编辑部署目录下的 `config.yaml`
  - 多数配置会在服务重新读取配置时生效；如果修改后未立即看到变化，可执行 `docker compose restart app`
