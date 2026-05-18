#!/usr/bin/env bash
# 向测试环境写入全模块演示数据（平台/设计/报价/订单/排产/报工/设备/维保）。
#
# 用法：
#   ./scripts/seed_demo_quotation_data.sh          # 预览将写入的内容
#   ./scripts/seed_demo_quotation_data.sh --yes    # 写入数据库
#
# 建议空库流程：
#   ./scripts/clear_all_app_data.sh --yes
#   ./scripts/seed_demo_quotation_data.sh --yes
#
# 实现见 scripts/demo_data.py（本脚本为兼容旧名称的入口）。
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/lib/run_app_python.sh
source "${ROOT}/scripts/lib/run_app_python.sh"
_run_app_python "$ROOT" "${ROOT}/scripts/demo_data.py" seed "$@"
