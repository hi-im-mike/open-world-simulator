"""Atlas' bounded menu decision, independent of world storage and execution."""

from dataclasses import dataclass
from queue import Empty, Queue
from threading import Lock, Thread
from time import monotonic


@dataclass(frozen=True)
class Choice:
    key: str
    label: str


@dataclass(frozen=True)
class Outcome:
    """Recorded by the environment after checking the result, never by the selector."""
    key: str
    result: str


@dataclass(frozen=True)
class Intent:
    world: str
    version: int
    actor: str
    key: str


@dataclass(frozen=True)
class Observation:
    world: str
    version: int
    actor: str
    name: str
    role: str
    goal: str
    location: str
    energy: int
    task: str
    choices: tuple[Choice, ...]
    recent: tuple[Outcome, ...] = ()
    council: str | None = None

    def intent(self, key):
        if key not in {c.key for c in self.choices}:
            raise ValueError("Not a legal choice")
        return Intent(self.world, self.version, self.actor, key)


class Policy:
    """Stateless about worlds. Serialize calls to Atlas' stateful selector, never queue them."""

    def __init__(self, selector=None, *, guidance=None, timeout=2):
        self.selector = selector
        self._guidance = dict(guidance or {})
        self.timeout = timeout
        self._busy = Lock()

    @classmethod
    def atlas_local(cls, **options):
        # Optional checkout on PYTHONPATH. No Atlas service, state or cloud credentials.
        from simulator.ollama import select
        return cls(select, **options)

    def _select(self, obs):
        # Atlas live._view: menu-only decisions, no design/authoring or public thought.
        task = obs.task
        if obs.recent:
            history = ", ".join(f"{o.key}: {o.result}" for o in obs.recent[-3:])
            task += f" Recent outcomes: {history}. Try a different approach after a failure."
        view = dict(format="village", name=obs.name, role=obs.role, goal=obs.goal,
                    location=obs.location, energy=obs.energy, task=task,
                    labels=[c.label for c in obs.choices])
        if obs.council:
            # The environment supplies the god's domain in goal, not the petitioner's goal.
            view.update(name=obs.council, role="Council")
        elif note := self._guidance.get((obs.world, obs.actor)):
            view["inspiration"] = {"from": "Architect", "advice": note}
        menu = [{"type": "decree" if obs.council else "intent", "target": c.key}
                for c in obs.choices]
        selected, _ = self.selector(view, [dict(c) for c in menu], desktop=False, timeout=self.timeout)
        if type(selected) is int and 0 <= selected < len(menu):  # Ollama
            return obs.choices[selected].key
        if isinstance(selected, dict):  # Foundry may also return spectator text. Discard it.
            selected = {k: v for k, v in selected.items() if k != "thought"}
            if selected in menu:
                return obs.choices[menu.index(selected)].key
        return None

    def decide(self, obs):
        keys = [c.key for c in obs.choices]
        if not keys or len(set(keys)) != len(keys):
            raise ValueError("Expected a nonempty, unambiguous menu")
        # Like Atlas, order is policy: the environment puts its safe rule first.
        fallback = obs.intent(keys[0])
        if not self.selector or len(keys) == 1 or not self._busy.acquire(blocking=False):
            return fallback
        deadline = monotonic() + self.timeout
        answer = Queue(maxsize=1)

        def predict():
            try:
                key = self._select(obs)
            except Exception:
                key = None  # Provider exceptions may contain private context.
            finally:
                self._busy.release()
            answer.put(key)

        Thread(target=predict, daemon=True).start()
        try:
            key = answer.get(timeout=self.timeout)
        except Empty:
            return fallback
        return obs.intent(key) if key and monotonic() <= deadline else fallback
