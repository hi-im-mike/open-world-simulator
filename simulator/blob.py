"""Azure Blob backing for a single simulator.

The in-memory SQLite database is a projection. Each transaction appends one
conditional block before returning a receipt. A periodic checkpoint references
a fresh log, so restore needs only two GETs, not one request per historical turn.
"""

import gzip
from http.client import HTTPSConnection, HTTPException
from io import BytesIO
import json
import os
import re
from urllib.parse import urlsplit
from uuid import uuid4
import zlib


class StorageError(OSError):
    """No URL, SAS, response body or underlying HTTP exception is exposed."""


class AzureBlobs:
    def __init__(self, url, sas):
        if not re.fullmatch(r"https://[a-z0-9]{3,24}\.blob\.core\.windows\.net/"
                            r"[a-z0-9](?:[a-z0-9]|-(?!-)){1,61}[a-z0-9]/?", url):
            raise ValueError("OWS_AZURE_CONTAINER_URL must be an HTTPS Azure container URL without query")
        endpoint = urlsplit(url)
        self.host = endpoint.hostname
        self.container = endpoint.path.rstrip("/")
        self._sas = sas.removeprefix("?")
        if not re.fullmatch(r"[\x21-\x7e]+", self._sas) or not re.search(r"(^|&)sig=[^&]+", self._sas):
            raise ValueError("Set OWS_AZURE_SAS to a container SAS")

    def _request(self, name, *, body=None, headers=None, append=False, limit=0):
        if not re.fullmatch(r"[a-z0-9/.-]+", name) or ".." in name:
            raise ValueError("Invalid storage key")
        connection = HTTPSConnection(self.host, timeout=8)
        method = "GET" if body is None else "PUT"
        query = "comp=appendblock&" if append else ""
        try:
            connection.request(method, f"{self.container}/{name}?{query}{self._sas}", body,
                               {"x-ms-version": "2023-11-03", **(headers or {})})
            response = connection.getresponse()
            if method == "GET" and response.status == 404 and response.getheader("x-ms-error-code") == "BlobNotFound":
                return None
            if response.status in (409, 412):
                raise StorageError("Azure write conflict: stop other writers and reopen the save")
            if response.status != (200 if method == "GET" else 201):
                raise StorageError(f"Azure {method} failed (HTTP {response.status})")
            etag = response.getheader("ETag")
            if not etag:
                raise StorageError("Missing Azure ETag")
            data = response.read(limit + 1)
            if len(data) > limit or (method == "GET" and str(len(data)) != response.getheader("Content-Length")):
                raise StorageError("Incomplete or oversized Azure blob")
            return data, etag
        except StorageError:
            raise
        except (OSError, HTTPException, ValueError):
            raise StorageError(f"Azure {method} interrupted; reopen the save to verify the last write") from None
        finally:
            connection.close()

    def read(self, name, limit):
        return self._request(name, limit=limit)

    def put(self, name, data, *, etag=None, log=False):
        condition = {"If-Match": etag} if etag else {"If-None-Match": "*"}
        headers = {"x-ms-blob-type": "AppendBlob" if log else "BlockBlob", **condition}
        return self._request(name, body=data, headers=headers)[1]

    def append(self, name, data, etag, offset):
        headers = {"If-Match": etag, "x-ms-blob-condition-appendpos": str(offset)}
        return self._request(name, body=data, headers=headers, append=True)[1]


def configured():
    mode = os.getenv("OWS_STORAGE", "local")
    url, sas = os.getenv("OWS_AZURE_CONTAINER_URL", ""), os.getenv("OWS_AZURE_SAS", "")
    if mode == "azure":
        return AzureBlobs(url, sas)
    if mode != "local" or url or sas:
        raise ValueError("Set OWS_STORAGE=azure with the Azure settings, or local without them")
    return None


class Journal:
    # Keep peak memory bounded in a 1 GiB container. Roll over before the
    # transaction *after* the limit, never between an append and its commit.
    CHECKPOINT = "v1/checkpoint.gz"
    MAX_DB = 96 * 1024 * 1024
    MAX_LOG = 16 * 1024 * 1024
    MAX_EVENT = 256 * 1024
    INTERVAL = 512

    def __init__(self, store):
        self.store = store
        self.checkpoint_tag = None
        self.failed = False
        self.sealed = False

    def checkpoint(self, db):
        # Create the target before switching the pointer. A racing writer
        # cannot replace a newer checkpoint; an orphaned empty log is harmless.
        image = db.serialize()
        if len(image) > self.MAX_DB:
            raise StorageError("Simulator exceeds the Azure checkpoint size limit")
        name = f"v1/events/{uuid4().hex}.jsonl"
        tag = self.store.put(name, b"", log=True)
        data = gzip.compress(name.encode() + b"\n" + image, compresslevel=1)
        self.checkpoint_tag = self.store.put(self.CHECKPOINT, data, etag=self.checkpoint_tag)
        self.name, self.tag, self.offset, self.count = name, tag, 0, 0

    def restore(self, db):
        saved = self.store.read(self.CHECKPOINT, self.MAX_DB + 1024 * 1024)
        if saved is None:
            raise StorageError("No Azure save; run init-azure once against an empty container")
        data, self.checkpoint_tag = saved
        try:
            with gzip.GzipFile(fileobj=BytesIO(data)) as stream:
                self.name = stream.readline(128).decode("ascii").rstrip("\n")
                image = stream.read(self.MAX_DB + 1)
        except (OSError, EOFError, UnicodeError, zlib.error):
            raise StorageError("Unreadable Azure checkpoint") from None
        if (not re.fullmatch(r"v1/events/[0-9a-f]{32}\.jsonl", self.name)
                or not image.startswith(b"SQLite format 3\0") or len(image) > self.MAX_DB):
            raise StorageError("Invalid Azure checkpoint")
        db.deserialize(image)
        if (db.execute("PRAGMA quick_check").fetchone() != ("ok",)
                or not db.execute("SELECT 1 FROM worlds LIMIT 1").fetchone()):
            raise StorageError("Invalid SQLite image in Azure checkpoint")
        current = self.store.read(self.name, self.MAX_LOG)
        if current is None:
            raise StorageError("Missing Azure event journal; refusing to reset the save")
        log, self.tag = current
        self.offset = len(log)
        if log and not log.endswith(b"\n"):
            raise StorageError("Incomplete Azure event journal")
        self.sealed = log.endswith(b"null\n")
        rows = log.removesuffix(b"null\n").splitlines()
        self.count = len(rows)
        return rows

    def prepare(self, db):
        if self.failed:
            raise StorageError("Reopen the Azure save before writing again")
        if self.sealed or self.count >= self.INTERVAL or self.offset + self.MAX_EVENT + 5 > self.MAX_LOG:
            # Fence off every writer holding the previous log's ETag before
            # publishing the checkpoint. A crash here leaves a recoverable seal.
            self.failed = True
            if not self.sealed:
                self.store.append(self.name, b"null\n", self.tag, self.offset)
            self.checkpoint(db)
            self.sealed = self.failed = False

    def append(self, db, command, receipt):
        data = json.dumps([command, receipt], separators=(",", ":")).encode() + b"\n"
        pages = db.execute("PRAGMA page_count").fetchone()[0]
        if len(data) > self.MAX_EVENT or pages * db.execute("PRAGMA page_size").fetchone()[0] > self.MAX_DB:
            raise StorageError("Azure event or database size limit exceeded")
        # A lost response is ambiguous: never reuse the same in-memory
        # projection for a subsequent write. Restore and check the command ID.
        self.failed = True
        self.tag = self.store.append(self.name, data, self.tag, self.offset)
        self.offset += len(data)
        self.count += 1
