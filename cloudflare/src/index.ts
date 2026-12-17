import { DurableObject, WorkerEntrypoint } from "cloudflare:workers";
import { createRemoteJWKSet, jwtVerify } from "jose";

const ORIGIN = "https://world.mikegulik.com";
const SPECTATORS = "https://atlas.mikegulik.com";
const WORLD = "millbrook-atlas";
const VIEWER_MODULES = new Set(["/atlas.js", "/town-text.js"]);
const PUBLIC_ASSETS = new Set([
  ...VIEWER_MODULES, "/atlas.css", "/analytics.js", "/player.js", "/terrain.js", "/globe.js", "/village3d.js", "/vendor/three.js",
]);

// Optional secret: Atlas deployments without a Paper world need no new configuration.
export class Atlas extends DurableObject<Env & { OWS_MINECRAFT_WORLD?: string }> {
  private starting?: Promise<void>;
  private ready = false;

  private async startViewer(container: Container) {
    // A running instance retains its startup image and secrets across deployments.
    const release = this.env.RELEASE.id;
    if (container.running) {
      const current = (await container.inspect())?.labels.release;
      // A viewer-only upload uses --containers-rollout none and names the
      // exact running release. Never cycle a different writer by mistake.
      if (current !== release && this.env.RELEASE.tag?.startsWith("viewer-")) {
        if (!current || this.env.RELEASE.tag !== `viewer-${current}`) throw new Error("Unexpected Atlas release");
      } else if (current !== release) {
        await container.destroy();
      }
    }
    if (!container.running) {
      container.start({
        image: container.images.base, instance: "basic", enableInternet: true,
        labels: { release },
        env: {
          OWS_WORLD: WORLD, OWS_MODEL: "foundry", OWS_PUBLIC_ORIGIN: ORIGIN, OWS_STORAGE: "azure",
          OWS_FOUNDRY_BUDGET_USD: "100",
          OWS_FOUNDRY_ENDPOINT: this.env.OWS_FOUNDRY_ENDPOINT,
          OWS_FOUNDRY_DEPLOYMENT: this.env.OWS_FOUNDRY_DEPLOYMENT,
          OWS_FOUNDRY_KEY: this.env.OWS_FOUNDRY_KEY,
          OWS_AZURE_CONTAINER_URL: this.env.OWS_AZURE_CONTAINER_URL,
          OWS_AZURE_SAS: this.env.OWS_AZURE_SAS,
          ...(this.env.OWS_MINECRAFT_WORLD?.trim() && { OWS_MINECRAFT_WORLD: this.env.OWS_MINECRAFT_WORLD.trim() }),
        },
      });
    }
    await container.setInactivityTimeout(20 * 60 * 1000);
    const viewer = container.getTcpPort(8081);
    for (let attempt = 0; attempt < 100 && container.running; attempt++) {
      try {
        const status = await viewer.fetch("http://container/live/status", { signal: AbortSignal.timeout(1000) });
        await status.body?.cancel();
        if (status.ok) return;
      } catch {
        // The process may still be restoring the save before opening the port.
      }
      await scheduler.wait(250);
    }
    throw new Error("Atlas viewer failed to start");
  }

  async fetch(request: Request) {
    const container = this.ctx.container;
    if (!container) return unavailable();
    try {
      if (!container.running || !this.ready) {
        this.starting ??= this.startViewer(container).finally(() => { this.starting = undefined; });
        await this.starting;
        this.ready = true;
      }
      const url = new URL(request.url);
      url.protocol = "http:";
      url.host = "container";
      const forwarded = new Request(url, request);
      forwarded.headers.delete("Host");
      return await container.getTcpPort(8081).fetch(forwarded);
    } catch {
      this.ready = false;
      // Never retry an ambiguous Architect command.
      return unavailable();
    }
  }
}

// Cache only rotating public signing keys, never assertions or authorization decisions.
const signingKeys = new Map<string, ReturnType<typeof createRemoteJWKSet>>();

async function isOwner(request: Request, env: Env) {
  const token = request.headers.get("Cf-Access-Jwt-Assertion");
  if (!token || !env.ACCESS_TEAM || !/^[a-z0-9-]+$/.test(env.ACCESS_TEAM)
      || !env.ACCESS_AUD?.trim() || !env.OWNER_EMAIL?.trim()) return false;

  const issuer = `https://${env.ACCESS_TEAM}.cloudflareaccess.com`;
  let keys = signingKeys.get(issuer);
  if (!keys) {
    keys = createRemoteJWKSet(new URL("/cdn-cgi/access/certs", issuer));
    signingKeys.set(issuer, keys);
  }
  try {
    const { payload } = await jwtVerify(token, keys, {
      issuer, audience: env.ACCESS_AUD, algorithms: ["RS256"], requiredClaims: ["exp"],
    });
    if (payload.type !== "app" || typeof payload.email !== "string" || !payload.email.trim()) return false;
    // Keep plus tags and dots significant: each login must be explicitly listed.
    const email = payload.email.toLowerCase();
    return env.OWNER_EMAIL.split(",").some(address => address.trim().toLowerCase() === email);
  } catch {
    return false;
  }
}

function viewer(env: Env) {
  if (!env.OWS_FOUNDRY_KEY?.trim() || !env.OWS_FOUNDRY_DEPLOYMENT?.trim() ||
      !/^https:\/\/[a-z0-9][a-z0-9-]{1,62}\.openai\.azure\.com\/?$/.test(env.OWS_FOUNDRY_ENDPOINT)) {
    throw new Error("Foundry is not configured");
  }
  if (!env.OWS_AZURE_SAS?.trim() ||
      !/^https:\/\/[a-z0-9]{3,24}\.blob\.core\.windows\.net\/[a-z0-9-]{3,63}\/?$/.test(env.OWS_AZURE_CONTAINER_URL)) {
    throw new Error("Azure storage is not configured");
  }
  return env.WORLD.getByName(WORLD);
}

function unavailable() {
  console.error(JSON.stringify({ message: "Atlas viewer unavailable" }));
  return new Response("Viewer unavailable", { status: 503 });
}

// Build a fresh GET for the public feed. Never forward the owner's /live,
// arbitrary query strings, cookies, or even a valid owner's credentials.
function spectatorRequest(url: URL): Request | null {
  if (url.pathname === "/") return new Request(`${ORIGIN}/spectator`);
  if (/^\/sites\/(?:catalog\.json|[1-9][0-9]{0,11}\.html)?$/.test(url.pathname)) {
    return new Request(ORIGIN + url.pathname);
  }
  if (url.pathname === "/spectator/live") {
    const feed = new URL("/spectator/live", ORIGIN);
    const agent = url.searchParams.get("agent");
    if (agent && /^[a-z][a-z0-9-]{0,63}$/.test(agent)) feed.searchParams.set("agent", agent);
    return new Request(feed);
  }
  if (PUBLIC_ASSETS.has(url.pathname) || /^\/meshes\/[a-f0-9]{64}\.glb$/.test(url.pathname)) {
    return new Request(ORIGIN + url.pathname);
  }
  return null;
}

async function proxy(env: Env, request: Request, cache = "private, no-store") {
  try {
    const path = new URL(request.url).pathname;
    const module = request.method === "GET" && VIEWER_MODULES.has(path);
    const response = module ? await env.VIEWER.fetch(ORIGIN + path) : await viewer(env).fetch(request);
    // Do not expose startup/proxy diagnostics to the browser.
    if (response.status >= 500 || response.status === 429) {
      await response.body?.cancel();
      return unavailable();
    }
    const result = new Response(response.body, response);
    result.headers.set("Cache-Control", response.ok && !module ? cache : "no-store");
    if (module) result.headers.set("X-Content-Type-Options", "nosniff");
    return result;
  } catch {
    return unavailable();
  }
}

// Only the Crossing service binding selects this named entrypoint. The synthetic
// hostname isn't a route, and neither credentials nor routing headers cross it.
export class Minecraft extends WorkerEntrypoint<Env> {
  async fetch(request: Request) {
    const { href, pathname } = new URL(request.url);
    if (href !== `https://minecraft.internal${pathname}` ||
        !/^\/minecraft\/(decide|outcome|command|status)$/.test(pathname)) {
      return new Response(null, { status: 404 });
    }
    const method = pathname === "/minecraft/status" ? "GET" : "POST";
    if (request.method !== method) return new Response(null, { status: 405 });

    const headers = new Headers();
    if (method === "POST") headers.set("Content-Type", "application/json");
    if (pathname === "/minecraft/command") {
      headers.set("Origin", ORIGIN);
      headers.set("X-Crossing", "owner");
    }
    // Re-establish a fixed byte length at the service boundary. Python reads
    // bounded JSON with Content-Length, not chunked transfer encoding.
    const body = method === "POST" ? await request.arrayBuffer() : undefined;
    if (body && body.byteLength > 4096) return new Response(null, { status: 413 });
    return proxy(this.env, new Request(ORIGIN + pathname, {
      method, headers, body, redirect: "manual",
    }));
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.origin === SPECTATORS) {
      if (request.method !== "GET") return new Response("Read only", { status: 405, headers: { Allow: "GET" } });
      if (url.pathname === "/admin") return Response.redirect(`${ORIGIN}/`, 302);
      const read = spectatorRequest(url);
      if (!read) return new Response("Not found", { status: 404 });
      const response = await proxy(env, read, PUBLIC_ASSETS.has(url.pathname) ? "public, max-age=300" : "no-store");
      if (url.pathname === "/" && response.ok) {
        // Only the signed-out world loads Cloudflare's automatically injected
        // beacon. The proxied site reports to /cdn-cgi/rum on this same origin.
        const csp = response.headers.get("Content-Security-Policy");
        const beacon = "https://static.cloudflareinsights.com/beacon.min.js";
        if (csp) response.headers.set("Content-Security-Policy",
          csp.replace("script-src 'self';", `script-src 'self' ${beacon} ${beacon}/;`));
      }
      return response;
    }
    if (url.origin !== ORIGIN || !await isOwner(request, env)) {
      return new Response("Forbidden", { status: 403 });
    }
    // Never fall through to Python if the more-specific Crossing route is absent.
    // BaseHTTPRequestHandler collapses multiple leading slashes.
    if (/^\/+minecraft(?:\/|$)/.test(url.pathname)) return new Response("Not found", { status: 404 });

    // Allowlist headers: no Access JWT, cookies, credentials or routing overrides.
    const headers = new Headers();
    if (request.method === "POST") {
      if (!/^\/live\/(pause|resume|hold|auto|architect)$/.test(url.pathname)
          || request.headers.get("Origin") !== ORIGIN
          || request.headers.get("X-Simulator") !== "live") {
        return new Response("Forbidden", { status: 403 });
      }
      headers.set("Origin", ORIGIN);
      headers.set("X-Simulator", "live");
      const type = request.headers.get("Content-Type");
      if (type) headers.set("Content-Type", type);
    } else if (request.method !== "GET") {
      return new Response("Method not allowed", { status: 405 });
    }

    return proxy(env, new Request(request, { headers, redirect: "manual" }));
  },

  async scheduled(_event, env) {
    // A read resets inactivity (or cold-starts the same instance) without unpausing it.
    try {
      const status = await viewer(env).fetch(`${ORIGIN}/live/status`);
      await status.body?.pipeTo(new WritableStream());
      if (status.ok) return;
    } catch {
      // Never relay SDK or storage errors into cron logs.
    }
    throw new Error("Atlas keepalive failed");
  },
} satisfies ExportedHandler<Env>;
