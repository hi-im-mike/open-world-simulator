import { createRemoteJWKSet, jwtVerify } from "jose";
import { ids, InvalidFeed, publicFeed, publicJournal } from "./feed.js";
import { mapRequest } from "./map.js";
export { Crossing } from "./crossing.js";

const PUBLIC = "https://atlas.mikegulik.com";
const OWNER = "https://world.mikegulik.com";
const SYNC = "https://crossing-sync.mikegulik.com";
const FEED = "/minecraft/feed";
const STATUS = "/minecraft/status";
const COMMAND = "/minecraft/command";
const ASSETS = new Set(["/minecraft/", "/minecraft/index.html", "/minecraft/app.js",
  "/minecraft/camera.js", "/minecraft/avatars.js", "/minecraft/explorers.js", "/minecraft/styles.css"]);
const ACTIONS = new Set(["pause", "resume", "model-on", "model-off"]);
const CSP = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; frame-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'";
const signingKeys = new Map();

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
  if (!token || !audience?.trim() || !email?.trim() || !/^https:\/\/[a-z0-9-]+\.cloudflareaccess\.com$/.test(issuer)) {
    return false;
  }
  try {
    let keys = signingKeys.get(issuer);
    if (!keys) {
      keys = createRemoteJWKSet(new URL("/cdn-cgi/access/certs", issuer));
      signingKeys.set(issuer, keys);
    }
    const { payload } = await jwtVerify(token, keys, {
      algorithms: ["RS256"], issuer, audience, requiredClaims: ["exp", "email"],
    });
    return payload.type === "app" && payload.email === email;
  } catch {
    return false;
  }
}

async function isPlugin(request, secret) {
  const authorization = request.headers.get("Authorization");
  if (!secret?.trim() || !authorization) return false;
  const digest = text => crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  const [actual, expected] = await Promise.all([digest(authorization), digest(`Bearer ${secret}`)]);
  return crypto.subtle.timingSafeEqual(actual, expected);
}

async function readJSONText(request, limit) {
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
    return text + decoder.decode();
  } catch (error) {
    if (error instanceof RequestError) throw error;
    throw new RequestError(400);
  }
}

async function readJSON(request, limit) {
  const text = await readJSONText(request, limit);
  try {
    return JSON.parse(text);
  } catch {
    throw new RequestError(400);
  }
}

function world(env) {
  // Do not inherit a previous world's markers, journal or desired flags.
  return env.CROSSING.getByName("survival-v1");
}

async function atlas(env, path, body) {
  const request = new Request("https://minecraft.internal" + path, {
    method: body === undefined ? "GET" : "POST", redirect: "manual",
    headers: body === undefined ? {} : { "Content-Type": "application/json" }, body,
  });
  try {
    const response = await env.ATLAS.fetch(request);
    const expected = response.status === 200 || (response.status >= 400 && response.status < 500);
    if (expected && response.headers.get("Content-Type")?.split(";")[0] === "application/json") {
      return new Response(response.body, {
        status: response.status, headers: { "Content-Type": "application/json" },
      });
    }
    await response.body?.cancel();
  } catch {
    // Never retry an ambiguous decision, outcome or command.
  }
  throw new RequestError(503);
}

async function controls(response) {
  const state = await readJSON(response, 128 * 1024).catch(() => null);
  if (typeof state?.paused !== "boolean" || typeof state.modelOff !== "boolean") throw new RequestError(502);
  // Private status is never forwarded to the public viewer.
  return state;
}

function validCommand(command) {
  if (ACTIONS.has(command?.action)) return Object.keys(command).length === 1;
  if (!ids.includes(command?.actor)) return false;
  if (command.action === "whisper") {
    return Object.keys(command).length === 4 && typeof command.voice === "string" && typeof command.message === "string";
  }
  return command.action === "cancel_whisper" && Object.keys(command).length === 3 && Number.isSafeInteger(command.id);
}

async function sync(env, snapshot) {
  const crossing = world(env);
  const { desired, refresh, error } = await crossing.sync(snapshot);
  if (error) throw new RequestError(error);
  if (refresh) {
    try {
      const response = await atlas(env, STATUS);
      if (!response.ok) throw new RequestError(503);
      const { paused, modelOff, activity } = await controls(response);
      return Response.json(await crossing.remember({ paused, modelOff }, refresh, publicJournal(activity)));
    } catch {
      // Keep the last confirmed flags through a transient outage, never invent defaults.
      console.warn(JSON.stringify({ message: "Crossing status refresh failed" }));
    }
  }
  if (!desired) throw new RequestError(503);
  return Response.json(desired);
}

async function feed(env, ctx, owner) {
  // Ignore query strings and request headers: there is only one public representation.
  const cache = owner ? null : await caches.open("survival-feed-v1");
  const key = PUBLIC + FEED;
  const cached = await cache?.match(key);
  if (cached) return cached;
  const body = await world(env).latest();
  if (body === null) throw new RequestError(404);
  const response = Response.json(body, {
    headers: {
      "Cache-Control": owner ? "no-store" : "public, max-age=0, s-maxage=2",
    },
  });
  if (cache) ctx.waitUntil(cache.put(key, response.clone()));
  return response;
}

async function route(request, env, ctx) {
  const { origin, pathname, href } = new URL(request.url);
  const owner = origin === OWNER;
  const browserOrigin = request.headers.get("Origin");
  if (!owner && origin !== PUBLIC && origin !== SYNC) throw new RequestError(404);
  if (owner && ((browserOrigin !== null && browserOrigin !== OWNER) || !await isOwner(request, env))) {
    throw new RequestError(403);
  }
  const read = request.method === "GET" || request.method === "HEAD";
  if (pathname.startsWith("/minecraft/map/")) {
    if (origin !== SYNC && !read) throw new RequestError(405);
    return mapRequest(request, env, ctx);
  }
  if (origin === SYNC) {
    if (href !== SYNC + pathname || !/^\/minecraft\/(sync|decide|outcome)$/.test(pathname)) throw new RequestError(404);
    if (request.method !== "POST") throw new RequestError(405);
    if (pathname !== "/minecraft/sync") {
      if (!await isPlugin(request, env.CROSSING_DECISION_SECRET)) throw new RequestError(403);
      // Python validates the original integer precision and duplicate fields.
      return atlas(env, pathname, await readJSONText(request, 4096));
    }
    if (!await isPlugin(request, env.CROSSING_SYNC_SECRET)) throw new RequestError(403);
    return sync(env, publicFeed(await readJSON(request, 8192)));
  }

  if (owner && (pathname === COMMAND || pathname === STATUS)) {
    if (request.method !== (pathname === COMMAND ? "POST" : "GET")) throw new RequestError(405);
    let body;
    if (pathname === COMMAND) {
      if (browserOrigin !== OWNER || request.headers.get("X-Crossing") !== "owner") throw new RequestError(403);
      const command = await readJSON(request, 4096);
      if (!validCommand(command)) throw new RequestError(400);
      body = JSON.stringify(command);
    }
    const response = await atlas(env, pathname, body);
    if (!response.ok) return response;
    const state = await controls(response);
    if (pathname === COMMAND) await world(env).remember({ paused: state.paused, modelOff: state.modelOff });
    return Response.json(state);
  }
  if (!read) throw new RequestError(405);
  if (pathname === FEED) return feed(env, ctx, owner);
  if (!ASSETS.has(pathname) && !(owner && pathname === "/minecraft/owner.js")) throw new RequestError(404);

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
    if (!headers.has("Cache-Control") || new URL(request.url).origin !== PUBLIC) headers.set("Cache-Control", "no-store");
    if (!headers.has("Content-Security-Policy")) headers.set("Content-Security-Policy", CSP);
    headers.set("X-Content-Type-Options", "nosniff");
    headers.set("Referrer-Policy", "no-referrer");
    return new Response(request.method === "HEAD" ? null : response.body, { status: response.status, headers });
  },
};
