#!/usr/bin/env python3
"""Cron-based background scheduler for startup & periodic Garmin GPX sync and dataset rebuild."""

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


def has_credentials() -> bool:
    data_dir = os.environ.get("DATA_DIR")
    tokens_dir = Path(data_dir) / ".garmin_tokens" if data_dir else Path(".garmin_tokens")
    if tokens_dir.is_dir() and any(tokens_dir.iterdir()):
        return True
    if os.environ.get("GARMIN_EMAIL") and os.environ.get("GARMIN_PASSWORD"):
        return True
    return False


def run_sync(reason: str = "scheduled") -> None:
    ts = datetime.now().astimezone().isoformat(timespec="seconds")
    print(f"[sync-scheduler] Starting {reason} Garmin GPX sync at {ts}...", flush=True)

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
    print(f"[sync-scheduler] {reason.capitalize()} sync and rebuild completed at {done_ts}.", flush=True)


def main() -> int:
    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    sync_on_start = os.environ.get("SYNC_ON_START", "1").strip().lower() not in DISABLED_VALUES
    if sync_on_start:
        if has_credentials():
            try:
                run_sync(reason="startup")
            except Exception as exc:
                print(
                    f"[sync-scheduler] Unexpected error during startup sync: {exc}",
                    file=sys.stderr,
                    flush=True,
                )
        else:
            print(
                "[sync-scheduler] Skipping startup sync: no Garmin credentials or cached tokens found.",
                flush=True,
            )

    if stop_event.is_set():
        return 0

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

        if not has_credentials():
            print(
                "[sync-scheduler] Skipping scheduled sync: no Garmin credentials or cached tokens found.",
                flush=True,
            )
            continue

        try:
            run_sync(reason="scheduled")
        except Exception as exc:
            print(f"[sync-scheduler] Unexpected error during sync: {exc}", file=sys.stderr, flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
