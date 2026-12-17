import { createRemoteJWKSet, jwtVerify } from "jose";
import { InvalidFeed, publicFeed } from "./feed.js";
import { decide, observation } from "./decide.js";
export { Crossing } from "./crossing.js";

const PUBLIC = "https://atlas.mikegulik.com";
const OWNER = "https://world.mikegulik.com";
const SYNC = "https://crossing-sync.mikegulik.com/minecraft/sync";
const DECIDE = "https://crossing-sync.mikegulik.com/minecraft/decide";
const FEED = "/minecraft/feed";
const ASSETS = new Set(["/minecraft/", "/minecraft/index.html", "/minecraft/app.js", "/minecraft/styles.css"]);
const ACTIONS = new Set(["pause", "resume", "reassign", "model-off"]);
const CSP = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'";

class RequestError extends Error {
  constructor(status) {
    super();
    this.status = status;
  }
}

async function isOwner(request, env) {
  const token = request.headers.get("Cf-Access-Jwt-Assertion");
  const issuer = env.CROSSING_ACCESS_ISSUER;
  const audience = env.CROSSING_ACCESS_AUD;
  const email = env.CROSSING_OWNER_EMAIL;
  if (!token || !audience || !email || !/^https:\/\/[a-z0-9-]+\.cloudflareaccess\.com$/.test(issuer)) {
    return false;
  }
  try {
    const keys = createRemoteJWKSet(new URL("/cdn-cgi/access/certs", issuer));
    const { payload } = await jwtVerify(token, keys, {
      algorithms: ["RS256"], issuer, audience, requiredClaims: ["exp", "email"],
    });
    return payload.email === email;
  } catch {
    return false;
  }
}

async function isPlugin(request, secret) {
  const authorization = request.headers.get("Authorization");
  if (!secret || !authorization) return false;
  const digest = text => crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  const [actual, expected] = await Promise.all([digest(authorization), digest(`Bearer ${secret}`)]);
  return crypto.subtle.timingSafeEqual(actual, expected);
}

async function readJSON(request, limit) {
  const type = request.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase();
  if (type !== "application/json") throw new RequestError(415);
  if (Number(request.headers.get("Content-Length")) > limit) throw new RequestError(413);
  if (!request.body) throw new RequestError(400);
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let text = "";
  try {
    for await (const chunk of request.body) {
      limit -= chunk.byteLength;
      if (limit < 0) throw new RequestError(413);
      text += decoder.decode(chunk, { stream: true });
    }
    return JSON.parse(text + decoder.decode());
  } catch (error) {
    if (error instanceof RequestError) throw error;
    throw new RequestError(400);
  }
}

function world(env) {
  return env.CROSSING.getByName("millbrook-crossing");
}

async function feed(env, ctx, owner) {
  // Ignore query strings and request headers: there is only one public representation.
  const cache = owner ? null : await caches.open("millbrook-crossing-feed-v1");
  const key = PUBLIC + FEED;
  const cached = await cache?.match(key);
  if (cached) return cached;
  const body = await world(env).latest();
  if (body === null) throw new RequestError(404);
  const response = new Response(body, {
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": owner ? "no-store" : "public, max-age=0, s-maxage=30",
    },
  });
  if (cache) ctx.waitUntil(cache.put(key, response.clone()));
  return response;
}

async function route(request, env, ctx) {
  const { origin, pathname, href } = new URL(request.url);
  if (href === DECIDE) {
    if (request.method !== "POST") throw new RequestError(405);
    const config = JSON.parse(env.CROSSING_HOSTED || "{}");
    if (!/^[\w-]{43}$/.test(config?.token) || !await isPlugin(request, config.token)
        || await isPlugin(request, env.CROSSING_SYNC_SECRET)) throw new RequestError(403);
    const obs = await readJSON(request, 8192);
    if (!observation(obs, config.world)) throw new RequestError(400);
    return decide(obs, config, env.CROSSING_MODEL, world(env), readJSON);
  }
  if (href === SYNC) {
    if (request.method !== "POST") throw new RequestError(405);
    if (!await isPlugin(request, env.CROSSING_SYNC_SECRET)) throw new RequestError(403);
    const snapshot = publicFeed(await readJSON(request, 128 * 1024));
    const result = await world(env).sync(JSON.stringify(snapshot));
    if (result.throttled) throw new RequestError(429);
    return Response.json({ action: result.action });
  }

  const owner = origin === OWNER;
  if (!owner && origin !== PUBLIC) throw new RequestError(404);
  if (owner && !await isOwner(request, env)) throw new RequestError(403);
  if (owner && pathname === "/minecraft/command") {
    if (request.method !== "POST") throw new RequestError(405);
    if (request.headers.get("Origin") !== OWNER || request.headers.get("X-Crossing") !== "owner") {
      throw new RequestError(403);
    }
    const command = await readJSON(request, 256);
    if (!ACTIONS.has(command?.action) || Object.keys(command).length !== 1) throw new RequestError(400);
    if (!await world(env).enqueue(command.action)) throw new RequestError(429);
    return Response.json({ queued: true }, { status: 202 });
  }
  if (request.method !== "GET" && request.method !== "HEAD") throw new RequestError(405);
  if (pathname === FEED) return feed(env, ctx, owner);
  if (!ASSETS.has(pathname)) throw new RequestError(404);

  const path = pathname === "/minecraft/" ? "/minecraft/index.html" : pathname;
  const asset = await env.ASSETS.fetch(origin + path);
  if (asset.status !== 200) throw new RequestError(404);
  return new Response(asset.body, {
    headers: {
      "Content-Type": asset.headers.get("Content-Type"),
      "Cache-Control": owner ? "no-store" : "public, max-age=30",
    },
  });
}

export default {
  async fetch(request, env, ctx) {
    let response;
    try {
      response = await route(request, env, ctx);
    } catch (error) {
      let status = 500;
      if (error instanceof RequestError) status = error.status;
      else if (error instanceof InvalidFeed) status = 400;
      else console.error(JSON.stringify({ message: "Crossing request failed" }));
      response = new Response(null, { status });
    }
    const headers = new Headers(response.headers);
    if (!headers.has("Cache-Control")) headers.set("Cache-Control", "no-store");
    headers.set("Content-Security-Policy", CSP);
    headers.set("X-Content-Type-Options", "nosniff");
    headers.set("Referrer-Policy", "no-referrer");
    return new Response(request.method === "HEAD" ? null : response.body, { status: response.status, headers });
  },
};
