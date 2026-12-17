from contextlib import closing
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from simulator import blob, designs
from simulator.live import village_turn
from simulator.meshes import Meshes
from simulator.replay import VillageReplay
from simulator.service import Service


WORLD = "millbrook-atlas"
URL = "https://millbrook.blob.core.windows.net/world"


class Store:
    """Simulate conditional blob writes, including a lost acknowledgement."""
    def __init__(self):
        self.objects = {}
        self.version = 0

    def read(self, name, limit):
        return self.objects.get(name)

    def put(self, name, data, *, etag=None, log=False):
        if self.objects.get(name, (None, None))[1] != etag:
            raise blob.StorageError("conflict")
        self.version += 1
        self.objects[name] = data, self.version
        return self.version

    def append(self, name, data, etag, offset):
        prior, _ = self.objects[name]
        if len(prior) != offset:
            raise blob.StorageError("offset")
        return self.put(name, prior + data, etag=etag)


class AzureTests(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        with closing(Service(":memory:")) as initial:
            blob.Journal(self.store).checkpoint(initial.db)

    def open(self):
        service = Service(":memory:", blobs=self.store)
        self.addCleanup(service.close)
        self.assertEqual(service.db.execute("PRAGMA database_list").fetchone()[2], "")
        return service

    def test_reopen_restores_join_controls_actions_and_deduplication(self):
        service = self.open()
        profile = {**service.pack(WORLD)["agents"]["mei"], "name": "Quinn"}
        service.join(WORLD, "quinn", profile)
        service.act(WORLD, "mei", {"id": "fast", "version": 1, "action": {"type": "speed", "value": 12}},
                    decision="Architect", architect=True)
        command = {"id": "move", "version": 2, "action": service.menu(WORLD, "mei")[0][0]}
        receipt = service.act(WORLD, "mei", command, decision="Rules")
        before = self.store.version
        restored = self.open()
        self.assertEqual(restored.frame(WORLD), service.frame(WORLD))
        self.assertEqual(VillageReplay(restored.db, WORLD).frame(3)["atlas"], service.frame(WORLD)["atlas"])
        self.assertIsNone(restored.join(WORLD, "quinn", profile))
        self.assertEqual(restored.act(WORLD, "mei", command), receipt)
        self.assertEqual(self.store.version, before)

    def test_concurrent_writers_and_reinitialization_cannot_overwrite(self):
        first, second = self.open(), self.open()
        village_turn(first, WORLD)
        with self.assertRaises(blob.StorageError):
            village_turn(second, WORLD)
        with self.assertRaises(blob.StorageError):
            blob.Journal(self.store).checkpoint(second.db)
        self.assertEqual(second.turn(WORLD), 0)
        self.assertEqual(self.open().frame(WORLD), first.frame(WORLD))

    def test_failed_append_rolls_back_and_requires_restore_even_after_lost_response(self):
        for accepted in (False, True):
            service = self.open()
            append = self.store.append

            def interrupt(*args):
                if accepted:
                    append(*args)
                raise blob.StorageError("timeout")

            with patch.object(self.store, "append", interrupt), self.assertRaises(blob.StorageError):
                village_turn(service, WORLD)
            self.assertEqual(service.turn(WORLD), 0)
            with self.assertRaises(blob.StorageError):
                village_turn(service, WORLD)
            self.assertEqual(self.open().turn(WORLD), int(accepted))

    def test_interrupted_rotation_resumes_without_losing_or_forking_history(self):
        service = self.open()
        village_turn(service, WORLD)
        stale = self.open()
        service.journal.INTERVAL = 1
        with patch.object(service.journal, "checkpoint", side_effect=blob.StorageError("interrupted")):
            with self.assertRaises(blob.StorageError):
                village_turn(service, WORLD)
        self.assertEqual(self.open().turn(WORLD), 1)
        service = self.open()
        self.assertTrue(service.journal.sealed)
        village_turn(service, WORLD)
        with self.assertRaises(blob.StorageError):
            village_turn(stale, WORLD)
        self.assertEqual(self.open().frame(WORLD), service.frame(WORLD))

    def test_missing_or_corrupt_save_fails_closed(self):
        with self.assertRaises(blob.StorageError):
            Service(":memory:", blobs=Store())
        key = self.open().journal.name
        del self.store.objects[key]
        with self.assertRaises(blob.StorageError):
            self.open()
        self.store.put(key, b"truncated")
        with self.assertRaises(blob.StorageError):
            self.open()
        self.store.objects[key] = b'[{},{}]\n', 10
        with self.assertRaises(blob.StorageError):
            self.open()

    def test_opt_in_import_does_not_modify_source(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "world.sqlite3"
            with closing(Service(path)) as local:
                village_turn(local, WORLD)
            before = path.read_bytes()
            self.store = Store()
            with closing(Service(":memory:", import_db=path)) as imported:
                blob.Journal(self.store).checkpoint(imported.db)
            village_turn(self.open(), WORLD)
            self.assertEqual(self.open().turn(WORLD), 2)
            self.assertEqual(path.read_bytes(), before)

    def test_mesh_restored_without_sculta_and_not_refetched_per_frame(self):
        design = {"name": "Example", "parts": []}
        digest = designs.digest(design)
        data = b"glTF\x02\0\0\0"
        self.store.put(f"v1/meshes/{digest}.glb", data)
        with closing(Meshes(command=None, blobs=self.store)) as meshes:
            self.assertEqual(meshes.build(design)[0], "ready")
            self.store.objects.clear()
            self.assertEqual(meshes.status(digest), "ready")
            self.assertEqual(meshes.path(digest).read_bytes(), data)

    def test_invalid_configuration_never_falls_back(self):
        for env in ({"OWS_STORAGE": "azure"}, {"OWS_STORAGE": "typo"}, {"OWS_AZURE_SAS": "sig=unused"}):
            with patch.dict(os.environ, env, clear=True), self.assertRaises(ValueError):
                blob.configured()
        for url in (URL.replace("https:", "http:"), URL + "?sig=test", URL + "/subdir", "https://example.com/a"):
            with self.assertRaises(ValueError):
                blob.AzureBlobs(url, "sig=unused")

    @patch("simulator.blob.HTTPSConnection")
    def test_transport_guards_append_and_redacts_errors(self, connect):
        store = blob.AzureBlobs(URL, "?sig=test-secret")
        connection = connect.return_value
        response = connection.getresponse.return_value
        response.status = 412
        with self.assertRaises(blob.StorageError) as failure:
            store.append("v1/test", b"row", '"old"', 321)
        self.assertNotIn("test-secret", str(failure.exception))
        method, target, body, headers = connection.request.call_args.args
        self.assertEqual((method, target, body), ("PUT", "/world/v1/test?comp=appendblock&sig=test-secret", b"row"))
        self.assertEqual(headers["If-Match"], '"old"')
        self.assertEqual(headers["x-ms-blob-condition-appendpos"], "321")
        connection.request.side_effect = OSError("sig=test-secret")
        with self.assertRaises(blob.StorageError) as failure:
            store.read("v1/test", 100)
        self.assertNotIn("test-secret", str(failure.exception))
