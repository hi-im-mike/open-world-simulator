package com.mikegulik.crossing;

import static com.mikegulik.crossing.DecisionClient.*;
import static com.mikegulik.crossing.Settlement.*;
import static org.junit.jupiter.api.Assertions.*;

import java.io.IOException;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.CompletableFuture;
import java.util.function.Function;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.io.TempDir;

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
        record Cell(Pos p, int y) {}
        final Map<Cell, String> blocks = new HashMap<>();
        final Map<Pos, EnumMap<Supply, Integer>> stores = new HashMap<>();
        final List<Pos> crew = new ArrayList<>();
        final Set<Integer> stuck = new HashSet<>();
        int changes, saves;
        boolean crash, airborne;

        Bank() {
            for (int z = -2; z <= 2; z++) blocks.put(new Cell(new Pos(-7,z), 1), "oak_log");
            for (Pos p : List.of(STORE, DEPOT)) blocks.put(new Cell(p, 1), "chest");
            stock(STORE, Supply.WHEAT, 64);
            stock(STORE, Supply.LANTERN, 2);
        }
        public Coordinates location(int actor) {
            Pos p = crew.get(actor);
            return new Coordinates(p.x() + .5, -60, p.z() + .5);
        }
        public boolean standing(int actor, Pos p) { return !airborne && crew.get(actor).equals(p); }
        public boolean occupied(Pos p) { return crew.contains(p); }
        public void stop(int actor) {}
        public void walk(int actor, Pos target) {
            if (stuck.contains(actor)) return;
            // Walk one supported cell per tick, including the detour around an unfinished bridge.
            var frontier = new ArrayDeque<Pos>();
            var path = new HashMap<Pos, Pos>();
            Pos origin = crew.get(actor);
            frontier.add(origin);
            path.put(origin, origin);
            var terrain = new Settlement(this);
            while (!frontier.isEmpty()) {
                Pos p = frontier.remove();
                if (p.equals(target)) {
                    while (!path.get(p).equals(origin)) p = path.get(p);
                    assertEquals(1, p.distance(origin));
                    crew.set(actor, p);
                    return;
                }
                for (Pos q : List.of(new Pos(p.x()+1, p.z()), new Pos(p.x()-1, p.z()),
                        new Pos(p.x(), p.z()+1), new Pos(p.x(), p.z()-1))) {
                    if (terrain.safe(q) && path.putIfAbsent(q, p) == null) frontier.add(q);
                }
            }
        }
        public String block(Pos p, int y) {
            boolean water = p.x() >= 0 && p.x() < 10 && Math.abs(p.z()) <= 7;
            return blocks.getOrDefault(new Cell(p, y), y == -1 && water ? "water" :
                    (y == 0 && !water ? "grass_block" : "air"));
        }
        public void replace(Pos p, int y, String material) {
            assertFalse(occupied(p));
            changes++;
            blocks.put(new Cell(p, y), material);
        }
        public int count(Pos p, Supply supply) {
            return stores.computeIfAbsent(p, k -> new EnumMap<>(Supply.class)).getOrDefault(supply, 0);
        }
        public void stock(Pos p, Supply supply, int amount) {
            assertTrue(amount >= 0 && amount <= 64);
            stores.computeIfAbsent(p, k -> new EnumMap<>(Supply.class)).put(supply, amount);
        }
        public void saveWorld() {
            saves++;
            if (crash) throw new IllegalStateException("crash after world save");
        }
    }

    private final UUID world = UUID.randomUUID();
    private final Bank bank = new Bank();
    private final List<Observation> requests = new ArrayList<>();
    private final List<Outcome> reports = new ArrayList<>();
    private final List<String> logs = new ArrayList<>();
    private Function<Observation, CompletableFuture<Selection>> decide = v -> chosen("explore");
    private Function<Outcome, CompletableFuture<Boolean>> ack = o -> CompletableFuture.completedFuture(true);
    private final Crossing.Transport client = new Crossing.Transport() {
        public CompletableFuture<Selection> decide(Observation v) {
            requests.add(v);
            return decide.apply(v);
        }
        public CompletableFuture<Boolean> outcome(Outcome event) {
            reports.add(event);
            return ack.apply(event);
        }
    };
    @TempDir Path directory;
    private Path checkpoint;
    private Crossing crossing;
    private Checkpoint state;
    private long now;
    private int seconds = Crossing.periodSeconds(null);

    private CompletableFuture<Selection> chosen(String key) {
        return CompletableFuture.completedFuture(new Selection(key, "foundry"));
    }
    @BeforeEach void setup() throws IOException {
        checkpoint = directory.resolve("checkpoint.json");
        legacy(1);
        restart();
    }
    private void legacy(int step) throws IOException {
        Files.writeString(checkpoint, """
                {"world":"%s","ground":-61,"end":123,"state":{"step":%d,"tick":79190,"held":true,
                "frames":[{"positions":[[-5,-4],[-5,-2],[-5,0],[-5,2],[-5,4]]}]}}
                """.formatted(world, step));
    }
    private void restart() throws IOException {
        state = Checkpoint.read(checkpoint, world, bank, -61);
        bank.crew.clear();
        for (var resident : state.residents) bank.crew.add(resident.position);
        crossing = new Crossing(bank, state, client, () -> state.write(checkpoint), logs::add, seconds);
    }
    private void runUntil(long end) {
        for (; now <= end; now += 500) crossing.tick(now);
    }
    private Crossing.Resident actor(int i) { return state.residents.get(i); }
    private void solo(String key) {
        for (int i = 1; i < 5; i++) actor(i).due = now + seconds * 1000L;
        decide = v -> {
            assertTrue(v.choices().contains(key), v.toString());
            return chosen(key);
        };
    }

    @Test void defaultAndConfiguredPeriodsKeepSavedDeadlinesAndStagger() throws IOException {
        assertEquals(300, seconds);
        for (Object value : List.of(299, 86_401, -1, "300", 5.5, true))
            assertThrows(IllegalArgumentException.class, () -> Crossing.periodSeconds(value));
        runUntil(5_000);
        assertEquals(300, requests.getFirst().periodSeconds());
        assertEquals(300_500, actor(0).due);
        seconds = 600;
        restart();
        runUntil(14_500);
        assertEquals(1, requests.size());
        runUntil(15_500);
        assertEquals(600, requests.getLast().periodSeconds());
        assertEquals(615_500, actor(1).due);
        assertEquals(300_500, actor(0).due);
        runUntil(300_500);
        assertEquals("juniper:2", requests.getLast().id());
    }

    @Test void upgradingFromTwoZeroPreservesTheOutstandingWindow() throws IOException {
        actor(0).due = 900_500;
        state.write(checkpoint);
        restart();
        runUntil(15_000);
        assertTrue(requests.isEmpty());
        runUntil(15_500);
        assertEquals("mei:1", requests.getFirst().id());
        assertEquals(900_500, actor(0).due);
    }

    @Test void onePendingOneStuckAndThreeFreeWithIndependentClocks() {
        var waiting = new CompletableFuture<Selection>();
        decide = v -> v.actor().equals("juniper") ? waiting : chosen("survey");
        bank.stuck.add(1);
        runUntil(14_500);
        assertEquals(1, requests.size());
        runUntil(15_000);
        assertEquals(2, requests.size());
        runUntil(60_000);
        assertEquals(IDS, requests.stream().map(Observation::actor).toList());
        assertTrue(requests.stream().allMatch(v -> v.choices().containsAll(
                List.of("explore", "survey", "petition", "light", "deliver")) && !v.choices().contains("gather")));
        assertEquals("success", actor(2).last.result());
        assertEquals("pending", crossing.feed(now).actors().get(1).result());
        assertEquals("waiting", crossing.feed(now).actors().get(0).source());
        runUntil(80_000);
        assertEquals("blocked", actor(1).last.result());
        assertEquals("success", actor(4).last.result());
        waiting.complete(new Selection("explore", "foundry"));
        runUntil(299_500);
        assertEquals(5, requests.size());
        assertEquals(5, reports.size());
        runUntil(380_000);
        assertEquals(9, requests.size());
        assertTrue(requests.subList(5, 9).stream().noneMatch(v -> v.actor().equals("juniper")));
        runUntil(380_500);
        assertEquals(10, requests.size());
        assertTrue(requests.subList(5, 10).stream().allMatch(v -> v.version() == 2));
        assertTrue(logs.stream().anyMatch(line -> line.contains("actor=mei id=mei:1 options=")
                && line.contains("choice=survey source=foundry result=blocked")));
    }

    @Test void pauseCancelsLateRepliesAndMovingActorsEvenAfterResume() throws IOException {
        var late = new CompletableFuture<Selection>();
        decide = v -> v.actor().equals("juniper") ? late : chosen("explore");
        runUntil(16_000);
        Pos atPause = bank.crew.get(1);
        crossing.controls(new Controls(true, true));
        crossing.controls(new Controls(false, true));
        late.complete(new Selection("light", "foundry"));
        runUntil(20_000);
        assertEquals(atPause, bank.crew.get(1));
        assertEquals(List.of("stale", "stale"), reports.stream().map(Outcome::result).toList());
        assertEquals("light", reports.getFirst().choice());
        assertEquals("foundry", reports.getFirst().source());
        assertEquals(0, bank.changes);
        restart();
        assertTrue(crossing.feed(now).modelOff());
        runUntil(44_500);
        assertEquals("rules", actor(2).last.source());
    }

    @Test void retryOutboxIndependentlyAcrossRestartUntilAcknowledged() throws IOException {
        decide = v -> CompletableFuture.failedFuture(new IOException("offline"));
        ack = o -> CompletableFuture.completedFuture(!o.actor().equals("juniper"));
        runUntil(35_000);
        assertTrue(actor(0).unreported);
        assertFalse(actor(1).unreported);
        Outcome original = reports.getFirst();
        assertEquals("rules", original.source());
        assertEquals("explore", original.choice());
        restart();
        assertEquals(bank.crew.getFirst(), new Pos(original.x(), original.z()));
        runUntil(301_000);
        assertEquals(1, requests.stream().filter(v -> v.actor().equals("juniper")).count());
        assertTrue(reports.stream().filter(o -> o.actor().equals("juniper")).allMatch(original::equals));
        ack = o -> CompletableFuture.completedFuture(true);
        runUntil(325_000);
        assertTrue(requests.stream().anyMatch(v -> v.id().equals("juniper:2")));
        assertEquals(0, bank.changes);
    }

    @Test void legacyHeldStockIsRecoveredExactlyOnceWithoutChangingTerrain() throws IOException {
        legacy(2);
        bank.blocks.remove(new Bank.Cell(new Pos(-7, -2), 1));
        restart();
        assertTrue(actor(1).log);
        assertEquals(0, bank.changes);
        decide = v -> chosen(v.actor().equals("mei") ? "stock" : "rest");
        runUntil(25_000);
        assertEquals(4, bank.count(STORE, Supply.OAK_PLANKS));
        assertFalse(actor(1).log);
        restart();
        runUntil(45_000);
        assertEquals(4, bank.count(STORE, Supply.OAK_PLANKS));
        assertEquals(1, bank.saves);
        assertEquals("stock", actor(1).last.choice());
        assertEquals(4, actor(1).last.stock());
    }

    @Test void noMissingWrongWorldOrUnsafeCheckpointReset() throws IOException {
        assertThrows(NoSuchFileException.class, () -> Checkpoint.read(directory.resolve("missing"), world, bank, -61));
        assertThrows(IllegalStateException.class, () -> Checkpoint.read(checkpoint, UUID.randomUUID(), bank, -61));
        assertThrows(IllegalStateException.class, () -> Checkpoint.read(checkpoint, world, bank, -60));
        bank.blocks.put(new Bank.Cell(new Pos(-5, 0), 1), "stone");
        assertThrows(IllegalStateException.class, this::restart);
        assertEquals(0, bank.changes);
    }

    @Test void verifiedPetitionGatherStockAndAnotherActorsBuild() throws IOException {
        decide = v -> chosen(switch (v.actor()) {
            case "juniper" -> switch ((int)v.version()) {
                case 1 -> "petition";
                case 2 -> "gather";
                default -> "stock";
            };
            case "tasha" -> v.choices().contains("build") ? "build" : "explore";
            default -> "survey";
        });
        runUntil(310_000);
        assertEquals("success", actor(0).last.result());
        assertEquals("air", bank.block(new Pos(-7, -2), 1));
        assertTrue(actor(0).log);
        assertEquals(0, bank.count(STORE, Supply.OAK_PLANKS));
        restart();
        runUntil(695_000);
        assertEquals(3, bank.count(STORE, Supply.OAK_PLANKS));
        assertEquals("oak_planks", bank.block(new Pos(0, 0), 0));
        assertEquals("build", actor(3).last.choice());
        assertEquals(2, bank.changes);
        assertFalse(actor(0).log);
        assertEquals(3, bank.saves);
    }

    @Test void neverSpendACompetingActorsChangedStockOrAcceptDrift() {
        bank.stock(STORE, Supply.OAK_PLANKS, 1);
        decide = v -> chosen("build");
        runUntil(0);
        bank.stock(STORE, Supply.OAK_PLANKS, 0);
        runUntil(14_500);
        assertEquals("stale", actor(0).last.result());
        bank.stock(STORE, Supply.OAK_PLANKS, 1);
        runUntil(15_000);
        bank.crew.set(1, new Pos(-5, -3));
        runUntil(20_000);
        assertEquals("stale", actor(1).last.result());
        assertEquals(0, bank.changes);
    }

    @Test void crashAfterPlacementDoesNotRepeatDebitOrModelCall() throws IOException {
        solo("build");
        bank.stock(STORE, Supply.OAK_PLANKS, 4);
        bank.crash = true;
        assertThrows(IllegalStateException.class, () -> runUntil(15_000));
        assertEquals(3, bank.count(STORE, Supply.OAK_PLANKS));
        bank.crash = false;
        restart();
        runUntil(20_000);
        assertEquals(1, bank.changes);
        assertEquals(3, bank.count(STORE, Supply.OAK_PLANKS));
        assertEquals(1, requests.size());
        assertEquals(1, reports.size());
        assertEquals("success", reports.getFirst().result());
    }

    @Test void interruptedNavigationIsStaleNotRepeated() throws IOException {
        solo("light");
        runUntil(500);
        crossing.shutdown();
        Pos stopped = bank.crew.getFirst();
        restart();
        assertEquals(stopped, bank.crew.getFirst());
        runUntil(25_000);
        assertEquals(0, bank.changes);
        assertEquals(1, requests.size());
        assertEquals("stale", reports.getFirst().result());
        assertEquals("light", reports.getFirst().choice());
    }

    @Test void lanternPlacementAndPhysicalDeliveryRequireReach() {
        decide = v -> chosen(v.actor().equals("juniper") ? "light" :
                v.choices().contains("deliver") ? "deliver" : "survey");
        runUntil(55_000);
        assertEquals("lantern", bank.block(new Pos(-1, -1), 1));
        assertEquals(1, bank.count(STORE, Supply.LANTERN));
        assertEquals(0, bank.count(STORE, Supply.WHEAT));
        assertEquals(64, bank.count(DEPOT, Supply.WHEAT));
        assertTrue(bank.crew.get(1).distance(DEPOT) <= 2);
        assertEquals("stale", actor(2).last.result());
        assertEquals(2, bank.saves);
    }

    @Test void interruptedInferenceDoesNotSpendAgainOrLoseTheVersion() throws IOException {
        decide = v -> new CompletableFuture<>();
        runUntil(500);
        restart();
        runUntil(14_500);
        assertEquals(1, requests.size());
        assertEquals("juniper:1", reports.getFirst().decisionId());
        assertEquals("stale", reports.getFirst().result());
        assertEquals("rules", reports.getFirst().source());
        assertEquals(0, bank.changes);
        runUntil(15_000);
        assertEquals("mei:1", requests.getLast().id());
    }

    private void finishDeck() {
        state.write(checkpoint);
        for (int z = -2; z <= 2; z++) bank.blocks.remove(new Bank.Cell(new Pos(-7, z), 1));
        for (int x = 0; x < 10; x++) for (int z = 0; z < 2; z++) {
            bank.blocks.put(new Bank.Cell(new Pos(x, z), 0), "oak_planks");
        }
    }

    @Test void lastBridgePlankStartsBothFollowOnsThenIdlesAcrossRestart() throws IOException {
        finishDeck();
        bank.blocks.remove(new Bank.Cell(new Pos(9, 1), 0));
        bank.stock(STORE, Supply.OAK_PLANKS, 1);
        bank.stock(STORE, Supply.WHEAT, 0);
        bank.stock(DEPOT, Supply.WHEAT, 64);
        restart();
        decide = v -> chosen("build");
        runUntil(700_000);
        assertEquals(new Project("bridge", "oak_planks", 20, 1, 1, 1), requests.getFirst().project());
        assertEquals("oak_planks", bank.block(new Pos(9, 1), 0));
        assertEquals(0, bank.count(STORE, Supply.OAK_PLANKS));
        assertEquals(List.of("bridge", "depot-haystack", "depot-haystack", "depot-haystack",
                        "depot-haystack", "riverbank-bench", "riverbank-bench", "riverbank-bench"),
                requests.stream().map(r -> r.project().name()).toList());
        assertEquals(List.of(1, 4, 3, 2, 1, 3, 2, 1), requests.stream().map(r -> r.project().remaining()).toList());
        assertEquals(List.of(1, 64, 55, 46, 37, 28, 19, 10), requests.stream().map(r -> r.project().available()).toList());
        assertTrue(requests.stream().allMatch(r -> r.choices().contains("build") && r.periodSeconds() == 300));
        assertTrue(reports.stream().allMatch(o -> o.result().equals("success")));
        assertEquals(8, reports.size());
        assertEquals(1, bank.count(DEPOT, Supply.WHEAT));
        assertNull(Projects.current(bank));
        assertTrue(crossing.feed(now).paused());
        assertTrue(logs.contains("Projects complete; explorers idle. No new decisions."));
        // Grass naturally becomes dirt below hay. Never reopen a finished plan.
        bank.blocks.put(new Bank.Cell(new Pos(12, -5), 0), "dirt");
        restart();
        assertTrue(crossing.feed(now).paused());
        crossing.controls(new Controls(false, false));
        runUntil(2_000_000);
        assertEquals(8, requests.size());
        assertEquals(8, bank.changes);
    }

    @Test void completionRetiresEarlierRequestsWithoutACouncilCall() throws IOException {
        finishDeck();
        bank.blocks.remove(new Bank.Cell(new Pos(9, 1), 0));
        bank.stock(STORE, Supply.OAK_PLANKS, 1);
        restart();
        var late = new CompletableFuture<Selection>();
        decide = v -> v.actor().equals("juniper") ? late : chosen("build");
        runUntil(28_000);
        assertEquals("depot-haystack", Projects.current(bank).plan().name());
        late.complete(new Selection("petition", "foundry"));
        runUntil(29_500);
        assertEquals("stale", actor(0).last.result());
        assertFalse(actor(0).petitioned);
        assertEquals(1, bank.changes);
    }

    @Test void completedLegacyBridgeNeedsDeliveryBeforeItCanBuild() throws IOException {
        finishDeck();
        restart();
        decide = v -> chosen(v.choices().contains("deliver") ? "deliver" : "build");
        for (int i = 2; i < 5; i++) actor(i).due = 300_000;
        runUntil(60_000);
        assertEquals(0, requests.getFirst().project().available());
        assertFalse(requests.getFirst().choices().contains("build"));
        assertEquals("deliver", reports.getFirst().choice());
        assertEquals(64, requests.get(1).project().available());
        assertEquals(0, bank.count(STORE, Supply.WHEAT));
        assertEquals(55, bank.count(DEPOT, Supply.WHEAT));
        assertEquals("hay_block", bank.block(new Pos(12, -5), 1));
    }

    @Test void legacyPilotResumesWithDeliveredWheatAndNoInventedPlanks() throws IOException {
        finishDeck();
        legacy(100);
        bank.stock(STORE, Supply.LANTERN, 0);
        bank.stock(STORE, Supply.WHEAT, 0);
        bank.stock(DEPOT, Supply.WHEAT, 64);
        restart();
        runUntil(80_000);
        assertEquals(5, reports.size());
        assertTrue(requests.stream().allMatch(v -> v.choices().equals(List.of("explore", "survey", "rest", "build"))
                && v.project().equals(new Project("depot-haystack", "wheat", 4, 4, 9, 64))));
        assertTrue(reports.stream().allMatch(o -> o.result().equals("success")));
        assertEquals(0, bank.changes);
        assertEquals(64, bank.count(DEPOT, Supply.WHEAT));
    }

    @Test void idleWithNoWheatOrBlockedSitesAndNoDebitOnStockDrift() throws IOException {
        finishDeck();
        bank.stock(STORE, Supply.WHEAT, 0);
        bank.stock(DEPOT, Supply.WHEAT, 8);
        restart();
        runUntil(30_000);
        assertTrue(requests.isEmpty());
        bank.stock(DEPOT, Supply.WHEAT, 64);
        for (var plot : Projects.ORDER.get(1).plots()) bank.blocks.put(new Bank.Cell(plot.cell(), 1), "stone");
        runUntil(40_000);
        assertTrue(requests.isEmpty());
        bank.blocks.remove(new Bank.Cell(new Pos(12, -5), 1));
        solo("build");
        runUntil(41_000);
        bank.stock(DEPOT, Supply.WHEAT, 55);
        runUntil(65_000);
        assertEquals("stale", reports.getFirst().result());
        assertEquals(55, bank.count(DEPOT, Supply.WHEAT));
        assertEquals(0, bank.changes);
    }

    @Test void finalBaleRecoveryKeepsExactlyOneDebitAndRetriesOnlyTheReceipt() throws IOException {
        finishDeck();
        for (var plan : Projects.ORDER) if (!plan.timber()) {
            for (var plot : plan.plots()) bank.blocks.put(new Bank.Cell(plot.cell(), 1), "hay_block");
        }
        bank.blocks.remove(new Bank.Cell(new Pos(11, 4), 1));
        bank.stock(STORE, Supply.WHEAT, 0);
        bank.stock(DEPOT, Supply.WHEAT, 10);
        restart();
        solo("build");
        bank.crash = true;
        assertThrows(IllegalStateException.class, () -> runUntil(20_000));
        bank.crash = false;
        ack = o -> CompletableFuture.completedFuture(false);
        restart();
        runUntil(25_000);
        assertTrue(actor(0).unreported);
        assertTrue(crossing.feed(now).paused());
        ack = o -> CompletableFuture.completedFuture(true);
        runUntil(400_000);
        assertFalse(actor(0).unreported);
        assertEquals(1, bank.count(DEPOT, Supply.WHEAT));
        assertEquals(1, bank.changes);
        assertEquals(1, requests.size());
        assertTrue(reports.size() >= 2);
        assertTrue(reports.stream().allMatch(reports.getFirst()::equals));
    }

    @Test void finalStepDoesNotCutCornersOrCountAsArrival() {
        var settlement = new Settlement(bank);
        var target = new Pos(-1, 0);
        bank.crew.set(0, new Pos(-2, 0));
        assertTrue(settlement.clearStep(0, target));
        assertFalse(settlement.reached(0, target, false));
        bank.crew.set(0, new Pos(-2, -1));
        assertTrue(settlement.clearStep(0, target));
        bank.replace(new Pos(-1, -1), 1, "lantern");
        assertFalse(settlement.clearStep(0, target));
        bank.crew.set(0, new Pos(-3, 0));
        assertFalse(settlement.clearStep(0, target));
        bank.crew.set(0, new Pos(-2, 0));
        bank.airborne = true;
        assertFalse(settlement.clearStep(0, target));
    }

    @Test void stockingStillRequiresReachClearanceAndFirmFooting() {
        actor(0).log = true;
        solo("stock");
        bank.stuck.add(0);
        bank.crew.set(0, new Pos(-4, 1));
        runUntil(5_000);
        bank.crew.set(0, new Pos(-4, 0));
        bank.airborne = true;
        runUntil(10_000);
        assertEquals(0, bank.count(STORE, Supply.OAK_PLANKS));
        bank.airborne = false;
        runUntil(11_000);
        assertEquals(4, bank.count(STORE, Supply.OAK_PLANKS));
        assertEquals("success", actor(0).last.result());
    }
}
