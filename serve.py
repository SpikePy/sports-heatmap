#!/usr/bin/env python3
"""Serve the Sports Heatmap website locally and open it in the default browser."""

import argparse
import functools
import http.server
import threading
import webbrowser
from pathlib import Path

SITE_DIR = Path(__file__).resolve().parent / "site"


class ReusableThreadingHTTPServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve the Sports Heatmap site locally.")
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind to (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port to listen on (default: 8000)")
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open a browser tab on startup",
    )
    args = parser.parse_args()

    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SITE_DIR))
    url = f"http://{args.host}:{args.port}"

    with ReusableThreadingHTTPServer((args.host, args.port), handler) as httpd:
        print(f"Serving {SITE_DIR} at {url} (Ctrl+C to stop)")
        if not args.no_browser:
            threading.Timer(0.2, webbrowser.open_new_tab, args=(url,)).start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nServer stopped.")


if __name__ == "__main__":
    main()
