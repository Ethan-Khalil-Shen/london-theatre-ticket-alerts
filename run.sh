#!/usr/bin/env bash
# 启动抢票助手（macOS）。
#   ./run.sh               一直运行：到点提醒 + 定时监控（Ctrl+C 停止）
#   ./run.sh upcoming      看接下来 7 天会发哪些提醒（--days 14 看两周）
#   ./run.sh check         把所有网页监控立刻跑一遍
#   ./run.sh test-notify   发一条测试通知到手机
#   ./run.sh validate      检查配置文件有没有写错
set -euo pipefail

cd "$(dirname "$0")"
PY="./.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "还没安装，请先运行 ./setup.sh" >&2
  exit 1
fi

if [ "$#" -eq 0 ] || [ "$1" = "run" ]; then
  # caffeinate -i：程序运行期间，Mac 不会因为闲置自动睡眠（合上盖子仍然会睡）
  exec caffeinate -i "$PY" -m ticketbot "$@"
fi
exec "$PY" -m ticketbot "$@"
