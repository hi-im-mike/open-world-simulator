"""Local JSON interface. All state changes go through Service.act."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import re
import sqlite3

from .blob import StorageError
from .definitions import unique_fields
from .engine import Refused, choose
from .service import NotFound


ROUTE = re.compile(r"/worlds/([^/]+)/agents/([^/]+)(?:/(actions|events/([0-9]{1,18})))?")
VILLAGE = re.compile(r"/worlds/([^/]+)/village")


class LocalServer(HTTPServer):
    on_tick = None

    def __init__(self, service, port, *, host="127.0.0.1"):
        self.service = service
        super().__init__((host, port), Handler)

    def service_actions(self):
        if self.service.journal and self.service.journal.failed:
            raise StorageError("Azure save unavailable; restart to recover")
        if self.on_tick:
            self.on_tick()


class Handler(BaseHTTPRequestHandler):
    timeout = 2  # Idle browser preconnections must not hold the scheduler indefinitely.

    def reply(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def dispatch(self):
        service = self.server.service
        if self.command == "GET" and self.path == "/worlds":
            return service.catalog()
        shared = VILLAGE.fullmatch(self.path)
        if self.command == "GET" and shared and service.is_village(shared[1]):
            return service.public(shared[1])
        match = ROUTE.fullmatch(self.path)
        if not match:
            raise NotFound("unknown route")
        world, agent, resource, turn = match.groups()
        if self.command == "GET":
            if turn:
                return service.event(world, agent, int(turn))
            if not resource:
                view = service.snapshot(world, agent)
                if view.get("format") == "village":
                    return {**view, "suggested": view["available"][0] if view["available"] else None}
                return {**view, "suggested": choose(view)}
        if self.command == "POST" and resource == "actions":
            if self.headers.get_content_type() != "application/json":
                raise ValueError("expected application/json")
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                raise ValueError("expected a JSON command of 1–4096 bytes")
            command = json.loads(self.rfile.read(size), object_pairs_hook=unique_fields)
            return service.act(world, agent, command)
        raise NotFound("unknown route")

    def do_GET(self):
        try:
            self.reply(200, self.dispatch())
        except NotFound as exc:
            self.reply(404, {"error": str(exc)})
        except Refused as exc:
            self.reply(409, {"error": str(exc)})
        except (ValueError, RecursionError):
            self.reply(400, {"error": "invalid JSON command, content type or size"})
        except (StorageError, sqlite3.Error):
            self.reply(503, {"error": "database unavailable"})

    do_POST = do_GET
