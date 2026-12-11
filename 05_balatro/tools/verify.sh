#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd)

if [[ ${1:-} == --exe ]]; then
  target=${2:?Usage: verify.sh --exe FILE}
  stub=$root/sample/love_stub.bin
  stub_size=$(wc -c < "$stub")
  archive=$(mktemp)
  trap 'rm -f -- "$archive"' EXIT
  cmp -n "$stub_size" -- "$stub" "$target"
  tail -c "+$((stub_size + 1))" -- "$target" > "$archive"
  unzip -tqq "$archive"
  entries=$(unzip -Z1 "$archive")
  grep -Fxq main.lua <<< "$entries"
  grep -Fxq conf.lua <<< "$entries"
  echo "Verified EXE $target"
  exit
fi

cd "$root/src"
inventory=$(mktemp -d)
trap 'rm -rf -- "$inventory"' EXIT
export LC_ALL=C
cut -c 67- ../analysis/manifest.sha256 | tr '\n' '\0' | sort -z > "$inventory/expected"
find . ! -type d -print0 | sort -z > "$inventory/actual"
if ! cmp -s "$inventory/expected" "$inventory/actual"; then
  echo 'Missing or unexpected src/ entries' >&2
  comm -z -3 "$inventory/expected" "$inventory/actual" | tr '\0' '\n' >&2
  exit 1
fi
if [[ -n $(find . ! -type d ! -type f -print -quit) ]]; then
  echo 'Non-regular file in src/' >&2
  exit 1
fi
sha256sum --check --strict --quiet ../analysis/manifest.sha256
echo 'Source manifest verified'
