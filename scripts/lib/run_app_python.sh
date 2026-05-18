#!/usr/bin/env bash
# 在 venv 或 docker app 容器内执行 Python（供 demo_data 等脚本复用）。
set -euo pipefail

_run_app_python() {
  local root="$1"
  local script="$2"
  shift 2
  cd "$root"

  if [[ -x "${root}/venv/bin/python" ]]; then
    export PROJECT_ROOT="$root"
    exec "${root}/venv/bin/python" "$script" "$@"
  fi

  local compose_cmd=()
  if docker compose version >/dev/null 2>&1; then
    compose_cmd=(docker compose)
  elif command -v docker-compose >/dev/null 2>&1; then
    compose_cmd=(docker-compose)
  else
    echo "未找到 ${root}/venv/bin/python，也未检测到 docker compose。" >&2
    echo "请先在部署目录执行 ./install.sh 启动服务，再运行本脚本。" >&2
    exit 1
  fi

  local app_id
  app_id="$("${compose_cmd[@]}" ps -q app 2>/dev/null || true)"
  if [[ -z "${app_id}" ]]; then
    echo "未检测到 app 容器在运行。请先执行 ./install.sh（或 docker compose up -d）。" >&2
    exit 1
  fi

  local rel_script container_script
  if [[ "$script" == "${root}/"* ]]; then
    rel_script="${script#"${root}/"}"
  else
    rel_script="$script"
  fi
  container_script="/app/${rel_script}"
  if [[ ! -f "${root}/${rel_script}" ]]; then
    echo "未找到脚本: ${root}/${rel_script}" >&2
    echo "若刚升级部署包，请确认 docker-compose.yml 已挂载 ./scripts:/app/scripts:ro 后执行 docker compose up -d。" >&2
    exit 1
  fi

  exec "${compose_cmd[@]}" exec -T app env PROJECT_ROOT="/app" python "$container_script" "$@"
}
