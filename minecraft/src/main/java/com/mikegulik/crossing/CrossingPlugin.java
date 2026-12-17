package com.mikegulik.crossing;

import static com.mikegulik.crossing.Crossing.*;
import static java.nio.file.StandardCopyOption.*;

import com.google.gson.Gson;
import java.io.*;
import java.net.URI;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.time.Duration;
import java.util.*;
import java.util.logging.Level;
import net.kyori.adventure.text.Component;
import org.bukkit.*;
import org.bukkit.event.EventHandler;
import org.bukkit.event.Listener;
import org.bukkit.event.block.BlockExplodeEvent;
import org.bukkit.event.entity.EntityExplodeEvent;
import org.bukkit.event.player.PlayerJoinEvent;
import org.bukkit.event.player.PlayerPortalEvent;
import org.bukkit.plugin.java.JavaPlugin;

public final class CrossingPlugin extends JavaPlugin implements Listener {
    private static final Gson JSON = new Gson();
    private static final URI SYNC = URI.create("https://crossing-sync.mikegulik.com/minecraft/sync");
    private record Save(UUID world, int ground, long end, State state) {}
    private record Command(String action) {}
    private Path checkpoint;
    private Set<UUID> spectators = Set.of();
    private Save save;
    private List<Persona> cast;
    private PaperSite site;
    private World world;
    private Crossing engine;
    private boolean sending;
    private HttpClient client;
    private DecisionClient decisions;
    private String token;
    private long nextSync;

    static Set<UUID> spectatorAccess(String configured, Set<UUID> allowlist) {
        String value = configured.strip();
        Set<UUID> expected = Set.of();
        if (!value.isEmpty()) {
            UUID spectator = UUID.fromString(value);
            if (!spectator.toString().equalsIgnoreCase(value)) throw new IllegalArgumentException("Invalid spectator UUID");
            expected = Set.of(spectator);
        }
        if (!expected.equals(allowlist)) {
            throw new IllegalStateException("Paper allowlist must be empty or match the single configured spectator");
        }
        return expected;
    }

    @Override public void onEnable() {
        saveDefaultConfig();
        if (!getConfig().getBoolean("enable-pilot")) {
            getLogger().info("Pilot disabled. Check the isolated server settings before enabling.");
            return;
        }
        try {
            world = getServer().getWorlds().getFirst();
            if (!getServer().getOnlineMode() || !getServer().hasWhitelist() || !getServer().isWhitelistEnforced()
                    || !world.getName().equals("crossing") || world.getSeed() != 731
                    || !getServer().getOnlinePlayers().isEmpty() || !getServer().getOperators().isEmpty()) {
                throw new IllegalStateException("Require a dedicated crossing world, online mode, enforced allowlist and no players or operators");
            }
            spectators = spectatorAccess(getConfig().getString("spectator-uuid", ""),
                    getServer().getWhitelistedPlayers().stream().map(OfflinePlayer::getUniqueId)
                            .collect(java.util.stream.Collectors.toSet()));
            try (Reader reader = new InputStreamReader(Objects.requireNonNull(getResource("cast.json")), StandardCharsets.UTF_8)) {
                cast = List.of(JSON.fromJson(reader, Persona[].class));
            }
            if (!cast.stream().map(Persona::id).toList().equals(IDS)) throw new IllegalStateException("Cast mismatch");
            checkpoint = getDataFolder().toPath().resolve("checkpoint.json");
            boolean fresh = !Files.exists(checkpoint);
            if (fresh && Files.exists(getDataFolder().toPath().resolve("events.jsonl"))) {
                throw new IllegalStateException("Restore the missing checkpoint before restarting");
            }
            save = fresh ? new Save(world.getUID(), world.getHighestBlockYAt(-5, 0),
                    System.currentTimeMillis() + Duration.ofDays(7).toMillis(), new State())
                    : JSON.fromJson(Files.readString(checkpoint), Save.class);
            if (!world.getUID().equals(save.world) || save.end <= System.currentTimeMillis()) {
                throw new IllegalStateException("Different world or pilot expired; do not reset the checkpoint");
            }
            getServer().getPluginManager().registerEvents(this, this);
            // Citizens finishes registration on the next server tick.
            getServer().getScheduler().runTaskLater(this, () -> start(fresh), 10);
        } catch (Exception error) {
            halt(error);
        }
    }

    private void start(boolean fresh) {
        try {
            site = new PaperSite(world, save.ground);
            if (fresh) site.initialize();
            world.setDifficulty(Difficulty.PEACEFUL);
            world.setGameRule(GameRules.PVP, false);
            world.setGameRule(GameRules.MOB_GRIEFING, false);
            world.setGameRule(GameRules.SPAWN_MOBS, false);
            world.setGameRule(GameRules.FIRE_SPREAD_RADIUS_AROUND_PLAYER, 0);
            world.setGameRule(GameRules.TNT_EXPLODES, false);
            world.setGameRule(GameRules.SPECTATORS_GENERATE_CHUNKS, false);
            world.setGameRule(GameRules.ALLOW_ENTERING_NETHER_USING_PORTALS, false);
            world.setGameRule(GameRules.RESPAWN_RADIUS, 0);
            world.getWorldBorder().setCenter(0, 0);
            world.getWorldBorder().setSize(256);
            for (int x = -1; x <= 1; x++) for (int z = -1; z <= 0; z++) world.addPluginChunkTicket(x, z, this);
            site.spawn(cast, save.state);
            token = getConfig().getString("publisher-token", "");
            if (!token.isBlank() && !token.matches("[a-zA-Z0-9_-]{32,128}")) {
                throw new IllegalStateException("Invalid publisher configuration");
            }
            boolean local = getConfig().getBoolean("local-decisions", false);
            boolean hosted = getConfig().getBoolean("hosted-decisions", false);
            if ((local || hosted) && !save.state.modelOff) {
                String secret = hosted ? getConfig().getString("decision-token", "")
                        : System.getenv("CROSSING_DECISION_TOKEN");
                if (local != hosted && secret != null && !secret.equals(token)
                        && secret.matches(hosted ? "[a-zA-Z0-9_-]{43}" : "[a-zA-Z0-9_-]{32,128}")) {
                    decisions = hosted ? new DecisionClient(secret) : new DecisionClient(secret, 8798);
                } else {
                    getLogger().warning("Require one decision mode and a separate valid token; local rules continue.");
                }
            }
            getLogger().info("Decision transport: " + (decisions == null ? "rules" : hosted ? "HTTPS" : "loopback"));
            engine = decisions == null ? new Crossing(site, save.state)
                    : new Crossing(site, save.state, save.world, cast, decisions::request);
            if (fresh) persist(engine.observe(JUNIPER, "start", "We found a stream beside camp."));
            if (!token.isBlank()) client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(4)).build();
            generate(0);
            getServer().getScheduler().runTaskTimer(this, this::tick, 10, 10);
        } catch (Exception error) {
            halt(error);
        }
    }

    // One chunk at a time, just the 16 x 16 chunks inside the border; never pin the entire world.
    private void generate(int index) {
        while (index < 256 && world.isChunkGenerated(index % 16 - 8, index / 16 - 8)) index++;
        if (index == 256) return;
        int next = index + 1;
        world.getChunkAtAsync(index % 16 - 8, index / 16 - 8).thenRun(() -> {
            if (isEnabled()) getServer().getScheduler().runTaskLater(this, () -> generate(next), 5);
        });
    }

    @EventHandler public void onJoin(PlayerJoinEvent event) {
        var player = event.getPlayer();
        if (player.hasMetadata("NPC")) return;
        if (!spectators.contains(player.getUniqueId())) player.kick(Component.text("Private pilot"));
        else player.setGameMode(GameMode.SPECTATOR);
    }
    @EventHandler public void onPortal(PlayerPortalEvent event) { event.setCancelled(true); }
    @EventHandler public void onExplosion(EntityExplodeEvent event) { event.setCancelled(true); }
    @EventHandler public void onExplosion(BlockExplodeEvent event) { event.setCancelled(true); }

    private void tick() {
        try {
            long now = System.currentTimeMillis();
            if (now >= save.end) {
                engine.command("pause");
                persist(null);
                getLogger().info("Seven-day pilot ended. Stop hosting and cancel renewal.");
                getServer().getPluginManager().disablePlugin(this);
                return;
            }
            Frame frame = engine.advance();
            String notice = engine.takeDecisionNotice();
            if (notice != null) getLogger().info(notice);
            if (frame != null) persist(frame);
            if (client != null && !sending && now >= nextSync) {
                nextSync = now + 30_000;
                String body = JSON.toJson(new Feed(now, now, save.state.paused, cast,
                        save.state.frames, site.surface()));
                sync(body);
            }
        } catch (Exception error) {
            halt(error);
        }
    }

    private void persist(Frame event) throws IOException {
        if (event != null && Set.of("gather", "stock", "deck", "light", "load", "deliver").contains(event.action())) {
            world.save();
        }
        Path temporary = checkpoint.resolveSibling("checkpoint.tmp");
        Files.writeString(temporary, JSON.toJson(save));
        Files.move(temporary, checkpoint, ATOMIC_MOVE, REPLACE_EXISTING);
        if (event != null) Files.writeString(checkpoint.resolveSibling("events.jsonl"),
                JSON.toJson(event) + "\n", StandardOpenOption.CREATE, StandardOpenOption.APPEND);
    }

    private void sync(String body) {
        var request = HttpRequest.newBuilder(SYNC).timeout(Duration.ofSeconds(8))
                .header("Content-Type", "application/json").header("Authorization", "Bearer " + token)
                .POST(HttpRequest.BodyPublishers.ofString(body)).build();
        sending = true;
        client.sendAsync(request, HttpResponse.BodyHandlers.ofString()).whenComplete((response, error) -> {
            if (!isEnabled()) return;
            getServer().getScheduler().runTask(this, () -> {
                sending = false;
                if (error != null || response.statusCode() != 200) {
                    getLogger().warning("Sync unavailable; local rules continue.");
                    return;
                }
                try {
                    Command received = JSON.fromJson(response.body(), Command.class);
                    if (received != null && received.action != null) {
                        engine.command(received.action);
                        persist(null);
                    }
                } catch (IOException e) {
                    halt(e);
                } catch (RuntimeException e) {
                    getLogger().warning("Invalid command response ignored.");
                }
            });
        });
    }

    private void halt(Exception error) {
        getLogger().log(Level.SEVERE, "Crossing stopped; check the dedicated world and backup.", error);
        getServer().getPluginManager().disablePlugin(this);
    }
    @Override public void onDisable() {
        if (client != null) client.shutdownNow();
        if (decisions != null) decisions.close();
        if (site != null) site.close();
        if (world != null) world.removePluginChunkTickets(this);
    }
}
