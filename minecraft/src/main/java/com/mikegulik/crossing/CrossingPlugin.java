package com.mikegulik.crossing;

import java.nio.file.Path;
import java.nio.file.Files;
import java.util.*;
import java.util.concurrent.CompletableFuture;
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
    private Set<UUID> spectators = Set.of();
    private PaperSite site;
    private World world;
    private Crossing engine;
    private DecisionClient client;
    private BlueMapPublisher publisher;
    private CompletableFuture<DecisionClient.Controls> syncing;
    private boolean receivedControls;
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
        if (!getConfig().getBoolean("enable-intelligence")) {
            getLogger().info("Survival disabled. Configure Crossing before enabling.");
            return;
        }
        try {
            world = getServer().getWorlds().getFirst();
            if (!getServer().getOnlineMode() || !getServer().hasWhitelist() || !getServer().isWhitelistEnforced()
                    || !world.getName().equals("frontier") || world.getEnvironment() != World.Environment.NORMAL
                    || world.getWorldType() == WorldType.FLAT
                    || !getServer().getOnlinePlayers().isEmpty() || !getServer().getOperators().isEmpty()) {
                throw new IllegalStateException("Require a normal frontier world, online mode, enforced allowlist and no players or operators");
            }
            spectators = spectatorAccess(getConfig().getString("spectator-uuid", ""),
                    getServer().getWhitelistedPlayers().stream().map(OfflinePlayer::getUniqueId)
                            .collect(java.util.stream.Collectors.toSet()));
            String decision = getConfig().getString("decision-token", "");
            String sync = getConfig().getString("publisher-token", "");
            String map = getConfig().getString("map-token", "");
            if (!DecisionClient.validToken(map) || map.equals(sync) || map.equals(decision)) {
                throw new IllegalStateException("Require a dedicated BlueMap token");
            }
            client = new DecisionClient(decision, sync);
            getServer().getPluginManager().registerEvents(this, this);
            // Citizens finishes registration on the next server tick.
            getServer().getScheduler().runTaskLater(this, () -> start(map), 10);
        } catch (Exception error) {
            halt(error);
        }
    }

    private void start(String map) {
        try {
            Path checkpoint = getDataFolder().toPath().resolve("survival.json");
            site = new PaperSite(world, this);
            if (Files.exists(checkpoint)) {
                activate(map, checkpoint, null);
                return;
            }
            Location origin = site.landing();
            getLogger().info("Generating the expedition landing area");
            List<CompletableFuture<Chunk>> loading = new ArrayList<>();
            for (int dx = -2; dx <= 2; dx++) for (int dz = -2; dz <= 2; dz++) {
                loading.add(world.getChunkAtAsync((origin.getBlockX() >> 4) + dx, (origin.getBlockZ() >> 4) + dz));
            }
            CompletableFuture.allOf(loading.toArray(CompletableFuture[]::new)).whenComplete((done, error) -> {
                if (isEnabled()) getServer().getScheduler().runTask(this, () -> {
                    if (error != null) halt(new IllegalStateException("Could not generate terrain", error));
                    else activate(map, checkpoint, origin);
                });
            });
        } catch (Exception error) {
            halt(error);
        }
    }

    private void activate(String map, Path checkpoint, Location origin) {
        try {
            int seconds = Crossing.periodSeconds(getConfig().get("decision-period-seconds"));
            Checkpoint state = origin != null ? new Checkpoint(world.getUID(), site.starts(origin))
                    : Checkpoint.read(checkpoint, world.getUID());
            world.setDifficulty(Difficulty.NORMAL);
            world.setGameRule(GameRules.PVP, false);
            world.setGameRule(GameRules.MOB_GRIEFING, false);
            world.setGameRule(GameRules.SPAWN_MOBS, true);
            world.setGameRule(GameRules.FIRE_SPREAD_RADIUS_AROUND_PLAYER, 0);
            world.setGameRule(GameRules.TNT_EXPLODES, false);
            world.setGameRule(GameRules.SPECTATORS_GENERATE_CHUNKS, false);
            world.setGameRule(GameRules.ALLOW_ENTERING_NETHER_USING_PORTALS, false);
            world.setGameRule(GameRules.RESPAWN_RADIUS, 0);
            site.spawn(state);
            engine = new Crossing(site, state, client, () -> state.write(checkpoint), getLogger()::info, seconds);
            state.write(checkpoint);
            getLogger().info("Frontier ready: five explorers, world=" + world.getUID() + ", decision period=" + seconds + "s");
            publisher = new BlueMapPublisher(Path.of("bluemap/web"), map);
            site.follow();
            getServer().getScheduler().runTaskTimer(this, this::tick, 40, 10);
            // BlueMap reads saved chunks. Waiting for vanilla autosave leaves moving NPCs over a blank map.
            getServer().getScheduler().runTaskTimer(this, () -> world.save(), 180, 600);
        } catch (Exception error) {
            halt(error);
        }
    }

    @EventHandler public void onJoin(PlayerJoinEvent event) {
        var player = event.getPlayer();
        if (player.hasMetadata("NPC")) return;
        if (!spectators.contains(player.getUniqueId())) player.kick(Component.text("Private world"));
        else player.setGameMode(GameMode.SPECTATOR);
    }
    @EventHandler public void onPortal(PlayerPortalEvent event) { event.setCancelled(true); }
    @EventHandler public void onExplosion(EntityExplodeEvent event) { event.setCancelled(true); }
    @EventHandler public void onExplosion(BlockExplodeEvent event) { event.setCancelled(true); }

    private void tick() {
        try {
            long now = System.currentTimeMillis();
            if (syncing != null && syncing.isDone()) {
                var controls = syncing.getNow(null);
                syncing = null;
                if (controls != null) {
                    engine.controls(controls);
                    receivedControls = true;
                } else {
                    getLogger().warning("Sync unavailable; retaining last known controls");
                }
            }
            // On restart do not race a pause that arrived while Paper was down.
            if (receivedControls) engine.tick(now);
            if (syncing == null && now >= nextSync) {
                nextSync = now + 4_000;
                var center = site.follow();
                publisher.follow(center.x(), center.z());
                syncing = client.sync(engine.feed(now)).exceptionally(error -> null);
            }
        } catch (Exception error) {
            halt(error);
        }
    }

    private void halt(Exception error) {
        engine = null; // Never overwrite a write-ahead edit after a save failure.
        getLogger().log(Level.SEVERE, "Crossing stopped; check the dedicated world and backup.", error);
        getServer().getPluginManager().disablePlugin(this);
    }
    @Override public void onDisable() {
        if (publisher != null) publisher.close();
        if (client != null) client.close();
        try {
            if (engine != null) engine.shutdown();
        } finally {
            if (site != null) site.close();
            if (world != null) world.removePluginChunkTickets(this);
        }
    }
}
