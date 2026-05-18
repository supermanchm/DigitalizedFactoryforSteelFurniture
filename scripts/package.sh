#!/usr/bin/env bash
# =====================================================================
#
# 兼容性提示：
# - 请用 bash 运行（不要用 sh）。如果误用 sh，本脚本会自动切换到 bash。
# 钢制家具数字化工厂 - 发布打包脚本（只负责输出部署包）
# ---------------------------------------------------------------------
# 用法：
#   ./scripts/package.sh v1.0.0
#
# 产物：
#   deploy/steel-factory-vX.Y.Z.tar.gz
#
# 包内包含：
#   - docker-compose.yml
#   - .env.example
#   - config.yaml
#   - INSTALL.md（部署手册，不依赖任何脚本）
#   - images/*.tar（可选：离线部署用镜像）
# =====================================================================
if [ -z "${BASH_VERSION:-}" ]; then
  exec bash "$0" "$@"
fi

set -euo pipefail

VERSION="${1:-}"
if [ -z "$VERSION" ]; then
  echo "用法: $0 <version>，例如 $0 v1.0.0" >&2
  exit 1
fi

if [[ ! "$VERSION" =~ ^v[0-9]+\.[0-9]+\.[0-9]+(-[A-Za-z0-9.-]+)?$ ]]; then
  echo "[WARN] 版本号 '${VERSION}' 不符合 vX.Y.Z 规范，仍将继续" >&2
fi

cd "$(dirname "$(readlink -f "$0")")/.."
ROOT="$(pwd)"

RELEASE_NAME="steel-factory-${VERSION}"
RELEASE_DIR="deploy/${RELEASE_NAME}"

log() { echo "[$(date +%H:%M:%S)] $*"; }

COMPOSE=()
if docker compose version >/dev/null 2>&1; then
  COMPOSE=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE=(docker-compose)
else
  echo "[ERROR] 未检测到 docker compose。请安装 Docker 24+（自带 compose v2）或安装 docker-compose。" >&2
  exit 1
fi

log "[1/5] 构建镜像 ${VERSION}..."
# 在部分受限网络/代理环境中，buildx/bake 的鉴权请求可能失败。
# 打包脚本优先选择兼容性更好的 legacy builder。
DOCKER_BUILDKIT=0 COMPOSE_DOCKER_CLI_BUILD=0 COMPOSE_BAKE=0 VERSION="$VERSION" "${COMPOSE[@]}" build --pull

log "[2/5] 准备 release 目录..."
rm -rf "$RELEASE_DIR"
mkdir -p "$RELEASE_DIR/images"

log "[3/5] 导出镜像..."
APP_IMG="steel-factory/app:${VERSION}"
WEB_IMG="steel-factory/web:${VERSION}"
DB_IMG="postgres:16-alpine"

# 确保基础 db 镜像也在离线包里（测试机不通外网时必须）
log "拉取 db 镜像 ${DB_IMG}..."
docker pull "$DB_IMG" >/dev/null

docker save "$APP_IMG" -o "$RELEASE_DIR/images/steel-factory-app-${VERSION}.tar"
docker save "$WEB_IMG" -o "$RELEASE_DIR/images/steel-factory-web-${VERSION}.tar"
docker save "$DB_IMG"  -o "$RELEASE_DIR/images/postgres-16-alpine.tar"

log "[4/5] 复制部署文件..."
cp docker-compose.yml "$RELEASE_DIR/docker-compose.yml"
cp .env.example "$RELEASE_DIR/.env.example"
cp backend/app/config.yaml "$RELEASE_DIR/config.yaml"
[ -f scripts/INSTALL.md ] && cp scripts/INSTALL.md "$RELEASE_DIR/INSTALL.md"

log "[4.2/5] 复制运维脚本（scripts/*.sh、lib/、demo_data.py、REDEPLOY.md）..."
mkdir -p "$RELEASE_DIR/scripts"
if ls scripts/*.sh >/dev/null 2>&1; then
  cp scripts/*.sh "$RELEASE_DIR/scripts/"
  chmod +x "$RELEASE_DIR/scripts/"*.sh || true
fi
if [ -d scripts/lib ]; then
  mkdir -p "$RELEASE_DIR/scripts/lib"
  cp -a scripts/lib/. "$RELEASE_DIR/scripts/lib/"
  chmod +x "$RELEASE_DIR/scripts/lib/"*.sh 2>/dev/null || true
fi
[ -f scripts/demo_data.py ] && cp scripts/demo_data.py "$RELEASE_DIR/scripts/demo_data.py"
[ -f scripts/REDEPLOY.md ] && cp scripts/REDEPLOY.md "$RELEASE_DIR/scripts/REDEPLOY.md"

log "[4.5/5] 生成一键安装脚本..."
cat >"$RELEASE_DIR/install.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail

if [ -z "${BASH_VERSION:-}" ]; then
  exec bash "$0" "$@"
fi

cd "$(dirname "$(readlink -f "$0")")"

log() { echo "[$(date +%H:%M:%S)] $*"; }
err() { echo "[ERROR] $*" >&2; }

is_port_in_use() {
  local port="$1"
  (echo >/dev/tcp/127.0.0.1/"$port") >/dev/null 2>&1
}

pick_free_port() {
  local base="${1:-5432}"
  local candidates=("$base" 5433 5434 5435 5442 5452 55432)
  local p
  for p in "${candidates[@]}"; do
    if ! is_port_in_use "$p"; then
      echo "$p"
      return 0
    fi
  done
  return 1
}

pick_free_web_port() {
  local base="${1:-80}"
  local candidates=("$base" 8080 8081 8000 8001 3000 3001 8888)
  local p
  for p in "${candidates[@]}"; do
    if ! is_port_in_use "$p"; then
      echo "$p"
      return 0
    fi
  done
  return 1
}

COMPOSE=()
if docker compose version >/dev/null 2>&1; then
  COMPOSE=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE=(docker-compose)
else
  err "未检测到 docker compose。请安装 Docker 24+（自带 compose v2）或安装 docker-compose。"
  exit 1
fi

log "加载离线镜像（如存在）..."
if [ -d images ] && ls images/*.tar >/dev/null 2>&1; then
  for img in images/*.tar; do
    log "  - $(basename "$img")"
    docker load -i "$img" >/dev/null
  done
else
  log "未发现 images/*.tar，跳过 docker load"
fi

set_env_kv() {
  local k="$1" v="$2"
  if grep -qE "^${k}=" .env; then
    sed -i.bak "s|^${k}=.*|${k}=${v}|" .env
  else
    printf "\n%s=%s\n" "$k" "$v" >> .env
  fi
  rm -f .env.bak
}

log "准备 .env ..."
if [ -f .env ]; then
  # 需求：升级时希望 .env.example 的变更（如 LLM 配置）能生效。
  # 但不能直接覆盖整个 .env，否则会把 DB_PASSWORD/端口等现场配置覆盖掉，
  # 甚至导致每次 install 都生成新 DB_PASSWORD 并触发 down -v（清库）。
  DB_PASSWORD_OLD="$(grep -E '^DB_PASSWORD=' .env | head -1 | cut -d= -f2- || true)"
  WEB_PORT_OLD="$(grep -E '^WEB_PORT=' .env | head -1 | cut -d= -f2- || true)"
  DB_PORT_OLD="$(grep -E '^DB_PORT=' .env | head -1 | cut -d= -f2- || true)"
  cp .env.example .env

  if [ -n "${DB_PASSWORD_OLD:-}" ] && ! echo "$DB_PASSWORD_OLD" | grep -q '__will_be_generated_on_install__'; then
    if grep -qE '^DB_PASSWORD=' .env; then
      sed -i.bak "s|^DB_PASSWORD=.*$|DB_PASSWORD=${DB_PASSWORD_OLD}|" .env
    else
      printf "\nDB_PASSWORD=%s\n" "${DB_PASSWORD_OLD}" >> .env
    fi
    rm -f .env.bak
  fi

  if [ -n "${WEB_PORT_OLD:-}" ]; then
    if grep -qE '^WEB_PORT=' .env; then
      sed -i.bak "s|^WEB_PORT=.*$|WEB_PORT=${WEB_PORT_OLD}|" .env
    else
      printf "\nWEB_PORT=%s\n" "${WEB_PORT_OLD}" >> .env
    fi
    rm -f .env.bak
  fi

  if [ -n "${DB_PORT_OLD:-}" ]; then
    if grep -qE '^DB_PORT=' .env; then
      sed -i.bak "s|^DB_PORT=.*$|DB_PORT=${DB_PORT_OLD}|" .env
    else
      printf "\nDB_PORT=%s\n" "${DB_PORT_OLD}" >> .env
    fi
    rm -f .env.bak
  fi

else
  cp .env.example .env
fi

DEPLOY_UID="$(id -u)"
DEPLOY_GID="$(id -g)"
set_env_kv APP_UID "${DEPLOY_UID}"
set_env_kv APP_GID "${DEPLOY_GID}"

log "准备运行目录 (属主: ${DEPLOY_UID}:${DEPLOY_GID})..."
mkdir -p data/uploads/quotation_reports data/qrcodes data/logs
chown -R "${DEPLOY_UID}:${DEPLOY_GID}" data 2>/dev/null || true

WEB_PORT_CURRENT="$(grep -E '^WEB_PORT=' .env | head -1 | cut -d= -f2 | tr -d ' \"' || true)"
WEB_PORT_CURRENT="${WEB_PORT_CURRENT:-80}"
if is_port_in_use "$WEB_PORT_CURRENT"; then
  NEW_WEB_PORT="$(pick_free_web_port "$WEB_PORT_CURRENT" || true)"
  if [ -z "${NEW_WEB_PORT:-}" ]; then
    err "WEB_PORT=${WEB_PORT_CURRENT} 已被占用，且未找到可用端口。请手动修改 .env 中 WEB_PORT。"
    exit 1
  fi
  log "检测到 WEB_PORT=${WEB_PORT_CURRENT} 被占用，自动调整为 WEB_PORT=${NEW_WEB_PORT}"
  if grep -qE '^WEB_PORT=' .env; then
    sed -i.bak "s|^WEB_PORT=.*$|WEB_PORT=${NEW_WEB_PORT}|" .env
  else
    printf "\nWEB_PORT=%s\n" "${NEW_WEB_PORT}" >> .env
  fi
  rm -f .env.bak
fi

DB_PORT_CURRENT="$(grep -E '^DB_PORT=' .env | head -1 | cut -d= -f2 | tr -d ' \"' || true)"
DB_PORT_CURRENT="${DB_PORT_CURRENT:-5432}"
if is_port_in_use "$DB_PORT_CURRENT"; then
  NEW_DB_PORT="$(pick_free_port "$DB_PORT_CURRENT" || true)"
  if [ -z "${NEW_DB_PORT:-}" ]; then
    err "DB_PORT=${DB_PORT_CURRENT} 已被占用，且未找到可用端口。请手动修改 .env 中 DB_PORT。"
    exit 1
  fi
  log "检测到 DB_PORT=${DB_PORT_CURRENT} 被占用，自动调整为 DB_PORT=${NEW_DB_PORT}"
  if grep -qE '^DB_PORT=' .env; then
    sed -i.bak "s|^DB_PORT=.*$|DB_PORT=${NEW_DB_PORT}|" .env
  else
    printf "\nDB_PORT=%s\n" "${NEW_DB_PORT}" >> .env
  fi
  rm -f .env.bak
fi

NEW_DB_SECRET=0
if grep -q '^DB_PASSWORD=__will_be_generated_on_install__' .env; then
  log "生成强随机 DB_PASSWORD..."
  if command -v openssl >/dev/null 2>&1; then
    DB_PASS=$(openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c 32)
  else
    DB_PASS=$(head -c 4096 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 32)
  fi
  sed -i.bak "s|DB_PASSWORD=__will_be_generated_on_install__|DB_PASSWORD=${DB_PASS}|" .env
  rm -f .env.bak
  NEW_DB_SECRET=1
fi

# Postgres 数据卷只在首次初始化时写入密码；后续若改了 DB_PASSWORD 而卷仍在，会一直报密码错误。
if [ "${NEW_DB_SECRET:-0}" = "1" ] || [ "${FORCE_RESET_DB_VOLUME:-0}" = "1" ]; then
  if [ "${FORCE_RESET_DB_VOLUME:-0}" = "1" ]; then
    log "FORCE_RESET_DB_VOLUME=1：将删除本项目的 Postgres 卷并重建（数据库数据清空）。"
  else
    log "本次为新设定的 DB_PASSWORD，清理可能存在的旧 Postgres 卷，避免与新密码不一致。"
  fi
  "${COMPOSE[@]}" down -v 2>/dev/null || true
fi

log "启动服务..."
"${COMPOSE[@]}" up -d

log "完成。"
WEB_PORT_FINAL="$(grep -E '^WEB_PORT=' .env | head -1 | cut -d= -f2 | tr -d ' \"' || echo 80)"
WEB_PORT_FINAL="${WEB_PORT_FINAL:-80}"
log "访问: http://<server-ip>:${WEB_PORT_FINAL}"
EOF
chmod +x "$RELEASE_DIR/install.sh"

# 固化 docker-compose.yml 中的 ${VERSION:-dev} 占位符为具体版本号
sed -i.bak "s|\${VERSION:-dev}|${VERSION}|g" "$RELEASE_DIR/docker-compose.yml"
rm -f "$RELEASE_DIR/docker-compose.yml.bak"

log "[5/5] 打 tar.gz..."
mkdir -p deploy
TARBALL="deploy/${RELEASE_NAME}.tar.gz"
( cd deploy && tar czf "${RELEASE_NAME}.tar.gz" "${RELEASE_NAME}" )

rm -rf "$RELEASE_DIR"

echo
echo "[OK] 已生成部署包: ${TARBALL}"
ls -lh "$TARBALL"

echo
echo "下一步：把 tar.gz 给服务器，按 INSTALL.md 手工部署即可。"
