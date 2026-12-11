#!/bin/bash
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
"$SCRIPT_DIR/SlayTheSpire2" --rendering-driver opengl3 "$@"
