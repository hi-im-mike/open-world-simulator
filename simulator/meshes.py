"""Content-addressed GLB cache built by a local Sculta process.

Sculta (GPL-3.0-or-later) runs as a separate program, never imported or bundled in this
repository. Each build gets a time limit, an output-size limit and, for a native binary on
POSIX, a memory limit. Without Sculta, objects keep their designs and the viewer draws the
parts directly.
"""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from threading import Lock

from . import designs


MEMORY_MB = 512


def discover():
    """OWS_SCULTA names the program (or 'off'); otherwise look for sculta, then forma, on PATH."""
    chosen = os.getenv("OWS_SCULTA", "auto")
    if chosen == "off":
        return None
    if chosen != "auto":
        return chosen if shutil.which(chosen) or Path(chosen).is_file() else None
    return shutil.which("sculta") or shutil.which("forma")


def _native(command):
    try:
        with open(shutil.which(command) or command, "rb") as program:
            return program.read(4) == b"\x7fELF"
    except OSError:
        return False


def _feedback(text, names):
    """Turn Sculta's message into design feedback that names the agent's own parts."""
    lines = [l for l in text.splitlines() if l.strip()]
    line = next((l for l in lines if l.startswith("ERR")), lines[-1] if lines else "")
    line = re.sub(r"^ERR:\s*(line \d+:\s*)?", "", line)
    for internal, part in names.items():
        line = line.replace(f"'{internal}'", f"'{part}'")
    return (line or "the mesh engine rejected this design")[:300]


class Meshes:
    def __init__(self, directory, command="auto", *, workers=1, timeout=20, max_bytes=4_000_000):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.command = discover() if command == "auto" else command
        self.timeout, self.max_bytes = timeout, max_bytes
        self.lock = Lock()
        self.jobs, self.errors = {}, {}
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="mesh")

    def path(self, digest):
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("invalid mesh id")
        return self.directory / f"{digest}.glb"

    def status(self, digest):
        if self.path(digest).is_file():
            return "ready"
        with self.lock:
            job = self.jobs.get(digest)
            if job and not job.done():
                return "pending"
            if digest in self.errors:
                return "failed"
        return "pending" if self.command else "unavailable"

    def build(self, design):
        """Build now on the caller's thread. Returns (status, feedback)."""
        digest = designs.digest(design)
        target = self.path(digest)
        if target.is_file():
            return "ready", ""
        if not self.command:
            return "unavailable", "Sculta is not installed; the viewer draws the parts instead"
        text, names = designs.to_sculta(design)
        with tempfile.TemporaryDirectory(dir=self.directory) as scratch:
            out = Path(scratch) / "mesh.glb"
            limit = None
            if sys.platform != "win32" and _native(self.command):
                import resource

                def limit():
                    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_MB << 20, MEMORY_MB << 20))
                    resource.setrlimit(resource.RLIMIT_FSIZE, (self.max_bytes, self.max_bytes))
            try:
                result = subprocess.run(
                    [self.command, "eval", "--strict", "--scene", "--out", str(out), "-"],
                    input=text, capture_output=True, text=True, timeout=self.timeout, cwd=scratch,
                    env={"PATH": os.environ.get("PATH", "")}, preexec_fn=limit,
                )
            except subprocess.TimeoutExpired:
                return self._fail(digest, f"the mesh took longer than {self.timeout} s; use fewer parts or cuts")
            except OSError as exc:
                return self._fail(digest, f"could not run Sculta: {exc.strerror or exc}")
            if result.returncode:
                return self._fail(digest, _feedback(result.stdout + "\n" + result.stderr, names))
            try:
                size = out.stat().st_size
                with open(out, "rb") as glb:
                    header = glb.read(8)
            except OSError:
                return self._fail(digest, "Sculta finished without writing a mesh")
            if size > self.max_bytes or header[:4] != b"glTF" or int.from_bytes(header[4:8], "little") != 2:
                return self._fail(digest, "the mesh was not a valid GLB within the size limit")
            os.replace(out, target)
        with self.lock:
            self.errors.pop(digest, None)
        return "ready", ""

    def _fail(self, digest, message):
        with self.lock:
            self.errors[digest] = message
        return "failed", message

    def request(self, design):
        """Queue a build in the background; returns the current status."""
        digest = designs.digest(design)
        if self.path(digest).is_file() or not self.command:
            return self.status(digest)
        with self.lock:
            job = self.jobs.get(digest)
            if (job and not job.done()) or digest in self.errors:
                return self.status(digest)
            self.jobs[digest] = self.pool.submit(self.build, design)
        return "pending"

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
