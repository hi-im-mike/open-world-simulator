# Millbrook in the existing Paper world

Use this checklist **instead of** the old Crossing pilot or a fresh Atlas setup. This branch
supersedes [the hosted-path draft](https://github.com/hi-im-mike/open-world-simulator/pull/6):
it reuses outbound HTTPS, not the Worker prompt template, prepaid grants or shared job.
No new world, Java account, Python process on PebbleHost or paid add-on is required.

`VillageLive` reads the five live profiles, goals, memories and relationships from
`Service.village_data`. `world_adapter` offers legal Paper actions to the existing
`Foundry` selector. Verified outcomes, missions, petitions, receipts and private
whispers live in a separate UUID-scoped Azure object. Nothing from Minecraft is
written to the Atlas world, and Atlas whispers are not read. A rules fallback is
not evidence of model activity.

## Public 3D field guide

On [the map](https://atlas.mikegulik.com/minecraft/), select a figure, name or
roster entry to follow that explorer. **Show all** restores the group. The
original models use BlueMap 5.16's own Three.js scene and Paper positions, not
player skins or new NPCs. Profile copy describes the public roster and personal
goals, not private memories. The latest decision comes from Paper. The journal
shows up to four recent actions per explorer from the last 20 activity rows,
so it can lag the markers by one status refresh (about a minute).

**Supplies** is historical, not a live inventory. It shows west-store planks
after a journaled turn and east-depot wheat before a haystack or bench
decision. The edge retains that dated wheat reading after it falls outside
the 35-minute status window. If no reading has reached the edge yet, the
value is unknown, not zero. No lanterns or loose bales are inferred.

Deploy only `millbrook-crossing-edge` from `edge/` for the field guide. Its
existing authenticated refresh extracts structured event facts, never raw log
text. No new service, Paper upgrade, binding, secret or migration is needed.
Check `/minecraft/feed` after a refresh; `/minecraft/owner.js` and
`/minecraft/status` must return 404 on the public origin.

## Upgrade from Crossing 2.0.x

Deploy the updated **Atlas container** first. It accepts 2.0.x observations without
project data; neither the edge nor the private state needs changing. Stop Paper,
back up the whole server, rename the active `crossing-2.0.x.jar` to end in `.jar.disabled`,
upload only `crossing-2.1.0.jar` in `plugins/`, and start. Leave the existing config, checkpoint,
Citizens and BlueMap untouched. Check for `Decision period: 300s per explorer; 15s stagger`.

Paper waits five minutes after each explorer's reply and keeps starts at least
15 seconds apart. Previously scheduled turns keep their old deadlines once.
To change future intervals, set `decision-period-seconds` in `plugins/Crossing/config.yml`
to a whole number from 300 to 86400 and restart normally. Paper sends this value
on every decision; the Python adapter validates and enforces it independently.

## Shared projects

Paper checks the actual blocks at startup and after each saved edit. The first
unfinished entry in [`Projects.ORDER`](src/main/java/com/mikegulik/crossing/Projects.java)
is the shared priority, not a scripted assignment:

1. **Bridge** — 20 oak planks, one per deck cell. Existing planks count.
2. **Depot haystack** — four bales beside the east chest (36 wheat).
3. **Riverbank bench** — three bales facing the water (27 wheat).

If the original stack is still on the west bank, the explorers can deliver it.
Every bale costs nine wheat from the depot; all seven leave one of the original
64. No materials are generated. Missing wheat or obstructed bale sites prevent
new turns until a build or delivery becomes possible. Check `project=` in the
console and `projectAtSelection` in the owner's receipt history to see what
each explorer knew. The model still chooses from each explorer's legal actions.

When the list ends, Paper reports **Paused** in the public feed and logs
`Projects complete; explorers idle. No new decisions.` Pending receipts still
retry and the map stays live. The owner controls remain independent; toggling
Resume or restarting does not create more work or spend on errands.

## One maintenance checklist

Use a trusted operator machine and private secret manager. Do not paste credentials
in chat, tickets, shell arguments or the checkout. **Stop at any failed gate.**

1. **Before touching live services**, run [the local checks](../README.md#reproduce-locally).
   Test a detached, isolated backup of this save with the [BlueMap settings](BLUEMAP.md),
   Paper 1.21.11, Java 21 and matching Citizens, under the existing 4 GB limit. Use
   private test endpoints/data only; never point a clone at the live writer. Confirm
   no sustained tick lag or memory pressure, five active NPCs with no players,
   marker latency ≤10 seconds, changed terrain ≤120 seconds and recovery after
   restart. Keep the current protection, online mode, allowlist and spectator UUID.
   Record current Worker versions, routes and secret names. Back up the private
   Atlas save consistently per [Azure recovery](../AZURE.md#recovery-and-limits).
2. **Reconcile the budget.** Confirm the deployed Foundry alias really serves GPT-5.4
   nano Global Standard, ≤$0.20/$1.25 per million input/output tokens, and that
   other spend and any old grant are covered by the shared $100 ledger. Disable
   the old decision path before activation. Five explorers every five minutes plus
   600 council calls gives up to 43,800 calls in 30 days. At 1,200/128 tokens,
   that would be $17.52 **uncapped**. Minecraft automatically falls back to rules
   when a worst-case call cannot fit inside both $7/month and the shared $100.
   One-cent [prepayments](../AZURE.md#foundry-spending-controls) keep the 31-day
   write projection at 133,920 for turns, 600 for council and at most 3,000 for
   refills, leaving 2,480 for controls and retries.
   Allow $1/month **total** for operations: up to 140,000 Azure
   writes including reservations (~$0.70 at $0.05/10k), plus reads, transfer,
   storage, CPU, Workers, Durable Objects and R2. Check actual remaining allowances,
   including ~648,000 four-second syncs per 30 days and viewer traffic. Provider
   alerts are not hard caps. Do not enable if the remaining allowance cannot
   cover the load. Pause publishing before any overage; never auto-upgrade.
3. **PebbleHost:** stop normally. Back up level, Citizens, plugin directory,
   checkpoint, event journal and prior JAR together. Check the `world` UUID and
   pending edits against actual inventory, not a website frame. Never delete a
   checkpoint or clear a hold to get through startup.
4. **Prepare private state once.** On the operator machine use the existing
   `OWS_STORAGE=azure`, `OWS_AZURE_CONTAINER_URL` and `OWS_AZURE_SAS` environment,
   the Paper UUID and this month's already reserved pilot amount rounded **up**
   in cents (zero only if verified). From the repo root:

   ```sh
   python3 -m world_adapter.minecraft --prepare "$PAPER_UUID" --pilot-reserved-cents "$PILOT_CENTS"
   ```

   This reads the real roster (including Norm), creates `v1/minecraft/<uuid>.json`
   paused/model-off and `v1/minecraft-budget.json` conditionally. Do not rerun on
   restart or restore. Investigate any ambiguous write before proceeding.
5. **Cloudflare:** keep the existing [Atlas secrets and exact Access policy](../cloudflare/README.md#opt-in).
   Add `OWS_MINECRAFT_WORLD` to the private Atlas configuration. Create or verify
   the dedicated private `MAP_BUCKET` binding from the [edge config](edge/wrangler.jsonc);
   no public bucket URL. Configure `CROSSING_ACCESS_ISSUER`, `CROSSING_ACCESS_AUD`
   and `CROSSING_OWNER_EMAIL` for Michael. Set independent random 32-byte base64url
   secrets `CROSSING_SYNC_SECRET`, `CROSSING_DECISION_SECRET`, `CROSSING_MAP_SECRET`
   and match them to Paper's `publisher-token`, `decision-token`, `map-token`.
   Use private, protected JSON secret files outside the checkout. Deploy only the
   verified existing services, Atlas first, then the scoped edge routes:

   ```sh
   (cd cloudflare && npx wrangler deploy --secrets-file "$ATLAS_SECRETS_FILE")
   (cd minecraft/edge && npx wrangler deploy --secrets-file "$EDGE_SECRETS_FILE")
   ```

   Require the whole owner host behind Access, no bypass. Verify existing Atlas
   home, journals and turn continuity; unsigned/other-user requests must not
   control the world, and the public host must reject writes.
6. **Install and start once:** replace the old Crossing JAR with
   `minecraft/target/crossing-2.1.0.jar`; preserve its data. Apply the verified
   [BlueMap 5.16 setup](BLUEMAP.md), accepting resource terms only if agreed.
   In [Crossing's private config](src/main/resources/config.yml) retain the
   spectator UUID, set the three matching tokens and **only after the backup and
   all preflight checks** set `enable-intelligence: true`. The old `enable-pilot`
   flag has no effect. Never put Azure credentials on Paper. Start normally without
   hot reload. Verify the private console, current UUID, five positions, unchanged
   inventories and public map. No Minecraft client is needed.
7. **Accept or pause.** At [owner controls](https://world.mikegulik.com/minecraft/)
   enable the model, send a private suggestion and resume. With no players online,
   compare the [private status](https://world.mikegulik.com/minecraft/status)
   `verified` counts and `evidence` with Paper logs and [live 3D](https://atlas.mikegulik.com/minecraft/).
   Require **two successful Foundry choices for each of five IDs within 35 minutes**.
   Match options, choice, actor, decision ID, source, position and result; verify
   actual Foundry usage. Orbit and zoom, follow moving markers and see a real
   block change without reloading. Verify a blocked route changes a subsequent
   choice, a mission advances, a petition gets terms, and the whisper outcome
   is private. Toggle model-off, verify `rules`, resume and restart. Confirm no
   duplicate inventory changes, memory loss, replayed intents or reset spend.

**Rollback:** pause, switch off inference and stop Paper. Restore prior Worker
versions and routes together and the matching backed-up server/plugin set if
needed; keep the current backup for reconciliation. Never rewind either spend
meter or the Atlas world. If the limits, private boundary or live evidence fail,
ask Michael before any substitution or added cost.

NOT AN OFFICIAL MINECRAFT SERVICE. NOT APPROVED BY OR ASSOCIATED WITH MOJANG OR MICROSOFT.
