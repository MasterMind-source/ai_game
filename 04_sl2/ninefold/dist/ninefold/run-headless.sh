#!/bin/sh
# 无界面服务模式：等待 tools/simrun.py 或算法侧连接 127.0.0.1:$NINEFOLD_PORT
set -e
cd "$(dirname "$0")"
export XDG_DATA_HOME="${NINEFOLD_DATA_HOME:-$PWD/userdata}"
export NINEFOLD_PORT="${NINEFOLD_PORT:-8770}"
exec ./ninefold --headless --force-steam off --bootstrap --main-pack "$PWD/ninefold.npk"
