"""Paced decisions on the API server's thread; only local inference runs off-thread."""

from concurrent.futures import Future
from threading import Lock, Thread
from time import monotonic
from uuid import uuid4

from . import engine, ollama


def menu(view):
    """Offer productive alternatives; a model cannot stall by circling or resting."""
    available = view["available"]
    if not view["energy"]:
        return [a for a in available if a["type"] == "rest"]
    pages = [a for a in available if a["type"] == "publish"]
    if pages:
        return pages
    people = view["people"]
    memory = view["memory"]
    due = engine.followups(people, memory)
    destinations = {people[k]["meetAt"] for k in due}
    if not due:
        destinations = {m["helpAt"] for m in memory.values() if "helped" not in m}
        if not destinations:
            destinations = {p["meetAt"] for k, p in people.items() if k not in memory}
    preferred = engine.choose(view)
    if not destinations:
        return [preferred] if preferred else []
    if view["location"] in destinations:
        kind = "help" if any("helped" not in m for m in memory.values()) else "listen"
        options = [a for a in available if a["type"] == kind]
    else:
        options = [a for a in available if a["type"] == "travel" and a["target"] in destinations]
    return sorted(options, key=lambda a: (a != preferred, a["target"]))


def current_frame(service, scope, view):
    """Bound the feed, retaining cited moments even in a long-running save."""
    journal = [{**event, "turn": event["version"]} for event in reversed(view.pop("recent"))]
    memory = view["memory"]
    last = view.get("lastReport") or max((m.get("reported", 0) for m in memory.values()), default=0)
    references = {m[k] for m in memory.values()
                  for k in ("heard", "helped", "reported", "checked") if k in m}
    letter = service.event(*scope, last) if last else None
    if letter:
        references.update(letter["sources"])
    for entry in journal:
        if entry["action"]["type"] == "report":
            references.update(entry["sources"])
    return {
        **view, "turn": view["version"], "journal": journal, "letter": letter,
        "moments": {n: service.event(*scope, n) for n in references},
    }


class Live:
    """One scheduler per integrated server, independent of browser connection count."""

    def __init__(self, service, scope, *, interval=5, desktop=False, select=ollama.select):
        self.service, self.scope = service, scope
        self.interval, self.timeout = interval, 20
        self.select, self.desktop = select, desktop
        self.lock = Lock()
        self.paused = False
        self.worker = self.pending = None
        self.model = "waiting"
        self.refresh()
        self.next_at = monotonic() + interval

    def refresh(self):
        view = self.service.snapshot(*self.scope, history=30)
        self.frame = current_frame(self.service, self.scope, view)

    def status(self, paused=None):
        with self.lock:
            if paused is not None and paused != self.paused:
                self.paused = paused
                self.pending = None  # discard any late prediction, even across pause/resume
                self.next_at = monotonic() + self.interval
            return {"protocol": "millbrook-live-1", "paused": self.paused,
                    "model": self.model, "turn": self.frame["turn"]}

    def read(self):
        with self.lock:
            thinking = self.pending is not None and not self.pending[1].done()
            return {**self.frame, "paused": self.paused, "model": self.model, "thinking": thinking}

    def predict(self, choices):
        # One bounded background call. A late result belongs solely to its original turn.
        answer = Future()
        self.deadline = deadline = monotonic() + self.timeout
        if self.worker and self.worker.is_alive():
            answer.set_result((None, "busy"))
        else:
            view, timeout = self.frame, self.timeout

            def request():
                result = self.select(view, choices, desktop=self.desktop, timeout=timeout)
                answer.set_result(result if monotonic() <= deadline else (None, "timed out"))

            self.worker = Thread(target=request, daemon=True)
            self.worker.start()
        self.pending = (choices, answer)

    def tick(self):
        with self.lock:
            # Refresh after a manual API command, even when the automatic policy is paused.
            if self.service.turn(self.scope[0]) != self.frame["turn"]:
                self.refresh()
                self.pending = None
                self.next_at = monotonic() + self.interval
            if self.paused:
                return
            now = monotonic()
            if self.pending is None:
                choices = menu(self.frame)
                if not choices:
                    return
                if len(choices) > 1:
                    self.predict(choices)
            if now < self.next_at:
                return
            index, source = 0, "Rules · required step"
            if self.pending:
                choices, result = self.pending
                if not result.done() and now < self.deadline:
                    return
                self.pending = None
                selected, self.model = result.result() if result.done() else (None, "timed out")
                if selected is not None:
                    self.timeout = 12
                    index, source = selected, f"Ollama · {self.model}"
                else:
                    self.timeout = 20
                    source = f"Rules · Ollama {self.model}"
            self.next_at = now + self.interval
            try:
                self.service.act(*self.scope, {
                    "id": uuid4().hex, "version": self.frame["turn"], "action": choices[index],
                }, decision=source)
            except engine.Refused:
                # A concurrent CLI writer won the version race. Never replay a stale choice.
                pass
            self.refresh()
