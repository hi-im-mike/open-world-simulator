# Millbrook Crossing

A standalone Paper plugin and spectator site. Nothing starts with Atlas. No shared world,
API calls to Atlas, Minecraft client distribution, game-account automation or default paid inference.
For the existing managed pilot use [hosted activation](HOSTED.md), **not** the fresh
world setup or the default edge configuration below.
The embedded roster is a five-field snapshot of the public Millbrook cast at turn 4414.
Norm is the entertainer; his unset accent uses a local purple fallback. To refresh it, review
a **public** spectator export offline and run `python3 import_roster.py /path/to/export.json`.
Never commit a whole export. The plugin starts fresh journals.

## Reproduce the model-free trial

From this directory with JDK 21, Maven 3.9+ and Python 3.10+ for the loopback test,
run `mvn clean package`. The jar in
`target/crossing-1.1.1.jar` contains only the pilot. The tests run the same state machine
with a one-cell-per-step simulated walker and an in-memory site. `target/trial.json` is its
last 100 frames and final surface, **not** a live server feed. No game client or EULA
acceptance is needed for this test. Don't upload the fixture to the public site.
To inspect the headless trial without hosting, run `python3 preview.py` and open
`http://127.0.0.1:8797/minecraft/`. The timestamp is the trial time, so a stale
indicator is expected after a minute. This local server has no write paths.

The simulator assigns one task at a time. Juniper surveys ten blocks of stream, Mei turns
five marked logs into twenty planks, Tasha builds two lanes, Mr. Okafor lights the banks,
and Norm leads a delivery of 64 wheat. Every explorer must walk the deck waypoints.
Mei can stock from the clear chest approach or one supported cell short of it.
The first stock run and blocked stock retries can offer a scouting detour without
handing another explorer the gathered log.
There is no teleport recovery. After the crossing, residents make inspection walks between
camp and grove. No model or decision service is enabled by default. For the optional
[local decision adapter](../README.md), the same rules still own movement, inventories
and block edits. `model-off` is idempotent and persists across restarts. Paid inference
needs separate authorization and a reliable shared Foundry cap.

## Operator preflight — no automatic purchases or deployment

The **entire** week, including tax, hosting, web and any other charges, must stay at or
below **$8**. The planned $6 monthly PebbleHost Budget 6 GB order can default to $10
because of an optional protection upgrade. Keep standard protection and the free port,
disable paid upgrades and automatic renewal, and verify the actual final total. Confirm
custom plugins, outbound HTTPS, private save export, no idle suspension and available
Cloudflare allowances. If uncertain leave publishing off and do not start a paid service.

1. Use only a **new dedicated server**, not any existing save. Michael reviews the
   [EULA](https://www.minecraft.net/eula), [Usage Guidelines](https://www.minecraft.net/usage-guidelines)
   and host/plugin terms and handles every approval. Use Paper **1.21.11** on Java 21 and
   [Citizens 2.0.41 build 4111](https://ci.citizensnpcs.co/job/Citizens2/4111/artifact/dist/target/).
   Check compatibility on a private instance before opening the viewer. No extra user
   accounts: these are server NPCs. Never turn off online authentication.
2. While stopped, apply `server.properties.example` before the first generation of the
   `crossing` level. Preserve host networking. Disable the End in the server configuration
   and any host idle suspension. Add only Citizens and the built plugin to `plugins/`.
   The pilot is disabled by default. Start once, confirm `whitelist list` reports zero
   entries and there are no operators, then stop. Keep online mode and allowlist enforcement on.
3. For browser-only viewing, leave `spectator-uuid` blank and the allowlist empty.
   No Java player name or game login is needed. Leave the publisher token blank for local testing. Back up the
   blank level and plugin directory together. Set `enable-pilot: true`, then start. The plugin
   verifies the world identity and flat plot before carving a shallow stream around spawn.
   Do not reinitialize an existing level or delete checkpoints to bypass a startup failure.
4. Confirm the five NPCs stay active with nobody online. Spot-check the event
   log against the actual bridge and both inventories. Confirm empty-server operation,
   restart, a blocked path and detached restore before relying on unattended operation.
5. Explorers without an active job roam the banks. A blocked path retries, releases
   the job, then takes a break before trying again. A changed inventory or site blocks
   work until inspection and resume, but does not stop exploring. Owner pause stops
   everyone. A world edit is saved before its checkpoint; pending edits check the
   expected block and exact before/after inventory counts. Take private consistent backups
   while stopped: the world, plugin checkpoint and append-only event journal together.
   Never publish the plugin configuration, raw save or backup.

**Optional Java spectator:** Only if requested, allowlist one authenticated player and
set `spectator-uuid` to that player's UUID before restarting. The plugin requires an
exact match and forces spectator mode. To return to browser-only, remove the allowlist
entry and clear `spectator-uuid` together. Never disable the allowlist or online mode.

## Web boundary

The edge project deploys separately. Verify the two existing custom domains and confirm
the new paths are unused; never replace a custom domain, root route or the Atlas Worker.
The pilot uses the **trailing slash**. A direct link requires no Atlas navigation edits.

In `edge/`, use Node 22.24+ and `npm ci`, `npm test`, `npm run dry-run`.
Tests supply local signing keys; the missing-production-secrets warning is expected.
No test requires a Cloudflare login. Before any approved deployment:

1. Verify `crossing-sync.mikegulik.com` is available, with a dedicated proxied DNS record
   for the Worker route (an originless placeholder, not the game host). No wildcard DNS.
2. Bind the existing Access team's HTTPS issuer without trailing slash as `CROSSING_ACCESS_ISSUER`,
   the application's audience tag as `CROSSING_ACCESS_AUD`, and Michael's exact signed-in
   identity as `CROSSING_OWNER_EMAIL`. Never fall back to trusting an email header.
3. Use a new pilot-only random 32-byte base64url value without padding for `CROSSING_SYNC_SECRET`
   and the plugin's `publisher-token`. Enter secrets privately, never in a command argument
   or source file. With publishing still disabled, verify namespace separation and the
   new SQLite Durable Object migration. Allow at most the single pilot instance.
4. After approval and before enabling the publisher, check unsigned owner requests require
   Access, the private sync endpoint rejects anonymous POSTs, and the public feed returns
   404 before the first snapshot. Then verify owner commands end-to-end with Michael.
   Cached public reads can trail a change by up to two 30-second intervals. Commands expire
   after two minutes, with at-most-once delivery, not guaranteed acknowledgement.

- `https://atlas.mikegulik.com/minecraft/` — read-only. A first-party rotatable surface
  renderer uses just 390 sampled block columns and five NPC positions. This substitutes
  for BlueMap on the pilot: no client assets, extra game port, tile server or map add-on.
  The map is current terrain; replay shows recorded activity and markers.
- `https://world.mikegulik.com/minecraft/` — Cloudflare Access required, including every
  nested asset and command. Confirm the existing Access application covers all paths
  and only the approved owner. Verify a signed-out browser and a non-owner cannot read
  controls or write, and that the public host rejects commands.
- A dedicated HTTPS sync endpoint receives only the pilot feed. The server sends one
  snapshot per 30 seconds and receives at most one queued command in its response.
  Acknowledgement is not confirmation of execution: check the next feed. On a network
  failure the server keeps working locally. Use the game panel to stop it in an emergency.

Check that the existing Atlas homepage, dashboard and journals are unchanged before
and after any route change. Do not publish if the trust boundary, quotas or billing have
not been verified. Do not create a new paid plan. Monitor usage and stop before the
remaining allowance runs out. The plugin stops its own work after seven days; this does
**not** stop billing. At closeout stop the game server, make a private export, cancel
renewal, withdraw only the pilot routes and retire the pilot credentials. Never restore,
stop or modify the Atlas service as part of pilot recovery.

NOT AN OFFICIAL MINECRAFT SERVICE. NOT APPROVED BY OR ASSOCIATED WITH MOJANG OR MICROSOFT.
