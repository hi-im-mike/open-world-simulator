# Atlas cutover to one Paper survival world

1. In the existing owner controls, pause and turn the model off. Let the old
   plugin finish reporting outstanding decisions **before** replacing it or
   updating Atlas. Cancel any obsolete private whispers. Stop and back up the
   old server and checkpoint. Do not run a second server with the same tokens.
2. Keep `OWS_MINECRAFT_WORLD` at the **original UUID**. It names the existing
   Azure checkpoint, not the replacement level. Do **not** run `--prepare`,
   create another checkpoint or reset either budget. After updating Atlas,
   [private status](https://world.mikegulik.com/minecraft/status) should show
   `paused: true`, `pending: []` and `paperWorld: null`. If decisions remain,
   use the matching previous versions to drain them before retrying.
3. Start the replacement plugin on the new random survival level, with its
   own fresh Paper UUID and the existing decision token. Use
   [Resume](https://world.mikegulik.com/minecraft/) with the model still off.
   The first valid authenticated survival observation binds `paperWorld`
   permanently. Check it matches Paper and confirm a `rules` receipt, then
   turn the model on. If the UUID differs, pause and investigate; another
   pause/resume or restart cannot change it.

Atlas drops the old scenario, receipts and actor versions. The turn counter,
whispers, per-actor inference deadlines, current monthly writes and refills,
and both existing spend ledgers survive. Minecraft still uses its $7 monthly
allowance inside the shared Atlas budget. A paced or exhausted decision falls
back to rules. Only verified successful Foundry actions count toward `verified`.
