import { Container } from "@cloudflare/containers";
import { createRemoteJWKSet, jwtVerify } from "jose";

const ORIGIN = "https://world.mikegulik.com";
const WORLD = "millbrook-atlas";

export class Atlas extends Container<Env> {
  defaultPort = 8081;
  sleepAfter = "20m";
  pingEndpoint = "viewer/live/status";
  envVars = {
    OWS_WORLD: WORLD,
    OWS_MODEL: "off",
    OWS_PUBLIC_ORIGIN: ORIGIN,
    OWS_STORAGE: "azure",
    OWS_AZURE_CONTAINER_URL: this.env.OWS_AZURE_CONTAINER_URL,
    OWS_AZURE_SAS: this.env.OWS_AZURE_SAS,
  };

  // Pin the viewer port even if a caller supplies the SDK's port override header.
  override fetch(request: Request) {
    return this.containerFetch(request, this.defaultPort);
  }

  override onError(): never {
    throw new Error("Atlas container failed");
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
    return payload.type === "app" && typeof payload.email === "string"
      && payload.email.toLowerCase() === env.OWNER_EMAIL.trim().toLowerCase();
  } catch {
    return false;
  }
}

function viewer(env: Env) {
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

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.origin !== ORIGIN || !await isOwner(request, env)) {
      return new Response("Forbidden", { status: 403 });
    }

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

    try {
      const response = await viewer(env).fetch(new Request(request, { headers, redirect: "manual" }));
      // The SDK may include internal error details in startup/proxy responses.
      if (response.status >= 500 || response.status === 429) {
        await response.body?.cancel();
        return unavailable();
      }
      const result = new Response(response.body, response);
      result.headers.set("Cache-Control", "private, no-store");
      return result;
    } catch {
      return unavailable();
    }
  },

  async scheduled(_event, env) {
    // A read renews sleepAfter (or cold-starts the same instance) without unpausing it.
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
