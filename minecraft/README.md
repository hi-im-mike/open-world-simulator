# Frontier · five explorers on one Paper server

This is a replacement for the flat pilot, **not** a second Paper instance. Paper
1.21.11, Java 21, Citizens 2.0.41 and BlueMap 5.16 stay on PebbleHost. The JAR
still identifies itself as Crossing to reuse the existing private config.

## Upgrade from Crossing 2.x

1. **New world.** Pause the old run, disable inference, drain receipts and stop
   Paper normally. Back up the entire server. Keep the old world and checkpoint
   for rollback. In the existing `server.properties`, change these lines:

   ```properties
   level-name=frontier
   level-seed=
   level-type=minecraft\:normal
   generate-structures=true
   difficulty=normal
   ```

   There must be no existing `frontier` world or `plugins/Crossing/survival.json`
   on first install. Keep the enforced spectator allowlist, online mode, no
   operators and `pause-when-empty-seconds=-1`. `gamemode=spectator` limits
   **human** visitors; the explorers use survival mode.
2. **Install.** With Paper stopped, move the old Crossing JAR outside `plugins/`
   and move the entire old `bluemap/web/maps/crossing/` render outside the
   webroot. Install `target/crossing-3.0.0.jar` in `plugins/` and replace
   [plugins/BlueMap/maps/crossing.conf](plugins/BlueMap/maps/crossing.conf).
   Keep the existing `plugins/Crossing/config.yml` and tokens, Citizens and
   [BlueMap setup](BLUEMAP.md). No paid add-ons or updater.
3. **Start.** The operator must deploy the matching Atlas and edge first;
   [cutover instructions](../world_adapter/README.md). Start Paper once. Look
   for `Frontier ready: five explorers`, then verify the new terrain and five
   markers. In [owner controls](https://world.mikegulik.com/minecraft/), resume
   with inference off, check the new `paperWorld` UUID and rules receipts,
   then enable the model. **Never run `--prepare` again.**

To roll back, pause and stop Paper, restore the matching server backup, Atlas
Minecraft checkpoint and service versions together. Preserve current usage and
spend; never rewind the budget or `_quota` ledgers.

## What to expect

The seed is random. The group looks for a walkable patch near woodland, not a
fixed scenario. Each explorer navigates through Citizens, removes actual log
blocks and samples surface stone or stone beneath shallow soil. A blocked
route is retried with a different local goal. The five carry a starter pick,
six meals and a reusable wool tent each. They spend wood to replace a worn
pick, forage wild plants for trail food, eat as exertion lowers food, pitch
individual shelters at night and reclaim them at dawn. Death loses harvested
stock. Terrain and available resources vary; they cannot swim across an ocean,
craft arbitrary items or guarantee hostile mob spawns with zero online players.
Supplies, hunger, tools and tents are plugin mechanics, not five player accounts.

Atlas selects only from offered actions at the existing pace (default five
minutes per explorer, at least 15 seconds between starts). Local rules handle
the work in between and all night decisions. A pause stops work and protects
the NPCs. Use a normal stop to save the world and `survival.json` together.
Never copy a save between UUIDs. The existing $7/month Minecraft model
allowance, shared Atlas meter and operations safeguards remain in place.

On [the map](https://atlas.mikegulik.com/minecraft/) select a figure, label or
roster entry to follow an explorer. **Show all** returns to group tracking.
Supplies and positions come from Paper. Journals are the last verified Atlas
decisions, not a stream of every reflex. They can lag by a status refresh.
Neither the browser nor Paper receives model or Azure credentials.

NOT AN OFFICIAL MINECRAFT SERVICE. NOT APPROVED BY OR ASSOCIATED WITH MOJANG OR MICROSOFT.
