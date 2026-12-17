# Millbrook Atlas on Cloudflare

One live world on two [Worker Custom Domains](https://developers.cloudflare.com/workers/configuration/routing/custom-domains/):

- **[Spectators](https://atlas.mikegulik.com/)** can follow explorers, read journals and the
  chronicle, inspect landmarks, view public thoughts, projects, supply pages,
  inventories, moods, relationship memories, ferry crossings, surveys, settlements and prices. Share a focused
  link such as `https://atlas.mikegulik.com/?agent=mei`. Treat journal and chronicle
  text as public, including messages recorded by the simulation. Only GET is accepted.
  The Worker forwards fixed assets, generated meshes and a separate `/spectator/live`
  feed without inboxes, full command payloads, pending offers or uncharted deposits.
  The [reading room](https://atlas.mikegulik.com/sites/), its `catalog.json`
  and numbered pages include only approved editions.
- **[Owner](https://world.mikegulik.com/)** is gated by Cloudflare Access on every path.
  The public **Owner sign-in** link redirects here. Gods, Architect, private whispers, pause, resume and
  speed controls require a [verified Access assertion](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/)
  with the expected issuer, audience, expiration and exact owner email. Only same-origin
  commands are accepted, even for a signed-in owner. Review or withdraw sites at
  the [editor’s desk](https://world.mikegulik.com/?dashboard=computer).
  Private proofs and the Pages starter are served under `/computer/` on this host only.

Both hosts use the same named instance on viewer port 8081. No `workers.dev` or
preview URLs; the simulator API on 8084 stays internal.

The [public dashboard](https://atlas.mikegulik.com/?dashboard=1) uses the same
read-only feed with aggregated explorer activity over 500 world turns.
[Owner configuration](https://world.mikegulik.com/?dashboard=config) lists
rules, god roles and recipes. Adding or editing an explorer uses the protected
`/live/architect` command and the existing event journal. Profile fields are
public, and new expeditions can incur further model usage.

## Check locally

Use Node 22.24+ or 24 LTS, npm and a running Docker engine with buildx. From `cloudflare/`:

```sh
npm ci
npm run typecheck
npm test
npm run dry-run
```

`typecheck` regenerates the ignored Wrangler types. Tests run in workerd with
ephemeral signing keys and fake Access, Container and storage inputs. The dry
run builds `../Dockerfile` with the repository root as context and bundles the
Worker without deploying. None of these checks need production secrets.

## Opt in

1. Use a Workers Paid account with Containers and an active `mikegulik.com`
   Cloudflare zone. Reserve `world.mikegulik.com` and `atlas.mikegulik.com` without
   conflicting records. Custom Domains provision DNS and TLS. Require HTTPS.
2. **Before deploying**, create a Zero Trust Access self-hosted application
   covering `world.mikegulik.com`, all paths. Keep `atlas.mikegulik.com` outside
  this application. In one Allow policy, add each
   owner address separately under **Include → Emails**. List both the primary
   address and any intended `+world` alias. Do not add bypass policies. Copy the
   application's AUD tag and the team's `cloudflareaccess.com` subdomain.
3. [Initialize the private Azure save](../AZURE.md) or import an existing one.
   Deploy GPT-5.4 nano Global Standard in Microsoft Foundry with
   [structured outputs](https://learn.microsoft.com/azure/ai-foundry/openai/how-to/structured-outputs)
   enabled. Use a dedicated resource with key authentication. Configure the
   [budget alerts and spend meter](../AZURE.md#foundry-spending-controls).
   Without the meter the live world uses offline rules. The deployment name
   is the value passed to the model API.
   Never run a second simulator against the same store. Put the following
   eight string values in a protected JSON object **outside the checkout**:

   | Worker secret | Value |
   | --- | --- |
   | `ACCESS_TEAM` | Team slug only, e.g. `myteam` |
   | `ACCESS_AUD` | Application Audience (AUD) tag |
   | `OWNER_EMAIL` | Same exact addresses as Access, comma-separated, e.g. `owner+world@example.org,owner@example.org`. A single address still works. |
   | `OWS_AZURE_CONTAINER_URL` | `https://account.blob.core.windows.net/container`, no query |
   | `OWS_AZURE_SAS` | Container SAS query string, not a URL |
   | `OWS_FOUNDRY_ENDPOINT` | Azure OpenAI origin, e.g. `https://example.openai.azure.com` without a path |
   | `OWS_FOUNDRY_DEPLOYMENT` | Deployment name, e.g. `atlas-decisions` |
   | `OWS_FOUNDRY_KEY` | Inference resource key, **not** a provisioning identity's client secret |

4. Authenticate Wrangler and check the target account with `npx wrangler whoami`.
   **Live deployment** (uploads the image, creates resources and starts billing):

   ```sh
   npx wrangler deploy --secrets-file /absolute/path/to/private.json
   ```

   This [sets Worker secrets](https://developers.cloudflare.com/workers/configuration/secrets/)
   alongside code. Keep values out of command arguments, logs, browser code and
   Docker builds. Remove the temporary file securely. Subsequent `npx wrangler deploy`
   runs preserve secrets. Use a full deployment, not a percentage rollout:
   on first use a new Worker version replaces the prior instance to pick up
   its image and secrets. Confirm the new version can read and advance the
   save before revoking the old SAS.

For a **viewer-only** change to `atlas.js` or `town-text.js`, the Worker serves
those two modules from its `VIEWER` binding after checking the host and method.
The public homepage alone allows the automatic Cloudflare Insights script;
the proxied beacon reports to the same origin. The owner CSP is unchanged.

To retain the current writer, verify its running release ID first, then use
`npx wrangler deploy --containers-rollout none --tag viewer-<running-release-id> --durable-objects-code-update-mode immediate`.
The tag names the container's startup release, not necessarily the latest
viewer release. A mismatch refuses to replace the writer. Never use that
tag for storage, model, secret, image or simulator changes. Verify that the
same turn or later, active watch countdown and budget continue after upload.

Only the storage and inference settings and optional `OWS_MINECRAFT_WORLD` reach Python alongside `OWS_STORAGE=azure`,
`OWS_WORLD=millbrook-atlas`, `OWS_MODEL=foundry` and
`OWS_PUBLIC_ORIGIN=https://world.mikegulik.com`.

For turns with multiple choices, Atlas sends the current explorer's or council
member's name, role, goal, location, energy, task and labeled legal choices to
Foundry. Explorer prompts include their mood and, for peer choices, their
own trust, warmth and relationship labels. No extra calls are made for this.
The model selects an index and explorers may include a short public
in-character thought. The design and supply notice steps also call Foundry:
the model writes bounded text and picks paint and fittings, while the engine
owns recipes, deadlines, inventory, travel and effects. Only validated fields
are recorded; replay never requests inference. An invalid response or temporary outage
uses the first legal choice and records the fallback in the journal. Network
and HTTP errors impose a cooldown. Only live Atlas uses this provider.

The owner can send private advice via **Gods → Private whispers**. It is stored
in the Azure save and sent to Foundry only for the intended explorer's next
eligible decision, with output limited to a legal choice index. No generated
text from that call is published. Sending or withdrawing updates a private
revision, not the simulation clock. Withdrawal cancels pending influence; it
does not erase stored history or recall a request already sent to the model.

## Optional Minecraft connection

After approval and backup, use the same account, named Atlas instance and private
viewer port 8081. Keep the two Custom Domains and their root routes as they are.

1. Include `OWS_MINECRAFT_WORLD` (the exact Paper world UUID, not the level name)
   in Atlas's protected secrets file. Use a **full** Atlas deployment with the
   updated Python image, not a viewer-only release. The additional named Worker
   entrypoint `Minecraft` is for a [private service binding](https://developers.cloudflare.com/workers/runtime-apis/bindings/service-bindings/rpc/#named-entrypoints)
   only. Never create a DNS record or public route for `minecraft.internal`.
2. Confirm the existing Access application covers **all** `world.mikegulik.com`
   paths, with no bypass. Verify the dedicated `crossing-sync.mikegulik.com`
   hostname has a proxied, originless DNS record (not the Paper server). Require
   HTTPS. Provision a private `millbrook-crossing-map` R2 bucket, no public domain
   or `r2.dev` access. Check R2, Workers and Durable Object quotas before enabling.
3. In `../minecraft/edge/`, run `npm ci`, `npm test`, `npm run dry-run`. The edge
   Worker binds `ATLAS` to `millbrook-atlas#Minecraft`, `MAP_BUCKET` to the bucket
   above and `CROSSING` to its existing SQLite Durable Object. Its three Worker
   routes cover only `/minecraft/*` on the spectator, owner and sync hosts.
   Supply these **six edge secrets** separately from the Atlas secrets:

   | Secret | Value |
   | --- | --- |
   | `CROSSING_ACCESS_ISSUER` | `https://<ACCESS_TEAM>.cloudflareaccess.com` without trailing slash |
   | `CROSSING_ACCESS_AUD` | Owner Access application's AUD tag |
   | `CROSSING_OWNER_EMAIL` | Michael's single exact email claim, not a list |
   | `CROSSING_SYNC_SECRET` | Paper publisher token, for `POST /minecraft/sync` |
   | `CROSSING_DECISION_SECRET` | Paper decision token, for `POST /minecraft/decide` and `/minecraft/outcome` |
   | `CROSSING_MAP_SECRET` | BlueMap publisher token, for `PUT /minecraft/map/*` |

   Use three independent random 32-byte tokens encoded as unpadded base64url.
   Pass each only as an HTTPS bearer credential to the sync host. Never use
   production credentials for local tests.
4. Before enabling publishers, check both Atlas roots, unsigned owner denial,
   anonymous sync denial, spectator write denial and absence of public status.
   Only owner `POST /minecraft/command` with matching `Origin` and `X-Crossing: owner`
   writes controls. A successful command updates the edge's two cached booleans;
   sync refreshes them from Python at most once per minute. If Python is unavailable,
   sync keeps the last confirmed flags or returns 503 if none exist. Check applied
   flags on the feed, not just the command response. Whispers never enter that feed.

## Verify and operate

- Signed out on the spectator host, open an agent's journal and verify the turn
  advances. `/live` and `/replay/0` must return 404, and a POST to `/live/pause`
  must return 405. `/admin` should redirect to the owner host.
- Signed out on the owner host, `/` and `/live/status` should require Access, never return world
  data. An unlisted alias must be denied. For each listed login, check `/live/status`
  reports `millbrook-atlas`, test pause/resume, then leave it running. Verify
  a journal event says `Foundry · <deployment>` (not `Rules · Foundry ...`)
  to confirm a model decision actually committed. `/worlds`
  should return 404. Confirm the turn advances after closing all tabs for
  longer than 20 minutes and check Cron Trigger results for failures.
- Browser requests and a five-minute cron read of `/live/status` target the
  same named instance using the [Durable Object Container API](https://developers.cloudflare.com/containers/api/durable-object-container/).
  The inactivity timeout is 20 minutes. Cron wakes a stopped instance
  but does not unpause a running simulation. Restarts reset pause preferences;
  missed triggers can interrupt progression. Container files are ephemeral.
- Budget for continuous [Container usage](https://developers.cloudflare.com/containers/platform/pricing/)
  (provisioned memory/disk, active CPU, egress), Worker/DO requests, logs and
  [Azure costs](../AZURE.md#budget). `basic` is the starting size; keep
  the single fixed `getByName` key (no user-selected instances). For
  on-demand operation set `triggers.crons` to `[]` and redeploy; the clock
  then stops after inactivity. Pausing simulation alone does not stop billing.
