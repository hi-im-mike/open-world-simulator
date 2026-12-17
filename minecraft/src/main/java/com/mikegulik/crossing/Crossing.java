package com.mikegulik.crossing;

import static com.mikegulik.crossing.DecisionClient.*;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.function.Function;

/** One active reservation. Citizens and the headless trial drive this same state machine. */
final class Crossing {
    static final int JUNIPER = 0, MEI = 1, OKAFOR = 2, TASHA = 3, NORM = 4;
    static final List<String> IDS = List.of("juniper", "mei", "okafor", "tasha", "norm");
    static final List<Pos> START = List.of(new Pos(-5, -4), new Pos(-5, -2), new Pos(-5, 0),
            new Pos(-5, 2), new Pos(-5, 4));
    static final Pos STORE = new Pos(-4, -2), DEPOT = new Pos(13, -2);
    static final Pos WEST = new Pos(-1, -1), EAST = new Pos(10, -1);

    record Pos(int x, int z) {
        int[] pair() { return new int[] {x, z}; }
        int distance(Pos p) { return Math.abs(x - p.x) + Math.abs(z - p.z); }
    }
    record Persona(String id, String name, String role, String goal, String color) {}
    record Frame(long tick, String actor, String action, String journal, List<int[]> positions,
                 int deck, int lights, int crossed, boolean delivered) {}
    record Feed(long updated, long terrainAt, boolean paused, List<Persona> agents,
                List<Frame> frames, List<List<Object>> terrain) {}
    enum Supply { OAK_PLANKS, LANTERN, WHEAT }

    interface Site {
        Pos position(int actor);
        boolean standing(int actor, Pos target);
        void walk(int actor, Pos target);
        void stop(int actor);
        String block(Pos cell, int height);
        void replace(Pos cell, int height, String material);
        boolean occupied(Pos cell);
        int count(Pos chest, Supply supply);
        void stock(Pos chest, Supply supply, int amount);

        default List<List<Object>> surface() {
            List<List<Object>> tiles = new ArrayList<>();
            for (int x = -8; x <= 17; x++) for (int z = -7; z <= 7; z++) {
                Pos p = new Pos(x, z);
                int y = 8;
                while (y > -2 && block(p, y).equals("air")) y--;
                tiles.add(List.of(x, y, z, block(p, y)));
            }
            return tiles;
        }
    }

    static final class State {
        int step, retries, idle, crossed, patrol;
        long tick;
        int substitute = -1;
        boolean paused, held, delivered;
        List<Frame> frames = new ArrayList<>();
        boolean modelOff, scouted, handedOff;
        Map<String, List<Outcome>> recent = new HashMap<>();
    }

    private enum Action { SURVEY, GATHER, STOCK, DECK, LIGHT, RETURN, LOAD, WALK, CROSS, DELIVER, REST, INSPECT }
    private record Job(int actor, Pos target, Action action, int number, String journal) {}
    private static final List<Job> PLAN = plan();
    private static final String[] NOTES = {
        "The path is still clear on my map.", "Both trading posts are within walking distance.",
        "The lights are still guiding us home.", "Our settlement has a safe way across.",
        "I led another cheerful walk to the river."
    };
    private final State state;
    private final Site site;
    private Pos last;
    private final String world;
    private final List<Persona> cast;
    private final Function<Observation, CompletableFuture<String>> select;
    private record Pending(Observation view, CompletableFuture<String> reply) {}
    private Pending pending;
    private String decisionNotice;
    private Pos scout;
    private int scoutTicks;

    Crossing(Site site, State state) {
        this(site, state, null, List.of(), null);
    }

    Crossing(Site site, State state, UUID world, List<Persona> cast,
             Function<Observation, CompletableFuture<String>> select) {
        this.site = site;
        this.state = state;
        this.world = "minecraft:" + world;
        this.cast = List.copyOf(cast);
        this.select = select;
    }

    private static List<Job> plan() {
        List<Job> jobs = new ArrayList<>();
        jobs.add(new Job(JUNIPER, new Pos(-1, 2), Action.SURVEY, 0, "I mapped ten blocks of water between the banks."));
        for (int i = 0; i < 5; i++) {
            jobs.add(new Job(MEI, new Pos(-6, i - 2), Action.GATHER, i, "I collected a marked oak log."));
            jobs.add(new Job(MEI, new Pos(-4, -1), Action.STOCK, i, "I stocked four more planks for Tasha."));
        }
        for (int i = 0; i < 20; i++) {
            jobs.add(new Job(TASHA, new Pos(i / 2 - 1, i % 2), Action.DECK, i,
                    "I laid plank " + (i + 1) + " of 20 on the crossing."));
        }
        jobs.add(new Job(TASHA, new Pos(-3, 3), Action.RETURN, 0, "I checked the new path back to camp."));
        jobs.add(new Job(OKAFOR, new Pos(-2, -1), Action.LIGHT, 0, "I lit the western approach."));
        jobs.add(new Job(NORM, new Pos(-3, -2), Action.LOAD, 0, "A stack of wheat for our first supper!"));
        for (int actor : new int[] {NORM, OKAFOR, JUNIPER, MEI, TASHA}) {
            // Record each physical waypoint, not just arrival on the opposite bank.
            for (int x = -1; x < 10; x++) {
                jobs.add(new Job(actor, new Pos(x, 0), Action.WALK, x, ""));
            }
            jobs.add(new Job(actor, new Pos(10, 0), Action.CROSS, actor, "I reached the grove on foot."));
            if (actor == NORM) {
                jobs.add(new Job(actor, new Pos(12, -2), Action.DELIVER, 0, "Supper delivered. Let's celebrate!"));
            }
            if (actor == OKAFOR) {
                jobs.add(new Job(actor, new Pos(11, -1), Action.LIGHT, 1, "Both banks now shine at night."));
            }
            jobs.add(new Job(actor, new Pos(15, actor * 2 - 4), Action.REST, 0, "I joined the others at the grove."));
        }
        return List.copyOf(jobs);
    }

    boolean complete() { return state.step == PLAN.size(); }
    private Job current() {
        if (!complete()) return PLAN.get(state.step);
        int actor = state.patrol % 5;
        Pos to = (state.patrol / 5) % 2 == 0 ? START.get(actor) : new Pos(15, actor * 2 - 4);
        return new Job(actor, to, Action.INSPECT, 0, NOTES[actor]);
    }
    private int actor() { return state.substitute >= 0 ? state.substitute : current().actor; }

    private boolean transferable() {
        return switch (current().action) {
            case SURVEY, DECK, LIGHT -> true;
            default -> false;
        };
    }

    private void remember(int who, String key, String result) {
        var recent = state.recent.computeIfAbsent(IDS.get(who), ignored -> new ArrayList<>());
        recent.add(new Outcome(key, result));
        if (recent.size() > 3) recent.removeFirst();
    }

    // Stocking can take a scouting detour, but the gathered log stays with Mei.
    private Observation menu(Job job, int who, Pos here, long version) {
        var choices = new ArrayList<Choice>();
        if (state.retries > 0 && transferable() && !state.handedOff) {
            choices.add(new Choice("handoff", "Let the next explorer try the blocked path"));
        }
        choices.add(new Choice("work", "Continue the reserved " + job.action + " task"));
        boolean boundary = switch (job.action) {
            case SURVEY, LIGHT, LOAD, INSPECT -> true;
            case STOCK -> job.number == 0 || state.retries > 0;
            case GATHER, DECK -> job.number == 0;
            default -> false;
        };
        if ((boundary || state.retries > 0 && transferable()) && !state.scouted
                && (here.x < 0 || here.x >= 10)) {
            choices.add(new Choice("explore", "Scout this bank before returning to work"));
        }
        Persona p = cast.get(who);
        String task = complete() ? "Maintain the completed crossing. INSPECT from bank to bank. Patrol " + state.patrol
                : "Build a safe crossing and deliver wheat. Step " + state.step + ": " + job.action;
        return new Observation(world, version, p.id, p.name, p.role, p.goal, here.x + "," + here.z, 5,
                task + ". Blocked attempts: " + state.retries, List.copyOf(choices),
                List.copyOf(state.recent.getOrDefault(p.id, List.of())));
    }

    String takeDecisionNotice() {
        String notice = decisionNotice;
        decisionNotice = null;
        return notice;
    }

    // Poll on the game thread. Workers receive only immutable data and cannot touch the site.
    private String choose(Job job, int who, Pos here) {
        if (select == null || state.modelOff || last != null) return "work";
        Observation view = menu(job, who, here, pending == null ? state.tick : pending.view.version());
        if (pending == null) {
            if (view.choices().size() == 1) return "work";
            site.stop(who);
            try {
                pending = new Pending(view, select.apply(view).orTimeout(10, TimeUnit.SECONDS)
                        .exceptionally(error -> null));
            } catch (RuntimeException unavailable) {
                decisionNotice = "decision source=local choice=work";
                return "work";
            }
        }
        if (!pending.reply.isDone()) return null;
        Pending finished = pending;
        pending = null;
        Selection result = view.equals(finished.view) ? view.selection(finished.reply.getNow(null))
                : new Selection("work", "stale");
        decisionNotice = "decision source=" + result.source() + " actor=" + view.actor()
                + " version=" + view.version() + " choice=" + result.key();
        return result.key();
    }

    private Frame scout(int who) {
        boolean arrived = site.standing(who, scout);
        if (!arrived && ++scoutTicks < 60) {
            site.walk(who, scout);
            return null;
        }
        site.stop(who);
        scout = null;
        remember(who, "explore", arrived ? "arrived" : "blocked");
        return observe(who, "explore", arrived ? "I scouted the bank." : "I couldn't reach the lookout.");
    }

    // Stay on the current bank. Only the explorer working on a goal needs a reserved route.
    private void explore() {
        for (int i = 0; i < IDS.size(); i++) {
            if (!state.held && i == actor() && !betweenPatrols()) continue;
            Pos here = site.position(i);
            if (here.x >= 0 && here.x < 10) continue;
            int turn = (int)(state.tick / 120) + i;
            int x = (here.x < 0 ? -6 : 11) + Math.floorMod(turn * 3, 5);
            int z = Math.floorMod(turn * 7, 11) - 5;
            if (here.equals(new Pos(x, z))) continue;
            site.stop(i);
            site.walk(i, new Pos(x, z));
        }
    }

    void command(String command) {
        switch (command) {
            case "pause" -> {
                state.paused = true;
                for (int i = 0; i < IDS.size(); i++) site.stop(i);
            }
            case "resume" -> { state.paused = false; state.held = false; state.retries = state.idle = 0; }
            case "reassign" -> {
                site.stop(actor());
                // A crossing, carried cargo or personal inspection belongs to that explorer.
                if (transferable()) state.substitute = (actor() + 1) % 5;
                state.held = false;
                state.retries = state.idle = 0;
                last = null;
            }
            case "model-off" -> state.modelOff = true;
            default -> throw new IllegalArgumentException("Unsupported command");
        }
        pending = null; // Even pause followed immediately by resume invalidates the old menu.
        if (scout != null) {
            site.stop(actor());
            scout = null;
        }
    }

    private boolean betweenPatrols() {
        return complete() && last == null && pending == null && !state.scouted && state.tick % 1200 != 0;
    }

    private boolean atWorkFace(Job job, int who, Pos here) {
        if (site.standing(who, job.target)) return true;
        // Citizens may stop one cell short. Only stocking can reach through the
        // clear approach cell to the chest immediately beyond it.
        return job.action == Action.STOCK && here.distance(job.target) == 1
                && !here.equals(STORE) && clear(here) && clear(job.target)
                && site.standing(who, here);
    }

    /** Called every ten server ticks. Returns only observations suitable for the spectator log. */
    Frame advance() {
        if (state.paused) return null;
        state.tick += 10;
        if (state.held && state.retries > 3 && state.tick % 600 == 0) command("resume");
        if (state.tick % 120 == 0) explore();
        if (state.held || betweenPatrols()) {
            if (state.tick % 120 != 0) return null;
            int scout = (int)(state.tick / 120 % IDS.size());
            return observe(scout, "explore", "I'm scouting the riverbank.");
        }
        Job job = current();
        int who = actor();
        Pos here = site.position(who);
        if (scout != null) return scout(who);
        String intent = choose(job, who, here);
        if (intent == null) return null;
        if (intent.equals("handoff")) {
            state.substitute = (who + 1) % IDS.size();
            state.handedOff = true;
            remember(who, intent, "assigned to " + IDS.get(actor()));
            return observe(who, "handoff", "I asked another explorer to try the route.");
        }
        if (intent.equals("explore")) {
            state.scouted = true;
            scoutTicks = 0;
            scout = new Pos(here.x < 0 ? -3 : 11, here.z > 0 ? -4 : 4);
            return scout(who);
        }
        if (!atWorkFace(job, who, here)) {
            if (last == null) site.stop(who);
            if (last == null || here.distance(job.target) < last.distance(job.target)) {
                state.idle = 0;
                last = here;
            }
            if (++state.idle >= 60) {
                site.stop(who);
                state.idle = 0;
                last = null;
                remember(who, "work", job.action + " blocked");
                if (++state.retries == 3) {
                    command("reassign");
                    state.retries = 3;
                    return observe(who, "retry", "The path is blocked. I released the task for another attempt.");
                }
                if (state.retries > 3) return hold(who, "No safe path. Waiting for inspection.");
                return observe(who, "retry", "I stopped to look for a clearer path.");
            }
            site.walk(who, job.target);
            return null;
        }
        site.stop(who);
        try {
            perform(job);
        } catch (IllegalStateException e) {
            remember(who, "work", job.action + " unverified");
            return hold(who, "The site or inventory changed. Waiting for inspection.");
        }
        remember(who, "work", job.action + " verified");
        state.scouted = state.handedOff = false;
        if (complete()) state.patrol++;
        else state.step++;
        state.substitute = -1;
        state.idle = state.retries = 0;
        last = null;
        return observe(who, job.action.name().toLowerCase(java.util.Locale.ROOT), job.journal);
    }

    private Frame hold(int who, String reason) {
        state.held = true;
        return observe(who, "hold", reason);
    }

    private void perform(Job job) {
        int i = job.number;
        switch (job.action) {
            case SURVEY -> {
                for (int x = 0; x < 10; x++) for (int z = 0; z < 2; z++) {
                    Pos p = new Pos(x, z);
                    require(site.block(p, -1).equals("water") && site.block(p, 0).equals("air"));
                }
            }
            case GATHER -> change(new Pos(-7, i - 2), 1, "oak_log", "air");
            case STOCK -> inventory(STORE, Supply.OAK_PLANKS, i * 4, (i + 1) * 4);
            case DECK -> {
                Pos cell = new Pos(i / 2, i % 2);
                require(site.block(job.target, 0).equals(i < 2 ? "grass_block" : "oak_planks"));
                require(site.block(cell, -1).equals("water") && clear(cell));
                place(cell, 0, Supply.OAK_PLANKS, 20 - i);
            }
            case LIGHT -> {
                Pos p = i == 0 ? WEST : EAST;
                require(site.block(p, 0).equals("grass_block"));
                place(p, 1, Supply.LANTERN, 2 - i);
            }
            case LOAD -> inventory(STORE, Supply.WHEAT, 64, 0);
            case DELIVER -> {
                inventory(DEPOT, Supply.WHEAT, 0, 64);
                state.delivered = true;
            }
            case WALK, CROSS, INSPECT -> {
                require(deck() == 20);
                if (job.action == Action.CROSS) state.crossed |= 1 << i;
            }
            case REST -> {
                if (state.step == PLAN.size() - 1) {
                    require(deck() == 20 && lights() == 2 && state.crossed == 31
                            && site.count(DEPOT, Supply.WHEAT) == 64);
                }
            }
            case RETURN -> require(deck() == 20);
        }
    }

    // Replaying a pending operation after a crash accepts its exact postcondition, never a second debit.
    private void place(Pos p, int y, Supply supply, int before) {
        String kind = supply.name().toLowerCase(java.util.Locale.ROOT);
        require(site.count(STORE, supply) == before ||
                (site.block(p, y).equals(kind) && site.count(STORE, supply) == before - 1));
        change(p, y, "air", kind);
        inventory(STORE, supply, before, before - 1);
    }
    private void inventory(Pos chest, Supply supply, int before, int after) {
        if (site.count(chest, supply) == after) return;
        require(site.count(chest, supply) == before);
        site.stock(chest, supply, after);
        require(site.count(chest, supply) == after);
    }
    private void change(Pos p, int height, String before, String after) {
        if (site.block(p, height).equals(after)) return;
        require(site.block(p, height).equals(before) && !site.occupied(p));
        site.replace(p, height, after);
        require(site.block(p, height).equals(after));
    }
    private static void require(boolean ok) {
        if (!ok) throw new IllegalStateException("Unverified site");
    }
    private boolean clear(Pos p) {
        return site.block(p, 1).equals("air") && site.block(p, 2).equals("air");
    }
    private int deck() {
        int count = 0;
        for (int x = 0; x < 10; x++) for (int z = 0; z < 2; z++) {
            Pos p = new Pos(x, z);
            if (site.block(p, 0).equals("oak_planks") && clear(p)) count++;
        }
        return count;
    }
    private int lights() {
        return (int) List.of(WEST, EAST).stream().filter(p -> site.block(p, 1).equals("lantern")).count();
    }
    Frame observe(int who, String action, String journal) {
        List<int[]> positions = new ArrayList<>();
        for (int n = 0; n < 5; n++) positions.add(site.position(n).pair());
        Frame frame = new Frame(state.tick, IDS.get(who), action, journal, positions, deck(), lights(),
                Integer.bitCount(state.crossed), state.delivered);
        state.frames.add(frame);
        if (state.frames.size() > 100) state.frames.removeFirst();
        return frame;
    }
}
