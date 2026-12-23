#!/usr/bin/env python3
"""Serve the Sports Heatmap website locally and open it in the default browser."""

import argparse
import functools
import http.server
import os
import threading
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

SITE_DIR = Path(__file__).resolve().parent / "site"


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
