# Private Millbrook Atlas on Cloudflare

Optional hosting for **one owner, one world**. Cloudflare Access protects
`https://world.mikegulik.com`. The Worker also [verifies the Access assertion](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/)
against the team's rotating keys, issuer, application audience, expiration and
owner email. No spectator access, `workers.dev` or preview URLs. Only viewer
port 8081 is proxied, including same-origin controls; the API on 8084 stays internal.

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
   Cloudflare zone. Reserve `world.mikegulik.com` without a conflicting record
   (especially a CNAME). The [Worker Custom Domain](https://developers.cloudflare.com/workers/configuration/routing/custom-domains/)
   provisions DNS and TLS. Require HTTPS.
2. **Before deploying**, create a Zero Trust Access self-hosted application
   covering that entire hostname, all paths. In one Allow policy, add each
   owner address separately under **Include → Emails**. List both the primary
   address and any intended `+world` alias. Do not add bypass policies. Copy the
   application's AUD tag and the team's `cloudflareaccess.com` subdomain.
3. [Initialize the private Azure save](../AZURE.md) or import an existing one.
   Never run a second simulator against the same store. Put the following
   five string values in a protected JSON object **outside the checkout**:

   | Worker secret | Value |
   | --- | --- |
   | `ACCESS_TEAM` | Team slug only, e.g. `myteam` |
   | `ACCESS_AUD` | Application Audience (AUD) tag |
   | `OWNER_EMAIL` | Same exact addresses as Access, comma-separated, e.g. `owner+world@example.org,owner@example.org`. A single address still works. |
   | `OWS_AZURE_CONTAINER_URL` | `https://account.blob.core.windows.net/container`, no query |
   | `OWS_AZURE_SAS` | Container SAS query string, not a URL |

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

Only the two Azure values reach Python alongside `OWS_STORAGE=azure`,
`OWS_WORLD=millbrook-atlas`, `OWS_MODEL=off` and
`OWS_PUBLIC_ORIGIN=https://world.mikegulik.com`.

## Verify and operate

- Signed out, `/` and `/live/status` should require Access, never return world
  data. An unlisted alias must be denied. For each listed login, check `/live/status`
  reports `millbrook-atlas`, test pause/resume, then leave it running. `/worlds`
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
