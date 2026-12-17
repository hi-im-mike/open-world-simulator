package com.mikegulik.crossing;

import com.google.gson.Gson;
import com.google.gson.JsonObject;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import java.util.regex.Pattern;

/** One outbound publisher for the bounded BlueMap 5.16 file store. Never runs on the tick thread. */
public final class BlueMapPublisher implements AutoCloseable {
    private static final URI ENDPOINT = URI.create("https://crossing-sync.mikegulik.com/minecraft/map/");
    private static final String MAP = "maps/crossing/";
    private static final String SETTINGS = MAP + "settings.json";
    private static final String TEXTURES = MAP + "textures.json";
    private static final Pattern TILE = Pattern.compile(
            "maps/crossing/tiles/([0-9])/x-?\\d(?:/\\d){0,5}/z-?\\d(?:/\\d){0,5}\\.(prbm|png)");
    private static final Set<String> ASSETS = Set.of("assets/index-Pvo3QD2A.js", "assets/index-BgiqB2rB.css",
            "assets/Quicksand-BuVPtn-J.ttf", "assets/logo.png", "lang/en.conf");
    private static final Gson JSON = new Gson();
    private static final int MIB = 1024 * 1024;
    private static final int MAX_FILES = 128;

    private final String token;
    private final HttpClient client;
    private final ScheduledExecutorService worker;

    public BlueMapPublisher(Path webRoot, String token) {
        if (token == null || !token.matches("[A-Za-z0-9_-]{32,128}"))
            throw new IllegalArgumentException("Expected a dedicated BlueMap token");
        Path root = webRoot.toAbsolutePath().normalize();
        this.token = token;
        client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(4))
                .followRedirects(HttpClient.Redirect.NEVER).build();
        worker = Executors.newSingleThreadScheduledExecutor(
                Thread.ofPlatform().daemon().name("crossing-bluemap").factory());
        worker.scheduleWithFixedDelay(new Publisher(root, this::put), 0, 10, TimeUnit.SECONDS);
    }

    private void put(String key, byte[] body) throws IOException, InterruptedException {
        // R2's quota reservation is a single shared key; pace even the initial sync and retries.
        TimeUnit.MILLISECONDS.sleep(1250);
        var request = HttpRequest.newBuilder(ENDPOINT.resolve(key))
                .timeout(Duration.ofSeconds(15)).header("Authorization", "Bearer " + token)
                .PUT(HttpRequest.BodyPublishers.ofByteArray(body)).build();
        var response = client.send(request, HttpResponse.BodyHandlers.discarding());
        if (response.statusCode() != 204) throw new IOException("Map upload rejected");
    }

    @Override public void close() {
        worker.shutdownNow();
        client.shutdownNow();
    }

    @FunctionalInterface
    interface Upload {
        void put(String key, byte[] body) throws IOException, InterruptedException;
    }

    private static boolean tile(String key) {
        var match = TILE.matcher(key);
        return match.matches() && match.group(1).equals("0") == match.group(2).equals("prbm");
    }

    static final class Publisher implements Runnable {
        private record FileStamp(long size, java.nio.file.attribute.FileTime modified, Object inode) {}
        private final Map<String, FileStamp> stamps = new HashMap<>();
        private final Map<String, String> sent = new TreeMap<>();
        private final Path root;
        private final Upload upload;
        private Map<String, String> published = Map.of();
        private long lastPublished;
        private boolean failed;

        Publisher(Path root, Upload upload) {
            this.root = root;
            this.upload = upload;
        }

        @Override public void run() {
            try {
                sync();
                failed = false;
            } catch (InterruptedException stopped) {
                Thread.currentThread().interrupt();
            } catch (IOException | RuntimeException unavailable) {
                if (!failed) System.getLogger("Crossing").log(System.Logger.Level.WARNING,
                        "BlueMap sync incomplete. Check the bounded render, version, upload token and map quota.");
                failed = true;
            }
        }

        void sync() throws IOException, InterruptedException {
            if (!root.toRealPath().equals(root.toAbsolutePath().normalize())) throw new IOException("Linked webroot");
            var files = new TreeSet<>(ASSETS);
            files.add(SETTINGS);
            files.add(TEXTURES);
            Path tiles = root.resolve(MAP + "tiles");
            if (!tiles.toRealPath().equals(tiles.toAbsolutePath().normalize())) throw new IOException("Linked tiles");
            // Files.walk does not follow links. Do not enumerate heads, live data, other maps or add-ons.
            try (var paths = Files.walk(tiles, 14)) {
                var it = paths.iterator();
                int visited = 0;
                while (it.hasNext()) {
                    String key = root.relativize(it.next()).toString().replace('\\', '/');
                    if (tile(key)) files.add(key);
                    if (++visited > 2048 || files.size() > MAX_FILES) throw new IOException("Render too large");
                }
            }
            if (files.stream().noneMatch(k -> k.endsWith(".prbm"))) throw new IOException("No 3D tiles");
            sent.keySet().retainAll(files);
            stamps.keySet().retainAll(files);
            for (String key : files) {
                if (Thread.interrupted()) throw new InterruptedException();
                Path path = root.resolve(key);
                if (!path.toRealPath().equals(path.toAbsolutePath().normalize())) throw new IOException("Linked asset");
                FileStamp before = stamp(path);
                if (before.equals(stamps.get(key))) continue;
                int limit = key.equals(TEXTURES) ? 16 * MIB : key.equals(SETTINGS) ? 8192 : 4 * MIB;
                if (before.size < 1 || before.size > limit) throw new IOException("Invalid asset size");
                byte[] body;
                try (var stream = Files.newInputStream(path, LinkOption.NOFOLLOW_LINKS)) {
                    body = stream.readNBytes((int) before.size + 1);
                }
                if (body.length != before.size || !before.equals(stamp(path))) throw new IOException("Render in progress");
                if (key.equals(SETTINGS)) body = publicSettings(body);
                String hash = digest(body);
                if (!hash.equals(sent.get(key))) {
                    upload.put(key, body);
                    sent.put(key, hash);
                }
                stamps.put(key, before);
            }
            // Commit only complete scans. The heartbeat distinguishes quiet terrain from a lost publisher.
            if (!sent.equals(published) || System.nanoTime() - lastPublished >= TimeUnit.MINUTES.toNanos(1)) {
                upload.put("changes.json", JSON.toJson(sent).getBytes(StandardCharsets.UTF_8));
                published = Map.copyOf(sent);
                lastPublished = System.nanoTime();
            }
        }

        private static FileStamp stamp(Path path) throws IOException {
            var attrs = Files.readAttributes(path, BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
            if (!attrs.isRegularFile()) throw new IOException("Not a file");
            return new FileStamp(attrs.size(), attrs.lastModifiedTime(), attrs.fileKey());
        }

        private static String digest(byte[] body) {
            try {
                return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(body));
            } catch (NoSuchAlgorithmException impossible) {
                throw new AssertionError(impossible);
            }
        }

        // Only project numeric geometry and lighting fields. Never relay a configured display
        // name, executable root settings or third-party metadata, even inside a layer.
        private record Hires(int[] tileSize, double[] scale, int[] translate) {}
        private record Lowres(int[] tileSize, int lodCount, int lodFactor) {}
        private record Settings(boolean perspectiveView, int[] startPos, double[] skyColor,
                                double[] voidColor, double skyLight, double ambientLight,
                                Hires hires, Lowres lowres) {}

        private static byte[] publicSettings(byte[] bytes) throws IOException {
            var source = JSON.fromJson(new String(bytes, StandardCharsets.UTF_8), Settings.class);
            if (!source.perspectiveView) throw new IOException("Perspective disabled");
            JsonObject result = JSON.toJsonTree(source).getAsJsonObject();
            result.addProperty("name", "Millbrook Crossing");
            return JSON.toJson(result).getBytes(StandardCharsets.UTF_8);
        }
    }
}
