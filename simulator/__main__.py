import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from threading import Thread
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


def published_port(bind, name, actual):
    """Docker may forward a different host port. Native URLs always use the socket."""
    return int(os.getenv(name, actual)) if bind == "0.0.0.0" else actual


def main():
    parser = argparse.ArgumentParser(description="Offline world simulator")
    parser.add_argument("--worlds", type=Path, default=DEFAULT_WORLDS, help="JSON pack directory")
    parser.add_argument("--db", help="SQLite file (watch reads only; demo ignores)")
    commands = parser.add_subparsers(dest="command", required=True)
    server = commands.add_parser("serve", help="serve JSON on loopback")
    server.add_argument("--port", type=int, default=8080)
    start = commands.add_parser("start", help="run the live API, viewer and independent story replay")
    start.add_argument("--port", type=int, default=8080, help="API port")
    start.add_argument("--viewer-port", type=int, default=8081)
    start.add_argument("--interval", type=int, default=5, help="seconds per live turn (1–60)")
    start.add_argument("--replay-only", action="store_true", help="disable live decisions and controls")
    start.add_argument("--bind", choices=("127.0.0.1", "0.0.0.0"), default="127.0.0.1",
                       help="use 0.0.0.0 only inside a container published to loopback")
    for name, help_text in (("demo", "run in memory"), ("run", "advance saved state"),
                            ("show", "read saved state"), ("watch", "watch read-only replay")):
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("--world", default="north-pole-millbrook")
        cmd.add_argument("--agent", default="juniper")
        if name == "watch":
            cmd.add_argument("--port", type=int, default=8081)
        if name in ("demo", "watch"):
            cmd.add_argument("--no-sites", action="store_true", help="disable site creation in memory")
        if name in ("demo", "run"):
            cmd.add_argument("--steps", type=int, default=64, help="maximum turns")
    args = parser.parse_args()
    if getattr(args, "steps", 1) < 1:
        parser.error("steps must be positive")
    if not 1 <= getattr(args, "interval", 5) <= 60:
        parser.error("interval must be 1–60 seconds")
    database = ":memory:" if args.command == "demo" else args.db or "worlds.sqlite3"
    try:
        if args.command == "watch":
            from .replay import recording
            from .watch import WatchServer
            replay = recording(args.world, args.agent, database=args.db,
                               directory=args.worlds, allow_sites=not args.no_sites)
            with WatchServer(replay, args.port) as http:
                print(f"Watch: http://127.0.0.1:{http.server_port}/", flush=True)
                http.serve_forever()
            return
        with closing(Service(database, args.worlds, allow_sites=not getattr(args, "no_sites", False))) as service:
            if args.command == "start":
                from .replay import recording
                from .watch import WatchServer
                scope = ("north-pole-millbrook", "juniper")
                replay = recording(*scope, directory=args.worlds)
                live = None
                if not args.replay_only:
                    from .live import Live
                    live = Live(service, scope, interval=args.interval,
                                desktop=os.getenv("OWS_DOCKER_DESKTOP") == "1")
                with (LocalServer(service, args.port, host=args.bind) as api,
                      WatchServer(replay, args.viewer_port, host=args.bind, live=live,
                                  api_port=published_port(args.bind, "OWS_PUBLIC_API_PORT", api.server_port)) as ui):
                    viewer_port = published_port(args.bind, "OWS_PUBLIC_VIEWER_PORT", ui.server_port)
                    print(f"API: http://127.0.0.1:{ui.api_port}/worlds")
                    print(f"Guide: http://127.0.0.1:{viewer_port}/guide/")
                    print(f"Viewer: http://127.0.0.1:{viewer_port}/", flush=True)
                    worker = Thread(target=ui.serve_forever, daemon=True)
                    worker.start()
                    try:
                        api.on_tick = live.tick if live else None
                        api.serve_forever(poll_interval=.1)
                    finally:
                        ui.shutdown()
                        worker.join()
            elif args.command == "serve":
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
