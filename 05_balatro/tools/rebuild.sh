#!/usr/bin/env bash
# 把 src/ 重新打包成可运行的 Balatro.exe（LÖVE 融合包：原始 PE 头 + 追加 ZIP）
# 不触碰 Steam 库里的本体，产物只落在 build/。
set -euo pipefail
cd "$(dirname "$0")/.."

OUT=${1:-build/Balatro_patched.exe}
SRC=${SRC:-src}
ROOT=$(pwd)
LOVE=${OUT%.exe}.love
LOVE_ABS=$ROOT/$LOVE
mkdir -p build

[ -f sample/love_stub.bin ] || { echo "缺少 sample/love_stub.bin（前 394752 字节原始 PE 头）"; exit 1; }
[ -f "$SRC/main.lua" ] || { echo "缺少 $SRC/main.lua"; exit 1; }

# 1) 打包 game.love：main.lua/conf.lua 必须在根
rm -f "$LOVE"
( cd "$SRC" && zip -q -r9 -X "$LOVE_ABS" . -x '.*' -x '*/.*' )
unzip -tqq "$LOVE_ABS" >/dev/null

# 2) 拼接：stub + love
cat sample/love_stub.bin "$LOVE" > "$OUT"
chmod +x "$OUT"

# 3) 结构自检
# 注意：unzip 对融合 exe 会因“前置额外字节”警告返回 1，这里显式吞掉
zlist() { unzip -Z1 "$1" 2>/dev/null || true; }
ENTRIES=$(unzip -l "$OUT" 2>/dev/null | tail -1 | awk '{print $2}' || true)
LUAS=$(zlist "$OUT" | grep -c '\.lua$' || true)
HEAD_SHA=$(head -c 394752 "$OUT" | sha256sum | cut -d' ' -f1)
[ "$HEAD_SHA" = "$(sha256sum sample/love_stub.bin | cut -d' ' -f1)" ] || { echo "PE 头不一致"; exit 1; }
zlist "$OUT" | grep -qx 'main.lua' || { echo "根缺少 main.lua，LÖVE 会启动失败"; exit 1; }

echo "构建完成: $OUT"
echo "  条目 $ENTRIES / lua $LUAS（原始基线 304 / 47）"
echo "  size $(stat -c%s "$OUT")"
echo "  sha256 $(sha256sum "$OUT" | cut -d' ' -f1)"
