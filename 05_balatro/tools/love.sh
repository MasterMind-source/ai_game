#!/usr/bin/env bash
set -euo pipefail
if [[ -n ${BALATRO_LOVE_BIN:-} ]]; then
  exec "$BALATRO_LOVE_BIN" "$@"
fi
root=$(cd -- "$(dirname -- "$0")/.." && pwd)
export APPDIR=$root/toolchains/love-11.5/squashfs-root
unset FUSE_PATH
exec "$APPDIR/AppRun" "$@"
