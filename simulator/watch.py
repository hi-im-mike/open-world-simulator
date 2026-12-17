"""Read-only player with a separate live controller. No storage access."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re

from . import computer, sandbox
from .definitions import unique_fields
from .engine import Refused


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
    "/village.js": ("village.js", "text/javascript"),
    "/village3d.js": ("village3d.js", "text/javascript"),
    "/village.css": ("village.css", "text/css"),
    "/atlas.css": ("atlas.css", "text/css"),
    "/atlas.js": ("atlas.js", "text/javascript"),
    "/town-text.js": ("town-text.js", "text/javascript"),
    "/analytics.js": ("analytics.js", "text/javascript"),
    "/terrain.js": ("terrain.js", "text/javascript"),
    "/globe.js": ("globe.js", "text/javascript"),
    "/vendor/three.js": ("vendor/three.js", "text/javascript"),
    **{f"/{name}.webp": (f"{name}.webp", "image/webp")
       for name in ("juniper", "tasha", "okafor", "mei")},
}
MESH = re.compile(r"/meshes/([0-9a-f]{64})\.glb")
FOCUS = re.compile(r"[a-z][a-z0-9-]{0,63}")


class WatchServer(ThreadingHTTPServer):
    minecraft = None  # Only mounted inside the private, explicitly enabled Atlas container.

    def __init__(self, replay, port, *, host="127.0.0.1", api_port=None, live=None, meshes=None, origin=None):
        if origin is not None and not re.fullmatch(r"https://[a-z0-9-]+(?:\.[a-z0-9-]+)+", origin):
            raise ValueError("OWS_PUBLIC_ORIGIN must be an HTTPS origin without a path")
        self.origin = origin
        self.replay = replay
        self.api_port = api_port
        self.live = live
        self.meshes = meshes
        self.village = getattr(replay, "village", False)
        self.atlas = getattr(replay, "atlas", False)
        super().__init__((host, port), LiveHandler if live else WatchHandler)


def focus(query):
    """The ?agent= a village viewer follows, if it is a well-formed id."""
    match = re.search(r"(?:^|&)agent=([^&]*)", query)
    return match[1] if match and FOCUS.fullmatch(match[1]) else None


def spectator_frame(frame):
    """Publish journal entries, not raw commands, private mail or the owner frame."""
    def pick(record, *keys):
        return {key: record[key] for key in keys if key in record}

    atlas = frame["atlas"]
    view = pick(atlas, "seed", "season", "weather", "treasury", "routes", "log", "market", "materials")
    def article(item):
        return pick(item, "source", "title", "url", "published", "topic", "turn")

    def trial(item):
        result = pick(item, "title", "region", "host", "evidence", "chapter", "uses", "visitors", "impact",
                      "unit", "verdict", "opened")
        if "inspiration" in item:
            result["inspiration"] = article(item["inspiration"])
        return result

    if news := atlas.get("newsstand"):
        view["newsstand"] = {**pick(news, "turn", "fetched"), "items": [article(i) for i in news["items"]]}
    view["sites"] = [{**pick(s, "id", "author", "agent", "status"), "title": s["page"]["title"]}
                     for s in atlas.get("sites", [])
                     if s["status"] == "published"]
    if "life" in atlas:
        view["life"] = pick(atlas["life"], "number", "turn")
        view["ventures"] = [pick(v, "id", "chapter", "title", "services", "owners", "fee", "visits", "income")
                            for v in atlas["ventures"]]
    if "motion" in atlas:
        view["motion"] = pick(atlas["motion"], "id", "title", "agent", "wage", "status", "reviewed")
    view["inventions"] = []
    for plan in atlas.get("inventions", []):
        summary = pick(plan, "id", "kind", "region", "target", "title", "purpose", "effect", "color", "modules",
                       "proposer", "designer", "publisher", "stage", "requires", "deadline", "collected",
                       "completed", "expired", "object", "startedAt", "finishedAt", "opens", "retired",
                       "need", "reason", "gain", "estimate", "uses", "saved", "benefit", "wood")
        if "ratings" in plan:
            summary["ratings"] = [pick(r, "person", "stars", "watch") for r in plan["ratings"]]
        summary["contributions"] = [pick(c, "agent", "material", "turn", "color") for c in plan["contributions"]]
        if "site" in plan:
            summary["site"] = pick(plan["site"], "headline", "body", "turn")
        view["inventions"].append(summary)
    view["landmarks"] = {
        key: {**pick(entry, "agent", "turn", "activity", "created", "material", "crossings"),
              "trips": [pick(t, "agent", "turn", "origin", "destination", "energy") for t in entry.get("trips", [])],
              "layers": [pick(layer, "creator", "turn", "material") for layer in entry.get("layers", [])]}
        for key, entry in atlas.get("landmarks", {}).items()
    }
    containers = atlas.get("containers", {})
    view["containers"] = {
        "place:library": [
            {**pick(book, "turn", "author", "region", "material", "survey", "biome", "stock"),
             "readers": [pick(reader, "turn", "agent") for reader in book["readers"]]}
            for book in containers.get("place:library", [])],
        "feature:well": [pick(wish, "turn", "author", "book", "gold", "recipient", "granted")
                         for wish in containers.get("feature:well", [])],
    }
    view["regions"] = {
        key: {**pick(r, "name", "seed", "biome", "lat", "lon", "discovered", "settlement", "blocks", "tier"),
              "deposits": r["deposits"] if r["discovered"] is not None else {}}
        for key, r in atlas["regions"].items()
    }
    view["people"] = {
        key: {**pick(p, "region", "ambition", "gold", "inventory", "colors", "friends", "known", "completed", "visiting"),
              "mood": pick(p["mood"], "label", "strength", "reason", "turn"),
              "bonds": {peer: {**pick(b, "trust", "warmth", "status"),
                               "recent": [pick(m, "turn", "reason") for m in b["recent"]]}
                        for peer, b in p["bonds"].items()},
              **({"thought": pick(p["thought"], "turn", "text")} if "thought" in p else {})}
        for key, p in atlas["people"].items()
    }
    for key, p in atlas["people"].items():
        if m := p.get("mission"):
            view["people"][key]["mission"] = {
                **pick(m, "aim", "tested", "helped", "lesson", "interests", "favorites"),
                "observed": len(m["observations"]),
                "readings": [article(i) for i in m.get("readings", [])],
                "history": [trial(t) for t in m["history"]],
                "findings": {k: pick(r, "title", "unit", "uses", "impact", "partners")
                             for k, r in m.get("findings", {}).items()},
                **{k: trial(m[k]) for k in ("trip", "trial") if k in m},
            }
        if mind := p.get("mind"):
            view["people"][key]["mind"] = {
                "drives": pick(mind["drives"], "curiosity", "wealth", "belonging", "creativity",
                               "recognition", "comfort", "purpose", "independence"),
                "goals": [pick(g, "title", "purpose", "steps", "results", "partner", "status", "progress", "id",
                               "chapter", "wage", "material", "ended", "outcome") for g in mind["goals"]],
                "memories": [pick(m, "turn", "text") for m in mind["memories"]],
                "loans": [pick(d, "id", "lender", "due") for d in mind.get("loans", [])],
                "remaining": mind["remaining"],
            }
    return {
        **pick(frame, "format", "world", "turn", "paused", "settled", "watchIn", "order", "places", "maxEnergy", "agent"),
        "atlas": view,
        **({"town": sandbox.dashboard(atlas, owner=False)} if "town" in atlas else {}),
        "analytics": frame.get("analytics", {}),
        "activities": {agent: [pick(item, "type", "turn", "count", "example") for item in items]
                       for agent, items in frame.get("activities", {}).items()},
        "transactions": [pick(t, "turn", "kind", "sender", "recipient", "asset", "amount", "paid")
                         for t in frame.get("transactions", [])],
        "agents": {key: pick(agent, "name", "role", "goal", "avatar", "color", "location", "energy", "waiting")
                   for key, agent in frame["agents"].items()},
        "objects": {key: pick(obj, "id", "revision", "region", "place", "carriedBy", "x", "z", "rotation",
                              "size", "design", "mesh", "name", "function", "creator", "created", "material")
                    for key, obj in frame["objects"].items() if not obj.get("removed")},
        "journal": [{**pick(event, "version", "agent", "text", "region", "decision", "hours", "savedHours"),
                     **({"article": article(event["article"])} if event.get("article") else {}),
                     "action": {"type": event["action"]["type"]}} for event in frame["journal"]],
    }


class WatchHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        path, _, query = self.path.partition("?")
        match = re.fullmatch(r"/replay/([0-9]{1,9})", path)
        mesh = MESH.fullmatch(path)
        if path in ASSETS or path in GUIDE_ASSETS:
            root, files = (GUIDE, GUIDE_ASSETS) if path in GUIDE_ASSETS else (STATIC, ASSETS)
            filename, mime = files[path]
            if path == "/" and self.server.atlas:
                filename = "atlas.html"
            if not (root / filename).is_file():
                self.send_error(404)
                return
            data = (root / filename).read_bytes()
            if path == "/" and self.server.live:
                data = data.replace(b"<body>", b"<body data-live>")
            if path == "/" and self.server.village and not self.server.atlas:
                # Same page and controls; the village script and styles replace the single-agent ones.
                data = data.replace(b"<body", b"<body data-village", 1)
                data = data.replace(b'src="/watch.js"', b'src="/village.js"')
                data = data.replace(b'href="/watch.css">', b'href="/watch.css">\n  <link rel="stylesheet" href="/village.css">')
            if root == GUIDE and filename == "index.html" and self.server.api_port:
                port = int(self.server.api_port)
                link = (f'<p>Running now: <a href="http://127.0.0.1:{port}/worlds">'
                        f'world catalog on port {port}</a>.</p>')
                data = data.replace(b"<!-- active-catalog -->", link.encode())
        elif match and int(match[1]) <= self.server.replay.total:
            frame = (self.server.replay.frame(int(match[1]), focus(query)) if self.server.village
                     else self.server.replay.frame(int(match[1])))
            self.send_frame(frame)
            return
        elif mesh and self.server.meshes and self.server.meshes.path(mesh[1]).is_file():
            self.send_data("model/gltf-binary", self.server.meshes.path(mesh[1]).read_bytes(),
                           cache="public, max-age=31536000, immutable")
            return
        else:
            self.send_error(404)
            return
        self.send_data(mime, data)

    def send_frame(self, original):
        frame = dict(original)
        frame.pop("preview", None)  # only our renderer may supply srcdoc
        if frame.get("site"):
            from .preview import render
            frame["preview"] = render(frame["site"]["page"])
        if frame.get("format") == "village":
            meshes = self.server.meshes
            frame["objects"] = {
                key: {**obj, "meshStatus": meshes.status(obj["mesh"]) if meshes else "unavailable"}
                for key, obj in frame["objects"].items()
            }
        self.send_data("application/json", json.dumps(frame).encode())

    def send_data(self, mime, data, cache="no-store", status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data: blob:; connect-src 'self'; frame-src 'self'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)


class LiveHandler(WatchHandler):
    """Optional controller, never installed by the standalone read-only player."""

    def paper(self):
        # Only the private Atlas service binding forwards these exact paths.
        environment = self.server.minecraft
        if environment is None:
            return self.send_error(404)
        mime = "application/json"
        try:
            if self.command == "GET":
                result = environment.controls()
            else:
                size = int(self.headers.get("Content-Length", "0"))
                if self.headers.get_content_type() != mime or not 0 < size <= 4096:
                    raise ValueError
                body = json.loads(self.rfile.read(size), object_pairs_hook=unique_fields)
                if self.path == "/minecraft/command":
                    result = environment.controls(body)
                else:
                    result = environment.paper(body, outcome=self.path == "/minecraft/outcome")
        except Refused:
            return self.send_data(mime, b'{"error":"Refresh the observation"}', status=409)
        except (ValueError, RecursionError):
            return self.send_data(mime, b'{"error":"Invalid request"}', status=400)
        except (OSError, LookupError):
            return self.send_data(mime, b'{"error":"Environment unavailable"}', status=503)
        self.send_data(mime, json.dumps(result).encode())

    def do_GET(self):
        if self.path == "/minecraft/status":
            return self.paper()
        path, _, query = self.path.partition("?")
        if self.server.atlas and path.startswith(("/sites/", "/computer/")):
            # Cloudflare only forwards /sites/ and numbered published editions
            # from the spectator hostname. /computer/ stays on the owner origin.
            if path == "/computer/kit.zip":
                return self.send_data("application/zip", computer.starter())
            a = self.server.live.read()["atlas"]
            if match := re.fullmatch(r"/computer/([1-9][0-9]{0,11})\.html", path):
                site = computer.find(a, int(match[1]))
                if not site or "page" not in site:
                    return self.send_error(404)
                html = computer.publish.edition(site, preview=True)
            elif path == "/sites/catalog.json":
                return self.send_data("application/json", json.dumps(computer.catalog(a)).encode())
            elif path == "/sites/":
                html = computer.publish.index(computer.catalog(a))
                links = "".join(f'<article><a href="/?dashboard={key}">{app["title"]}</a></article>'
                                for key, app in sandbox.civic_apps.APPS.items()
                                if a.get("town", {}).get("apps", {}).get(key, {}).get("published"))
                if links:
                    html = html.replace("<footer>", links + "<footer>")
            elif match := re.fullmatch(r"/sites/([1-9][0-9]{0,11})\.html", path):
                site = computer.find(a, int(match[1]))
                if not site or site["status"] != "published":
                    return self.send_error(404)
                html = computer.publish.edition(site)
            else:
                return self.send_error(404)
            self.send_data("text/html; charset=utf-8", html.encode())
        elif self.server.atlas and path == "/spectator":
            page = (STATIC / "atlas.html").read_bytes()
            self.send_data("text/html; charset=utf-8", page.replace(b"<body>", b"<body data-live data-spectator>"))
        elif self.server.atlas and path == "/spectator/live":
            self.send_frame(spectator_frame(self.server.live.read(focus(query))))
        elif path == "/live":
            live = self.server.live
            self.send_frame(live.read(focus(query)) if self.server.village else live.read())
        elif path == "/live/status":
            self.send_frame(self.server.live.status())
        else:
            super().do_GET()

    def do_POST(self):
        if self.path in ("/minecraft/command", "/minecraft/decide", "/minecraft/outcome"):
            return self.paper()
        architect = self.server.atlas and self.path == "/live/architect"
        hold = self.server.atlas and self.path in ("/live/hold", "/live/auto")
        if not architect and not hold and self.path not in ("/live/pause", "/live/resume"):
            self.send_error(404)
            return
        # Behind the Worker, trust the configured HTTPS origin, not forwarded headers.
        expected = self.server.origin or "http://" + self.headers.get("Host", "")
        if self.headers.get("X-Simulator") != "live" or self.headers.get("Origin") != expected:
            self.send_error(403)
            return
        if hold:
            self.send_frame(self.server.live.status(pause_on_offer=self.path == "/live/hold"))
            return
        if architect:
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if self.headers.get_content_type() != "application/json" or not 0 < size <= 4096:
                    raise ValueError
                command = json.loads(self.rfile.read(size), object_pairs_hook=unique_fields)
                self.send_frame(self.server.live.intervene(command))
            except Refused as exc:
                self.send_data("application/json", json.dumps({"error": str(exc)}).encode(), status=409)
            except (ValueError, RecursionError):
                self.send_data("application/json", b'{"error":"Invalid command"}', status=400)
            return
        self.send_frame(self.server.live.status(paused=self.path == "/live/pause"))
