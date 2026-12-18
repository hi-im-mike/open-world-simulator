package com.mikegulik.crossing;

import static com.mikegulik.crossing.Settlement.*;

import java.util.*;

/** Paper owns the blueprints. The save itself is the progress ledger, including on upgrade. */
final class Projects {
    record Plot(Pos cell, Pos from) {}
    record Plan(String name, Supply material, int perBlock, List<Plot> plots) {
        boolean timber() { return material == Supply.OAK_PLANKS; }
        Pos chest() { return timber() ? STORE : DEPOT; }
        String block() { return timber() ? "oak_planks" : "hay_block"; }
        int height() { return timber() ? 0 : 1; }
        boolean supported(Site site, Pos cell) {
            String base = site.block(cell, height() - 1);
            // Normal random ticks turn grass into dirt underneath a solid bale.
            return timber() ? base.equals("water") : base.equals("grass_block") || base.equals("dirt");
        }
        boolean placed(Site site, Pos cell) {
            return supported(site, cell) && site.block(cell, height()).equals(block());
        }
    }

    // The five original logs make exactly the deck. Use the delivered wheat
    // on the far bank instead: 4 + 3 hay bales at 9 wheat each, leaving one.
    static final List<Plan> ORDER = List.of(
            new Plan("bridge", Supply.OAK_PLANKS, 1, deck()),
            new Plan("depot-haystack", Supply.WHEAT, 9, List.of(
                    new Plot(new Pos(12, -5), new Pos(12, -6)),
                    new Plot(new Pos(13, -5), new Pos(13, -6)),
                    new Plot(new Pos(12, -4), new Pos(12, -3)),
                    new Plot(new Pos(13, -4), new Pos(13, -3)))),
            new Plan("riverbank-bench", Supply.WHEAT, 9, List.of(
                    new Plot(new Pos(11, 2), new Pos(12, 2)),
                    new Plot(new Pos(11, 3), new Pos(12, 3)),
                    new Plot(new Pos(11, 4), new Pos(12, 4)))));

    private static List<Plot> deck() {
        List<Plot> plots = new ArrayList<>();
        for (int x = 0; x < 10; x++) for (int z = 0; z < 2; z++) {
            plots.add(new Plot(new Pos(x, z), new Pos(x - 1, z)));
        }
        return List.copyOf(plots);
    }

    record Active(Plan plan, int remaining) {
        DecisionClient.Project describe(Site site) {
            return new DecisionClient.Project(plan.name(), plan.material().name().toLowerCase(Locale.ROOT),
                    plan.plots().size(), remaining, plan.perBlock(), site.count(plan.chest(), plan.material()));
        }
    }

    static Active current(Site site) {
        for (Plan plan : ORDER) {
            int missing = 0;
            for (Plot plot : plan.plots()) if (!plan.placed(site, plot.cell())) missing++;
            if (missing > 0) return new Active(plan, missing);
        }
        return null;
    }

    // A crash can leave the last block of a plan placed but its debit unconfirmed.
    // Recover by exact footprint, never by the newly active project's index.
    static Plan forEdit(Work work) {
        Plot plot = new Plot(work.edit(), work.target());
        for (Plan plan : ORDER) if (plan.plots().contains(plot)) return plan;
        throw new IllegalStateException("Unknown project site");
    }
}
