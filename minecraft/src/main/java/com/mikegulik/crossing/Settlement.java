package com.mikegulik.crossing;

import java.util.*;

/** Fixed, bounded work sites in the existing save. No terrain generation or role assignments. */
final class Settlement {
    static final List<String> IDS = List.of("juniper", "mei", "okafor", "tasha", "norm");
    static final Pos STORE = new Pos(-4, -2), DEPOT = new Pos(13, -2);
    static final Pos COUNTER = new Pos(-4, -1), DROP = new Pos(12, -2);
    private static final List<Pos> LIGHTS = List.of(new Pos(-1, -1), new Pos(10, -1));
    record Pos(int x, int z) {
        int distance(Pos p) { return Math.abs(x - p.x) + Math.abs(z - p.z); }
    }
    record Coordinates(double x, double y, double z) {
        Pos cell() { return new Pos((int)Math.floor(x), (int)Math.floor(z)); }
    }
    enum Supply { OAK_PLANKS, LANTERN, WHEAT }
    interface Site {
        Coordinates location(int actor);
        boolean standing(int actor, Pos p);
        void walk(int actor, Pos target);
        void stop(int actor);
        String block(Pos p, int height);
        void replace(Pos p, int height, String material);
        boolean occupied(Pos p);
        int count(Pos chest, Supply supply);
        void stock(Pos chest, Supply supply, int amount);
        void saveWorld();
    }

    // A remote choice can only index a plan made here, never supply coordinates, material or quantity.
    record Work(Pos target, Pos edit, int before, Pos pickup) {
        Work(Pos target) { this(target, null, 0, null); }
    }

    private final Site site;
    Settlement(Site site) { this.site = site; }
    int planks() { return site.count(STORE, Supply.OAK_PLANKS); }
    boolean clear(Pos p) { return site.block(p, 1).equals("air") && site.block(p, 2).equals("air"); }
    boolean safe(Pos p) {
        return p != null && p.x >= -12 && p.x <= 20 && Math.abs(p.z) <= 10
                && switch (site.block(p, 0)) {
                    case "oak_planks", "grass_block" -> clear(p);
                    default -> false;
                };
    }

    Map<String, Work> options(Crossing.Resident resident, Pos here, Projects.Active active) {
        if (active == null) return Map.of();
        Projects.Plan plan = active.plan();
        Map<String, Work> menu = new LinkedHashMap<>();
        boolean west = here.x < 5;
        int offset = Math.floorMod(resident.version + IDS.indexOf(resident.id), 5);
        for (int i = 0; i < 5; i++) {
            int n = (i + offset) % 5;
            Pos explore = new Pos(west ? -8 - n : 16 + n, here.z > 0 ? -5 : 5);
            Pos survey = new Pos(west ? -1 : 10, here.z >= 0 ? -2 - n : 2 + n);
            if (safe(explore)) menu.putIfAbsent("explore", new Work(explore));
            if (safe(survey) && surveyed(survey)) menu.putIfAbsent("survey", new Work(survey));
        }
        Pos bench = new Pos(west ? -5 : 14, 5);
        if (safe(bench)) menu.put("rest", new Work(bench));
        if (!safe(COUNTER) || !site.block(STORE, 1).equals("chest")
                || !site.block(DEPOT, 1).equals("chest")) return Map.of();
        int stock = site.count(plan.chest(), plan.material());
        Pos pickup = plan.timber() ? COUNTER : DROP;
        if (stock >= plan.perBlock() && safe(pickup)) {
            for (Projects.Plot plot : plan.plots()) {
                Pos p = plot.cell();
                if (plan.supported(site, p) && site.block(p, plan.height()).equals("air")
                        && clear(p) && safe(plot.from()) && !site.occupied(p)) {
                    menu.put("build", new Work(plot.from(), p, stock, pickup));
                    break;
                }
            }
        }
        int wheat = site.count(STORE, Supply.WHEAT);
        if (safe(DROP) && site.count(DEPOT, Supply.WHEAT) == 0 && (resident.wheat ? wheat == 0 : wheat == 64)) {
            menu.put("deliver", new Work(DROP, DEPOT, wheat, resident.wheat ? null : COUNTER));
        }
        // After the bridge, only schedule a choice if a real project step is possible.
        if (!plan.timber()) return menu.containsKey("build") || menu.containsKey("deliver") ? menu : Map.of();
        menu.put("petition", new Work(COUNTER));
        if (resident.log && stock <= 60) menu.put("stock", new Work(COUNTER, STORE, stock, null));
        // A petition is necessary but not sufficient. Only the private council service can
        // authorize a gather by selecting it after accepting terms; offline rules never do.
        if (resident.petitioned && !resident.log) {
            for (int z = -2; z <= 2; z++) {
                Pos log = new Pos(-7, z), target = new Pos(-6, z);
                if (site.block(log, 1).equals("oak_log") && safe(target) && !site.occupied(log)) {
                    menu.put("gather", new Work(target, log, 0, null));
                    break;
                }
            }
        }
        int lamps = site.count(STORE, Supply.LANTERN);
        if (lamps > 0) for (Pos p : LIGHTS) {
            Pos target = new Pos(p.x < 0 ? -2 : 11, p.z);
            if (safe(target) && safe(p) && !site.occupied(p)) {
                menu.put("light", new Work(target, p, lamps, COUNTER));
                break;
            }
        }
        return menu;
    }

    boolean clearStep(int actor, Pos target) {
        Pos here = site.location(actor).cell();
        if (Math.abs(here.x - target.x) > 1 || Math.abs(here.z - target.z) > 1
                || !safe(here) || !safe(target) || !site.standing(actor, here)) return false;
        return here.distance(target) == 1 || here.distance(target) == 2
                && safe(new Pos(here.x, target.z)) && safe(new Pos(target.x, here.z));
    }

    boolean reached(int actor, Pos target, boolean allowAdjacent) {
        Pos here = site.location(actor).cell();
        // Citizens sometimes settles one short of the counter or log. Require firm, clear
        // footing and an unobstructed approach; this still bounds reach to two cells.
        return (here.equals(target) || allowAdjacent && here.distance(target) == 1)
                && safe(here) && safe(target) && site.standing(actor, here);
    }

    boolean surveyed(Pos target) {
        Pos water = new Pos(target.x < 0 ? 0 : 9, target.z);
        return site.block(water, -1).equals("water") && site.block(water, 0).equals("air");
    }

    /** Called only after journaling a verified arrival. Replay can finish a partially saved
     * edit, but cannot charge a second time or consume another actor's cargo. */
    void apply(Crossing.Resident resident) {
        Work work = resident.applying;
        int before = work.before;
        Pos p = work.edit;
        require(before >= 0 && before <= 64 && safe(resident.position) && safe(work.target)
                && resident.position.distance(work.target) <= 1 && work.target.distance(p) == 1);
        switch (resident.selection.choice()) {
            case "gather" -> {
                require(p.x == -7 && Math.abs(p.z) <= 2 && resident.petitioned && !resident.log);
                change(p, 1, "oak_log", "air");
                resident.log = true;
                resident.petitioned = false;
            }
            case "stock" -> {
                require(resident.log && p.equals(STORE) && before <= 60);
                inventory(STORE, Supply.OAK_PLANKS, before, before + 4);
                resident.log = false;
            }
            case "build" -> {
                Projects.Plan plan = Projects.forEdit(work);
                require(plan.supported(site, p) && site.block(p, 2).equals("air")
                        && (!plan.timber() || clear(p)));
                place(p, plan.height(), plan.chest(), plan.material(), plan.perBlock(), plan.block(), before);
            }
            case "light" -> {
                require(LIGHTS.contains(p) && site.block(p, 0).equals("grass_block"));
                place(p, 1, STORE, Supply.LANTERN, 1, "lantern", before);
            }
            case "deliver" -> {
                require(p.equals(DEPOT) && (resident.wheat ? before == 0 : before == 64));
                int received = site.count(DEPOT, Supply.WHEAT);
                require(received == 0 || received == 64);
                inventory(STORE, Supply.WHEAT, before, 0);
                inventory(DEPOT, Supply.WHEAT, 0, 64);
                resident.wheat = false;
            }
            default -> throw new IllegalStateException("Invalid pending edit");
        }
        site.saveWorld();
    }
    private void place(Pos p, int y, Pos chest, Supply supply, int cost, String block, int before) {
        int actual = site.count(chest, supply);
        require(before >= cost && (actual == before || actual == before - cost));
        change(p, y, "air", block);
        inventory(chest, supply, before, before - cost);
    }
    private void inventory(Pos p, Supply supply, int before, int after) {
        int actual = site.count(p, supply);
        if (actual == after) return;
        require(actual == before);
        site.stock(p, supply, after);
        require(site.count(p, supply) == after);
    }
    private void change(Pos p, int y, String before, String after) {
        String actual = site.block(p, y);
        if (actual.equals(after)) return;
        require(actual.equals(before) && !site.occupied(p));
        site.replace(p, y, after);
        require(site.block(p, y).equals(after));
    }
    static void require(boolean ok) {
        if (!ok) throw new IllegalStateException("Unverified Crossing checkpoint or site; restore a consistent backup");
    }
}
