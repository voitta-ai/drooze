#!/bin/bash
# Start everything Сыроежкина needs and play: OBS (her camera), the capture service (her ears), the agent.
#
#   evening/play.sh game              # the game's meeting (ZOOM_MEETING): intro to the host, banter, camera
#   evening/play.sh test              # the test meeting (ZOOM_TEST_MEETING), never the game's
#   evening/play.sh test --observe    # extra arguments go to the agent (here: save nothing to the site)
#
# Run it from a terminal that has Accessibility and Screen & System Audio Recording permissions.
# OBS and the capture service keep running after the agent stops; `capturectl stop` stops the latter.
# The profile holds the model keys; it is loaded before strict mode, which its completion scripts do not survive.
REPO="$(cd "$(dirname "$0")/.." && pwd)"
case "${1:-}" in
  game) MODE=() ;;
  test) MODE=(--test) ;;
  *) echo "usage: $0 game|test [agent arguments...]   (the meeting is always named: tests never use the game's)"; exit 2 ;;
esac
shift
source ~/.bash_profile >/dev/null 2>&1 || true
set -euo pipefail
cd "$REPO"
CAPTURE="$REPO/capture/capturectl"

# This Mac's Zoom is hers: whatever it holds (another meeting, a preview, a rejoin offer) is stopped first.
if pgrep -xq zoom.us; then
  echo "stopping Zoom so it holds only the meeting she opens"
  pkill -x zoom.us || true
  sleep 2
fi

if ! pgrep -xq OBS; then
  echo "starting OBS (her camera)"
  open -a OBS --args --profile Syroezhkina --collection Syroezhkina --startvirtualcam
  sleep 5
fi

# OBS can come up without starting its virtual camera; Zoom then shows nothing, or falls back to the FaceTime camera.
vcam_on() {
  local log
  log=$(ls -t ~/Library/Application\ Support/obs-studio/logs/*.txt 2>/dev/null | head -1)
  [ -n "$log" ] && grep -E 'Starting Virtual Camera output|Virtual Camera Stop' "$log" | tail -1 | grep -q Starting
}
CAMERA=(--camera)
if ! vcam_on; then
  echo "OBS's virtual camera is not running: click Start Virtual Camera in OBS (waiting 60 s)"
  for _ in $(seq 1 60); do vcam_on && break; sleep 1; done
  if ! vcam_on; then
    echo "still not running: she joins with video off"
    CAMERA=()
  fi
fi

if ! curl -s -m 2 -o /dev/null http://127.0.0.1:8765/; then
  echo "starting the capture service (her ears)"
  "$CAPTURE" start --host 127.0.0.1
  for _ in $(seq 1 20); do
    curl -s -m 2 -o /dev/null http://127.0.0.1:8765/ && break
    sleep 1
  done
  curl -s -m 2 -o /dev/null http://127.0.0.1:8765/ || { echo "the capture service did not come up: see ${CAPTURE%/*}/capture.log"; exit 1; }
fi

exec .venv/bin/python -m evening --zoom --chat-intro --banter --auction-bid 100 --auction-cap 100 ${CAMERA[@]+"${CAMERA[@]}"} ${MODE[@]+"${MODE[@]}"} "$@"
