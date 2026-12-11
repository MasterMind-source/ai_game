#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

bash tools/verify.sh
mkdir -p build
exec 9>build/.arena.lock
flock 9
work=$(mktemp -d "$PWD/build/.arena.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
cp -a src "$work/arena_src"
patch --batch --forward --fuzz=0 -d "$work/arena_src" -p1 < patches/arena_hooks.patch
cp -a mod/balatro_arena "$work/arena_src/balatro_arena"
( cd "$work/arena_src" && zip -q -r -X "$work/Balatro_arena.love" . )
cat sample/love_stub.bin "$work/Balatro_arena.love" > "$work/Balatro_arena.exe"
chmod +x "$work/Balatro_arena.exe"
bash tools/verify.sh --exe "$work/Balatro_arena.exe"

rm -rf -- build/arena_src
mv -- "$work/arena_src" "$work/Balatro_arena.love" "$work/Balatro_arena.exe" build/
echo 'Built build/Balatro_arena.love and build/Balatro_arena.exe'
