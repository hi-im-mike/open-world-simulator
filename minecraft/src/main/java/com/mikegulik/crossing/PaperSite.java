package com.mikegulik.crossing;

import static com.mikegulik.crossing.Settlement.*;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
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
    private static final Map<String, String> DISPLAY = Map.of("juniper", "Juniper Pinecone", "mei", "Mei",
            "okafor", "Mr. Okafor", "tasha", "Tasha", "norm", "Norm");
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

    public void saveWorld() { world.save(); }

    void spawn(Checkpoint state) {
        for (var resident : state.residents) {
            NPC npc = registry.createNPC(EntityType.PLAYER, DISPLAY.get(resident.id));
            npc.setProtected(true);
            npc.getNavigator().getDefaultParameters().distanceMargin(.15).range(48).avoidWater(true)
                    .destinationTeleportMargin(-1).stuckAction(null).stationaryTicks(80);
            if (!npc.spawn(feet(resident.position))) throw new IllegalStateException("Could not spawn " + resident.id);
            ((LivingEntity) npc.getEntity()).setCollidable(false);
            crew.add(npc);
        }
    }

    void close() {
        registry.deregisterAll();
        CitizensAPI.removeNamedNPCRegistry("crossing");
    }

    public Coordinates location(int actor) {
        NPC npc = crew.get(actor);
        if (!npc.isSpawned()) throw new IllegalStateException("Missing NPC");
        Location p = npc.getEntity().getLocation();
        if (!world.equals(p.getWorld())) throw new IllegalStateException("NPC outside Crossing");
        return new Coordinates(p.getX(), p.getY(), p.getZ());
    }

    public boolean standing(int actor, Pos target) {
        Coordinates p = location(actor);
        // Citizens can settle off-centre on a valid work cell. Verify support and feet height.
        return p.cell().equals(target) && cell(target, 0).getType().isSolid()
                && Math.abs(p.y() - (ground + 1)) < .1;
    }

    public void walk(int actor, Pos target) {
        var nav = crew.get(actor).getNavigator();
        if (!nav.isNavigating() && cell(target, 0).getType().isSolid()
                && cell(target, 1).isPassable() && cell(target, 2).isPassable()) {
            // Vanilla navigation can stop one cell short. Walk the final clear
            // step to its centre; never teleport or broaden the arrival check.
            if (new Settlement(this).clearStep(actor, target)) nav.setStraightLineTarget(feet(target));
            else nav.setTarget(feet(target));
        }
    }
    public void stop(int actor) {
        var nav = crew.get(actor).getNavigator();
        if (nav.isNavigating()) nav.cancelNavigation();
    }
    public boolean occupied(Pos p) {
        for (int i = 0; i < crew.size(); i++) if (location(i).cell().equals(p)) return true;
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
}
