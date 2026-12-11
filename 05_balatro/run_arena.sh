#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
export PYTHONPATH="$PWD/backend${PYTHONPATH:+:$PYTHONPATH}"
exec "${BALATRO_ARENA_PYTHON:-$PWD/.venv/bin/python}" -m balatro_arena.desktop "$@"
