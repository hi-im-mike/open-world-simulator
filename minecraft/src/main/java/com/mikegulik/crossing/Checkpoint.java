package com.mikegulik.crossing;

import static com.mikegulik.crossing.Settlement.*;

import com.google.gson.*;
import java.io.*;
import java.nio.file.*;
import java.util.*;

/** The world and this file are a single backup unit. Never create a replacement world or empty save. */
final class Checkpoint {
    private static final Gson JSON = new GsonBuilder().setStrictness(Strictness.STRICT).create();
    UUID world;
    int ground;
    DecisionClient.Controls controls;
    List<Crossing.Resident> residents;

    static Checkpoint read(Path path, UUID expected, Site site, int elevation) throws IOException {
        JsonObject json = JSON.fromJson(Files.readString(path), JsonObject.class);
        require(expected.toString().equals(json.get("world").getAsString())
                && json.get("ground").getAsInt() == elevation);
        Checkpoint state = JSON.fromJson(json, Checkpoint.class);
        if (!json.has("residents")) state.migrate(json.getAsJsonObject("state"), site);
        require(state.controls != null && state.residents.size() == IDS.size());
        Settlement settlement = new Settlement(site);
        require(site.block(STORE, 1).equals("chest") && site.block(DEPOT, 1).equals("chest"));
        for (int i = 0; i < IDS.size(); i++) {
            Crossing.Resident r = state.residents.get(i);
            require(IDS.get(i).equals(r.id) && r.version >= 0 && settlement.safe(r.position));
            if (r.pending != null) {
                require(!r.unreported && worldMatches(r.pending.world(), expected, r.pending.actor(), r.id,
                        r.pending.version(), r.version));
                if (r.selection != null) require(r.pending.choices().contains(r.selection.choice()));
            }
            if (r.unreported) {
                require(r.last != null && worldMatches(r.last.world(), expected, r.last.actor(), r.id,
                        r.last.version(), r.version) && r.last.decisionId().equals(r.id + ":" + r.version));
            }
            require(r.applying == null || r.pending != null && r.selection != null);
        }
        return state;
    }

    private static boolean worldMatches(UUID world, UUID expected, String actor, String id, long version, long current) {
        return expected.equals(world) && id.equals(actor) && version > 0 && version == current;
    }

    private record LegacyFrame(List<int[]> positions) {}
    private record Legacy(int step, boolean paused, boolean modelOff, List<LegacyFrame> frames) {}

    private void migrate(JsonObject old, Site site) {
        // The new runtime has its own explicit opt-in. The old pilot end is never extended.
        Legacy pilot = JSON.fromJson(old, Legacy.class);
        require(pilot != null && !pilot.frames.isEmpty() && pilot.step >= 0);
        List<int[]> positions = pilot.frames.getLast().positions;
        require(positions.size() == IDS.size());
        controls = new DecisionClient.Controls(pilot.paused, pilot.modelOff);
        residents = new ArrayList<>();
        for (int i = 0; i < IDS.size(); i++) {
            int[] pair = positions.get(i);
            require(pair.length == 2);
            residents.add(new Crossing.Resident(IDS.get(i), new Pos(pair[0], pair[1])));
        }
        // Legacy steps 1..10 alternated log removal and stocking. Count physical evidence,
        // including a world save that made it to disk just before the old checkpoint.
        if (pilot.step <= 10) {
            int logs = 0;
            for (int z = -2; z <= 2; z++) {
                String material = site.block(new Pos(-7, z), 1);
                require(material.equals("air") || material.equals("oak_log"));
                if (material.equals("air")) logs++;
            }
            int stocked = site.count(STORE, Supply.OAK_PLANKS);
            require(logs >= pilot.step / 2 && logs <= (pilot.step + 1) / 2);
            require(stocked >= 4 * ((pilot.step - 1) / 2) && stocked <= 4 * (pilot.step / 2));
            int carried = 4 * logs - stocked;
            require(carried == 0 || carried == 4);
            residents.get(IDS.indexOf("mei")).log = carried == 4;
        }
        // The original wheat stack was in Norm's custody between LOAD and DELIVER.
        if (pilot.step >= 33 && pilot.step <= 46 && site.count(STORE, Supply.WHEAT) == 0
                && site.count(DEPOT, Supply.WHEAT) == 0) residents.get(IDS.indexOf("norm")).wheat = true;
    }

    void write(Path checkpoint) {
        Path temporary = checkpoint.resolveSibling("checkpoint.tmp");
        try {
            Files.writeString(temporary, JSON.toJson(this), StandardOpenOption.CREATE,
                    StandardOpenOption.TRUNCATE_EXISTING, StandardOpenOption.SYNC);
            Files.move(temporary, checkpoint, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        } catch (IOException error) {
            throw new UncheckedIOException(error);
        }
    }
}
