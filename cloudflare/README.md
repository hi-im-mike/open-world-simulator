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
   covering that entire hostname, all paths. Allow only the owner's exact
   email via your identity provider. Do not add bypass policies. Copy the
   application's AUD tag and the team's `cloudflareaccess.com` subdomain.
3. Prepare the private Azure Blob container described in the simulator docs.
   Never run a second simulator against the same store. Put the following
   five string values in a protected JSON object **outside the checkout**:

   | Worker secret | Value |
   | --- | --- |
   | `ACCESS_TEAM` | Team slug only, e.g. `myteam` |
   | `ACCESS_AUD` | Application Audience (AUD) tag |
   | `OWNER_EMAIL` | One email matching the Access policy |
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
   runs preserve secrets. After SAS rotation ensure the instance restarts before
   revoking the old SAS: settings are injected at container startup.

Only the two Azure values reach Python alongside `OWS_STORAGE=azure`,
`OWS_WORLD=millbrook-atlas`, `OWS_MODEL=off` and
`OWS_PUBLIC_ORIGIN=https://world.mikegulik.com`.

## Verify and operate

- Signed out, `/` and `/live/status` should require Access, never return world
  data. A different identity must be denied. As owner, check `/live/status`
  reports `millbrook-atlas`, test pause/resume, then leave it running. `/worlds`
  should return 404. Confirm the turn advances after closing all tabs for
  longer than 20 minutes and check Cron Trigger results for failures.
- Browser requests and a five-minute cron read of `/live/status` target the
  same named instance. `sleepAfter` is 20 minutes. Cron wakes a stopped instance
  but does not resume a paused simulation. Restarts and missed triggers can
  interrupt progression; the container filesystem is ephemeral.
- Budget for continuous [Container usage](https://developers.cloudflare.com/containers/platform/pricing/)
  (provisioned memory/disk, active CPU, egress), Worker/DO requests, logs and
  Azure costs. `basic` is the starting size; keep `max_instances: 1`. For
  on-demand operation set `triggers.crons` to `[]` and redeploy; the clock
  then stops after inactivity. Pausing simulation alone does not stop billing.
- Wrangler warns about legacy scheduling. The requested `@cloudflare/containers`
  helper requires that policy. Cloudflare has [deprecated the helper](https://developers.cloudflare.com/containers/guides/migrate-to-durable-object-container-api/);
  [changing policies](https://developers.cloudflare.com/containers/guides/migrate-to-durable-object-scheduling-policy/)
  requires native lifecycle code and a replacement application, not a flag flip.
