package com.mikegulik.crossing;

import static com.mikegulik.crossing.DecisionClient.*;

import java.util.*;
import java.util.concurrent.CompletableFuture;
import java.util.function.Consumer;

/** Atlas picks occasional goals; navigation, gathering and survival continue between calls. */
final class Crossing {
    static final List<String> IDS = List.of("juniper", "mei", "okafor", "tasha", "norm");
    static final long STAGGER = 15_000;

    static int periodSeconds(Object value) {
        if (value == null) return 300;
        if (value instanceof Integer seconds && seconds >= 300 && seconds <= 86_400) return seconds;
        throw new IllegalArgumentException("decision-period-seconds must be an integer from 300 to 86400");
    }

    interface Transport {
        CompletableFuture<Selection> decide(Observation observation);
        CompletableFuture<Boolean> outcome(Outcome report);
    }

    record Pos(int x, int y, int z) {
        Pos offset(int dx, int dy, int dz) { return new Pos(x + dx, y + dy, z + dz); }
        double distance(Pos p) { return Math.hypot(x - p.x, z - p.z); }
    }
    record Point(double x, double y, double z) {
        Pos cell() { return new Pos((int)Math.floor(x), (int)Math.floor(y), (int)Math.floor(z)); }
    }
    record Work(Pos target, Pos block) {}
    interface Site {
        boolean night();
        Point location(int i);
        boolean alive(int i);
        void respawn(int i);
        void stop(int i);
        void pause(int i, boolean paused);
        Map<String, Work> options(int i);
        boolean arrived(int i, Work work);
        void walk(int i, Pos target);
        boolean perform(int i, String action, Work work);
        void pack(int i);
    }

    static final class Resident {
        String id;
        Pos position;
        // Expedition kit: packed tent, pick, and trail rations. Only harvested blocks count as stock.
        List<Pos> tent = new ArrayList<>();
        int wood, stone, food = 20, meals = 6, exertion, pick = 59;
        double health = 20;
        long version, due, started;
        Observation pending;
        Selection selection;
        Outcome outbox;
        String action = "waiting", source = "waiting", decisionId = "", result = "waiting";
        transient CompletableFuture<Selection> reply;
        transient CompletableFuture<Boolean> receipt;
        transient long retryAt, deadline, nextAction;
        transient Map<String, Work> options;
        transient Work work;

        Resident(String id, Pos position) {
            this.id = id;
            this.position = position;
        }

        String choose(Set<String> available) {
            if (available.contains("shelter")) return "shelter";
            if (available.contains("eat") && food <= 16) return "eat";
            if (meals < 6 && !action.equals("forage") && available.contains("forage")) return "forage";
            if (!action.equals("chop") && available.contains("chop") && (wood <= stone || pick == 0))
                return "chop";
            if (!action.equals("mine") && !action.equals("chop") && available.contains("mine")) return "mine";
            if (available.contains("explore")) return "explore";
            return available.iterator().next();
        }
    }

    private final Site site;
    private final Checkpoint state;
    private final Transport client;
    private final Runnable persist;
    private final Consumer<String> log;
    private final int seconds;
    private long nextSlot;

    Crossing(Site site, Checkpoint state, Transport client, Runnable persist, Consumer<String> log, int seconds) {
        this.seconds = periodSeconds(seconds);
        this.site = site;
        this.state = state;
        this.client = client;
        this.persist = persist;
        this.log = log;
        for (int i = 0; i < IDS.size(); i++) {
            Resident r = state.residents.get(i);
            nextSlot = Math.max(nextSlot, r.started + STAGGER);
            // Never replay an edit or a paid selection after restart.
            if (r.pending != null) finish(i, r, "stale", 0);
        }
    }

    void controls(Controls controls) {
        boolean changed = !controls.equals(state.controls);
        state.controls = controls;
        for (int i = 0; i < IDS.size(); i++) {
            Resident r = state.residents.get(i);
            site.pause(i, controls.paused());
            if (controls.paused() && (r.work != null || r.pending != null)
                    || controls.modelOff() && r.pending != null && r.selection != null && r.source.equals("foundry"))
                finish(i, r, "stale", 0);
        }
        if (changed) persist.run();
    }

    void shutdown() {
        for (int i = 0; i < IDS.size(); i++) {
            site.stop(i);
            state.residents.get(i).position = site.location(i).cell();
        }
        persist.run();
    }

    void tick(long now) {
        for (int i = 0; i < IDS.size(); i++) {
            Resident r = state.residents.get(i);
            if (r.outbox != null) report(r, now);
            if (state.controls.paused()) continue;
            if (!site.alive(i)) {
                if (r.work != null || r.pending != null) finish(i, r, "stale", now);
                site.pack(i);
                site.respawn(i);
                log.accept("respawn actor=" + r.id);
                persist.run();
                continue;
            }
            boolean night = site.night();
            if (!r.tent.isEmpty()) {
                if (night) continue;
                site.pack(i);
                persist.run();
            }
            if (night && r.pending != null || r.work != null && night != r.action.equals("shelter")) {
                finish(i, r, "stale", now);
                r.nextAction = now;
            }
            if (r.reply != null) {
                if (!r.reply.isDone()) continue;
                Selection choice = r.reply.getNow(null);
                if (choice == null || state.controls.modelOff() && choice.source().equals("foundry"))
                    choice = new Selection(r.choose(r.options.keySet()), "rules");
                r.reply = null;
                r.due = now + seconds * 1000L;
                select(r, choice, now);
                persist.run();
            }
            if (r.work != null) {
                if (now >= r.deadline) finish(i, r, "blocked", now);
                else if (site.arrived(i, r.work))
                    finish(i, r, site.perform(i, r.action, r.work) ? "success" : "blocked", now);
                else site.walk(i, r.work.target());
            } else if (now >= r.nextAction) {
                r.position = site.location(i).cell();
                r.options = site.options(i);
                if (r.options.isEmpty()) {
                    r.nextAction = now + 2000;
                } else if (!night && r.outbox == null && now >= r.due && now >= nextSlot && r.options.size() > 1) {
                    begin(r, now);
                } else {
                    select(r, new Selection(r.choose(r.options.keySet()), "rules"), now);
                }
            }
        }
    }

    private void begin(Resident r, long now) {
        Pos here = r.position;
        r.pending = new Observation(state.world, r.id, ++r.version, here.x(), here.z(), r.wood,
                List.copyOf(r.options.keySet()), seconds, new Survival(here.y(), r.food, r.wood, r.stone, false));
        r.started = now;
        r.due = now + seconds * 1000L;
        nextSlot = now + STAGGER;
        persist.run();
        r.reply = client.decide(r.pending).exceptionally(error -> null);
    }

    private void select(Resident r, Selection selection, long now) {
        r.selection = selection;
        r.action = selection.choice();
        r.source = selection.source();
        r.result = "pending";
        r.decisionId = r.pending == null ? "" : r.pending.id();
        r.work = r.options.get(r.action);
        r.deadline = now + 12_000;
    }

    private void finish(int i, Resident r, String result, long now) {
        site.stop(i);
        if (r.selection == null) {
            r.action = r.pending.choices().getFirst();
            r.source = "rules";
            r.decisionId = r.pending.id();
        }
        r.position = site.location(i).cell();
        r.result = result;
        if (result.equals("success") && !Set.of("shelter", "rest", "eat").contains(r.action) && ++r.exertion >= 3) {
            r.exertion = 0;
            r.food = Math.max(0, r.food - 1);
        }
        if (r.pending != null) {
            r.outbox = new Outcome(state.world, r.id, r.version, r.action, r.pending.id(),
                    r.source, result, r.position.x(), r.position.z(), r.wood);
        }
        log.accept("actor=" + r.id + " action=" + r.action + " result=" + result + " source=" + r.source
                + " id=" + r.decisionId + " at=" + r.position + " food=" + r.food + " wood=" + r.wood + " stone=" + r.stone);
        r.pending = null;
        r.selection = null;
        r.reply = null;
        r.work = null;
        r.nextAction = now + (result.equals("success") ? 5500 : 1500);
        persist.run();
    }

    private void report(Resident r, long now) {
        if (r.receipt != null) {
            if (!r.receipt.isDone()) return;
            boolean accepted = Boolean.TRUE.equals(r.receipt.getNow(false));
            r.receipt = null;
            if (accepted) {
                r.outbox = null;
                persist.run();
                return;
            }
            log.accept("outcome retry actor=" + r.id + " id=" + r.outbox.decisionId());
            r.retryAt = now + 15_000;
        }
        if (now >= r.retryAt) r.receipt = client.outcome(r.outbox).exceptionally(error -> false);
    }

    Feed feed(long now) {
        List<Marker> markers = new ArrayList<>();
        for (int i = 0; i < IDS.size(); i++) {
            Resident r = state.residents.get(i);
            Point p = site.location(i);
            markers.add(new Marker(r.id, p.x(), p.y(), p.z(), r.action, r.source, r.decisionId, r.result,
                    r.food, r.wood, r.stone));
        }
        return new Feed(now, state.controls.paused(), state.controls.modelOff(), List.copyOf(markers));
    }
}
