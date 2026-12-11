#!/bin/sh
# 包目录移动后重建与安装目录的硬链接（不复制 2.3GB）
# 用法：tools/relink.sh [安装目录]
set -e
SRC="${1:-$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/Slay the Spire 2}"
[ -d "$SRC" ] || { echo "安装目录不存在: $SRC" >&2; exit 1; }
cd "$(dirname "$0")/.."
ln_file() {
  [ -e "$2" ] && [ ! -L "$2" ] && [ "$(stat -c %i "$2")" = "$(stat -c %i "$SRC/$1")" ] && return 0
  rm -rf "$2"
  if [ -d "$SRC/$1" ]; then cp -a "$SRC/$1" "$2"; else ln "$SRC/$1" "$2"; fi
}
ln_file SlayTheSpire2.pck ninefold.npk
for f in "$SRC"/data_sts2_linuxbsd_x86_64/*; do
  ln_file "data_sts2_linuxbsd_x86_64/$(basename "$f")" "data_sts2_linuxbsd_x86_64/$(basename "$f")"
done
for f in "$SRC"/lib*.so* "$SRC"/controller_config "$SRC"/release_info.json "$SRC"/crashpad_handler "$SRC"/launch_*.sh; do
  [ -e "$f" ] && ln_file "$(basename "$f")" "$(basename "$f")"
done
ln_file SlayTheSpire2 ninefold
echo "relink ok"
