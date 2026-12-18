package com.mikegulik.crossing;

import static com.mikegulik.crossing.DecisionClient.*;
import static com.mikegulik.crossing.Settlement.*;

import java.util.*;
import java.util.concurrent.CompletableFuture;
import java.util.function.Consumer;

/** Poll immutable HTTP results on Paper's thread. No actor owns a shared turn, route or job. */
final class Crossing {
    static final int DEFAULT_SECONDS = 300;
    static final long STAGGER = 15_000, ROUTE_LIMIT = 60_000;

    static int periodSeconds(Object value) {
        if (value == null) return DEFAULT_SECONDS;
        if (value instanceof Integer seconds && seconds >= DEFAULT_SECONDS && seconds <= 86_400) return seconds;
        throw new IllegalArgumentException("decision-period-seconds must be an integer from 300 to 86400");
    }
    interface Transport {
        CompletableFuture<Selection> decide(Observation observation);
        CompletableFuture<Boolean> outcome(Outcome report);
    }

    static final class Resident {
        String id;
        Pos position;
        long version, due;
        Long started;
        boolean log, wheat, petitioned;
        Observation pending;
        Selection selection;
        Work applying;
        Outcome last;
        boolean unreported;

        transient CompletableFuture<Selection> reply;
        transient CompletableFuture<Boolean> receipt;
        transient long retryAt, deadline;
        transient Map<String, Work> options;
        transient boolean invalidated, visitedStore;

        Resident(String id, Pos position) {
            this.id = id;
            this.position = position;
        }
    }

    private final Site site;
    private final Settlement settlement;
    private final Checkpoint state;
    private final Transport client;
    private final Runnable persist;
    private final Consumer<String> log;
    private final int seconds;
    private long nextSlot;
    private Projects.Active project;

    Crossing(Site site, Checkpoint state, Transport client, Runnable persist, Consumer<String> log, int seconds) {
        this.seconds = periodSeconds(seconds);
        this.site = site;
        this.settlement = new Settlement(site);
        this.state = state;
        this.client = client;
        this.persist = persist;
        this.log = log;
        for (int i = 0; i < IDS.size(); i++) {
            Resident r = state.residents.get(i);
            // Honor already scheduled deadlines. 2.0.0 saves predate started
            // and always scheduled the next turn fifteen minutes after reply.
            long started = r.started == null ? r.due - 900_000 : r.started;
            nextSlot = Math.max(nextSlot, started + STAGGER);
            if (r.pending == null) continue;
            // Never re-submit a model request or replay a walk after a restart.
            if (r.applying != null) {
                settlement.apply(r);
                finish(i, r, "success");
            } else {
                if (r.selection == null) r.selection = fallback(r);
                finish(i, r, "stale");
            }
        }
        refreshProject();
    }

    private void refreshProject() {
        Projects.Active next = Projects.current(site);
        if (project != null && (next == null || project.plan() != next.plan())) {
            log.accept("project=" + project.plan().name() + " complete");
            // Retire selections from the previous project, including petitions,
            // but always drain their receipts through the normal outbox.
            for (Resident r : state.residents) if (r.pending != null) r.invalidated = true;
        }
        project = next;
        if (next == null) {
            log.accept("Projects complete; explorers idle. No new decisions.");
        } else {
            Project p = next.describe(site);
            log.accept("project=" + p.name() + " remaining=" + p.remaining() + "/" + p.total()
                    + " material=" + p.material() + " perBlock=" + p.perBlock() + " available=" + p.available());
        }
    }

    void controls(Controls controls) {
        if (controls.equals(state.controls)) return;
        state.controls = controls;
        for (int i = 0; i < IDS.size(); i++) {
            Resident r = state.residents.get(i);
            if (controls.paused()) site.stop(i);
            if (r.pending != null && (controls.paused() || controls.modelOff())) r.invalidated = true;
        }
        persist.run();
    }

    void shutdown() {
        // Keep the last verified cell for a route interrupted mid-step, never raw air/water.
        for (int i = 0; i < IDS.size(); i++) {
            site.stop(i);
            Pos at = site.location(i).cell();
            if (settlement.safe(at) && site.standing(i, at)) state.residents.get(i).position = at;
        }
        persist.run();
    }

    void tick(long now) {
        for (int i = 0; i < IDS.size(); i++) {
            Resident r = state.residents.get(i);
            if (r.unreported) report(r, now);
            if (r.pending != null) {
                advance(i, r, now);
            } else if (project != null && !state.controls.paused() && !r.unreported
                    && now >= r.due && now >= nextSlot) {
                begin(i, r, now);
            }
        }
    }

    private void begin(int i, Resident r, long now) {
        Pos here = site.location(i).cell();
        r.options = settlement.options(r, here, project);
        if (!r.options.keySet().containsAll(List.of("explore", "survey"))) return;
        if (settlement.safe(here) && site.standing(i, here)) r.position = here;
        r.pending = new Observation(state.world, r.id, ++r.version, here.x(), here.z(), settlement.planks(),
                List.copyOf(r.options.keySet()), seconds, project.describe(site));
        r.started = now;
        r.due = now + seconds * 1000L;
        nextSlot = now + STAGGER;
        r.invalidated = r.visitedStore = false;
        persist.run(); // Reserve the revision and charge window before even attempting HTTPS.
        try {
            r.reply = client.decide(r.pending).exceptionally(error -> null);
        } catch (RuntimeException offline) {
            r.reply = CompletableFuture.completedFuture(null);
        }
    }

    private Selection fallback(Resident r) {
        // No inventory, council or paid-model effects on a transport failure.
        return new Selection(r.version % 2 == 0 ? "survey" : "explore", "rules");
    }

    private void advance(int i, Resident r, long now) {
        if (r.selection == null) {
            if (!r.reply.isDone()) return;
            Selection chosen = r.reply.getNow(null);
            if (chosen == null || !r.invalidated && state.controls.modelOff() && chosen.source().equals("foundry")) {
                chosen = fallback(r);
                log.accept("decision fallback actor=" + r.id + " id=" + r.pending.id() + " reason=unavailable");
            }
            r.selection = chosen;
            r.reply = null;
            // Atlas reserves its window on receipt. Start our next
            // interval after the reply so a faster round trip cannot arrive early.
            r.due = now + seconds * 1000L;
            r.deadline = now + ROUTE_LIMIT;
            Pos origin = new Pos(r.pending.x(), r.pending.z());
            if (!site.location(i).cell().equals(origin) || settlement.planks() != r.pending.stock()) {
                r.invalidated = true;
            }
            persist.run();
            notice(r, "pending");
        }
        String key = r.selection.choice();
        Work work = r.options.get(key);
        if (r.invalidated || state.controls.paused() || work == null) {
            finish(i, r, "stale");
            return;
        }
        boolean collecting = work.pickup() != null && !r.visitedStore;
        Pos target = collecting ? work.pickup() : work.target();
        boolean near = collecting || key.equals("stock") || key.equals("gather") || key.equals("petition")
                || key.equals("deliver");
        if (now >= r.deadline || !settlement.safe(target)) {
            finish(i, r, "blocked");
        } else if (!settlement.reached(i, target, near)) {
            site.walk(i, target);
        } else if (work.edit() != null && !work.equals(settlement.options(r, site.location(i).cell(),
                Projects.current(site)).get(key))) {
            finish(i, r, "stale");
        } else if (collecting) {
            site.stop(i);
            // Debit only at the final face, after another check against the live inventory.
            r.visitedStore = true;
        } else if (key.equals("survey") && !settlement.surveyed(target)) {
            finish(i, r, "blocked");
        } else {
            if (work.edit() != null) {
                r.position = site.location(i).cell();
                r.applying = work;
                persist.run();
                settlement.apply(r);
            }
            finish(i, r, "success");
            if (work.edit() != null) refreshProject();
        }
    }

    private void notice(Resident r, String result) {
        log.accept("decision actor=" + r.id + " id=" + r.pending.id() + " options=" + r.pending.choices()
                + " choice=" + r.selection.choice() + " source=" + r.selection.source() + " result=" + result);
    }

    private void finish(int i, Resident r, String result) {
        site.stop(i);
        Pos at = site.location(i).cell();
        if (settlement.safe(at) && site.standing(i, at)) r.position = at;
        if (result.equals("success")) r.petitioned = r.selection.choice().equals("petition");
        r.last = new Outcome(state.world, r.id, r.version, r.selection.choice(), r.pending.id(),
                r.selection.source(), result, at.x(), at.z(), settlement.planks());
        r.unreported = true;
        notice(r, result);
        r.pending = null;
        r.selection = null;
        r.applying = null;
        persist.run(); // Durable outbox. A lost acknowledgement resends the same evidence, not the action.
    }

    private void report(Resident r, long now) {
        if (r.receipt != null) {
            if (!r.receipt.isDone()) return;
            boolean accepted = Boolean.TRUE.equals(r.receipt.getNow(false));
            r.receipt = null;
            if (accepted) {
                r.unreported = false;
                persist.run();
                return;
            }
            log.accept("outcome retry actor=" + r.id + " id=" + r.last.decisionId());
            r.retryAt = now + 15_000;
        }
        if (now < r.retryAt) return;
        try {
            r.receipt = client.outcome(r.last).exceptionally(error -> false);
        } catch (RuntimeException offline) {
            r.receipt = CompletableFuture.completedFuture(false);
        }
    }

    Feed feed(long now) {
        List<Marker> markers = new ArrayList<>();
        for (int i = 0; i < IDS.size(); i++) {
            Resident r = state.residents.get(i);
            Coordinates p = site.location(i);
            if (r.selection != null) {
                markers.add(new Marker(r.id, p.x(), p.y(), p.z(), r.selection.choice(), r.selection.source(),
                        r.pending.id(), "pending"));
            } else if (r.last != null && r.pending == null) {
                markers.add(new Marker(r.id, p.x(), p.y(), p.z(), r.last.choice(), r.last.source(),
                        r.last.decisionId(), r.last.result()));
            } else {
                markers.add(new Marker(r.id, p.x(), p.y(), p.z(), "waiting", "waiting", "", "waiting"));
            }
        }
        return new Feed(now, project == null || state.controls.paused(), state.controls.modelOff(), List.copyOf(markers));
    }
}
