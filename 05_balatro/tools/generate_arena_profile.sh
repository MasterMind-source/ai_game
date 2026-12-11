#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD
# This tool uses the already-built arena stage, with a temporary startup hook.
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cp -a build/arena_src "$work/game"
cat tools/arena_profile.lua >> "$work/game/main.lua"
env -u DISPLAY -u WAYLAND_DISPLAY xvfb-run -a -s '-screen 0 1280x720x24' timeout 60s env \
  XDG_DATA_HOME="$work/data" XDG_CONFIG_HOME="$work/config" \
  BALATRO_ARENA_ENABLED=1 BALATRO_ARENA_HEADLESS=1 BALATRO_ARENA_NO_STEAM=1 \
  BALATRO_ARENA_IDENTITY=arena-template BALATRO_ARENA_READY_FILE= SDL_VIDEODRIVER=x11 \
  "$root/tools/love.sh" "$work/game"
source="$work/data/love/arena-template"
mkdir -p "$work/profile/1"
install -m 0444 "$source/settings.jkr" "$work/profile/"
install -m 0444 "$source/1/"{profile,meta}.jkr "$work/profile/1/"
mkdir -p data
# An existing published template must be moved aside explicitly before regenerating.
mv -T -- "$work/profile" data/profile.template
chmod 0555 data/profile.template{,/1}
( cd data && sha256sum profile.template/settings.jkr profile.template/1/{profile,meta}.jkr ) \
  > data/profile.template.sha256
