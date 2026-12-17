package com.mikegulik.crossing;

import static com.mikegulik.crossing.Crossing.*;
import static org.junit.jupiter.api.Assertions.*;

import com.google.gson.Gson;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.*;
import org.junit.jupiter.api.RepeatedTest;
import org.junit.jupiter.api.Test;

class CrossingTest {
    @Test void browserOnlyRequiresAnEmptyAllowlist() {
        UUID player = UUID.randomUUID();
        assertTrue(CrossingPlugin.spectatorAccess("", Set.of()).isEmpty());
        assertTrue(CrossingPlugin.spectatorAccess("  ", Set.of()).isEmpty());
        assertThrows(IllegalStateException.class, () -> CrossingPlugin.spectatorAccess("", Set.of(player)));
    }

    @Test void optionalSpectatorMustMatchTheOnlyAllowlistedPlayer() {
        UUID player = UUID.randomUUID(), other = UUID.randomUUID();
        String configured = player.toString();
        assertEquals(Set.of(player), CrossingPlugin.spectatorAccess(configured, Set.of(player)));
        for (Set<UUID> invalid : List.of(Set.<UUID>of(), Set.of(other), Set.of(player, other))) {
            assertThrows(IllegalStateException.class, () -> CrossingPlugin.spectatorAccess(configured, invalid));
        }
        assertThrows(IllegalArgumentException.class, () -> CrossingPlugin.spectatorAccess("invalid", Set.of()));
        assertThrows(IllegalArgumentException.class, () -> CrossingPlugin.spectatorAccess("1-2-3-4-5", Set.of()));
    }

    private static class Bank implements Site {
        private record Cell(Pos pos, int y) {}
        private final Map<Cell, String> blocks = new HashMap<>();
        private final Map<Pos, EnumMap<Supply, Integer>> stores = new HashMap<>();
        private final List<Pos> crew = new ArrayList<>(START);
        private boolean stuck;
        private int changes;
        Bank() {
            for (int z = -2; z <= 2; z++) blocks.put(new Cell(new Pos(-7,z), 1), "oak_log");
            for (Pos p : List.of(STORE, DEPOT)) blocks.put(new Cell(p, 1), "chest");
            stock(STORE, Supply.WHEAT, 64);
            stock(STORE, Supply.LANTERN, 2);
        }
        public Pos position(int actor) { return crew.get(actor); }
        public boolean standing(int actor, Pos p) { return crew.get(actor).equals(p); }
        public boolean occupied(Pos p) { return crew.contains(p); }
        public void stop(int actor) {}
        public void walk(int actor, Pos target) {
            if (stuck) return;
            Pos p = crew.get(actor);
            int x = p.x(), z = p.z();
            boolean crossing = Math.min(x, target.x()) < 0 && Math.max(x, target.x()) >= 10;
            if (crossing && z != 0) z -= Integer.signum(z);
            else if (x != target.x()) x += Integer.signum(target.x() - x);
            else z += Integer.signum(target.z() - z);
            Pos next = new Pos(x,z);
            assertEquals(1, p.distance(next), "no teleport");
            assertNotEquals("air", block(next, 0), "no walking on water");
            crew.set(actor, next);
        }
        public String block(Pos p, int y) {
            boolean water = p.x() >= 0 && p.x() < 10;
            return blocks.getOrDefault(new Cell(p, y), y == -1 && water ? "water" :
                    (y == 0 && !water ? "grass_block" : "air"));
        }
        public void replace(Pos p, int y, String material) {
            assertTrue(switch (material) {
                case "oak_planks" -> y == 0 && p.x() >= 0 && p.x() < 10 && p.z() >= 0 && p.z() < 2;
                case "lantern" -> y == 1 && (p.equals(EAST) || p.equals(WEST));
                case "air" -> y == 1 && p.x() == -7 && Math.abs(p.z()) <= 2;
                default -> false;
            });
            changes++;
            blocks.put(new Cell(p,y), material);
        }
        public int count(Pos p, Supply supply) {
            return stores.computeIfAbsent(p, k -> new EnumMap<>(Supply.class)).getOrDefault(supply, 0);
        }
        public void stock(Pos p, Supply supply, int amount) {
            assertTrue(amount >= 0 && amount <= 64);
            stores.computeIfAbsent(p, k -> new EnumMap<>(Supply.class)).put(supply, amount);
        }
    }

    private final Bank site = new Bank();
    private State state = new State();
    private Crossing crossing = new Crossing(site, state);

    @Test void exportHeadlessReplayForEdgeChecks() throws IOException {
        Gson gson = new Gson();
        var cast = List.of(gson.fromJson(Files.readString(Path.of("target/classes/cast.json")), Persona[].class));
        assertEquals(IDS, cast.stream().map(Persona::id).toList());
        assertEquals("Entertainer", cast.getLast().role());
        assertTrue(cast.stream().allMatch(p -> p.color().matches("#[a-f0-9]{6}")));
        crossing.observe(JUNIPER, "start", "We found a stream beside camp.");
        for (int i = 0; i < 7200 && !crossing.complete(); i++) crossing.advance();
        assertTrue(crossing.complete());
        var surface = site.surface();
        assertEquals(390, surface.size());
        assertEquals(20, surface.stream().filter(row -> row.getLast().equals("oak_planks")).count());
        long now = System.currentTimeMillis();
        Feed feed = new Feed(now, now, false, cast, state.frames, surface);
        Files.writeString(Path.of("target/trial.json"), gson.toJson(feed));
    }

    @RepeatedTest(3)
    void modelFreeTrial() {
        Set<String> authors = new HashSet<>();
        while (!crossing.complete() && state.tick < 72000) {
            Frame f = crossing.advance();
            assertFalse(state.held);
            if (f != null && !f.journal().isBlank()) authors.add(f.actor());
        }
        assertTrue(crossing.complete());
        assertEquals(new HashSet<>(IDS), authors);
        assertEquals(27, site.changes);
        assertEquals(64, site.count(DEPOT, Supply.WHEAT));
        for (Supply supply : Supply.values()) assertEquals(0, site.count(STORE, supply));
        restart();
        assertTrue(crossing.complete());
        Frame result = state.frames.getLast();
        assertEquals(5, result.crossed());
        assertEquals(20, result.deck());
        assertEquals(2, result.lights());
        assertTrue(result.delivered());
        System.out.printf("Model-free headless trial: %ds, %d planks, %d lights, %d crossings, 64 wheat%n",
                result.tick() / 20, result.deck(), result.lights(), result.crossed());
    }

    private void restart() {
        Gson gson = new Gson();
        state = gson.fromJson(gson.toJson(state), State.class);
        crossing = new Crossing(site, state);
    }

    @Test void interruptedPlacementDoesNotDebitTwice() {
        while (state.step < 12 && !state.held) crossing.advance();
        state.step--; // world saved, last operation's checkpoint not yet committed
        restart();
        assertEquals("deck", crossing.advance().action());
        assertEquals(19, site.count(STORE, Supply.OAK_PLANKS));
        assertEquals(6, site.changes);
    }

    @Test void shortageDoesNotCreateBlocks() {
        while (state.step < 11 && !state.held) crossing.advance();
        site.stock(STORE, Supply.OAK_PLANKS, 0);
        for (int i = 0; i < 40; i++) crossing.advance();
        assertTrue(state.held);
        assertEquals(5, site.changes);
        var positions = List.copyOf(site.crew);
        for (int i = 0; i < 65; i++) crossing.advance();
        assertNotEquals(positions, site.crew);
        assertTrue(state.held);
        assertEquals(5, site.changes);
    }

    @Test void pauseAndBoundedStuckRecovery() {
        crossing.command("pause");
        for (int i = 0; i < 100; i++) crossing.advance();
        assertEquals(0, state.tick);
        crossing.command("resume");
        site.stuck = true;
        for (int i = 0; i < 250; i++) crossing.advance();
        assertTrue(state.held);
        assertEquals(0, state.step);
        assertEquals(3, state.frames.stream().filter(f -> f.action().equals("retry")).count());
        site.stuck = false;
        restart();
        for (int i = 0; i < 80; i++) crossing.advance();
        assertTrue(state.step > 0);
        assertThrows(IllegalArgumentException.class, () -> crossing.command("arbitrary"));
    }
}
