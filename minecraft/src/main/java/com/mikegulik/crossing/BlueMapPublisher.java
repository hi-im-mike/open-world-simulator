package com.mikegulik.crossing;

import com.google.gson.Gson;
import com.google.gson.JsonObject;
import java.io.ByteArrayOutputStream;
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
import java.util.zip.GZIPOutputStream;

/** One outbound publisher for a moving window of the BlueMap 5.16 file store. */
public final class BlueMapPublisher implements AutoCloseable {
    private static final URI ENDPOINT = URI.create("https://crossing-sync.mikegulik.com/minecraft/map/");
    private static final String MAP = "maps/crossing/";
    private static final String SETTINGS = MAP + "settings.json";
    private static final String TEXTURES = MAP + "textures.json";
    private static final Set<String> ASSETS = Set.of("assets/index-Pvo3QD2A.js", "assets/index-BgiqB2rB.css",
            "assets/Quicksand-BuVPtn-J.ttf", "assets/logo.png", "lang/en.conf");
    private static final Gson JSON = new Gson();
    private static final int MIB = 1024 * 1024;

    private final String token;
    private final HttpClient client;
    private final ScheduledExecutorService worker;
    private final Publisher publisher;

    public BlueMapPublisher(Path webRoot, String token) {
        if (token == null || !token.matches("[A-Za-z0-9_-]{32,128}"))
            throw new IllegalArgumentException("Expected a dedicated BlueMap token");
        Path root = webRoot.toAbsolutePath().normalize();
        this.token = token;
        client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(4))
                .followRedirects(HttpClient.Redirect.NEVER).build();
        worker = Executors.newSingleThreadScheduledExecutor(
                Thread.ofPlatform().daemon().name("crossing-bluemap").factory());
        publisher = new Publisher(root, this::put);
        worker.scheduleWithFixedDelay(publisher, 5, 27, TimeUnit.SECONDS);
    }

    /** Tick thread: publish one atomic coordinate pair; all I/O stays on the worker. */
    public void follow(int x, int z) {
        publisher.follow(x, z);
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

    static final class Publisher implements Runnable {
        static final int HEADER = 24 * 1024;
        private record Center(int x, int z) {}
        private volatile Center center;
        private record FileStamp(long size, java.nio.file.attribute.FileTime modified, Object inode) {}
        private final Map<String, FileStamp> stamps = new HashMap<>();
        private final Map<String, String> sent = new TreeMap<>();
        private final Map<String, byte[]> tiles = new HashMap<>();
        private final Path root;
        private final Upload upload;
        private Map<String, String> published = Map.of();
        private long lastPublished;
        private boolean failed;

        Publisher(Path root, Upload upload) {
            this.root = root;
            this.upload = upload;
        }

        void follow(int x, int z) {
            center = new Center(x, z);
        }

        @Override public void run() {
            try {
                sync();
                failed = false;
            } catch (InterruptedException stopped) {
                Thread.currentThread().interrupt();
            } catch (IOException | RuntimeException unavailable) {
                if (!failed) System.getLogger("Crossing").log(System.Logger.Level.WARNING,
                        "BlueMap sync incomplete. Check the frontier render, version, upload token and map quota.");
                failed = true;
            }
        }

        private static String digits(int coordinate) {
            String digits = Integer.toString(Math.abs(coordinate));
            return (coordinate < 0 ? "-" : "") + String.join("/", digits.split(""));
        }

        // Mirror 5.16's loadMapArea and pathFromCoords. Probe only the current window,
        // never walk the expanding world. Missing neighbours may not be rendered yet.
        private void tiles(Set<String> files, int level, int minX, int maxX, int minZ, int maxZ) {
            for (int x = minX; x <= maxX; x++) {
                for (int z = minZ; z <= maxZ; z++) {
                    String key = MAP + "tiles/" + level + "/x" + digits(x) + "/z" + digits(z)
                            + (level == 0 ? ".prbm" : ".png");
                    if (Files.exists(root.resolve(key), LinkOption.NOFOLLOW_LINKS)) files.add(key);
                }
            }
        }

        void sync() throws IOException, InterruptedException {
            Center here = center;
            if (here == null) return;
            if (!root.toRealPath().equals(root.toAbsolutePath().normalize())) throw new IOException("Linked webroot");
            var files = new TreeSet<>(ASSETS);
            files.add(SETTINGS);
            files.add(TEXTURES);
            int x = Math.floorDiv(here.x - 2, 32), z = Math.floorDiv(here.z - 2, 32);
            tiles(files, 0, x - 1, x + 1, z - 1, z + 1);
            if (files.stream().noneMatch(k -> k.endsWith(".prbm"))) throw new IOException("No 3D tiles");
            // The 160-block low-res view intersects at most 2x2 PNGs per level.
            for (int level = 1, size = 500; level <= 3; level++, size *= 5) {
                tiles(files, level, Math.floorDiv(here.x - 160, size), Math.floorDiv(here.x + 160, size),
                        Math.floorDiv(here.z - 160, size), Math.floorDiv(here.z + 160, size));
            }
            sent.keySet().retainAll(files);
            stamps.keySet().retainAll(files);
            tiles.keySet().retainAll(files);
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
                    if (key.startsWith(MAP + "tiles/")) {
                        var compressed = new ByteArrayOutputStream();
                        try (var gzip = new GZIPOutputStream(compressed)) { gzip.write(body); }
                        tiles.put(key, compressed.toByteArray());
                    } else upload.put(key, body);
                    sent.put(key, hash);
                }
                stamps.put(key, before);
            }
            // Commit only complete scans. The heartbeat distinguishes quiet terrain from a lost publisher.
            if (!sent.equals(published) || System.nanoTime() - lastPublished >= TimeUnit.MINUTES.toNanos(1)) {
                upload.put("window.bin", window());
                published = Map.copyOf(sent);
                lastPublished = System.nanoTime();
            }
        }

        // A single R2 update for the entire view, regardless of how many tiles changed.
        // Each tile has its own gzip member so the edge can serve it with one range read.
        private byte[] window() throws IOException {
            var ranges = new TreeMap<String, int[]>();
            int size = HEADER;
            for (var entry : tiles.entrySet()) {
                int length = entry.getValue().length;
                ranges.put(entry.getKey(), new int[]{size, length});
                size += length;
            }
            byte[] header = JSON.toJson(Map.of("files", sent, "ranges", ranges)).getBytes(StandardCharsets.UTF_8);
            if (header.length > HEADER || size > 4 * MIB) throw new IOException("Oversized map window");
            byte[] bytes = Arrays.copyOf(header, size);
            Arrays.fill(bytes, header.length, HEADER, (byte)' ');
            ranges.forEach((key, span) -> System.arraycopy(tiles.get(key), 0, bytes, span[0], span[1]));
            return bytes;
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
            if (!source.perspectiveView || !Arrays.equals(source.hires.tileSize, new int[]{32, 32})
                    || !Arrays.equals(source.hires.translate, new int[]{2, 2})
                    || !Arrays.equals(source.hires.scale, new double[]{1, 1})
                    || !Arrays.equals(source.lowres.tileSize, new int[]{500, 500})
                    || source.lowres.lodCount != 3 || source.lowres.lodFactor != 5)
                throw new IOException("Unexpected BlueMap geometry");
            JsonObject result = JSON.toJsonTree(source).getAsJsonObject();
            result.addProperty("name", "Frontier");
            return JSON.toJson(result).getBytes(StandardCharsets.UTF_8);
        }
    }
}
