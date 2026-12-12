"""Read-only viewer. Its only input is a frame provider. No engine or storage imports."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re


STATIC = Path(__file__).with_name("web")
GUIDE = STATIC.parents[1] / "guide"
GUIDE_ASSETS = {
    "/guide/": ("index.html", "text/html; charset=utf-8"),
    "/guide/index.html": ("index.html", "text/html; charset=utf-8"),
    "/guide/guide.css": ("guide.css", "text/css"),
    "/guide/guide.js": ("guide.js", "text/javascript"),
    "/guide/millbrook.svg": ("millbrook.svg", "image/svg+xml"),
}
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/watch.js": ("watch.js", "text/javascript"),
    "/player.js": ("player.js", "text/javascript"),
    "/millbrook.js": ("millbrook.js", "text/javascript"),
    "/watch.css": ("watch.css", "text/css"),
    "/millbrook.jpg": ("millbrook.jpg", "image/jpeg"),
    **{f"/{name}.webp": (f"{name}.webp", "image/webp")
       for name in ("juniper", "tasha", "okafor", "mei")},
}


class WatchServer(ThreadingHTTPServer):
    def __init__(self, replay, port, *, host="127.0.0.1", api_port=None, live=None):
        self.replay = replay
        self.api_port = api_port
        self.live = live
        super().__init__((host, port), LiveHandler if live else WatchHandler)


class WatchHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.partition("?")[0]
        match = re.fullmatch(r"/replay/([0-9]{1,3})", path)
        if path in ASSETS or path in GUIDE_ASSETS:
            root, files = (GUIDE, GUIDE_ASSETS) if path in GUIDE_ASSETS else (STATIC, ASSETS)
            filename, mime = files[path]
            if not (root / filename).is_file():
                self.send_error(404)
                return
            data = (root / filename).read_bytes()
            if path == "/" and self.server.live:
                data = data.replace(b"<body>", b"<body data-live>")
            if root == GUIDE and filename == "index.html" and self.server.api_port:
                port = int(self.server.api_port)
                link = (f'<p>Running now: <a href="http://127.0.0.1:{port}/worlds">'
                        f'world catalog on port {port}</a>.</p>')
                data = data.replace(b"<!-- active-catalog -->", link.encode())
        elif match and int(match[1]) <= self.server.replay.total:
            self.send_frame(self.server.replay.frame(int(match[1])))
            return
        else:
            self.send_error(404)
            return
        self.send_data(mime, data)

    def send_frame(self, original):
        frame = dict(original)
        frame.pop("preview", None)  # only our renderer may supply srcdoc
        if "site" in frame:
            from .preview import render
            frame["preview"] = render(frame["site"]["page"])
        self.send_data("application/json", json.dumps(frame).encode())

    def send_data(self, mime, data):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data:; connect-src 'self'; frame-src 'self'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)


class LiveHandler(WatchHandler):
    """Optional controller, never installed by the standalone read-only player."""

    def do_GET(self):
        if self.path == "/live":
            self.send_frame(self.server.live.read())
        elif self.path == "/live/status":
            self.send_frame(self.server.live.status())
        else:
            super().do_GET()

    def do_POST(self):
        if self.path not in ("/live/pause", "/live/resume"):
            self.send_error(404)
            return
        # A plain cross-origin form can't pause a local session.
        if (self.headers.get("X-Simulator") != "live" or
                self.headers.get("Origin") != "http://" + self.headers.get("Host", "")):
            self.send_error(403)
            return
        self.send_frame(self.server.live.status(paused=self.path == "/live/pause"))
