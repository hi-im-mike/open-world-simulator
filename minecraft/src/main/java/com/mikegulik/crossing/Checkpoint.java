package com.mikegulik.crossing;

import com.google.gson.*;
import java.io.*;
import java.nio.file.*;
import java.util.*;

/** One save for the active Overworld. Never reinterpret a pilot save as survival state. */
final class Checkpoint {
    private static final Gson JSON = new GsonBuilder().setStrictness(Strictness.STRICT).create();
    UUID world;
    DecisionClient.Controls controls = new DecisionClient.Controls(true, true);
    List<Crossing.Resident> residents = new ArrayList<>();

    Checkpoint(UUID world, List<Crossing.Pos> starts) {
        this.world = world;
        for (int i = 0; i < Crossing.IDS.size(); i++) {
            residents.add(new Crossing.Resident(Crossing.IDS.get(i), starts.get(i)));
        }
    }

    static Checkpoint read(Path path, UUID expected) throws IOException {
        Checkpoint state = JSON.fromJson(Files.readString(path), Checkpoint.class);
        if (!expected.equals(state.world) || state.controls == null || state.residents.size() != Crossing.IDS.size())
            throw new IOException("Wrong survival checkpoint. Restore the matching frontier world and save.");
        for (int i = 0; i < state.residents.size(); i++) {
            var r = state.residents.get(i);
            if (!Crossing.IDS.get(i).equals(r.id) || r.position == null || r.version < 0
                    || r.food < 0 || r.food > 20 || r.wood < 0 || r.stone < 0 || r.meals < 0
                    || r.pending != null && (!expected.equals(r.pending.world()) || r.version != r.pending.version()
                        || !r.id.equals(r.pending.actor()) || r.outbox != null)
                    || r.outbox != null && (!expected.equals(r.outbox.world()) || r.version != r.outbox.version()
                        || !r.id.equals(r.outbox.actor()))) throw new IOException("Invalid survival explorer");
        }
        return state;
    }

    void write(Path checkpoint) {
        Path temporary = checkpoint.resolveSibling("survival.tmp");
        try {
            Files.writeString(temporary, JSON.toJson(this), StandardOpenOption.CREATE,
                    StandardOpenOption.TRUNCATE_EXISTING, StandardOpenOption.SYNC);
            Files.move(temporary, checkpoint, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        } catch (IOException error) {
            throw new UncheckedIOException(error);
        }
    }
}
