import argparse
from contextlib import closing, ExitStack
import json
import os
from pathlib import Path
import sqlite3
from threading import Thread
from uuid import uuid4

from .api import LocalServer
from .blob import configured, Journal
from .definitions import DEFAULT_WORLDS, load_persona
from .engine import Refused, choose
from .service import NotFound, Service


def run(service, world, agent, steps):
    if service.is_village(world):
        from .live import village_turn
        print(f"{service.pack(world)['name']} · {world} · starting at turn {service.turn(world)}")
        last = None
        for _ in range(steps):
            event = village_turn(service, world, last)
            if event is None:
                print("Everyone is waiting for news.")
                break
            last = event["agent"]
            name = service.roster(world)[0][last]["name"]
            print(f"#{event['version']:02} · {event['minutes']:4}m · {name:<16} · {event['text']}")
        return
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


def join_personas(service, paths):
    """Add persona files to their villages. Rejoining with an unchanged file does nothing."""
    for path in paths:
        world, pid, profile = load_persona(path, service._worlds)
        receipt = service.join(world, pid, profile)
        if receipt:
            print(f"#{receipt['version']:02} · {world} · {receipt['text']}", flush=True)


def mesh_cache(args, database, blobs=None):
    from .meshes import Meshes
    if blobs:
        return Meshes(blobs=blobs)
    if args.meshes:
        return Meshes(args.meshes)
    if database == ":memory:":
        return None
    return Meshes(Path(database).resolve().parent / "meshes")


def main():
    parser = argparse.ArgumentParser(description="Offline world simulator")
    parser.add_argument("--worlds", type=Path, default=DEFAULT_WORLDS, help="JSON pack directory")
    parser.add_argument("--db", help="SQLite file (watch reads only; demo ignores)")
    personas = [Path(p) for p in os.getenv("OWS_PERSONAS", "").replace(";", ",").split(",") if p.strip()]
    parser.add_argument("--persona", action="append", default=personas, type=Path,
                        help="persona JSON to add to its village at startup (repeatable; or OWS_PERSONAS)")
    parser.add_argument("--meshes", type=Path, help="GLB cache directory (default: meshes next to the save)")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init-azure", help="create an Azure save; never replace an existing one")
    init.add_argument("--from-db", type=Path, help="import a trusted, stopped simulator save read-only")
    server = commands.add_parser("serve", help="serve JSON on loopback")
    server.add_argument("--port", type=int, default=8080)
    start = commands.add_parser("start", help="run the live API, viewer and independent story replay")
    start.add_argument("--world", default=os.getenv("OWS_WORLD", "north-pole-millbrook"),
                       help="world to run live (default north-pole-millbrook, or OWS_WORLD)")
    start.add_argument("--port", type=int, default=8080, help="API port")
    start.add_argument("--viewer-port", type=int, default=8081)
    start.add_argument("--interval", type=int, default=5, help="seconds per live turn (1–60)")
    start.add_argument("--benches", type=int, default=1, help="design jobs that may run at once (1–4)")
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
    if not 1 <= getattr(args, "benches", 1) <= 4:
        parser.error("benches must be 1–4")
    try:
        blobs = configured() if args.command != "demo" else None
        if blobs and (args.db or args.meshes):
            parser.error("Azure storage cannot be combined with --db or --meshes")
        if args.command == "init-azure":
            if not blobs:
                parser.error("init-azure requires OWS_STORAGE=azure")
            with closing(Service(":memory:", args.worlds, import_db=args.from_db)) as service:
                Journal(blobs).checkpoint(service.db)
            print("Azure save initialized.")
            return
        database = ":memory:" if blobs or args.command == "demo" else args.db or os.getenv("OWS_DB", "worlds.sqlite3")
        if args.command == "watch":
            from .replay import recording, Replay, VillageReplay
            from .watch import WatchServer
            meshes = None
            if blobs:
                if args.no_sites:
                    parser.error("a saved recording uses its original permissions")
                with closing(Service(database, args.worlds, blobs=blobs)) as service:
                    player = VillageReplay if service.is_village(args.world) else Replay
                    replay = player(service.db, args.world, args.agent)
            else:
                replay = recording(args.world, args.agent, database=args.db,
                                   directory=args.worlds, allow_sites=not args.no_sites)
                if args.db and getattr(replay, "village", False):
                    meshes = mesh_cache(args, args.db)
            with WatchServer(replay, args.port, meshes=meshes) as http:
                print(f"Watch: http://127.0.0.1:{http.server_port}/", flush=True)
                http.serve_forever()
            return
        with ExitStack() as stack:
            service = stack.enter_context(closing(Service(database, args.worlds, blobs=blobs,
                                                          allow_sites=not getattr(args, "no_sites", False))))
            if not blobs or args.command != "show":
                join_personas(service, args.persona)
            world = getattr(args, "world", None)
            if world and world not in service._worlds:
                raise NotFound(f"unknown world {world}")
            village_world = world and service.is_village(world)
            meshes = None
            if args.command == "serve" or (village_world and args.command != "show"):
                meshes = mesh_cache(args, database, blobs)
                if meshes:
                    stack.callback(meshes.close)
            service.meshes = meshes
            if args.command == "start":
                from .replay import recording
                from .watch import WatchServer
                agent = next(iter(service.pack(world)["agents"])) if village_world else "juniper"
                scope = (world, agent)
                replay = recording(*scope, directory=args.worlds)
                live = None
                if not args.replay_only:
                    desktop = os.getenv("OWS_DOCKER_DESKTOP") == "1"
                    if village_world:
                        from . import foundry, ollama
                        from .live import VillageLive
                        select = ollama.select
                        if os.getenv("OWS_MODEL") == "foundry":
                            if "atlasSeed" not in service.pack(world):
                                parser.error("Foundry decisions require an Atlas world")
                            select = foundry.configured(blobs)
                        live = VillageLive(service, world, interval=args.interval, desktop=desktop,
                                           meshes=meshes, benches=args.benches, select=select)
                        stack.callback(live.close)
                    else:
                        from .live import Live
                        live = Live(service, scope, interval=args.interval, desktop=desktop)
                origin = os.getenv("OWS_PUBLIC_ORIGIN")
                with (LocalServer(service, args.port, host="127.0.0.1" if origin else args.bind) as api,
                      WatchServer(replay, args.viewer_port, host=args.bind, live=live, meshes=meshes,
                                  origin=origin, api_port=None if origin else
                                  published_port(args.bind, "OWS_PUBLIC_API_PORT", api.server_port)) as ui):
                    if paper_world := os.getenv("OWS_MINECRAFT_WORLD"):
                        from world_adapter.minecraft import Minecraft
                        if not origin or not live or not village_world:
                            parser.error("Minecraft requires the private live Atlas service")
                        ui.minecraft = Minecraft(live, blobs, paper_world)
                    viewer_port = published_port(args.bind, "OWS_PUBLIC_VIEWER_PORT", ui.server_port)
                    if ui.api_port:
                        print(f"API: http://127.0.0.1:{ui.api_port}/worlds")
                    base = origin or f"http://127.0.0.1:{viewer_port}"
                    print(f"Guide: {base}/guide/")
                    print(f"Viewer: {base}/", flush=True)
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
                if village_world:
                    print(json.dumps(service.frame(world, args.agent), indent=2))
                else:
                    print(json.dumps(service.snapshot(args.world, args.agent), indent=2))
            else:
                run(service, args.world, args.agent, args.steps)
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, NotFound, Refused, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
