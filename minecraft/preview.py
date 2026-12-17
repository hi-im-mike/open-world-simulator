"""Local read-only replay of `mvn package`; no Cloudflare, accounts or live data."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).parent
PUBLIC = ROOT / "edge" / "public" / "minecraft"
ASSETS = {
    "": ("index.html", "text/html; charset=utf-8"),
    "app.js": ("app.js", "text/javascript; charset=utf-8"),
    "styles.css": ("styles.css", "text/css; charset=utf-8"),
}


class Replay(BaseHTTPRequestHandler):
    def do_GET(self):
        route = self.path.partition("?")[0]
        if not route.startswith("/minecraft/"):
            return self.send_error(404)
        leaf = route.removeprefix("/minecraft/")
        if leaf == "feed":
            replay = json.loads((ROOT / "target" / "trial.json").read_text())
            replay["paused"] = True
            payload = json.dumps(replay).encode()
            content_type = "application/json"
        elif leaf in ASSETS:
            name, content_type = ASSETS[leaf]
            payload = (PUBLIC / name).read_bytes()
            if not leaf:
                payload = payload.replace(b"<body>", b'<body><div style="padding:8px;text-align:center;'
                                          b'background:#163a32;color:white">Local headless replay, '
                                          b'not a live server</div>')
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)


if __name__ == "__main__":
    print("Headless trial only: http://127.0.0.1:8797/minecraft/")
    ThreadingHTTPServer(("127.0.0.1", 8797), Replay).serve_forever()
