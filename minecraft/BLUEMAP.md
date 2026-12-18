# BlueMap 5.16 · moving 3D window for Frontier

Use with the [server checklist](README.md). Do not expose BlueMap's webserver,
mount the save on the web, or upload the whole webroot. No terrain replay or substitute
renderer is provided. The public viewer requires WebGL2.

## Verify before installing

Use the [BlueMap 5.16 Paper release](https://modrinth.com/plugin/bluemap/version/Vb2ZE8bR)
for Paper 1.21.11, **not** the CLI, Fabric or Spigot artifact. The checked
[JAR](https://cdn.modrinth.com/data/swbUV1cr/versions/Vb2ZE8bR/bluemap-5.16-paper.jar)
has SHA-512
`4336174ede66d4c2f14d1830c068b7a8229afd0dd5e736526246486c1e3ff28eeed6c8044e74ddc81b5067a055a153189006389f5d3e70f434138fe7753628f2`.
Keep the JAR outside the repository. From this directory:

```sh
sha512sum "$BLUEMAP_JAR"
mvn -Dtest=BlueMapPublisherTest -Dbluemap.jar="$BLUEMAP_JAR" test
(cd edge && npm test)
```

The optional JAR test reads the embedded webapp archive and compares the five asset
hashes with the Worker pins. It doesn't start Paper or accept resource terms. Upgrades
require reviewing the pins, file layout, CSP, `BlueMap.HtmlMarker`, tile managers and
camera controls together. Don't relax the asset allowlist.

## Stage privately on a detached server

Keep Crossing disabled, omit production secrets, and prevent inbound map traffic.
Prepare configuration before starting BlueMap. Use the release's config templates or
generate them on the isolated copy with `accept-download: false`. Keep only one map,
an empty dedicated render directory and no custom resources, player skins, markers,
scripts or world add-ons.

With Paper stopped and the old publisher off:

1. Follow [server.properties.example](server.properties.example): `level-name=frontier`,
   `level-type=minecraft\:normal`, empty `level-seed=` and **no existing frontier save**
   for first generation. A blank seed does not replace an existing world. Back up the
   old world and checkpoint separately; never delete them or reuse them for Frontier.
2. Archive the **entire** old `bluemap/web/maps/crossing/` directory outside the
   webroot, including `rstate/`, settings, textures and tiles. Never merge renders.
   Repeat this step if replacing the world or changing storage, not on normal restarts.
3. Copy [plugins/BlueMap/maps/crossing.conf](plugins/BlueMap/maps/crossing.conf)
   into the same path under the server root. Remove any other map configs from
   `plugins/BlueMap/maps/` including auto-generated ones. The filename keeps the
   public ID `crossing`; the world is `frontier`. No fixed spawn or render mask.
4. For cutover, keep the old publisher stopped. Use the matching Worker before
   enabling the new publisher. It ignores legacy manifests and cached indices;
   terrain is unavailable until the first completed Frontier pass. **Never delete,
   reorder or reset R2 `_quota`**, even when starting a new world.

In `plugins/BlueMap/`, set these keys in the corresponding HOCON files:

```hocon
# core.conf
render-thread-count: 1
scan-for-mod-resources: false
metrics: false

# webserver.conf
enabled: false

# plugin.conf
update-cooldown: 15
live-player-markers: false
skin-download: false
write-players-interval: 0
write-markers-interval: 0

# webapp.conf
enabled: true
webroot: "bluemap/web"
use-cookies: false
scripts: []
styles: []

# storages/file.conf — explicitly override the default gzip suffix
storage-type: file
root: "bluemap/web/maps"
compression: none
```

Only the owner may set `accept-download: true` in `core.conf`, after confirming
Java Edition ownership, agreeing to the [EULA](https://www.minecraft.net/eula),
reviewing the [usage guidelines](https://www.minecraft.net/usage-guidelines)
and permitting BlueMap's client-resource download. Never redistribute the client JAR.
Check the render on the backup within 4 GB, including tick times and peak memory.
Use only a world approved for public viewing. The local render grows with explored
terrain; check free disk, generated textures and content. The moving window is not
a privacy mask: a coarse PNG can include terrain far beyond the crew.
If light data, licensing, privacy, available memory or quota is uncertain, stop.

After rendering, `bluemap/web/maps/crossing/` must contain `settings.json`,
`textures.json` and nonempty `tiles/0/...prbm` files. Higher LODs are PNG.
For example, tile (-13, 0) uses `tiles/0/x-1/3/z0.prbm`. A `.gz` suffix means
the wrong storage settings. Use real directories, not symlinks. Verify the generated
geometry: 32×32 hires, scale `[1,1]`, translation `[2,2]`, 500×500 lowres,
three levels with factor 5. The publisher rejects incompatible geometry.

## Outbound boundary and cost

- Use one Paper publisher. Set its `map-token` privately to an independent random
  32-byte base64url secret matching `CROSSING_MAP_SECRET`. It sends length-delimited
  HTTPS PUTs only to `https://crossing-sync.mikegulik.com/minecraft/map/…`.
  No inbound listener, public bucket, CORS, R2 credentials on Paper or client token.
  `MAP_BUCKET` must be a dedicated private R2 **Standard** bucket with no other writers.
- Atlas and Access-protected World serve the same approved terrain. Owner identity
  must be verified before *any* World route, including nested map files. The parent
  page needs `frame-src 'self'`; preserve the map's own `frame-ancestors 'self'`,
  `script-src 'self'`, `connect-src 'self'`, `font-src 'self'`, `img-src 'self' data:`
  and `style-src 'self' 'unsafe-inline'`. Do not add `unsafe-eval`, third-party origins,
  or a global `X-Frame-Options: DENY` to the map. The Worker builds the entry document,
  language list and root settings; only pinned BlueMap code can run. No `live/`,
  player heads, other dimensions, PHP, source maps, file listing or storage metadata.
- Paper passes the crew centroid to `follow(x, z)` every four seconds. After the
  first fix, a single background thread probes only a 3×3 mesh window and the PNGs
  intersecting ±160 blocks (up to 2×2 at each level). It never walks the full render.
  It waits 27 seconds between passes, compares file stamps and SHA-256, waits 1.25
  seconds per upload and republishes the current window on restart.
  Only a completed pass advances `changes.json`; an unchanged map heartbeats roughly
  every 81 seconds. Removed tiles drop out of the public index (up to 5 seconds of edge
  caching). A failed pass, including no nearby meshes, retries without advancing
  the heartbeat. A generic console warning avoids disclosing secrets.
- Paper uploads seven fixed files and a `window.bin` containing one padded
  24 KiB JSON index and individually gzipped tiles. The Worker validates index
  paths, hashes and ranges before replacing the old manifest object in one
  write. Public `changes.json` still contains only `time` and `files` keyed
  by real BlueMap paths. R2 range reads require the indexed ETag; a stale
  request gets 404 rather than the wrong mesh. Even if every scan changes,
  27 seconds between scans means at most 3,200 window uploads/day, plus
  static files, restarts and retries. No new R2 keys as explorers travel.
- The Worker conditionally reserves each write in private `_quota`: one per second,
  at most 4,000 per UTC day including heartbeats, and 128 distinct asset keys over
  the bucket's lifetime. Do not reset the ledger. At most 4 MiB per file except
  textures (16 MiB) and settings (8 KiB); the packed window also fits 4 MiB.
  One writer at the cap uses at most 248,000 successful Class A operations in
  31 days including reservations, and under 525 MiB plus metadata. Rate or quota
  rejection returns 429; do not bypass it.
- Confirm actual remaining [R2](https://developers.cloudflare.com/r2/pricing/) and
  [Workers](https://developers.cloudflare.com/workers/platform/limits/) allowances
  across the account, including reads, retries and concurrent viewers. A continuously
  visible tab requests ~21,600 feeds and ~4,320 manifests per day, plus assets,
  tile requests and, for the owner, ~7,200 status checks. Public read traffic is
  not hard-capped here. Stop before any overage; no automatic upgrade.

## Acceptance on the approved instance

1. Open `/minecraft/` on Atlas and World. All five markers should open in frame,
   with the camera targeting the crew's actual elevation, not BlueMap's sea-level
   fallback. Right-drag or twist to orbit, scroll
   or pinch to zoom. Manual framing should survive another position update;
   **Frame all explorers** restores automatic framing. Select each explorer to
   locate them. Confirm only the five
   named markers move, within 10 seconds; match source, action, result and decision
   ID with the private log. No player/marker file requests or private text on Atlas.
2. Follow the crew across tile boundaries, including negative coordinates.
   Verify arriving meshes, removal of departed paths from `changes.json`, and
   404s for retired tiles. Check that moves reuse R2 paths after the window fills.
   With no players online, time a verified Paper edit through world save, BlueMap's
   file update, the next manifest and the changed 3D mesh. It must appear within
   120 seconds **without a page reload**. Terrain sync age measures the publisher,
   not BlueMap's render queue. Check BlueMap's own console status if the file never
   changes. Browser polling is every 4 seconds for markers and 20 seconds for terrain.
   Disconnect publishing on the isolated copy: positions flag stale after 10 seconds
   and terrain after 100 seconds. Restore and verify recovery.
3. Verify unsigned and wrong-owner requests fail. Only World shows pause/resume,
   model off/on, and private per-explorer whisper, outcome and withdrawal. Verify a
   restart preserves the world and controls. If a gate fails, withdraw public access,
   stop publishing, preserve private diagnostics and follow the main rollback checklist.
