#!/bin/bash
# 长程验收：起包 -> 驱动一整幕 -> 打印结果。用法: longrun.sh PORT SEED TARGET_FLOOR
set -u
PORT=$1; SEED=$2; TARGET=${3:-40}
cd "$(dirname "$0")/.."
HOME=/home/master/.var/app/com.valvesoftware.Steam XDG_DATA_HOME="$PWD/userdata" \
  NINEFOLD_PORT=$PORT NINEFOLD_SEED=$SEED \
  timeout ${RUN_TIMEOUT:-900} ./ninefold --headless --force-steam off --bootstrap \
  --main-pack "$PWD/ninefold.npk" > "/tmp/longrun-$PORT.log" 2>&1 &
GAME=$!
for _ in $(seq 60); do sleep 1; ss -ltn 2>/dev/null | grep -q ":$PORT " && break; done
timeout ${DRIVE_TIMEOUT:-800} python3 -u tools/runflow.py $PORT $TARGET
echo "== log tail:"; tail -3 "/tmp/longrun-$PORT.log"
wait $GAME 2>/dev/null
