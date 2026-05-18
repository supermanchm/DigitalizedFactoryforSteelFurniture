#!/usr/bin/env bash
# 在 tests 目录下一键运行仓库全部测试（从仓库根目录执行 pytest tests）。
# 用法：./run_test.sh   或   bash run_test.sh
# 可追加 pytest 参数，例如：./run_test.sh -k maintenance --tb=long

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$ROOT"

export UNDER_PYTEST="${UNDER_PYTEST:-1}"

if [[ -x "${ROOT}/venv/bin/python" ]]; then
  PY="${ROOT}/venv/bin/python"
elif [[ -x "${ROOT}/.venv/bin/python" ]]; then
  PY="${ROOT}/.venv/bin/python"
else
  PY="python3"
fi

exec "${PY}" -m pytest tests "$@"
