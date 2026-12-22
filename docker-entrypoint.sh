#!/bin/sh
set -eu

DATA_DIR="${DATA_DIR:-/data}"
GPX_DIR="${DATA_DIR}/gpx"
TRACKS_FILE="${DATA_DIR}/tracks.json"

mkdir -p "${GPX_DIR}" "${DATA_DIR}/.garmin_tokens"

cmd="${1:-serve}"
if [ "$#" -gt 0 ]; then
  shift
fi

case "${cmd}" in
  serve)
    if [ "${AUTO_BUILD:-1}" = "1" ] && [ ! -f "${TRACKS_FILE}" ] && [ -n "$(find "${GPX_DIR}" -maxdepth 1 -name '*.gpx' -print -quit 2>/dev/null)" ]; then
      echo "No ${TRACKS_FILE} found, building dataset from ${GPX_DIR}..."
      python3 /app/build_data.py
    fi

    SCHED_PID=""
    cleanup() {
      if [ -n "${SCHED_PID}" ]; then
        kill -TERM "${SCHED_PID}" 2>/dev/null || true
      fi
      if [ -n "${SERVER_PID:-}" ]; then
        kill -TERM "${SERVER_PID}" 2>/dev/null || true
      fi
    }
    trap cleanup TERM INT

    python3 /app/sync_scheduler.py &
    SCHED_PID=$!

    python3 /app/serve.py "$@" &
    SERVER_PID=$!

    wait "${SERVER_PID}"
    STATUS=$?
    cleanup
    exit "${STATUS}"
    ;;
  download)
    exec python3 /app/download_gpx.py "$@"
    ;;
  build)
    exec python3 /app/build_data.py "$@"
    ;;
  sync)
    python3 /app/download_gpx.py "$@"
    exec python3 /app/build_data.py
    ;;
  *)
    exec "${cmd}" "$@"
    ;;
esac
