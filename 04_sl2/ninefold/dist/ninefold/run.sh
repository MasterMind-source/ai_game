#!/bin/sh
# 带界面实时观看：使用包内 userdata，不读写 Steam 目录
set -e
cd "$(dirname "$0")"
export XDG_DATA_HOME="$PWD/userdata"
export NINEFOLD_TITLE="Ninefold ${1:-}"
exec ./ninefold --force-steam off --main-pack "$PWD/ninefold.npk" "$@"
