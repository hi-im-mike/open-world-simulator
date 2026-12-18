package com.mikegulik.crossing;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.zip.GZIPInputStream;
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
    private static final String PNG = MAP + "tiles/1/x-1/z0.png";
    private static final int X = -412;
    @TempDir Path root;
    private final List<String> sent = new ArrayList<>();
    private BlueMapPublisher.Publisher publisher;
    private JsonObject manifest;

    private JsonObject index(byte[] window) {
        String header = new String(window, 0, BlueMapPublisher.Publisher.HEADER, StandardCharsets.UTF_8);
        return JsonParser.parseString(header).getAsJsonObject();
    }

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
                 "lowres":{"tileSize":[500,500],"lodCount":3,"lodFactor":5}}
                """);
        publisher = new BlueMapPublisher.Publisher(root, (key, body) -> {
            assertFalse(new String(body).contains("private"));
            if (key.equals("window.bin")) {
                manifest = index(body).getAsJsonObject("files");
                for (var range : index(body).getAsJsonObject("ranges").entrySet()) {
                    var span = range.getValue().getAsJsonArray();
                    var stream = new ByteArrayInputStream(body, span.get(0).getAsInt(), span.get(1).getAsInt());
                    try (var gzip = new GZIPInputStream(stream)) {
                        assertArrayEquals(Files.readAllBytes(root.resolve(range.getKey())), gzip.readAllBytes());
                    }
                }
            }
            sent.add(key);
        });
    }

    @Test void publishesOnlyRendererInputsAndCommitsChangesLast() throws Exception {
        for (String key : List.of("settings.json", "index.html", "assets/extra.js", MAP + "live/players.json",
                MAP + "assets/playerheads/owner.png", MAP + "live/markers.json", MAP + "tiles/1/x-3/z1.prbm",
                "maps/other/tiles/0/x1/z0.prbm", "sql.php", TILE + ".tmp"))
            file(key, "private");
        publisher.follow(X, 0);
        publisher.sync();
        assertEquals(8, sent.size());
        assertEquals("window.bin", sent.getLast());
        assertTrue(manifest.has(PNG));
        assertTrue(manifest.get(TILE).getAsString().matches("[a-f0-9]{64}"));
        sent.clear();
        file(TILE, "asset"); // same content, possibly a different file stamp
        publisher.sync();
        assertTrue(sent.isEmpty());
        file(TILE, "changed");
        publisher.sync();
        assertEquals(List.of("window.bin"), sent);
        sent.clear();
        Files.delete(root.resolve(PNG));
        publisher.sync();
        assertEquals(List.of("window.bin"), sent);
        assertFalse(manifest.has(PNG));
    }

    @Test void waitsForCrewAndFollowsTranslatedTilesAcrossAnExpandingWorld() throws Exception {
        publisher.sync();
        assertTrue(sent.isEmpty());
        for (int x = 100; x < 230; x++)
            file(MAP + "tiles/0/x" + x / 100 + "/" + x / 10 % 10 + "/" + x % 10 + "/z0.prbm", "private");
        publisher.follow(X, 0);
        publisher.sync();
        assertTrue(manifest.has(TILE));
        sent.clear();
        // At (1, 2) the translated hires centre is (-1, 0), not (0, 0).
        String left = MAP + "tiles/0/x-2/z-1.prbm";
        String right = MAP + "tiles/0/x1/z1.prbm";
        String middle = MAP + "tiles/0/x0/z0.prbm";
        String coarse = MAP + "tiles/3/x-1/z0.png";
        for (String key : List.of(left, right, middle, coarse)) file(key, "asset");
        publisher.follow(1, 2);
        publisher.sync();
        assertEquals(List.of("window.bin"), sent);
        assertTrue(manifest.has(left) && manifest.has(middle) && manifest.has(coarse));
        assertFalse(manifest.has(TILE));
        assertFalse(manifest.has(right));
        assertTrue(manifest.has(PNG));
        sent.clear();
        publisher.follow(2, 2);
        publisher.sync();
        assertEquals(List.of("window.bin"), sent);
        assertFalse(manifest.has(left));
        assertTrue(manifest.has(middle));
        assertTrue(manifest.has(right));
        sent.clear();
        publisher.follow(123456, -654321);
        assertThrows(IOException.class, publisher::sync);
        assertTrue(sent.isEmpty());
    }

    @Test void interruptedPassDoesNotCommitAndRetriesFailedAsset() throws Exception {
        var flaky = new BlueMapPublisher.Publisher(root, (key, body) -> {
            if (key.equals("window.bin") && !sent.contains("interrupted")) {
                sent.add("interrupted");
                throw new IOException();
            }
            sent.add(key);
        });
        flaky.follow(X, 0);
        assertThrows(IOException.class, flaky::sync);
        assertFalse(sent.contains("window.bin"));
        flaky.sync();
        assertEquals(1, sent.stream().filter("assets/logo.png"::equals).count());
        assertEquals("window.bin", sent.getLast());
    }

    @Test void rejectsLinksUnexpectedGeometryAndEmptyTokens() throws IOException {
        assertThrows(IllegalArgumentException.class, () -> new BlueMapPublisher(root, ""));
        publisher.follow(X, 0);
        Files.delete(root.resolve(TILE));
        Files.createSymbolicLink(root.resolve(TILE), file("other", "private"));
        assertThrows(IOException.class, publisher::sync);
        assertFalse(sent.contains("window.bin"));
        Files.delete(root.resolve(TILE));
        file(TILE, "asset");
        file(MAP + "settings.json", Files.readString(root.resolve(MAP + "settings.json")).replace("500", "32"));
        assertThrows(IOException.class, publisher::sync);
        assertFalse(sent.contains("window.bin"));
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
            if (!key.equals("window.bin")) return;
            var hashes = index(body).getAsJsonObject("files");
            hashes.entrySet().stream().filter(e -> !e.getKey().startsWith("maps/")).forEach(e -> {
                assertTrue(edge.contains(e.getKey()), e.getKey());
                assertTrue(edge.contains(e.getValue().getAsString()), e.getKey());
            });
            sent.add(key);
        });
        release.follow(X, 0);
        release.sync();
        assertEquals(List.of("window.bin"), sent);
    }
}
