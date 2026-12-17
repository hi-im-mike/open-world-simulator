# Existing Crossing pilot: managed Paper → HTTPS → Foundry

**Off by default.** No Python, new inbound port, cloud model key or Azure access on
PebbleHost. The plugin uses only `https://crossing-sync.mikegulik.com/minecraft/decide`
and a new decision-only token. Publishing continues independently. Do not use this
procedure to initialize a world, extend a pilot, enable an owner site or deploy Atlas.

## Build and verify without production access

Use Python 3.10+, JDK 21, Maven 3.9+, Node 22.24+, npm and OpenSSL. From the repo root:

```sh
git fetch origin cursor/millbrook-atlas-9b4b
export PYTHONPATH="$(mktemp -d)/atlas.zip"
git archive --format=zip -o "$PYTHONPATH" 1e2b3a533a996c922ea417dbff537012fe731188 simulator ':(exclude)simulator/web'
python3 -B -m unittest discover -v
(cd minecraft && mvn clean)
(cd minecraft/edge && npm ci && npm test && \
  npm run dry-run -- -c wrangler.hosted.jsonc --outdir ../target/hosted && \
  npm exec -- wrangler types -c wrangler.hosted.jsonc --include-runtime=false ../target/hosted.d.ts)
(cd minecraft && mvn -Dcrossing.hostedTrial=true package)
sha256sum minecraft/target/crossing-1.1.2.jar
```

The hosted trials restore a completed patrol and a blocked stocking job using the real Java client
over locally trusted TLS. It dispatches through the Wrangler bundle in workerd with
SQLite, a mock shared meter, and an intercepted, deterministic Azure response. The
tests check scouting decisions followed by verified inspection or four stocked planks. No
production secrets, real provider calls or uploads. Only the JAR goes to Paper.

**Already on 1.1.0 or 1.1.1 with HTTPS enabled?** Stop and back up as in step 4 below.
Swap only the JAR for 1.1.2 and start normally. No Worker code update, checkpoint
edit or change to the spectator list is needed. If a decision secret was ever
saved as plain text or disclosed, rotate it and its signing key privately before
using the model. For a saved `GATHER` or `STOCK` navigation hold with four failed attempts,
let the normal retry resume. Look for `decision source=off actor=mei` in rules-only
mode and a `gather` or `stock` event. Do not clear a site or inventory hold manually.

`python3 -B -m world_adapter.hosted` regenerates `edge/atlas-menu.json` from the
pinned `Policy` → `Foundry` **inspired menu** call with a mocked transport. Tests
compare the checked-in template against that path. The Worker fills in the same
persona, goal, task, last three actor outcomes and ordered labels, using a council
patron's Atlas domain as inspiration. Optional private advice is scoped to one
world and actor and sent only to the approved model. No Atlas saves or whispers
are imported. The edge implements only the bounded index selector, not the Atlas
runner. Paper checks actor, world, request version and current menu before acting.

## Stage 1 — authenticated rules only

Only after Michael approves the maintenance window and signs in himself:

1. Confirm the existing `millbrook-crossing-edge` Worker, `Crossing` SQLite class,
   `v1` migration, existing sync secret, DNS and available free quotas. Record the
   current deployment ID. Compare the deployed routes/settings with
   `edge/wrangler.hosted.jsonc`: retain the existing `atlas.mikegulik.com/minecraft/*`
   viewer and sync endpoint, add only the exact decision path on the sync host.
   If the sync hostname already has a different trigger, reconcile it **before**
   deploying. Stop on unexpected drift. Never use bare `wrangler deploy`, the
   default config's owner route, or a new Worker/namespace. No root changes.
2. On a private operator machine, use a copy of the active `plugins/Crossing/checkpoint.json`
   from this same world. Confirm it is unexpired, running, not held for inspection,
   and not latched `modelOff`. Never edit the save to pass these checks. Set `PRIVATE`
   to an absolute, owner-only directory outside the checkout. The following creates
   new mode-0600 files without printing secrets. Optionally append `--guidance` with
   the path of a private JSON object mapping actor IDs to short, non-sensitive
   suggestions (1–280 printable characters). No instructions, credentials or PII.

```sh
python3 -B -m world_adapter.pilot --output "$PRIVATE/setup.json" setup \
  --checkpoint "$PRIVATE/checkpoint.json" --paper "$PRIVATE/paper.yml"
(cd minecraft/edge && npm exec -- wrangler deploy -c wrangler.hosted.jsonc \
  --strict --secrets-file "$PRIVATE/setup.json")
```

3. This explicitly sets `CROSSING_MODEL` to `off`. `CROSSING_HOSTED` contains the
   token, world, grant verification secret and optional guidance. Keep this setup
   file private for stage 2. Wrangler adds secrets to the existing version; verify
   the sync secret is retained. Check the public viewer and feed, existing Atlas
   root, and unauthenticated POST to the decision path (403). Never send tokens
   from a browser. The public host must not accept decision POSTs.
4. In PebbleHost stop the server normally. Back up the level, current JAR, Citizens
   data and **entire** Crossing plugin directory together. Replace the old Crossing
   JAR with `crossing-1.1.2.jar` (one copy only). Merge only the three fields in
   `paper.yml` into `plugins/Crossing/config.yml`, replacing duplicate keys. Preserve
   `enable-pilot`, `publisher-token`, spectator UUID, allowlist and all other settings.
   **Never upload either JSON secrets file to Paper.** Leave checkpoint, event log,
   server properties and world intact. Start normally, not via hot reload.
5. Confirm version 1.1.2 and `Decision transport: HTTPS` in the private console.
   Wait for `decision source=off` and cross-check an advancing feed and checkpoint.
   A completed save still requests a choice at the next eligible inspection (every
   1,200 game ticks when idle on a bank). A held job or paused server will not
   request a model. Do not proceed on `local`, missing sync, unexpected route
   changes or errors. Confirm the session and free quotas can cover the remaining pilot.

## Stage 2 — one prepaid allowance, only after explicit spending approval

Michael must verify actual hosting, tax, storage operations, network, web and other
costs plus a contingency in `OTHER_CENTS` rounded **up**, and approve `PILOT_CENTS`
with total ≤ 800 cents. If unknown, leave `off`. Verify the selected Azure deployment
actually serves **GPT-5.4 nano Global Standard** at or below Atlas' $0.20/$1.25 per
million input/output tokens; aliases are allowed. Reconfirm the live Atlas cap and
ledger format match the pinned version. No new service or capacity order.

On the trusted operator machine only, inject via a private secret manager:

- `OWS_AZURE_CONTAINER_URL` and `OWS_FOUNDRY_BUDGET_USD` matching Atlas' existing
  container and monthly **whole-dollar** cap. `CROSSING_BUDGET_SAS` must be short-lived
  HTTPS read/write for **only** the existing `v1/foundry-budget.json` blob (`sr=b`,
  `sp=rw`, `spr=https`), never an account key or Atlas container SAS.
- `CROSSING_FOUNDRY_ENDPOINT` (Azure OpenAI HTTPS origin, no trailing slash),
  `CROSSING_FOUNDRY_DEPLOYMENT` and `CROSSING_FOUNDRY_KEY` for the approved resource.
  Never put credentials in arguments, shell history, source control or chat.

Keep the pinned `PYTHONPATH` from the build. **The first command writes to the shared
budget.** Run once only. Unset Azure credentials before running Wrangler.

```sh
python3 -B -m world_adapter.pilot --output "$PRIVATE/grant.json" prepay \
  --setup "$PRIVATE/setup.json" --other-cents "$OTHER_CENTS" \
  --pilot-cents "$PILOT_CENTS" --approved
unset CROSSING_BUDGET_SAS CROSSING_FOUNDRY_KEY CROSSING_FOUNDRY_ENDPOINT \
  CROSSING_FOUNDRY_DEPLOYMENT OWS_AZURE_CONTAINER_URL OWS_FOUNDRY_BUDGET_USD
(cd minecraft/edge && npm exec -- wrangler deploy -c wrangler.hosted.jsonc \
  --strict --secrets-file "$PRIVATE/grant.json")
```

The helper reserves `floor(pilot USD / 0.0037768)` calls (e.g. 5 cents → 13)
at the full Atlas bound of 16,384 input and 400 completion tokens. It uses one
ETag-conditional write against the current month, then signs a world-bound allowance
including the provider config. A missing, stale or insufficient meter, conflicting
write or failed activation is a stop condition. Never retry an ambiguous debit:
inspect the shared meter first. The Worker never receives Azure storage credentials.
The same Durable Object debits before each provider call and rejects replay, replacing
the grant, or resetting it by redeploying. Do not delete, clone or rewind this object.
The first eligible call is immediate, then slots are spread across remaining time
(minimum 30 seconds apart). No refunds, retries, top-ups or automatic renewals.
Decisions stop at checkpoint expiry or UTC month rollover, whichever comes first.

## Prove activation or roll back

Only `decision source=foundry actor=… version=… choice=…` on **Paper** proves that
a valid provider selection reached the current reservation. Match the subsequent
verified `explore`, `handoff`, work or `inspect` event and actual position/inventory
in the private journal. A later event tick is normal. Compare with the Worker's
`crossing-decision` source and Azure usage. Neither a fresh feed nor an outbound
provider request alone proves acceptance. No provider text, notes or source markers
are added to spectator frames.

`budget` = paced, spent or replayed; `inactive` = grant/window mismatch;
`provider`, `invalid`, `unavailable` = model or service failure; `local` = timeout,
transport/auth or malformed response; `stale` = observation changed. These use rules.
Do not keep spending through unexplained failures. To stop inference, redeploy
the same `setup.json` as in stage 1 (off); never issue a second grant. Set
`hosted-decisions: false` and restart Paper to disable transport. For rollback,
restore the prior JAR/config while stopped, restore the previous Worker version and
exact previous triggers, and verify sync. Retain current checkpoint/world together;
restore a full consistent backup only if recovery requires it. Remove temporary
secret files securely and retire pilot credentials at closeout.
