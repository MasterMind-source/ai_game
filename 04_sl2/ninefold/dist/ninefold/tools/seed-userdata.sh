#!/bin/sh
# 生成一份干净的包内用户目录（已开启 mods），不碰 Steam 云存档
set -e
cd "$(dirname "$0")/.."
rm -rf userdata
cp -r userdata.default userdata
echo "userdata seeded at $PWD/userdata"
