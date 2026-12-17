package com.mikegulik.crossing;

import com.google.gson.JsonParser;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.zip.ZipFile;
import java.util.zip.ZipInputStream;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;
import org.junit.jupiter.api.io.TempDir;

import static org.junit.jupiter.api.Assertions.*;

class BlueMapPublisherTest {
    private static final String MAP = "maps/crossing/";
    private static final String TILE = MAP + "tiles/0/x-1/3/z0.prbm";
    private static final String PNG = MAP + "tiles/1/x-3/z0.png";
    @TempDir Path root;
    private final List<String> sent = new ArrayList<>();
    private BlueMapPublisher.Publisher publisher;

    private Path file(String key, String value) throws IOException {
        Path path = root.resolve(key);
        Files.createDirectories(path.getParent());
        return Files.writeString(path, value);
    }

    @BeforeEach void render() throws IOException {
        for (String key : List.of(TILE, PNG, MAP + "textures.json", "assets/index-Pvo3QD2A.js",
                "assets/index-BgiqB2rB.css", "assets/Quicksand-BuVPtn-J.ttf", "assets/logo.png", "lang/en.conf"))
            file(key, "asset");
        file(MAP + "settings.json", """
                {"name":"private","perspectiveView":true,"extra":"private",
                 "hires":{"tileSize":[32,32],"scale":[1,1],"translate":[2,2],"extra":"private"},
                 "lowres":{"tileSize":[32,32],"lodCount":3,"lodFactor":5}}
                """);
        publisher = new BlueMapPublisher.Publisher(root, (key, body) -> {
            assertFalse(new String(body).contains("private"));
            if (key.equals("changes.json")) {
                var manifest = JsonParser.parseString(new String(body)).getAsJsonObject();
                assertEquals(Files.exists(root.resolve(PNG)), manifest.has(PNG));
                assertTrue(manifest.get(TILE).getAsString().matches("[a-f0-9]{64}"));
            }
            sent.add(key);
        });
    }

    @Test void publishesOnlyRendererInputsAndCommitsChangesLast() throws Exception {
        for (String key : List.of("settings.json", "index.html", "assets/extra.js", MAP + "live/players.json",
                MAP + "assets/playerheads/owner.png", MAP + "live/markers.json", MAP + "tiles/1/x-3/z1.prbm",
                "maps/other/tiles/0/x1/z0.prbm", "sql.php", TILE + ".tmp"))
            file(key, "private");
        publisher.sync();
        assertEquals(10, sent.size());
        assertEquals("changes.json", sent.getLast());
        sent.clear();
        file(TILE, "asset"); // same content, possibly a different file stamp
        publisher.sync();
        assertTrue(sent.isEmpty());
        file(TILE, "changed");
        publisher.sync();
        assertEquals(List.of(TILE, "changes.json"), sent);
        sent.clear();
        Files.delete(root.resolve(PNG));
        publisher.sync();
        assertEquals(List.of("changes.json"), sent);
    }

    @Test void interruptedPassDoesNotCommitAndRetriesFailedAsset() throws Exception {
        var flaky = new BlueMapPublisher.Publisher(root, (key, body) -> {
            if (key.equals(TILE) && !sent.contains(TILE)) {
                sent.add(TILE);
                throw new IOException();
            }
            sent.add(key);
        });
        assertThrows(IOException.class, flaky::sync);
        assertFalse(sent.contains("changes.json"));
        flaky.sync();
        assertEquals(2, sent.stream().filter(TILE::equals).count());
        assertEquals(1, sent.stream().filter("assets/logo.png"::equals).count());
        assertEquals("changes.json", sent.getLast());
    }

    @Test void rejectsLinksOverlargeRendersAndEmptyTokens() throws IOException {
        assertThrows(IllegalArgumentException.class, () -> new BlueMapPublisher(root, ""));
        Files.delete(root.resolve(TILE));
        Files.createSymbolicLink(root.resolve(TILE), file("other", "private"));
        assertThrows(IOException.class, publisher::sync);
        assertFalse(sent.contains("changes.json"));
        for (int x = 100; x < 230; x++)
            file(MAP + "tiles/0/x" + x / 100 + "/" + x / 10 % 10 + "/" + x % 10 + "/z0.prbm", "tile");
        assertThrows(IOException.class, publisher::sync);
        assertFalse(sent.contains("changes.json"));
    }

    // Optional local release contract test: read the vendor archive, never run the plugin
    // or download Minecraft resources. Every asset sent must match an edge checksum.
    @Test @EnabledIfSystemProperty(named = "bluemap.jar", matches = ".+")
    void paperReleaseMatchesWorkerPins() throws Exception {
        try (var jar = new ZipFile(System.getProperty("bluemap.jar"));
             var web = new ZipInputStream(jar.getInputStream(jar.getEntry("de/bluecolored/bluemap/webapp.zip")))) {
            for (var entry = web.getNextEntry(); entry != null; entry = web.getNextEntry()) {
                if (entry.getName().startsWith("assets/") || entry.getName().equals("lang/en.conf")) {
                    Path path = root.resolve(entry.getName()).normalize();
                    if (path.startsWith(root) && Files.isRegularFile(path)) Files.write(path, web.readAllBytes());
                }
            }
        }
        var edge = Files.readString(Path.of("edge/map.js"));
        var release = new BlueMapPublisher.Publisher(root, (key, body) -> {
            if (!key.equals("changes.json")) return;
            var hashes = JsonParser.parseString(new String(body)).getAsJsonObject();
            hashes.entrySet().stream().filter(e -> !e.getKey().startsWith("maps/")).forEach(e -> {
                assertTrue(edge.contains(e.getKey()), e.getKey());
                assertTrue(edge.contains(e.getValue().getAsString()), e.getKey());
            });
            sent.add(key);
        });
        release.sync();
        assertEquals(List.of("changes.json"), sent);
    }
}
