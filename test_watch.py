from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from simulator import engine, preview
from simulator.__main__ import published_port
from simulator.api import LocalServer
from simulator.definitions import load_worlds
from simulator.replay import recording
from simulator.service import Service
from simulator.watch import WatchServer, GUIDE_ASSETS


ELF = "north-pole-millbrook", "juniper"
PIP = "breakwater", "pip"


def act(service, scope, action=None):
    view = service.snapshot(*scope)
    command = {"id": str(view["version"]), "version": view["version"],
               "action": action or engine.choose(view)}
    return service.act(*scope, command)


class PageTests(unittest.TestCase):
    def test_permission_scope_exact_proposal_and_new_evidence_required(self):
        with closing(Service(":memory:")) as service:
            act(service, ELF)
            act(service, ELF)
            act(service, PIP)
            view = service.snapshot(*ELF)
            proposal = engine.choose(view)
            self.assertEqual(proposal["sources"], [2])
            with self.assertRaises(engine.Refused):
                act(service, PIP, proposal)
            for changed in ({"title": "invented"}, {"theme": "other"}, {"sources": [2.0]},
                            {"sources": [1]}, {"sections": ["other"]}, {"url": "ignored"}):
                with self.subTest(changed=changed), self.assertRaises(engine.Refused):
                    act(service, ELF, {**proposal, **changed})
            self.assertEqual(view, service.snapshot(*ELF))
            event = act(service, ELF, proposal)
            retry = {"id": "2", "version": 2, "action": proposal}
            self.assertEqual(service.act(*ELF, retry), event)
            with self.assertRaises(engine.Refused):
                act(service, ELF, proposal)
            self.assertNotIn("site", service.snapshot(*PIP))
            self.assertEqual(service.snapshot(*ELF)["site"]["revision"], 1)

    def test_other_agent_and_world_can_publish_field_notes_without_the_viewer(self):
        with TemporaryDirectory() as directory:
            harbor = load_worlds()["breakwater"]
            harbor["agents"]["pip"]["actions"].append("publish")
            harbor["agents"]["guest"] = dict(harbor["agents"]["pip"])
            path = Path(directory)
            (path / "one.json").write_text(json.dumps(harbor))
            (path / "two.json").write_text(json.dumps({**harbor, "id": "harbor"}))
            with closing(Service(path / "demo", path)) as service:
                act(service, PIP)
                proposal = next(a for a in service.snapshot(*PIP)["available"]
                                if a.get("sections") == ["lessons"])
                for scope in [("harbor", "pip"), ("breakwater", "guest")]:
                    with self.assertRaises(engine.Refused):
                        act(service, scope, proposal)
                act(service, PIP, proposal)
            with closing(Service(path / "demo", path)) as reopened:
                site = reopened.snapshot(*PIP)["site"]
                self.assertIn("tide chart", preview.render(site["page"]))
                self.assertEqual(site["page"]["author"], "Pip")
                for scope in [("harbor", "pip"), ("breakwater", "guest")]:
                    self.assertNotIn("site", reopened.snapshot(*scope))

    def test_standalone_preview_is_closed_and_text_only(self):
        page = json.loads(Path("examples/harbor-page.json").read_text())
        item = page["sections"][0]["items"][0]
        item["text"] = '<b>not markup</b> & "quotes"'
        self.assertIn("&lt;b&gt;not markup&lt;/b&gt; &amp; &quot;quotes&quot;", preview.render(page))
        doc = preview.standalone(page)
        self.assertIn('sandbox=""', doc)
        self.assertIn("default-src 'none'", doc)
        self.assertNotIn("<script", doc)
        self.assertNotIn("<b>", doc)
        for invalid in ({"sections": []}, {"sections": page["sections"] * 5},
                        {"title": "a" * 501}, {"theme": "unlisted"}, {"link": "x"}):
            with self.assertRaises(ValueError):
                preview.standalone({**page, **invalid})
        item["source"] = True
        with self.assertRaises(ValueError):
            preview.render(page)


class ReplayTests(unittest.TestCase):
    def test_every_frame_matches_live_engine_and_has_no_future_evidence(self):
        replay = recording(*ELF)
        with closing(Service(":memory:")) as service:
            for turn in range(replay.total + 1):
                frame = replay.frame(turn)
                snapshot = service.snapshot(*ELF)
                for key in ("energy", "location", "memory", "minutes", "site", "reportPressure"):
                    self.assertEqual(frame.get(key), snapshot.get(key), (key, turn))
                self.assertEqual(len(frame["journal"]), turn)
                self.assertTrue(all(e["turn"] <= turn for e in frame["journal"]))
                if turn < replay.total:
                    act(service, ELF)
        self.assertNotIn("Dear Santa", json.dumps(replay.frame(20)))
        self.assertNotIn("raised beak", json.dumps(replay.frame(1)))
        self.assertNotIn("site", replay.frame(2))
        self.assertEqual(replay.frame(3)["site"], replay.frame(6)["site"])
        self.assertNotIn("beak-first", preview.render(replay.frame(6)["site"]["page"]))
        self.assertIn("beak-first", preview.render(replay.frame(7)["site"]["page"]))
        self.assertEqual(replay.frame(19)["site"]["revision"], 6)

    def test_custom_session_read_only_and_partial_replay(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.db"
            with closing(Service(path)) as service:
                act(service, ELF, {"type": "travel", "target": "pantry"})
                act(service, ELF)
                act(service, ELF)
                act(service, PIP)
            before = path.read_bytes()
            replay = recording(*ELF, database=path)
            self.assertEqual(replay.total, 3)
            self.assertEqual(replay.frame(1)["location"], "pantry")
            self.assertEqual(set(replay.frame(3)["memory"]), {"mei"})
            self.assertNotIn("Ada", json.dumps(replay.frame(3)))
            with self.assertRaises(ValueError):
                replay.frame(4)
            self.assertEqual(path.read_bytes(), before)

    def test_independent_modes(self):
        self.assertEqual(recording(*ELF, allow_sites=False).total, 14)
        self.assertEqual(recording(*PIP).total, 4)
        core = """\
import sys
from simulator.service import Service
from simulator.engine import choose
s = Service(":memory:", allow_sites=False)
scope = "north-pole-millbrook", "juniper"
for i in range(14):
    s.act(*scope, {"id":str(i), "version":i, "action":choose(s.snapshot(*scope))})
assert s.event(*scope, 14)["action"]["type"] == "report"
assert not any("simulator." + m in sys.modules for m in ("sites","preview","watch","replay"))
"""
        subprocess.run([sys.executable, "-c", core], check=True)

    def test_only_container_uses_published_ports(self):
        for name, port in (("OWS_PUBLIC_API_PORT", 8084), ("OWS_PUBLIC_VIEWER_PORT", 8081)):
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(published_port("0.0.0.0", name, port), port)
                os.environ[name] = str(port + 10000)
                self.assertEqual(published_port("0.0.0.0", name, port), port + 10000)
                self.assertEqual(published_port("127.0.0.1", name, port), port)

    def test_native_bind_and_paired_catalog_link(self):
        replay = recording(*ELF)
        with closing(Service(":memory:")) as service, LocalServer(service, 0) as api:
            self.assertEqual(api.server_address[0], "127.0.0.1")
        for port in (8080, 8084, api.server_port):
            with self.subTest(port=port), WatchServer(replay, 0, api_port=port) as viewer:
                self.assertEqual(viewer.server_address[0], "127.0.0.1")
                for path in ("/guide/", "/guide/index.html"):
                    with closing(HTTPConnection(*viewer.server_address, timeout=3)) as client:
                        client.request("GET", path)
                        viewer.handle_request()
                        response = client.getresponse()
                        self.assertEqual(response.status, 200)
                        page = response.read().decode()
                        self.assertIn(f'href="http://127.0.0.1:{port}/worlds"', page)
                        self.assertEqual(page.count('/worlds"'), 1)

    def test_viewer_routes_are_separate_from_api(self):
        with WatchServer(recording(*ELF), 0) as server:
            def request(path, status=200, method="GET"):
                with closing(HTTPConnection(*server.server_address, timeout=3)) as client:
                    client.request(method, path)
                    server.handle_request()
                    response = client.getresponse()
                    self.assertEqual(response.status, status)
                    return response.getheader("Content-Type"), response.read()

            request("/?turn=3&site=1")
            self.assertNotIn("preview", json.loads(request("/replay/2")[1]))
            self.assertIn(preview.POLICY, json.loads(request("/replay/3")[1])["preview"])
            request("/replay/22", 404)
            request("/worlds", 404)
            request("/worlds/north-pole-millbrook/agents/juniper/actions", 501, "POST")
            self.assertIn(b'href="/guide/"', request("/")[1])
            guide = request("/guide/")[1]
            for link in ("/?turn=3&site=1", "/?turn=21&letter=1"):
                self.assertIn(link.replace("&", "&amp;").encode(), guide)
                self.assertEqual(request(link), request("/"))
            for route, (name, expected) in GUIDE_ASSETS.items():
                self.assertEqual(request(route), (expected, (Path("guide") / name).read_bytes()))
            request("/guide/unlisted", 404)
            classic = request("/")[1]
            self.assertNotIn(b"data-village", classic)
            self.assertIn(b'src="/watch.js"', classic)

    def test_village_viewer_routes_focus_and_meshes(self):
        from simulator import designs
        from simulator.live import VillageLive
        from simulator.meshes import Meshes
        with TemporaryDirectory() as directory, closing(Service(":memory:")) as service:
            meshes = Meshes(directory, None)
            shelf = designs.propose("shelf", "viewer")
            digest = designs.digest(shelf)
            meshes.path(digest).write_bytes(b"glTF\x02\x00\x00\x00fake")
            live = VillageLive(service, "living-millbrook", interval=0, select=lambda *a, **k: (None, "off"),
                               design=lambda *a, **k: (None, "off"))
            self.addCleanup(live.close)
            with WatchServer(recording("living-millbrook", "juniper"), 0, live=live, meshes=meshes) as server:
                def request(path, status=200):
                    with closing(HTTPConnection(*server.server_address, timeout=3)) as client:
                        client.request("GET", path)
                        server.handle_request()
                        response = client.getresponse()
                        self.assertEqual(response.status, status)
                        return response.getheader("Content-Type"), response.read()

                kind, page = request("/")
                self.assertLessEqual(len(page), 65536)
                for marker in (b'id="scrub"', b"data-village", b'src="/village.js"', b'href="/village.css"'):
                    self.assertIn(marker, page)
                self.assertNotIn(b'src="/watch.js"', page)
                for path in ("/village.js", "/village3d.js", "/vendor/three.js"):
                    self.assertEqual(request(path)[0], "text/javascript")
                self.assertEqual(request(f"/meshes/{digest}.glb"), ("model/gltf-binary", meshes.path(digest).read_bytes()))
                request(f"/meshes/{'0' * 64}.glb", 404)
                request("/meshes/../worlds.sqlite3", 404)
                frame = json.loads(request("/replay/5?agent=okafor")[1])
                self.assertEqual((frame["agent"], frame["objects"]["o1"]["place"]), ("okafor", "library"))
                self.assertEqual(frame["objects"]["o1"]["meshStatus"], "unavailable")
                self.assertEqual(json.loads(request("/replay/3?agent=../x")[1])["agent"], "juniper")
                self.assertNotIn("o1", json.loads(request("/replay/2")[1])["objects"])
                self.assertEqual(json.loads(request("/live?agent=tasha")[1])["agent"], "tasha")
                self.assertEqual(json.loads(request("/live/status")[1])["world"], "living-millbrook")
