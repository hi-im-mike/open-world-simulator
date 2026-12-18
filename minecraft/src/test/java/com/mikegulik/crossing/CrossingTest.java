package com.mikegulik.crossing;

import static com.mikegulik.crossing.Crossing.*;
import static com.mikegulik.crossing.DecisionClient.*;
import static org.junit.jupiter.api.Assertions.*;

import java.io.IOException;
import java.nio.file.Path;
import java.util.*;
import java.util.concurrent.CompletableFuture;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class CrossingTest implements Site, Transport {
    final Pos camp = new Pos(423, 88, -325);
    final Checkpoint state = new Checkpoint(UUID.randomUUID(), Collections.nCopies(5, camp));
    final List<Observation> calls = new ArrayList<>();
    final List<Outcome> receipts = new ArrayList<>();
    boolean dark, blocked, offline;
    long now = 100_000;
    Crossing engine;
    @TempDir Path temp;

    void start() {
        engine = new Crossing(this, state, this, () -> state.write(temp.resolve("save")), ignored -> {}, 300);
        engine.controls(new Controls(false, false));
    }

    void run(int seconds) {
        for (int t = 0; t < seconds * 2; t++) {
            engine.tick(now);
            now += 500;
        }
    }
    public boolean night() { return dark; }
    public boolean alive(int i) { return true; }
    public void respawn(int i) { fail(); }
    public Point location(int i) { return new Point(camp.x() + .5, camp.y(), camp.z() + .5); }
    public void stop(int i) {}
    public void pause(int i, boolean paused) {}
    public Map<String, Work> options(int i) {
        Work here = new Work(camp, null);
        return dark ? Map.of("shelter", here) : Map.of("chop", here, "explore", here, "mine", here, "eat", here);
    }
    public boolean arrived(int i, Work work) { return !blocked; }
    public void walk(int i, Pos target) {}
    public boolean perform(int i, String action, Work work) {
        var r = state.residents.get(i);
        switch (action) {
            case "shelter" -> r.tent.add(camp);
            case "chop" -> r.wood++;
            case "mine" -> r.stone++;
            case "eat" -> { r.food = 20; r.meals--; }
        }
        return true;
    }
    public void pack(int i) { state.residents.get(i).tent.clear(); }
    public CompletableFuture<Selection> decide(Observation obs) {
        calls.add(obs);
        return CompletableFuture.completedFuture(offline ? null : new Selection("explore", "foundry"));
    }
    public CompletableFuture<Boolean> outcome(Outcome event) {
        receipts.add(event);
        return CompletableFuture.completedFuture(!offline);
    }

    @Test void onlyAllowlistedSpectatorCanJoin() {
        UUID player = UUID.randomUUID();
        assertTrue(CrossingPlugin.spectatorAccess("", Set.of()).isEmpty());
        assertEquals(Set.of(player), CrossingPlugin.spectatorAccess(player.toString(), Set.of(player)));
        assertThrows(IllegalStateException.class, () -> CrossingPlugin.spectatorAccess("", Set.of(player)));
        assertThrows(IllegalStateException.class, () -> CrossingPlugin.spectatorAccess(player.toString(), Set.of()));
        assertThrows(IllegalArgumentException.class, () -> CrossingPlugin.spectatorAccess("invalid", Set.of()));
    }

    @Test void localActionsKeepEveryoneAliveWithoutExtraModelCalls() {
        start();
        run(15);
        assertEquals(1, calls.size());
        assertEquals(88, calls.getFirst().survival().y());
        run(130);
        assertEquals(IDS, calls.stream().map(Observation::actor).toList());
        assertTrue(state.residents.stream().allMatch(r -> r.stone > 0 && r.wood > 0 && r.meals < 6));
        assertEquals(5, receipts.size());
        dark = true;
        run(400);
        assertTrue(state.residents.stream().allMatch(r -> !r.tent.isEmpty()));
        assertEquals(5, calls.size());
        assertTrue(engine.feed(now).actors().stream().allMatch(m -> m.action().equals("shelter")));
        dark = false;
        run(6);
        assertTrue(state.residents.stream().allMatch(r -> r.tent.isEmpty()));
        assertEquals(6, calls.size());
        assertEquals(300, periodSeconds(null));
        for (Object bad : List.of(299, 86401, "300", 302.1))
            assertThrows(IllegalArgumentException.class, () -> periodSeconds(bad));
    }

    @Test void pauseAndBlockedRoutesNeverApplyRemoteEdits() {
        blocked = true;
        start();
        run(14);
        assertEquals("blocked", receipts.getFirst().result());
        while (now < 140_000 && calls.size() == 1) run(1);
        engine.controls(new Controls(true, true));
        blocked = false;
        run(350);
        assertEquals(2, calls.size());
        assertEquals("stale", receipts.getLast().result());
        assertTrue(state.residents.stream().allMatch(r -> r.wood == 0 && r.stone == 0));
    }

    @Test void failedReceiptsRetryWithoutReplayingOrBlockingLocalWork() {
        offline = true;
        start();
        run(380);
        assertEquals(5, calls.size());
        assertTrue(receipts.size() > calls.size());
        assertTrue(receipts.stream().allMatch(r -> r.source().equals("rules") && r.version() == 1));
        assertTrue(state.residents.stream().allMatch(r -> r.stone > 1));
        offline = false;
        run(90);
        assertEquals(10, calls.size());
    }

    @Test void restartRetiresPendingSelectionWithoutReplayAndRejectsOtherWorld() throws IOException {
        blocked = true;
        start();
        run(1);
        Path path = temp.resolve("save");
        assertThrows(IOException.class, () -> Checkpoint.read(path, UUID.randomUUID()));
        Checkpoint restored = Checkpoint.read(path, state.world);
        var after = new Crossing(this, restored, this, () -> {}, ignored -> {}, 300);
        after.tick(now);
        assertEquals(1, calls.size());
        assertEquals("stale", receipts.getFirst().result());
        assertEquals("juniper:1", receipts.getFirst().decisionId());
        assertEquals(0, restored.residents.getFirst().wood);
    }
}
