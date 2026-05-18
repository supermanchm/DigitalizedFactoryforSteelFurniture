#!/usr/bin/env bash
# 清空当前数据库内各业务 schema 表数据（保留表结构）。
#
# 用法：
#   ./scripts/clear_all_app_data.sh          # 预览将清空的表
#   ./scripts/clear_all_app_data.sh --yes    # 确认清空
#
# 覆盖 schema：platform, design, quotation, order, production_plan,
#               production_report, equipment, maintenance
#
# 实现见 scripts/demo_data.py
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/lib/run_app_python.sh
source "${ROOT}/scripts/lib/run_app_python.sh"
_run_app_python "$ROOT" "${ROOT}/scripts/demo_data.py" clear "$@"
