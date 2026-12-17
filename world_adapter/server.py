"""One private loopback endpoint for one Crossing world. Never accepts guidance over HTTP."""

import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import re
from secrets import compare_digest
from uuid import UUID

from . import Choice, Observation, Outcome, Policy


def parse(data, world):
    if (data["world"] != world or type(data["version"]) is not int or data["version"] < 0
            or data["actor"] not in ("juniper", "mei", "okafor", "tasha", "norm")
            or type(data["energy"]) is not int or "council" in data):
        raise ValueError("Invalid observation")
    choices = tuple(Choice(**c) for c in data["choices"])
    recent = tuple(Outcome(**o) for o in data["recent"])
    if (not 1 <= len(choices) <= 3 or len(recent) > 3
            or any(c.key not in ("work", "explore", "handoff") for c in choices)
            or any(not isinstance(s, str) or not 1 <= len(s) <= 512 for s in (
                data["name"], data["role"], data["goal"], data["location"], data["task"],
                *(c.label for c in choices), *(o.key for o in recent), *(o.result for o in recent)))):
        raise ValueError("Invalid menu or context")
    return Observation(**{**data, "choices": choices, "recent": recent})


def server(world, token, policy, port=8798):
    if (not re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", token)
            or world != f"minecraft:{UUID(world.removeprefix('minecraft:'))}"):
        raise ValueError("Set a dedicated token and canonical minecraft:<uuid> world")

    class Handler(BaseHTTPRequestHandler):
        timeout = 3

        def log_message(self, *args):
            pass  # No request or error text in logs.

        def do_POST(self):
            if self.path != "/decide" or not compare_digest(
                    self.headers.get("Authorization", "").encode(), f"Bearer {token}".encode()):
                self.send_error(403)
                return
            try:
                size = int(self.headers["Content-Length"])
                if not 0 < size <= 8192 or self.headers.get_content_type() != "application/json":
                    raise ValueError
                obs = parse(json.loads(self.rfile.read(size)), world)
                intent = policy.decide(obs)
            except (ValueError, KeyError, TypeError, RecursionError):
                self.send_error(400)
                return
            # Exact echo of one legal ID tuple, no free text, provider metadata or credentials.
            body = f"{world} {intent.version} {intent.actor} {intent.key}".encode("ascii")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return HTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--world", required=True)
    parser.add_argument("--atlas-local", action="store_true")
    args = parser.parse_args()
    notes = json.loads(os.getenv("CROSSING_GUIDANCE", "{}")).get(args.world, {})
    if not all(isinstance(text, str) and 1 <= len(text) <= 280 for text in notes.values()):
        parser.error("Expected private suggestions of 1–280 characters")
    guidance = {(args.world, actor): text for actor, text in notes.items()}
    policy = Policy.atlas_local(guidance=guidance) if args.atlas_local else Policy()
    with server(args.world, os.getenv("CROSSING_DECISION_TOKEN", ""), policy) as http:
        http.serve_forever()
