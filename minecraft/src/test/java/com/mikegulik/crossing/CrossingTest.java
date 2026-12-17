package com.mikegulik.crossing;

import static com.mikegulik.crossing.Crossing.*;
import static org.junit.jupiter.api.Assertions.*;

import com.google.gson.Gson;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyStore;
import java.security.cert.CertificateFactory;
import java.util.*;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManagerFactory;
import org.junit.jupiter.api.RepeatedTest;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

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
        private boolean airborne;
        private int changes;
        Bank() {
            for (int z = -2; z <= 2; z++) blocks.put(new Cell(new Pos(-7,z), 1), "oak_log");
            for (Pos p : List.of(STORE, DEPOT)) blocks.put(new Cell(p, 1), "chest");
            stock(STORE, Supply.WHEAT, 64);
            stock(STORE, Supply.LANTERN, 2);
        }
        public Pos position(int actor) { return crew.get(actor); }
        public boolean standing(int actor, Pos p) { return !airborne && crew.get(actor).equals(p); }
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

    private List<Persona> cast() throws IOException {
        return List.of(new Gson().fromJson(Files.readString(Path.of("target/classes/cast.json")), Persona[].class));
    }

    @Test void restoredStockHoldOffersAChoiceAndAcceptsBothObservedStoppingPositions() throws Exception {
        for (Pos stop : List.of(new Pos(-4, 0), new Pos(-3, -1))) {
            Bank bank = new Bank();
            bank.crew.set(MEI, stop);
            bank.stuck = true; // Citizens stops one block short of the approach cell.
            State saved = new Gson().fromJson("""
                    {"step":2,"retries":4,"tick":79190,"substitute":-1,"paused":false,"held":true,"frames":[]}
                    """, State.class);
            var calls = new ArrayList<DecisionClient.Observation>();
            Crossing restored = new Crossing(bank, saved, UUID.randomUUID(), cast(), view -> {
                calls.add(view);
                return CompletableFuture.completedFuture(view.reply("work") + " off");
            });
            Frame frame = restored.advance();
            assertEquals(1, calls.size());
            assertEquals(List.of("work", "explore"),
                    calls.getFirst().choices().stream().map(DecisionClient.Choice::key).toList());
            assertEquals("decision source=off actor=mei version=79200 choice=work", restored.takeDecisionNotice());
            assertEquals("stock", frame.action());
            assertEquals(3, saved.step);
            assertEquals(4, bank.count(STORE, Supply.OAK_PLANKS));
            assertEquals(stop, bank.position(MEI));
            assertNull(restored.advance());
            assertEquals(4, bank.count(STORE, Supply.OAK_PLANKS));
        }
    }

    @Test void allFiveSupplyRunsCanDecideAndFinishOneShortWithoutTeleporting() throws Exception {
        var jobs = new ArrayList<String>();
        crossing = new Crossing(site, state, UUID.randomUUID(), cast(), view -> {
            assertEquals("mei", view.actor());
            assertEquals(List.of("work", "explore"),
                    view.choices().stream().map(DecisionClient.Choice::key).toList());
            jobs.add(view.task());
            return CompletableFuture.completedFuture(view.reply("work") + " off");
        });
        site.stuck = true;
        state.step = 1;
        for (int n = 0; n < 5; n++) {
            // Emulate Citizens' actual stopping cells at the grove and chest.
            site.crew.set(MEI, new Pos(-5, n - 2));
            assertEquals("gather", crossing.advance().action());
            assertEquals("air", site.block(new Pos(-7, n - 2), 1));
            assertEquals(new Pos(-5, n - 2), site.position(MEI));
            site.crew.set(MEI, new Pos(-4, 0));
            assertEquals("stock", crossing.advance().action());
            assertEquals((n + 1) * 4, site.count(STORE, Supply.OAK_PLANKS));
        }
        assertEquals(10, jobs.size());
        assertTrue(jobs.get(2).contains("Step 3: GATHER"));
        assertEquals(11, state.step);
    }

    @Test void stockingStillRequiresReachClearanceAndFirmFooting() {
        state.step = 2;
        site.stuck = true;
        site.crew.set(MEI, new Pos(-4, 1));
        assertNull(crossing.advance());
        site.crew.set(MEI, new Pos(-4, 0));
        Bank.Cell obstruction = new Bank.Cell(new Pos(-4, -1), 1);
        site.blocks.put(obstruction, "stone");
        assertNull(crossing.advance());
        site.blocks.remove(obstruction);
        site.airborne = true;
        assertNull(crossing.advance());
        site.airborne = false;
        site.crew.set(MEI, STORE);
        assertNull(crossing.advance());
        assertEquals(0, site.count(STORE, Supply.OAK_PLANKS));
        site.crew.set(MEI, new Pos(-4, 0));
        assertEquals("stock", crossing.advance().action());
        assertEquals(4, site.count(STORE, Supply.OAK_PLANKS));
    }

    @Test void finishedSaveCanStillChooseAndVerifyPatrolActivities() throws Exception {
        while (!crossing.complete() && state.tick < 72000) crossing.advance();
        restart();
        state.tick = 1190 + 1200 * (state.tick / 1200);
        var pending = new CompletableFuture<String>();
        var views = new ArrayList<DecisionClient.Observation>();
        crossing = new Crossing(site, state, UUID.randomUUID(), cast(), view -> {
            views.add(view);
            return pending;
        });
        crossing.advance();
        var view = views.getFirst();
        assertTrue(view.task().contains("INSPECT"));
        assertTrue(view.recent().stream().anyMatch(o -> o.result().contains("verified")));
        pending.complete(view.reply("explore") + " foundry");
        crossing.advance();
        assertTrue(crossing.takeDecisionNotice().contains("source=foundry"));
        for (int i = 0; i < 80 && state.patrol == 0; i++) crossing.advance();
        assertEquals(1, state.patrol);
        assertEquals(1, views.size());
        assertEquals(27, site.changes);
        assertEquals("inspect", state.frames.getLast().action());
        assertEquals("work", view.accept(view.reply("explore") + " foundry\npause"));
        assertEquals("budget", view.selection(view.reply("work") + " budget").source());
    }

    @ParameterizedTest @ValueSource(strings = {"INSPECT", "STOCK"})
    @EnabledIfSystemProperty(named = "crossing.hostedTrial", matches = "true")
    void managedHostTlsThroughBundledWorkerAndSimulatedFoundry(String task) throws Exception {
        boolean stock = task.equals("STOCK");
        if (stock) {
            while (state.step < 2 && state.tick < 72000) crossing.advance();
            site.crew.set(MEI, new Pos(-3, -1));
            state.retries = 3;
        } else {
            while (!crossing.complete() && state.tick < 72000) crossing.advance();
            state.tick = 1190 + 1200 * (state.tick / 1200);
        }
        restart();
        UUID world = UUID.randomUUID();
        String token = (UUID.randomUUID().toString() + UUID.randomUUID()).substring(0, 43);
        var node = new ProcessBuilder("node", "hosted-trial.mjs").directory(Path.of("edge").toFile())
                .redirectError(ProcessBuilder.Redirect.INHERIT);
        node.environment().put("TEST_TOKEN", token);
        node.environment().put("TEST_WORLD", world.toString());
        node.environment().put("TEST_TASK", task);
        var process = node.start();
        var input = process.inputReader();
        String line;
        do { line = input.readLine(); assertNotNull(line, "Worker failed to start"); }
        while (!line.matches("\\d+ [A-Za-z0-9+/=]+"));
        String[] fixture = line.split(" ");
        var store = KeyStore.getInstance(KeyStore.getDefaultType());
        store.load(null);
        store.setCertificateEntry("fixture", CertificateFactory.getInstance("X.509").generateCertificate(
                new ByteArrayInputStream(Base64.getDecoder().decode(fixture[1]))));
        var trust = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        trust.init(store);
        var ssl = SSLContext.getInstance("TLS");
        ssl.init(null, trust.getTrustManagers(), null);
        URI uri = URI.create("https://127.0.0.1:" + fixture[0] + DecisionClient.HOSTED.getPath());
        try (var client = new DecisionClient(token, uri, HttpClient.newBuilder().sslContext(ssl))) {
            var calls = new ArrayDeque<CompletableFuture<String>>();
            crossing = new Crossing(site, state, world, cast(), view -> {
                calls.add(client.request(view));
                return calls.getLast();
            });
            crossing.advance();
            calls.getFirst().get(10, TimeUnit.SECONDS);
            crossing.advance();
            String notice = crossing.takeDecisionNotice();
            String actor = stock ? "mei" : "juniper";
            assertTrue(notice.matches("decision source=foundry actor=" + actor + " version=\\d+ choice=explore"), notice);
            for (int i = 0; i < 80 && (stock ? state.step == 2 : state.patrol == 0); i++) crossing.advance();
            assertEquals(1, calls.size());
            if (stock) {
                assertEquals(3, state.step);
                assertEquals(4, site.count(STORE, Supply.OAK_PLANKS));
                assertEquals("stock", state.frames.getLast().action());
            } else {
                assertEquals(1, state.patrol);
                assertEquals(27, site.changes);
            }
        }
        assertTrue(process.waitFor(10, TimeUnit.SECONDS));
        assertEquals(0, process.exitValue());
    }

    @Test void oldCheckpointAndOfflineSelectorsStillFinish() throws Exception {
        state = new Gson().fromJson("{\"step\":0,\"tick\":120,\"substitute\":-1,\"frames\":[]}", State.class);
        var requests = new ArrayList<DecisionClient.Observation>();
        crossing = new Crossing(site, state, UUID.randomUUID(), cast(), menu -> {
            requests.add(menu);
            return switch (requests.size()) {
                case 1 -> CompletableFuture.failedFuture(new TimeoutException());
                case 2 -> throw new IllegalStateException("offline");
                default -> CompletableFuture.completedFuture(menu.reply("pause"));
            };
        });
        for (int i = 0; i < 7200 && !crossing.complete(); i++) crossing.advance();
        assertTrue(crossing.complete());
        assertTrue(requests.size() >= 5);
        assertTrue(requests.stream().allMatch(r -> r.choices().size() == 2));
        assertTrue(state.recent.values().stream().allMatch(results -> results.size() <= 3));
        assertEquals(27, site.changes);
    }

    @Test void lateOrChangedMenusCannotOverrideCommandsOrTouchTheWorld() throws Exception {
        var requests = new ArrayList<DecisionClient.Observation>();
        var replies = new ArrayList<CompletableFuture<String>>();
        crossing = new Crossing(site, state, UUID.randomUUID(), cast(), menu -> {
            requests.add(menu);
            replies.add(new CompletableFuture<>());
            return replies.getLast();
        });
        for (int i = 0; i < 5; i++) assertNull(crossing.advance());
        assertEquals(1, requests.size());
        var view = requests.getFirst();
        assertEquals("work", view.accept(view.reply("handoff")));
        assertEquals("work", view.accept(view.reply("explore") + "\npause"));
        assertEquals("work", view.accept(view.reply("explore").replace("juniper", "mei")));
        assertEquals("work", view.accept(view.reply("explore").replace(view.world(), "custom:ridge")));
        crossing.command("pause");
        replies.getFirst().complete(view.reply("explore"));
        assertNull(crossing.advance());
        assertEquals(START, site.crew);
        crossing.command("resume");
        crossing.advance();
        assertEquals(2, requests.size());
        assertEquals("work", requests.getLast().accept(view.reply("explore")));
        site.crew.set(JUNIPER, new Pos(-5, -3)); // drift while the new request is outstanding
        replies.getLast().complete(requests.getLast().reply("explore"));
        while (state.step == 0 && state.tick < 600) crossing.advance();
        assertEquals("survey", state.frames.getFirst().action());
        crossing.advance();
        crossing.command("model-off");
        replies.getLast().complete(requests.getLast().reply("explore"));
        for (int i = 0; i < 40; i++) crossing.advance();
        assertEquals(3, requests.size());
        assertFalse(state.frames.stream().anyMatch(f -> f.action().equals("explore")));
        restart();
        assertTrue(state.modelOff);
    }

    @Test void repeatedScoutingCannotBypassReservationOrHold() throws Exception {
        crossing = new Crossing(site, state, UUID.randomUUID(), cast(),
                menu -> CompletableFuture.completedFuture(menu.reply("explore")));
        site.stuck = true;
        for (int i = 0; i < 320; i++) crossing.advance();
        assertTrue(state.held);
        assertEquals(0, site.changes);
        assertEquals(0, state.step);
        assertEquals(1, state.frames.stream().filter(f -> f.journal().contains("lookout")).count());
    }

    @Test void alwaysScoutingStillCompletesAllRequiredWork() throws Exception {
        crossing = new Crossing(site, state, UUID.randomUUID(), cast(),
                menu -> CompletableFuture.completedFuture(menu.reply("explore")));
        int visits = 0;
        for (int i = 0; i < 7200 && !crossing.complete(); i++) {
            Frame frame = crossing.advance();
            if (frame != null && frame.action().equals("explore")) visits++;
        }
        assertTrue(crossing.complete());
        assertEquals(15, visits);
        assertEquals(27, site.changes);
        assertEquals(64, site.count(DEPOT, Supply.WHEAT));
    }

    @Test void loopbackPolicyScoutsThenRespondsToVerifiedBlockedWork() throws Exception {
        // The real HTTP client and Python policy, with a deterministic replacement for inference.
        UUID world = UUID.randomUUID();
        String token = UUID.randomUUID().toString();
        ProcessBuilder python = new ProcessBuilder("python3", "-B", "-c", """
                import os, sys
                from world_adapter.test_policy import serve_trial
                serve_trial("minecraft:" + sys.argv[1], os.environ["TEST_TOKEN"])
                """, world.toString()).directory(Path.of("..").toFile()).redirectError(ProcessBuilder.Redirect.INHERIT);
        python.environment().put("TEST_TOKEN", token);
        Process process = python.start();
        int port = Integer.parseInt(process.inputReader().readLine());
        try (var client = new DecisionClient(token, port)) {
            var calls = new ArrayDeque<CompletableFuture<String>>();
            List<Persona> cast = cast();
            crossing = new Crossing(site, state, world, cast, menu -> {
                var reply = client.request(menu);
                calls.add(reply);
                return reply;
            });
            for (int i = 0; i < 150 && !state.handedOff; i++) {
                Frame frame = crossing.advance();
                if (!calls.isEmpty()) calls.removeFirst().get(4, TimeUnit.SECONDS);
                if (frame != null && frame.action().equals("explore")) {
                    assertEquals(new Pos(-3, 4), site.position(JUNIPER));
                    site.stuck = true;
                }
            }
            assertTrue(process.waitFor(6, TimeUnit.SECONDS));
            assertEquals(0, process.exitValue());
            assertEquals(List.of("explore", "retry", "handoff"), state.frames.stream().map(Frame::action).toList());
            assertEquals(MEI, state.substitute);
            assertEquals(1, state.retries);
            assertEquals(0, state.step);
            assertEquals(0, site.changes);
            site.stuck = false;
            for (int i = 0; i < 30 && state.step == 0; i++) crossing.advance();
            assertEquals(1, state.step);
            assertEquals("mei", state.frames.getLast().actor());
            String feed = new Gson().toJson(new Feed(0, 0, false, cast, state.frames, site.surface()));
            for (String privateValue : List.of(token, "owner only", "SURVEY blocked", world.toString())) {
                assertFalse(feed.contains(privateValue));
            }
        }
    }

    @Test void exportHeadlessReplayForEdgeChecks() throws IOException {
        Gson gson = new Gson();
        var cast = cast();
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
