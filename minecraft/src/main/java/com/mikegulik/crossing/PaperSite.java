package com.mikegulik.crossing;

import static com.mikegulik.crossing.Crossing.*;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import net.citizensnpcs.api.CitizensAPI;
import net.citizensnpcs.api.npc.NPC;
import net.citizensnpcs.api.npc.NPCRegistry;
import org.bukkit.*;
import org.bukkit.block.Block;
import org.bukkit.block.Chest;
import org.bukkit.entity.EntityType;
import org.bukkit.entity.LivingEntity;
import org.bukkit.inventory.Inventory;
import org.bukkit.inventory.ItemStack;

/** All world and Citizens calls happen on Paper's main thread. Heights are relative to the deck. */
final class PaperSite implements Site {
    private final World world;
    private final int ground;
    private final NPCRegistry registry = CitizensAPI.createInMemoryNPCRegistry("crossing");
    private final List<NPC> crew = new ArrayList<>();

    PaperSite(World world, int ground) {
        this.world = world;
        this.ground = ground;
    }

    private Block cell(Pos p, int y) { return world.getBlockAt(p.x(), ground + y, p.z()); }
    private Location feet(Pos p) { return cell(p, 1).getLocation().add(.5, 0, .5); }

    void initialize() {
        // Fail closed on existing builds and missing saves. Never carve a second time on restart.
        for (int x = -8; x <= 17; x++) for (int z = -7; z <= 7; z++) {
            Pos p = new Pos(x, z);
            if (world.getHighestBlockYAt(x, z) != ground || !block(p, 0).equals("grass_block")
                    || !block(p, -1).equals("dirt") || !block(p, -2).equals("dirt")) {
                throw new IllegalStateException("Expected a fresh default superflat crossing world");
            }
        }
        for (int x = 0; x < 10; x++) for (int z = -7; z <= 7; z++) {
            Pos p = new Pos(x, z);
            replace(p, 0, "air");
            replace(p, -1, "water");
        }
        for (int z = -2; z <= 2; z++) replace(new Pos(-7, z), 1, "oak_log");
        replace(STORE, 1, "chest");
        replace(DEPOT, 1, "chest");
        stock(STORE, Supply.LANTERN, 2);
        stock(STORE, Supply.WHEAT, 64);
        // A pair of stone-backed benches on each bank, away from work faces.
        for (int x : new int[] {-6, -5, -4, 13, 14, 15}) {
            replace(new Pos(x, 6), 1, "oak_planks");
            replace(new Pos(x, 7), 1, "cobblestone");
            replace(new Pos(x, 7), 2, "cobblestone");
        }
        world.setSpawnLocation(-4, ground + 1, 4, -90);
        world.save();
    }

    void spawn(List<Persona> cast, State state) {
        for (int i = 0; i < cast.size(); i++) {
            Pos at = START.get(i);
            if (!state.frames.isEmpty()) {
                int[] saved = state.frames.getLast().positions().get(i);
                at = new Pos(saved[0], saved[1]);
            }
            NPC npc = registry.createNPC(EntityType.PLAYER, cast.get(i).name());
            npc.setProtected(true);
            npc.getNavigator().getDefaultParameters().distanceMargin(.15)
                    .destinationTeleportMargin(-1).stuckAction(null).stationaryTicks(80);
            if (!npc.spawn(feet(at))) throw new IllegalStateException("Could not spawn " + cast.get(i).id());
            ((LivingEntity) npc.getEntity()).setCollidable(false);
            crew.add(npc);
        }
    }

    void close() {
        registry.deregisterAll();
        CitizensAPI.removeNamedNPCRegistry("crossing");
    }

    public Pos position(int actor) {
        NPC npc = crew.get(actor);
        if (!npc.isSpawned()) throw new IllegalStateException("Missing NPC");
        Location p = npc.getEntity().getLocation();
        return new Pos(p.getBlockX(), p.getBlockZ());
    }

    public boolean standing(int actor, Pos target) {
        var entity = crew.get(actor).getEntity();
        return position(actor).equals(target) && entity.isOnGround()
                && entity.getLocation().distanceSquared(feet(target)) <= .22;
    }

    public void walk(int actor, Pos target) {
        var nav = crew.get(actor).getNavigator();
        if (!nav.isNavigating() && cell(target, 0).getType().isSolid()
                && cell(target, 1).isPassable() && cell(target, 2).isPassable()) {
            nav.setTarget(feet(target));
        }
    }
    public void stop(int actor) {
        var nav = crew.get(actor).getNavigator();
        if (nav.isNavigating()) nav.cancelNavigation();
    }
    public boolean occupied(Pos p) {
        for (int i = 0; i < crew.size(); i++) if (position(i).equals(p)) return true;
        return false;
    }
    public String block(Pos p, int y) {
        return cell(p, y).getType().name().toLowerCase(Locale.ROOT);
    }
    public void replace(Pos p, int y, String material) {
        cell(p, y).setType(Material.valueOf(material.toUpperCase(Locale.ROOT)), false);
    }
    private Inventory chest(Pos p) {
        if (!(cell(p, 1).getState() instanceof Chest c)) throw new IllegalStateException("Missing chest");
        return c.getBlockInventory();
    }
    public int count(Pos p, Supply supply) {
        ItemStack item = chest(p).getItem(supply.ordinal());
        if (item == null) return 0;
        if (item.getType() != Material.valueOf(supply.name())) throw new IllegalStateException("Unexpected item");
        return item.getAmount();
    }
    public void stock(Pos p, Supply supply, int amount) {
        chest(p).setItem(supply.ordinal(), amount == 0 ? null : new ItemStack(Material.valueOf(supply.name()), amount));
    }
    List<List<Object>> surface() {
        List<List<Object>> tiles = new ArrayList<>();
        for (int x = -8; x <= 17; x++) for (int z = -7; z <= 7; z++) {
            Pos p = new Pos(x, z);
            int y = 8;
            while (y > -2 && cell(p, y).isEmpty()) y--;
            tiles.add(List.of(x, y, z, block(p, y)));
        }
        return tiles;
    }
}
