"""Paced decisions on the API server's thread; inference and design run off-thread."""

from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock, Thread
from time import monotonic, time
from uuid import uuid4

from . import (analytics, atlas, autonomy, commons, computer, dashboard, designs, engine, inventions,
               missions, newsstand, ollama, sandbox, social, townsfolk, transfers, village, whispers)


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


# ---- villages: several agents on one clock --------------------------------------------------

def rotation(order, last):
    """Everyone after the last actor, then the rest: each ready agent acts once per round."""
    if last in order:
        i = order.index(last) + 1
        return order[i:] + order[:i]
    return list(order)


def rules_design(pack, task, agent):
    """The offline designer: a valid, varied design for the request, seeded by maker and task."""
    need = pack["needs"][task["need"]]
    return designs.propose(need["function"], f"{agent}:{task['id']}", need["title"])


def village_turn(service, world, last=None, *, design=rules_design, decision="Rules"):
    """Advance one rules turn for the next ready agent. Returns the receipt, or None when settled."""
    pack = service.pack(world)
    data = service.village_data(world, history=0)
    for agent in rotation(list(data["roster"]), last):
        choices, _ = village.menu(pack, data["roster"], data["shared"], agent, data["states"][agent])
        if not choices:
            continue
        action = choices[0]
        if action.get("op") == "create":
            action = {**action, "design": design(pack, data["shared"]["tasks"][action["task"]], agent)}
        return service.act(world, agent, {"id": f"rules-{data['turn']}", "version": data["turn"],
                                          "action": action}, decision=decision)
    return None


def settle(service, world, limit=512, **options):
    """Run rules turns until every agent is waiting. Returns the receipts."""
    receipts, last = [], None
    for _ in range(limit):
        receipt = village_turn(service, world, last, **options)
        if receipt is None:
            break
        receipts.append(receipt)
        last = receipt["agent"]
    return receipts


class VillageLive:
    """Paced round-robin scheduler for a village.

    One clock, one accepted action per turn. Local model decisions (one at a time) and design
    jobs (a fixed number of benches) run off the server thread, however many agents join. An
    agent that is waiting or designing is skipped, so it never holds up the others; a decision
    prepared for an older turn is discarded.
    """

    def __init__(self, service, world, *, interval=5, desktop=False, select=ollama.select,
                 design=ollama.design, meshes=None, benches=1, attempts=3):
        self.service, self.world, self.pack = service, world, service.pack(world)
        self.interval, self.timeout = interval, 20
        self.select, self.design, self.desktop, self.meshes = select, design, desktop, meshes
        self.provider = getattr(select, "provider", "Ollama")
        self.benches, self.attempts = benches, attempts
        self.lock = Lock()
        self.paused = False
        self.worker = self.pending = None
        self.last = None
        self.model = "waiting"
        self.drafts, self.notes = {}, {}
        self.intervention = None
        self.pause_on_offer = False
        self.base_interval = interval
        self.pool = ThreadPoolExecutor(max_workers=benches, thread_name_prefix="design")
        self.edition_job = None
        self.retry_news = 0
        self.town_elapsed = 0
        self.town_tick = monotonic()
        self.refresh()
        self.daily = None
        if "atlas" in self.data["shared"]:
            self.daily = analytics.Daily(service.journal.store if service.journal else None)
            self.report = self.daily.refresh(service.db, world, self.data["turn"])
            self.report_minute = int(time()) // 60
        if meshes:
            for obj in self.data["shared"]["objects"].values():
                meshes.request(obj["design"])
        self.next_at = monotonic() + interval

    def refresh(self):
        self.data = self.service.village_data(self.world)
        if "atlas" in self.data["shared"]:
            self.interval = self.base_interval / self.data["shared"]["atlas"]["speed"]
            events = dashboard.recent(self.service.db, self.world, self.data["turn"])
            self.activities = dashboard.activities(events)
            self.transactions = transfers.ledger(events, self.data["shared"]["atlas"])
        self.pub = village.public(self.pack, self.data["roster"], self.data["joined"], self.data["shared"],
                                  self.data["states"], self.data["turn"])
        self.last = self.last or next((e["agent"] for j in self.data["journals"].values() for e in j
                                       if e["version"] == self.data["turn"]), None)

    def explorer_context(self, actors):
        """Read the current projection on a viewer thread, never SQLite or private mail."""
        from copy import deepcopy

        with self.lock:
            people = self.data["shared"]["atlas"]["people"]
            if not set(actors) <= people.keys():
                raise engine.Refused("Missing live explorers")
            context = {}
            for actor in rotation(list(actors), self.last):
                p = people[actor]
                mind = p.get("mind", {})
                goal = autonomy.current(p)
                context[actor] = {
                    "profile": deepcopy(self.data["roster"][actor]),
                    "memories": [m["text"] for m in mind.get("memories", [])[-3:]],
                    "recent": [r["text"] for r in self.data["journals"][actor][-2:]],
                    "goal": goal["purpose"] if goal else None,
                    "drives": dict(mind.get("drives", {})),
                    "trust": {k: b["trust"] for k, b in p["bonds"].items() if k in actors},
                }
            return context

    def intervene(self, command):
        """Marshal one HTTP request onto the simulation thread that owns SQLite."""
        if ("atlasSeed" not in self.pack or not isinstance(command, dict)
                or set(command) != {"version", "action"} or not isinstance(command["action"], dict)
                or type(command["version"]) is not int or command["version"] < 0):
            raise engine.Refused("Expected an atlas version and intervention")
        result = Future()
        with self.lock:
            if self.intervention:
                raise engine.Refused("Another intervention is pending")
            self.intervention = (command, result)
        try:
            return result.result(timeout=5)
        except TimeoutError:
            result.cancel()
            raise engine.Refused("Clock unavailable; refresh before retrying") from None

    def _apply_intervention(self):
        command, result = self.intervention
        self.intervention = None
        if not result.set_running_or_notify_cancel():
            return
        action = command["action"]
        if action.get("type") == "open_chapter":
            if set(action) != {"type"} or not self.pub["settled"]:
                result.set_exception(engine.Refused("Wait for the current chapter to finish."))
                return
            action = {**action, "started": int(time())}
            command = {**command, "action": action}
        # Interventions are attached to a recipient for event storage only;
        # they never consume that explorer's energy or rotation slot.
        recipient = action.get("agent", next(iter(self.data["roster"])))
        private = action.get("type") in ("whisper", "cancel_whisper")
        try:
            if action.get("type") == "add_explorer":
                profile = dashboard.profile(self.pack, self.data["roster"], action)
                self.service.join(self.world, recipient, profile, version=command["version"])
            elif not isinstance(recipient, str) or recipient not in self.data["roster"]:
                raise engine.Refused("Unknown agent")
            elif private:
                self.service.whisper(self.world, command)
            else:
                self.service.act(self.world, recipient, {**command, "id": uuid4().hex},
                                 decision="Architect", architect=True)
        except engine.Refused as exc:
            result.set_exception(exc)
            return
        if not private or (self.pending and self.pending[0] == recipient):
            self.pending = None
        self.refresh()
        if not private:
            self.next_at = monotonic() + self.interval
        result.set_result({"ok": True})

    def status(self, paused=None, *, pause_on_offer=None):
        with self.lock:
            if pause_on_offer is not None:
                self.pause_on_offer = pause_on_offer
                if pause_on_offer and any(p["offer"] for p in self.data["shared"]["atlas"]["people"].values()):
                    paused = True
            if paused is not None and paused != self.paused:
                self.paused = paused
                self.town_tick = monotonic()
                self.pending = None  # discard any late prediction, even across pause/resume
                self.next_at = monotonic() + self.interval
            return {"protocol": "millbrook-live-1", "paused": self.paused, "world": self.world,
                    "provider": self.provider, "model": self.model, "turn": self.data["turn"]}

    def read(self, focus=None):
        with self.lock:
            frame = village.view(self.pack, self.data, focus, self.pub)
            if "atlas" in frame:
                frame["activities"] = self.activities
                frame["analytics"] = self.report
                frame["transactions"] = self.transactions
                frame["configuration"] = dashboard.configuration(frame["atlas"])
                if "town" in frame["atlas"]:
                    frame["town"] = sandbox.dashboard(frame["atlas"], owner=True)
                    if (self.pub["settled"] and not self.paused and sandbox.active(frame["atlas"])
                            and autonomy.policy(frame["atlas"])["enabled"]):
                        frame["watchIn"] = max(0, round((townsfolk.INTERVAL - self.town_elapsed)
                                                       / frame["atlas"]["speed"]))
                # Owner control state only; not in the Atlas map, agent API or public projection.
                frame["whispers"] = self.data["shared"].get("whispers", {})
                frame["whisperRevision"] = self.data["shared"].get("whisperRevision", 0)
            frame["agents"] = {k: {**v} for k, v in frame["agents"].items()}
            for agent, note in self.notes.items():
                if agent in frame["agents"]:
                    frame["agents"][agent]["note"] = note
            thinking = self.pending is not None and self.pending[3] is not None and not self.pending[3].done()
            designing = sorted(a for (a, _), job in self.drafts.items() if not job.done())
            return {**frame, "paused": self.paused, "pauseOnOffer": self.pause_on_offer,
                    "model": self.model, "thinking": thinking,
                    "designing": designing, "next": self.pending[0] if self.pending else None}

    def brief(self, agent, task):
        need = self.pack["needs"][task["need"]]
        profile = self.data["roster"][agent]
        return {"title": need["title"], "brief": need["brief"], "function": need["function"],
                "maker": f"{profile['name']}, {profile['role']}",
                "max": list(designs.FUNCTIONS[need["function"]]["max"])}

    def draft(self, agent, task):
        """Design job: ask the model, check, try the mesh, retry with the reason, else use rules."""
        brief = self.brief(agent, task)
        feedback, reason = None, "disabled"
        for _ in range(self.attempts):
            raw, reason = self.design(brief, feedback=feedback, desktop=self.desktop)
            if raw is None:
                break
            try:
                proposal = designs.canonical({**raw, "function": brief["function"]}, brief["function"])
            except designs.DesignError as exc:
                feedback = {"design": raw, "reason": str(exc)}
                continue
            status, problem = self.meshes.build(proposal) if self.meshes else ("unavailable", "")
            if status == "failed":
                feedback = {"design": raw, "reason": problem}
                continue
            return proposal, f"Ollama · {reason} designer", status
        proposal = rules_design(self.pack, task, agent)
        status = self.meshes.build(proposal)[0] if self.meshes else "unavailable"
        note = f" after {reason}" if feedback is None else " after rejected model designs"
        return proposal, f"Rules designer{note}", status

    def _view(self, agent, choices):
        state = self.data["states"][agent]
        profile = self.data["roster"][agent]
        claim = self.pub["agents"][agent]["claim"]
        labels = [village.describe(self.pack, self.data["roster"], self.data["shared"], c, agent) for c in choices]
        if "atlasSeed" in self.pack:
            a = self.data["shared"]["atlas"]
            if choices[0]["type"] == "compose_site":
                return computer.writer_view(a, choices[0])
            p = a["people"][agent]
            god = p["god"] if p["petition"] else None
            offer = p["offer"]
            task = (f"Respond to {profile['name']}'s petition for {p['petition']}. Choose one council policy."
                    if god else f"{p['ambition']}. {p['gold']} gold. Inventory: {p['inventory']}.")
            if not god:
                task += social.context(p, choices)
                if p.get("mission") and choices[0]["type"] in (
                        "read_news", "choose_inquiry", "volunteer", "explore_region", "reflect", "claim_request"):
                    task += missions.context(a, agent)
                if sandbox.active(a) and choices[0]["type"] in ("claim_request", "reflect", "help_repair", "choose_route"):
                    town = a["town"]
                    ag = town["agendas"][agent]
                    task += (f" Watch {town['watch']}. Satisfaction: {townsfolk.wellbeing(town)['categories']}. "
                             f"Recent service: {ag['recent'][-2:]}. Favor urgent needs and measurable improvement. "
                             "Choose an affordable trip or freely decline work.")
                    if ag.get("failed"):
                        task += f" Request #{ag['failed']} failed previously. Try a different approach."
                if choices[0]["type"] in ("inspect_material", "explore_region", "revisit_region"):
                    lessons = [commons.topic(a, b) for b in commons.studied(a, p)]
                    if lessons:
                        task += " Studied field guides: " + "; ".join(lessons) + "."
            if offer:
                task += f" Offer: {offer}"
            if choices[0]["type"] in inventions.CREATIVE:
                plan = inventions.active(a)
                task += (f" Project: {plan['kind']} · {plan['title']}. {plan['purpose']} "
                         f"Effect: {plan['effect']} Materials needed: {plan['requires']}.")
            planning = {}
            if choices[0]["type"] == "reflect":
                available = autonomy.capabilities(a, agent)
                planning = {"capabilities": available, "partners": autonomy.peers(a, agent) or [agent]}
                task += autonomy.brief(a, agent)
                if recent := autonomy.recent_outcomes(a, agent):
                    planning["recent"] = recent
                    task += (f" Do not repeat these outcome/partner pairs: {recent}. Outcome is the first "
                             "applicable effect in priority order: lend, hire, admission, supply, petition, "
                             "teach, gather, study, rest. Petition, study and rest are solo.")
                task += " Capabilities: " + "; ".join(f"{key}: {autonomy.CAPABILITIES[key]}" for key in available)
            note = whispers.pending(self.data["shared"], agent)
            private = {"inspiration": whispers.context(note)} if note and whispers.eligible(choices) else {}
            return {**private, **planning, "format": "village", "name": god or profile["name"], "role": "Council" if god else profile["role"],
                    "goal": atlas.GODS[god] if god else profile["goal"], "location": a["regions"][p["region"]]["name"],
                    "energy": state["energy"], "task": task, "labels": labels}
        return {"format": "village", "name": profile["name"], "role": profile["role"], "goal": profile["goal"],
                "location": state["location"], "energy": state["energy"],
                "task": f"{claim['kind']} the {claim['title'].lower()}" if claim else None, "labels": labels}

    def ready(self):
        """The next agent in rotation with something to do now, starting design jobs on the way."""
        shared, states = self.data["shared"], self.data["states"]
        for agent in rotation(list(self.data["roster"]), self.last):
            choices, _ = village.menu(self.pack, self.data["roster"], shared, agent, states[agent])
            if not choices and whispers.pending(shared, agent):
                choices = whispers.idle_choices(shared["atlas"]["people"][agent])
            if not choices:
                self.notes.pop(agent, None)
                continue
            first = choices[0]
            if first.get("op") != "create":
                self.notes.pop(agent, None)
                return agent, choices, None
            key = (agent, first["task"])
            job = self.drafts.get(key)
            if job is None:
                if sum(not j.done() for j in self.drafts.values()) >= self.benches:
                    self.notes[agent] = "Waiting for a free design bench"
                    continue
                self.drafts[key] = job = self.pool.submit(self.draft, agent, shared["tasks"][first["task"]])
            if not job.done():
                title = self.pack["needs"][shared["tasks"][first["task"]]["need"]]["title"].lower()
                self.notes[agent] = f"Designing the {title}"
                continue
            proposal, source, _ = job.result()
            return agent, [{**first, "design": proposal}], source
        return None

    def predict(self, agent, choices):
        answer = Future()
        self.deadline = deadline = monotonic() + self.timeout
        if self.worker and self.worker.is_alive():
            answer.set_result((None, "busy"))
        else:
            view, timeout = self._view(agent, choices), self.timeout

            def request():
                result = self.select(view, choices, desktop=self.desktop, timeout=timeout)
                answer.set_result(result if monotonic() <= deadline else (None, "timed out"))

            self.worker = Thread(target=request, daemon=True)
            self.worker.start()
        return answer

    def refresh_news(self):
        """Fetch at most one edition for the entire town. Keep the last good one on failure."""
        if self.world != missions.WORLD or self.provider != "Foundry" or self.pending:
            return False
        a = self.data["shared"]["atlas"]
        stamp = int(time())
        if not a.get("missions") or not autonomy.policy(a)["enabled"]:
            return False
        old = a.get("newsstand", {})
        if self.edition_job is None:
            if stamp >= max(self.retry_news, old.get("fetched", 0) + newsstand.HOURS * 3600):
                self.edition_job = self.pool.submit(newsstand.fetch, old.get("items", []))
            return False
        if not self.edition_job.done():
            return False
        job, self.edition_job = self.edition_job, None
        self.retry_news = stamp + 3600
        if job.exception() or not (items := job.result()) or items == old.get("items"):
            return False
        self.service.act(self.world, "juniper", {"id": f"news-{stamp}", "version": self.data["turn"],
                         "action": {"type": "deliver_news", "items": items, "fetched": stamp}},
                         architect=True, decision="Newsstand")
        self.refresh()
        return True

    def tick(self):
        with self.lock:
            minute = int(time()) // 60
            if self.daily and minute != self.report_minute:
                self.report = self.daily.refresh(self.service.db, self.world, self.service.turn(self.world))
                self.report_minute = minute
            if self.intervention:
                self._apply_intervention()
                return
            if self.service.turn(self.world) != self.data["turn"]:
                self.refresh()
                self.pending = None
                self.next_at = monotonic() + self.interval
            clock = monotonic()
            town = self.data["shared"].get("atlas")
            running = (town and sandbox.active(town) and autonomy.policy(town)["enabled"])
            if running and not self.paused:
                self.town_elapsed += (clock - self.town_tick) * town["speed"]
            self.town_tick = clock
            if self.paused:
                return
            if running and not self.pending and (self.town_elapsed >= townsfolk.INTERVAL or
                    town["town"]["clock"] - town["town"]["watchStart"] >= 144):
                # One recorded weather/needs transition, never a backlog on restart.
                self.service.act(self.world, "juniper", {
                    "id": f"watch-{self.data['turn']}", "version": self.data["turn"],
                    "action": {"type": "town_watch", "watch": town["town"]["watch"] + 1},
                }, decision="Chronos", architect=True)
                self.town_elapsed = 0
                self.refresh()
                return
            if self.refresh_news():
                return
            now = monotonic()
            if self.pending is None:
                found = self.ready()
                if not found:
                    a = self.data["shared"].get("atlas")
                    stamp = int(time())
                    if a and now >= self.next_at and self.pub["settled"] and autonomy.due(a, stamp):
                        self.service.act(self.world, next(iter(self.data["roster"])), {
                            "id": f"chapter-{self.data['turn']}", "version": self.data["turn"],
                            "action": {"type": "open_chapter", "started": stamp},
                        }, decision="Chronos", architect=True)
                        self.refresh()
                        self.next_at = now + self.interval
                    return
                agent, choices, source = found
                if (whispers.pending(self.data["shared"], agent) and self.worker
                        and self.worker.is_alive() and monotonic() < self.deadline):
                    # An intervention can invalidate an in-flight decision. Give
                    # the old request time to finish before asking the recipient.
                    return
                creative = self.provider == "Foundry" and choices[0]["type"] in (*inventions.CREATIVE, "reflect", "compose_site")
                answer = self.predict(agent, choices) if creative or len(choices) > 1 else None
                self.pending = (agent, self.data["turn"], choices, answer, source)
            if now < self.next_at:
                return
            agent, turn, choices, answer, source = self.pending
            if answer is not None and not answer.done() and now < self.deadline:
                return
            action = choices[0]
            source = source or "Rules · required step"
            if answer is not None:
                selected, self.model = answer.result() if answer.done() else (None, "timed out")
                if selected is not None:
                    self.timeout = 12
                    action = selected if isinstance(selected, dict) else choices[selected]
                    source = f"{self.provider} · {self.model}"
                else:
                    self.timeout = 20
                    source = f"Rules · {self.provider} {self.model}"
            self.pending = None
            self.next_at = now + self.interval
            try:
                self.service.act(self.world, agent, {"id": uuid4().hex, "version": turn, "action": action},
                                 decision=source)
            except engine.Refused as exc:
                # A manual writer won the race, or a draft no longer fits. Never replay a stale choice.
                label = village.describe(self.pack, self.data['roster'], self.data['shared'], action, agent)
                self.notes[agent] = f"Couldn't {label}: {exc}"
            else:
                self.last = agent
                if self.pause_on_offer and action["type"] in ("decree", "counter"):
                    self.paused = True
                if action.get("op") == "create":
                    self.drafts.pop((agent, action["task"]), None)
            self.refresh()

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
