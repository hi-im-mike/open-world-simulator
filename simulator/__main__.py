import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from .api import LocalServer
from .definitions import DEFAULT_WORLDS
from .engine import choose
from .service import NotFound, Service


def run(service, world, agent, steps):
    view = service.snapshot(world, agent)
    print(f"{view['name']} · {world} · starting at turn {view['version']}")
    print(view["mission"])
    for _ in range(steps):
        action = choose(view)
        if action is None:
            print("No further move suggested.")
            break
        event = service.act(world, agent, {
            "id": uuid4().hex, "version": view["version"], "action": action,
        })
        print(f"#{event['version']:02} · {event['minutes']:3}m · {action['type']:6} · {event['text']}")
        view = service.snapshot(world, agent)


def main():
    parser = argparse.ArgumentParser(description="Offline world simulator")
    parser.add_argument("--worlds", type=Path, default=DEFAULT_WORLDS, help="JSON pack directory")
    parser.add_argument("--db", default="worlds.sqlite3", help="SQLite file (ignored by demo)")
    commands = parser.add_subparsers(dest="command", required=True)
    server = commands.add_parser("serve", help="serve JSON on loopback")
    server.add_argument("--port", type=int, default=8080)
    for name, help_text in (("demo", "run in memory"), ("run", "advance saved state"),
                            ("show", "read saved state")):
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("--world", default="north-pole-millbrook")
        cmd.add_argument("--agent", default="juniper")
        if name != "show":
            cmd.add_argument("--steps", type=int, default=64, help="maximum turns")
    args = parser.parse_args()
    if getattr(args, "steps", 1) < 1:
        parser.error("steps must be positive")
    database = ":memory:" if args.command == "demo" else args.db
    try:
        with closing(Service(database, args.worlds)) as service:
            if args.command == "serve":
                with LocalServer(service, args.port) as http:
                    print(f"http://127.0.0.1:{http.server_port}/worlds", flush=True)
                    http.serve_forever()
            elif args.command == "show":
                print(json.dumps(service.snapshot(args.world, args.agent), indent=2))
            else:
                run(service, args.world, args.agent, args.steps)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, NotFound, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
