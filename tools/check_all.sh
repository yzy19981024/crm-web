#!/usr/bin/env bash
# 一键研发自检：静态自检 → 语法编译 →（可选）接口冒烟。
# 用法：
#   tools/check_all.sh                    # 静态 + 编译
#   RUN_SMOKE=1 tools/check_all.sh        # 再加上接口冒烟（需本地服务已启动）
#   PYTHON=/path/to/python3 tools/check_all.sh
set -uo pipefail
cd "$(dirname "$0")/.."

PY="${PYTHON:-python3}"
fail=0

echo "== 1/3 启动自检（未定义全局名 / 导入 / 路由完整性） =="
"$PY" -m app.selfcheck || fail=1

echo "== 2/3 语法编译 =="
"$PY" -m compileall -q app run.py || fail=1

echo "== 3/3 接口冒烟（RUN_SMOKE=1 时执行） =="
if [ "${RUN_SMOKE:-0}" = "1" ]; then
  "$PY" tests/smoke.py || fail=1
else
  echo "  跳过（RUN_SMOKE=1 且服务已启动时执行）"
fi

if [ "$fail" -ne 0 ]; then
  echo "自检未通过 ❌"
  exit 1
fi
echo "自检全部通过 ✅"
