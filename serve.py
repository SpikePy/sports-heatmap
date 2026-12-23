#!/usr/bin/env python3
"""Serve the Sports Heatmap website locally and expose an on-demand Garmin sync endpoint."""

import argparse
import functools
import http.server
import json
import os
import re
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

APP_DIR = Path(__file__).resolve().parent
SITE_DIR = APP_DIR / "site"

sync_lock = threading.Lock()
sync_state: dict = {
    "running": False,
    "phase": "idle",
    "started_at": None,
    "finished_at": None,
    "last_ok": None,
    "message": "",
}


def has_garmin_credentials() -> bool:
    data_dir = os.environ.get("DATA_DIR")
    tokens_dir = Path(data_dir) / ".garmin_tokens" if data_dir else Path(".garmin_tokens")
    if tokens_dir.is_dir() and any(tokens_dir.iterdir()):
        return True
    return bool(os.environ.get("GARMIN_EMAIL") and os.environ.get("GARMIN_PASSWORD"))


def _run_sync_worker() -> None:
    try:
        with sync_lock:
            sync_state["phase"] = "downloading"
            sync_state["message"] = "Downloading GPX tracks from Garmin…"

        dl = subprocess.run(
            [sys.executable, str(APP_DIR / "download_gpx.py")],
            capture_output=True,
            text=True,
            check=False,
        )
        if dl.stdout:
            print(dl.stdout, end="", flush=True)
        if dl.stderr:
            print(dl.stderr, end="", file=sys.stderr, flush=True)

        if dl.returncode != 0:
            err_line = (dl.stderr or dl.stdout or "").strip().splitlines()
            msg = err_line[-1] if err_line else f"download_gpx.py exited with code {dl.returncode}"
            with sync_lock:
                sync_state.update(
                    running=False,
                    phase="idle",
                    finished_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                    last_ok=False,
                    message=f"Download failed: {msg}",
                )
            return

        m_dl = re.search(r"Downloaded:\s*(\d+)", dl.stdout)
        m_pr = re.search(r"Pruned deleted:\s*(\d+)", dl.stdout)
        downloaded = int(m_dl.group(1)) if m_dl else 0
        pruned = int(m_pr.group(1)) if m_pr else 0

        with sync_lock:
            sync_state["phase"] = "building"
            sync_state["message"] = "Rebuilding heatmap dataset…"

        bd = subprocess.run(
            [sys.executable, str(APP_DIR / "build_data.py")],
            capture_output=True,
            text=True,
            check=False,
        )
        if bd.stdout:
            print(bd.stdout, end="", flush=True)
        if bd.stderr:
            print(bd.stderr, end="", file=sys.stderr, flush=True)

        if bd.returncode != 0:
            err_line = (bd.stderr or bd.stdout or "").strip().splitlines()
            msg = err_line[-1] if err_line else f"build_data.py exited with code {bd.returncode}"
            with sync_lock:
                sync_state.update(
                    running=False,
                    phase="idle",
                    finished_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                    last_ok=False,
                    message=f"Build failed: {msg}",
                )
            return

        parts = [f"+{downloaded} new"]
        if pruned:
            parts.append(f"-{pruned} pruned")
        with sync_lock:
            sync_state.update(
                running=False,
                phase="idle",
                finished_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                last_ok=True,
                message=f"Synced ({', '.join(parts)})",
            )
    except Exception as exc:
        with sync_lock:
            sync_state.update(
                running=False,
                phase="idle",
                finished_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                last_ok=False,
                message=f"Sync error: {exc}",
            )


def start_sync() -> tuple[int, dict]:
    if not has_garmin_credentials():
        return 400, {
            **sync_state,
            "has_credentials": False,
            "message": "No Garmin credentials or cached tokens found.",
        }

    with sync_lock:
        if sync_state["running"]:
            return 202, {**sync_state, "has_credentials": True}
        sync_state.update(
            running=True,
            phase="downloading",
            started_at=datetime.now().astimezone().isoformat(timespec="seconds"),
            finished_at=None,
            last_ok=None,
            message="Starting Garmin sync…",
        )
        snapshot = {**sync_state, "has_credentials": True}

    threading.Thread(target=_run_sync_worker, daemon=True).start()
    return 202, snapshot


class ReusableThreadingHTTPServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True


class HeatmapRequestHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, tracks_file: Path | None = None, **kwargs):
        self._tracks_file = tracks_file
        super().__init__(*args, **kwargs)

    def translate_path(self, path: str) -> str:
        if self._tracks_file is not None and urlsplit(path).path == "/data/tracks.json":
            return str(self._tracks_file)
        return super().translate_path(path)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if urlsplit(self.path).path == "/api/sync":
            with sync_lock:
                payload = {**sync_state, "has_credentials": has_garmin_credentials()}
            self._send_json(200, payload)
            return
        super().do_GET()

    def do_POST(self) -> None:
        if urlsplit(self.path).path == "/api/sync":
            status, payload = start_sync()
            self._send_json(status, payload)
            return
        self._send_json(404, {"error": "Not found"})


def main() -> None:
    default_host = os.environ.get("HOST", "127.0.0.1")
    default_port = int(os.environ.get("PORT", "8000"))
    default_no_browser = os.environ.get("NO_BROWSER", "").lower() in {"1", "true", "yes"}
    data_dir = os.environ.get("DATA_DIR")
    default_tracks = Path(data_dir) / "tracks.json" if data_dir else None

    parser = argparse.ArgumentParser(description="Serve the Sports Heatmap site locally.")
    parser.add_argument(
        "--host", default=default_host, help=f"Host to bind to (default: {default_host})"
    )
    parser.add_argument(
        "--port", type=int, default=default_port, help=f"Port to listen on (default: {default_port})"
    )
    parser.add_argument(
        "--tracks-file",
        type=Path,
        default=default_tracks,
        help="Optional path to tracks.json served at /data/tracks.json (default: $DATA_DIR/tracks.json or site/data/tracks.json)",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        default=default_no_browser,
        help="Do not automatically open a browser tab on startup",
    )
    args = parser.parse_args()

    handler = functools.partial(
        HeatmapRequestHandler,
        directory=str(SITE_DIR),
        tracks_file=args.tracks_file,
    )
    url = f"http://{args.host}:{args.port}"

    with ReusableThreadingHTTPServer((args.host, args.port), handler) as httpd:
        print(f"Serving {SITE_DIR} at {url} (Ctrl+C to stop)", flush=True)
        if args.tracks_file is not None:
            print(f"Serving /data/tracks.json from {args.tracks_file}", flush=True)
        if not args.no_browser:
            threading.Timer(0.2, webbrowser.open_new_tab, args=(url,)).start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nServer stopped.")


if __name__ == "__main__":
    main()
