#!/usr/bin/env python3
"""Cron-based background scheduler for periodic Garmin GPX sync and dataset rebuild."""

import os
import signal
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

from croniter import croniter

APP_DIR = Path(__file__).resolve().parent
DISABLED_VALUES = {"", "0", "false", "off", "none", "disabled"}

stop_event = threading.Event()


def handle_signal(signum: int, _frame) -> None:
    print(f"[sync-scheduler] Received signal {signum}, stopping.", flush=True)
    stop_event.set()


def run_sync() -> None:
    ts = datetime.now().astimezone().isoformat(timespec="seconds")
    print(f"[sync-scheduler] Starting scheduled Garmin GPX sync at {ts}...", flush=True)

    dl = subprocess.run([sys.executable, str(APP_DIR / "download_gpx.py")], check=False)
    if dl.returncode != 0:
        print(
            f"[sync-scheduler] download_gpx.py exited with code {dl.returncode}; skipping rebuild.",
            file=sys.stderr,
            flush=True,
        )
        return

    bd = subprocess.run([sys.executable, str(APP_DIR / "build_data.py")], check=False)
    if bd.returncode != 0:
        print(
            f"[sync-scheduler] build_data.py exited with code {bd.returncode}.",
            file=sys.stderr,
            flush=True,
        )
        return

    done_ts = datetime.now().astimezone().isoformat(timespec="seconds")
    print(f"[sync-scheduler] Sync and rebuild completed at {done_ts}.", flush=True)


def main() -> int:
    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    expr = os.environ.get("SYNC_CRON", "0 3 * * *").strip()
    if expr.lower() in DISABLED_VALUES:
        print("[sync-scheduler] Scheduled sync is disabled via SYNC_CRON.", flush=True)
        return 0

    if not croniter.is_valid(expr):
        print(
            f"[sync-scheduler] Invalid SYNC_CRON expression: {expr!r}. Scheduled sync disabled.",
            file=sys.stderr,
            flush=True,
        )
        return 1

    print(f"[sync-scheduler] Enabled with cron schedule: '{expr}'", flush=True)

    while not stop_event.is_set():
        now = datetime.now().astimezone()
        next_run = croniter(expr, now).get_next(datetime)
        wait_seconds = max(1.0, (next_run - now).total_seconds())
        print(
            f"[sync-scheduler] Next sync at {next_run.isoformat(timespec='seconds')} "
            f"(in {int(wait_seconds)}s)",
            flush=True,
        )

        if stop_event.wait(timeout=wait_seconds):
            break

        try:
            run_sync()
        except Exception as exc:
            print(f"[sync-scheduler] Unexpected error during sync: {exc}", file=sys.stderr, flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
