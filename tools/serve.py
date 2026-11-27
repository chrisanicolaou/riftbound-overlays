"""Serves this repo for the local previews, like `python -m http.server 8765`, but tells the browser never to cache.

With plain http.server, a browser can keep using its old copy of a file for minutes after it changes, without asking
for it again. A reload then mixes old and new files, and a page can break with nothing to show why.

Run from anywhere: python tools/serve.py [port]   (default 8765, only reachable from this computer)
"""

import http.server
import sys
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class NoCacheHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    handler = partial(NoCacheHandler, directory=str(ROOT))
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        print(f"Serving {ROOT} at http://localhost:{port}/ (no caching). Ctrl+C to stop.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
