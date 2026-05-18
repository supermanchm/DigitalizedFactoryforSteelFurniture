#!/bin/bash
# 启动前将 bind mount 目录属主改为部署用户，避免宿主机出现 root:root 文件。
set -euo pipefail

APP_UID="${APP_UID:-1000}"
APP_GID="${APP_GID:-1000}"

writable_dirs=(
  /app/backend/uploads
  /app/logs
  /app/backend/static/assets/qrcodes
)

for dir in "${writable_dirs[@]}"; do
  mkdir -p "$dir"
  chown -R "${APP_UID}:${APP_GID}" "$dir" 2>/dev/null || true
done

exec gosu "${APP_UID}:${APP_GID}" "$@"
