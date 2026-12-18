package com.mikegulik.crossing;

import static com.mikegulik.crossing.Crossing.*;
import static org.bukkit.Material.*;

import java.util.*;
import net.citizensnpcs.api.CitizensAPI;
import net.citizensnpcs.api.event.NPCDeathEvent;
import net.citizensnpcs.api.npc.NPC;
import net.citizensnpcs.api.npc.NPCRegistry;
import org.bukkit.*;
import org.bukkit.block.Biome;
import org.bukkit.block.Block;
import org.bukkit.entity.EntityType;
import org.bukkit.entity.Player;
import org.bukkit.event.EventHandler;
import org.bukkit.event.Listener;
import org.bukkit.plugin.Plugin;

/** All terrain checks, edits and Citizens calls run on the Paper thread. */
final class PaperSite implements Site, Listener {
    private static final List<String> NAMES = List.of("Juniper", "Mei", "Mr. Okafor", "Tasha", "Norm");
    private static final List<Material> CANVAS = List.of(RED_WOOL, BLUE_WOOL, GREEN_WOOL, ORANGE_WOOL, PURPLE_WOOL);
    private static final Set<Material> SOIL = Set.of(DIRT, GRASS_BLOCK, PODZOL, COARSE_DIRT, ROOTED_DIRT, MYCELIUM);
    private static final Set<Material> STONE_TYPES = Set.of(STONE, GRANITE, ANDESITE, DIORITE, DEEPSLATE, TUFF);
    private static final Set<Material> GREENS = Set.of(SHORT_GRASS, FERN, BROWN_MUSHROOM, RED_MUSHROOM, MELON);
    private static final int[][] SIDES = {{1, 0}, {-1, 0}, {0, 1}, {0, -1}};
    private final NPCRegistry registry = CitizensAPI.createInMemoryNPCRegistry("crossing");
    private final List<NPC> crew = new ArrayList<>();
    private final Set<NPC> deaths = new HashSet<>();
    private final World world;
    private final Plugin plugin;
    private final Random random = new Random();
    private final Set<ChunkPos> tickets = new HashSet<>();
    private List<Resident> residents;
    private double bearing = random.nextDouble(2 * Math.PI);
    private long nextTurn;

    PaperSite(World world, Plugin plugin) {
        this.world = world;
        this.plugin = plugin;
        plugin.getServer().getPluginManager().registerEvents(this, plugin);
    }

    private record ChunkPos(int x, int z) {}

    Pos follow() {
        int x = 0, z = 0;
        Set<ChunkPos> needed = new HashSet<>();
        for (int i = 0; i < crew.size(); i++) {
            Pos p = location(i).cell();
            x += p.x();
            z += p.z();
            for (int dx = -1; dx <= 1; dx++) for (int dz = -1; dz <= 1; dz++)
                needed.add(new ChunkPos((p.x() >> 4) + dx, (p.z() >> 4) + dz));
        }
        Pos center = new Pos(Math.floorDiv(x, crew.size()), 0, Math.floorDiv(z, crew.size()));
        // Let terrain generation and the next save lead the walkers by a couple of chunks.
        for (int dx = -3; dx <= 3; dx++) for (int dz = -3; dz <= 3; dz++)
            needed.add(new ChunkPos((center.x() >> 4) + dx, (center.z() >> 4) + dz));
        tickets.removeIf(c -> {
            if (needed.contains(c)) return false;
            world.removePluginChunkTicket(c.x, c.z, plugin);
            return true;
        });
        for (ChunkPos c : needed) {
            if (tickets.contains(c)) continue;
            if (world.isChunkLoaded(c.x, c.z)) {
                world.addPluginChunkTicket(c.x, c.z, plugin);
                tickets.add(c);
            } else world.getChunkAtAsync(c.x, c.z);
        }
        if (world.getFullTime() >= nextTurn) {
            bearing += random.nextDouble(-1.2, 1.2);
            nextTurn = world.getFullTime() + 1600;
        }
        return center;
    }

    private Block block(Pos p) { return world.getBlockAt(p.x(), p.y(), p.z()); }
    private Location feet(Pos p) { return new Location(world, p.x() + .5, p.y(), p.z() + .5); }
    private boolean clear(Pos p) {
        Block b = block(p);
        return b.isPassable() && !b.isLiquid() && switch (b.getType()) {
            case FIRE, SOUL_FIRE, SWEET_BERRY_BUSH, POWDER_SNOW -> false;
            default -> true;
        };
    }
    private boolean safe(Pos p) {
        if (p.y() <= world.getMinHeight() || p.y() >= world.getMaxHeight() - 2) return false;
        Material floor = block(p.offset(0, -1, 0)).getType();
        return floor.isOccluding() && floor != MAGMA_BLOCK && floor != CACTUS && !Tag.LOGS.isTagged(floor)
                && clear(p) && clear(p.offset(0, 1, 0));
    }
    private Pos surface(int x, int z) {
        int y = world.getHighestBlockYAt(x, z, HeightMap.MOTION_BLOCKING_NO_LEAVES) + 1;
        Pos p = new Pos(x, y, z);
        return safe(p) ? p : null;
    }

    Location landing() {
        Location spawn = world.getSpawnLocation();
        var forest = world.locateNearestBiome(spawn, 1536, 32, 64, Biome.FOREST, Biome.BIRCH_FOREST,
                Biome.TAIGA, Biome.FLOWER_FOREST, Biome.OLD_GROWTH_BIRCH_FOREST);
        return forest == null ? spawn : forest.getLocation();
    }

    // Start on the same walkable patch, not five unrelated heightmap samples across a ravine.
    List<Pos> starts(Location origin) {
        Map<Pos, Boolean> ground = new LinkedHashMap<>();
        for (int dx = -20; dx <= 20; dx++) for (int dz = -20; dz <= 20; dz++) {
            Pos p = surface(origin.getBlockX() + dx, origin.getBlockZ() + dz);
            if (p == null) continue;
            boolean tree = false;
            for (int[] side : SIDES) tree |= Tag.LOGS.isTagged(block(p.offset(side[0], 0, side[1])).getType());
            ground.put(p, tree);
        }
        List<Pos> best = List.of();
        int bestScore = 0;
        while (!ground.isEmpty()) {
            var patch = new ArrayList<Pos>();
            var queue = new ArrayDeque<Pos>();
            queue.add(ground.keySet().iterator().next());
            int trees = 0;
            while (!queue.isEmpty()) {
                Pos p = queue.remove();
                Boolean tree = ground.remove(p);
                if (tree == null) continue;
                if (tree) trees++;
                patch.add(p);
                for (int[] side : SIDES) for (int dy = -1; dy <= 1; dy++) {
                    Pos q = p.offset(side[0], dy, side[1]);
                    if (ground.containsKey(q) && (dy == 0 || clear((dy < 0 ? q : p).offset(0, 2, 0)))) queue.add(q);
                }
            }
            int score = patch.size() + trees * 12;
            if (score > bestScore && patch.size() >= IDS.size()) {
                best = patch;
                bestScore = score;
            }
        }
        if (best.isEmpty()) throw new IllegalStateException("No dry landing near spawn; move world spawn to solid land");
        Pos anchor = best.get(best.size() / 2);
        best.sort(Comparator.comparingDouble(anchor::distance));
        var group = new ArrayList<Pos>();
        for (Pos p : best) {
            if (group.stream().noneMatch(q -> q.distance(p) < 2.5)) group.add(p);
            if (group.size() == IDS.size()) return group;
        }
        return best.subList(0, IDS.size());
    }

    void spawn(Checkpoint state) {
        residents = state.residents;
        for (int i = 0; i < IDS.size(); i++) {
            NPC npc = registry.createNPC(EntityType.PLAYER, NAMES.get(i));
            npc.data().set(NPC.Metadata.RESPAWN_DELAY, -1);
            npc.setProtected(true); // Until the first authenticated control sync.
            npc.getNavigator().getDefaultParameters().distanceMargin(.4).range(40).avoidWater(true)
                    .destinationTeleportMargin(-1).stuckAction(null).stationaryTicks(50);
            crew.add(npc);
            spawnAt(i, residents.get(i).position);
        }
    }
    private void spawnAt(int i, Pos p) {
        NPC npc = crew.get(i);
        if (!safe(p)) p = refuge(p);
        ChunkPos c = new ChunkPos(p.x() >> 4, p.z() >> 4);
        if (tickets.add(c)) world.addPluginChunkTicket(c.x, c.z, plugin);
        if (!npc.spawn(feet(p))) throw new IllegalStateException("Could not spawn " + IDS.get(i));
        Player player = (Player) npc.getEntity();
        player.setGameMode(GameMode.SURVIVAL);
        player.setCollidable(false);
        player.setHealth(Math.max(1, residents.get(i).health));
        residents.get(i).position = p;
    }
    private Pos refuge(Pos p) {
        for (int radius = 0; radius <= 12; radius++) {
            for (int dx = -radius; dx <= radius; dx++) for (int dz = -radius; dz <= radius; dz++) {
                if (Math.max(Math.abs(dx), Math.abs(dz)) != radius) continue;
                Pos q = surface(p.x() + dx, p.z() + dz);
                if (q != null) return q;
            }
        }
        return starts(landing()).getFirst();
    }
    @EventHandler public void died(NPCDeathEvent event) {
        if (crew.contains(event.getNPC())) deaths.add(event.getNPC());
    }
    public void respawn(int i) {
        Resident r = residents.get(i);
        if (!deaths.remove(crew.get(i))) {
            // A chunk becoming unticked is not a death. Retain supplies and the last confirmed position.
            spawnAt(i, r.position);
            return;
        }
        r.health = 20;
        r.food = 20;
        r.wood = r.stone = 0;
        r.action = "rest";
        r.result = "success";
        r.source = "rules";
        r.decisionId = "";
        spawnAt(i, refuge(location((i + 1) % crew.size()).cell()));
    }
    public boolean alive(int i) { return crew.get(i).isSpawned() && !crew.get(i).getEntity().isDead(); }
    public void pause(int i, boolean paused) {
        NPC npc = crew.get(i);
        npc.setProtected(paused);
        if (!alive(i)) return;
        Player player = (Player) npc.getEntity();
        Resident r = residents.get(i);
        player.setFoodLevel(r.food);
        if (!paused && r.food == 0 && player.getHealth() > 1) player.damage(1);
        r.health = player.getHealth();
    }
    void close() {
        registry.deregisterAll();
        CitizensAPI.removeNamedNPCRegistry("crossing");
    }
    public Point location(int i) {
        Location p = alive(i) ? crew.get(i).getEntity().getLocation() : feet(residents.get(i).position);
        return new Point(p.getX(), p.getY(), p.getZ());
    }
    public void stop(int i) {
        var nav = crew.get(i).getNavigator();
        if (nav.isNavigating()) nav.cancelNavigation();
    }
    public boolean night() { return world.getTime() >= 12000 && world.getTime() < 23500; }
    public void walk(int i, Pos target) {
        var nav = crew.get(i).getNavigator();
        if (nav.isNavigating() || !safe(target)) return;
        Pos here = location(i).cell();
        if (here.distance(target) <= 1 && here.y() == target.y()) nav.setStraightLineTarget(feet(target));
        else nav.setTarget(feet(target));
    }
    public boolean arrived(int i, Work work) {
        Pos here = location(i).cell();
        return here.y() == work.target().y() && here.distance(work.target()) <= (work.block() == null ? 0 : 1)
                && safe(here);
    }

    private boolean reserved(Pos p) {
        for (Resident r : residents) if (r.work != null && (p.equals(r.work.block()) || p.equals(r.work.target()))) return true;
        return false;
    }
    private boolean occupied(Pos p) {
        for (int i = 0; i < crew.size(); i++) {
            Pos here = location(i).cell();
            if (here.x() == p.x() && here.z() == p.z() && Math.abs(here.y() - p.y()) <= 2) return true;
        }
        return false;
    }

    /** A one-block test pit: strip loose topsoil, take a stone sample, backfill the surface. */
    private Pos sample(Pos p) {
        for (int depth = 1; depth <= 4; depth++) {
            Pos q = p.offset(0, -depth, 0);
            Material type = block(q).getType();
            if (STONE_TYPES.contains(type)) return q;
            if (!SOIL.contains(type)) break;
        }
        return null;
    }

    public Map<String, Work> options(int i) {
        Resident r = residents.get(i);
        Pos here = location(i).cell();
        boolean dark = night();
        Map<String, Work> choices = new LinkedHashMap<>();
        if (!dark && r.food < 20 && r.meals > 0) choices.put("eat", new Work(here, null));
        Pos center = residents.getFirst().position;
        double best = Double.NEGATIVE_INFINITY;
        double nearest = Double.POSITIVE_INFINITY;
        for (int dx = -12; dx <= 12; dx++) for (int dz = -12; dz <= 12; dz++) {
            int x = here.x() + dx, z = here.z() + dz;
            if (!world.isChunkLoaded(x >> 4, z >> 4)) continue;
            Pos p = surface(x, z);
            if (p == null || Math.abs(p.y() - here.y()) > 5 || reserved(p)) continue;
            double distance = p.distance(here);
            if (dark) {
                if (distance < nearest && canopy(i, p) != null) {
                    nearest = distance;
                    choices.put("shelter", new Work(p, null));
                }
                continue;
            }
            double score = random.nextDouble(9) + dx * Math.cos(bearing) + dz * Math.sin(bearing)
                    - Math.max(0, p.distance(center) - (i == 0 ? 18 : 10)) * 3;
            if (i == 0) {
                for (Resident other : residents) score -= Math.max(0, p.distance(other.position) - 19);
            }
            if (r.result.equals("blocked")) score = random.nextDouble(7) - distance - Math.abs(here.y() - p.y());
            if (score > best && distance >= (r.result.equals("blocked") ? 1 : 3)) {
                best = score;
                choices.put("explore", new Work(p, null));
            }
            if (i != 0 && p.distance(center) > 20 || distance > 10) continue;
            if (GREENS.contains(block(p).getType())) offer(choices, "forage", here, p, p);
            for (int[] side : SIDES) {
                Pos q = p.offset(side[0], 0, side[1]);
                if (!world.isChunkLoaded(q.x() >> 4, q.z() >> 4)) continue;
                for (int dy = 0; dy <= 2; dy++) {
                    Pos log = q.offset(0, dy, 0);
                    if (Tag.LOGS.isTagged(block(log).getType())) offer(choices, "chop", here, p, log);
                }
                if (distance <= 4 && (r.pick > 0 || r.wood >= 2) && !occupied(q) && clear(q)) {
                    Pos vein = sample(q);
                    if (vein != null) offer(choices, "mine", here, p, vein);
                }
            }
        }
        if (!dark && choices.isEmpty()) choices.put("rest", new Work(here, null));
        return choices;
    }
    private void offer(Map<String, Work> choices, String key, Pos here, Pos target, Pos edit) {
        Work old = choices.get(key);
        if ((old == null || here.distance(target) < here.distance(old.target())) && !reserved(edit))
            choices.put(key, new Work(target, edit));
    }

    public boolean perform(int i, String action, Work work) {
        Resident r = residents.get(i);
        Player player = (Player) crew.get(i).getEntity();
        Pos here = location(i).cell();
        Pos edit = work.block();
        if (edit != null && (here.distance(edit) > 2 || Math.abs(here.y() - edit.y()) > 4)) return false;
        switch (action) {
            case "chop" -> {
                if (!Tag.LOGS.isTagged(block(edit).getType()) || occupied(edit)) return false;
                block(edit).setType(AIR);
                r.wood++;
            }
            case "mine" -> {
                Pos column = new Pos(edit.x(), here.y(), edit.z());
                if (occupied(column) || !edit.equals(sample(column)) || r.pick == 0 && r.wood < 2) return false;
                if (r.pick == 0) {
                    r.wood -= 2;
                    r.pick = 59;
                }
                // Remove and return only the actual overburden. Leave the void at the bottom.
                List<Material> cover = new ArrayList<>();
                for (int y = here.y() - 1; y > edit.y(); y--) {
                    Block b = world.getBlockAt(edit.x(), y, edit.z());
                    cover.add(b.getType());
                    b.setType(AIR, false);
                }
                block(edit).setType(AIR, false);
                for (int k = cover.size() - 1; k >= 0; k--)
                    world.getBlockAt(edit.x(), here.y() - k - 1, edit.z()).setType(cover.get(k), false);
                r.pick--;
                r.stone++;
            }
            case "forage" -> {
                if (!GREENS.contains(block(edit).getType())) return false;
                block(edit).setType(AIR);
                r.meals++;
            }
            case "eat" -> {
                if (r.meals <= 0 || r.food >= 20) return false;
                r.meals--;
                r.food = Math.min(20, r.food + 5);
                player.setFoodLevel(r.food);
                player.setHealth(Math.min(20, player.getHealth() + 2));
                player.getWorld().playSound(player.getLocation(), Sound.ENTITY_GENERIC_EAT, 1, 1);
            }
            case "shelter" -> {
                List<Pos> tent = canopy(i, here);
                if (tent == null || !night()) return false;
                r.tent = tent;
                for (Pos p : tent) block(p).setType(CANVAS.get(i), false);
            }
            case "explore", "rest" -> { return true; }
            default -> { return false; }
        }
        player.swingMainHand();
        return true;
    }

    private List<Pos> canopy(int i, Pos p) {
        List<Pos> tent = new ArrayList<>();
        for (int j = 0; j < crew.size(); j++) {
            if (j != i && location(j).cell().distance(p) < 2.5) return null;
        }
        for (int[] side : SIDES) for (int dy = 0; dy <= 1; dy++) {
            Pos wall = p.offset(side[0], dy, side[1]);
            if (block(wall).getType().isOccluding()) continue;
            if (!block(wall).getType().isAir()) return null;
            tent.add(wall);
        }
        Pos roof = p.offset(0, 2, 0);
        if (!block(roof).getType().isAir()) return null;
        tent.add(roof);
        return tent;
    }
    public void pack(int i) {
        Resident r = residents.get(i);
        for (Pos p : r.tent) if (block(p).getType() == CANVAS.get(i)) block(p).setType(AIR, false);
        r.tent.clear();
    }
}
