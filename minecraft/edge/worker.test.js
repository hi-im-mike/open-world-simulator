import { env } from "cloudflare:workers";
import {
  createExecutionContext, evictDurableObject, runInDurableObject, waitOnExecutionContext,
} from "cloudflare:test";
import { exportJWK, generateKeyPair, SignJWT } from "jose";
import { afterEach, beforeAll, beforeEach, expect, test, vi } from "vitest";
import { InvalidFeed, publicFeed } from "./feed.js";
import worker from "./worker.js";

const atlas = "https://atlas.mikegulik.com/minecraft/";
const world = "https://world.mikegulik.com/minecraft/";
const privateBase = "https://crossing-sync.mikegulik.com/minecraft/";
const sync = privateBase + "sync";
const internal = "https://minecraft.internal/minecraft/";
const issuer = "https://test-team.cloudflareaccess.com";
const email = "owner@example.invalid";
const audience = "crossing-test";
const secret = crypto.randomUUID();
const decisionSecret = crypto.randomUUID();
const plugin = { Authorization: `Bearer ${secret}` };
const decision = { Authorization: `Bearer ${decisionSecret}` };
const upstream = vi.fn();
const desired = { paused: true, modelOff: true };
const state = { ...desired, whispers: { mei: { message: "private advice" } }, evidence: { mei: ["private receipt"] } };
const bindings = {
  ASSETS: env.ASSETS,
  CROSSING: env.CROSSING,
  ATLAS: { fetch: upstream },
  CROSSING_ACCESS_ISSUER: issuer,
  CROSSING_ACCESS_AUD: audience,
  CROSSING_OWNER_EMAIL: email,
  CROSSING_SYNC_SECRET: secret,
  CROSSING_DECISION_SECRET: decisionSecret,
  CROSSING_MAP_SECRET: crypto.randomUUID(),
};
const owner = { Origin: new URL(world).origin, "X-Crossing": "owner" };
let keys, jwk;

function signed(claims = {}, key = keys.privateKey) {
  return new SignJWT({ iss: issuer, email, type: "app", aud: [audience], exp: Math.floor(Date.now() / 1000) + 300, ...claims })
    .setProtectedHeader({ alg: "RS256", kid: "local" }).sign(key);
}

beforeAll(async () => {
  keys = await generateKeyPair("RS256");
  jwk = { ...await exportJWK(keys.publicKey), kid: "local", alg: "RS256" };
  owner["Cf-Access-Jwt-Assertion"] = await signed();
});

beforeEach(() => {
  vi.clearAllMocks();
  upstream.mockImplementation(() => Response.json(state));
  vi.stubGlobal("fetch", async url => {
    if (String(url) !== `${issuer}/cdn-cgi/access/certs`) throw new Error("Unexpected network request");
    return Response.json({ keys: [jwk] });
  });
});

afterEach(async () => {
  vi.unstubAllGlobals();
  await runInDurableObject(stub(), (_, ctx) => ctx.storage.deleteAll());
  await (await caches.open("survival-feed-v1")).delete(atlas + "feed");
});

async function request(url, init = {}, config = bindings) {
  const ctx = createExecutionContext();
  const response = await worker.fetch(new Request(url, init), config, ctx);
  await waitOnExecutionContext(ctx);
  return response;
}

function post(url, headers, value) {
  return request(url, {
    method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(value),
  });
}

function fixture() {
  return {
    time: Date.now(), paused: false, modelOff: false,
    actors: ["juniper", "mei", "okafor", "tasha", "norm"].map(id => ({
      id, x: 12345.5, y: 112, z: -8765, action: "explore", source: "foundry", decisionId: `${id}:1`, result: "success",
      food: 20, wood: 0, stone: 12,
    })),
  };
}

test("serves only the allowlisted assets, protects all owner reads, and handles HEAD", async () => {
  for (const path of ["", "index.html", "app.js", "camera.js", "avatars.js", "explorers.js", "styles.css"]) {
    const asset = await request(atlas + path);
    expect(asset.status, path).toBe(200);
    expect(asset.headers.get("Content-Security-Policy")).toContain("script-src 'self'; style-src 'self' 'unsafe-inline'");
    expect(asset.headers.get("Content-Security-Policy")).toContain("frame-src 'self'");
    expect((await request(world + path)).status).toBe(403);
    const head = await request(world + path, { method: "HEAD", headers: owner });
    expect(head.status).toBe(200);
    expect(head.headers.get("Cache-Control")).toBe("no-store");
    expect(await head.text()).toBe("");
  }
  expect((await request(atlas + "owner.js")).status).toBe(404);
  expect((await request(world + "owner.js")).status).toBe(403);
  expect((await request(world + "owner.js", { headers: owner })).status).toBe(200);
  expect((await request(atlas + "feed")).status).toBe(404);
  expect((await request(world + "feed")).status).toBe(403);
  for (const url of [atlas + "other.js", atlas + "../", sync + "/feed", atlas.replace("https:", "http:"), atlas.replace("atlas", "other")]) {
    expect((await request(url)).status).toBe(404);
  }
});

test("requires a valid signature, issuer, audience, expiration and exact owner identity", async () => {
  const other = await generateKeyPair("RS256");
  const invalid = [
    "invalid", await signed({}, other.privateKey), await signed({ email: email.toUpperCase() }),
    await signed({ type: "org" }), await signed({ type: undefined }),
    await signed({ aud: ["other"] }), await signed({ iss: issuer + ".invalid" }),
    await signed({ exp: 1 }), await signed({ exp: undefined }), await signed({ nbf: 9e9 }),
  ];
  for (const token of invalid) {
    const headers = { ...owner, "Cf-Access-Jwt-Assertion": token, "Cf-Access-Authenticated-User-Email": email };
    expect((await post(world + "command", headers, { action: "pause" })).status).toBe(403);
    expect((await request(world + "status", { headers })).status).toBe(403);
  }
  expect((await request(world, { headers: owner }, { ...bindings, CROSSING_OWNER_EMAIL: "" })).status).toBe(403);
  expect(upstream).not.toHaveBeenCalled();
});

test("separates plugin, public and owner capabilities and bounds JSON requests", async () => {
  for (const base of [atlas, world]) {
    expect((await post(base + "sync", { ...owner, ...plugin }, fixture())).status).toBe(405);
  }
  expect((await post(atlas + "command", owner, { action: "resume" })).status).toBe(405);
  expect((await request(sync)).status).toBe(405);
  for (const headers of [owner, {}, decision, { Authorization: "Bearer wrong" }]) {
    expect((await post(sync, headers, fixture())).status).toBe(403);
  }
  for (const headers of [plugin, { ...owner, Origin: new URL(atlas).origin }, { ...owner, Origin: "" }, { ...owner, "X-Crossing": "" }]) {
    expect((await post(world + "command", headers, { action: "resume" })).status).toBe(403);
  }
  for (const bad of [null, { action: "console" }, { action: "pause", extra: true }, { action: "reassign" },
      { action: "whisper", actor: "human", voice: "direct", message: "secret" },
      { action: "cancel_whisper", actor: "mei", id: 1.5 }]) {
    expect((await post(world + "command", owner, bad)).status).toBe(400);
  }
  expect((await post(sync, { ...plugin, "Content-Type": "text/plain" }, fixture())).status).toBe(415);
  expect((await post(sync, plugin, "x".repeat(131072))).status).toBe(413);
  expect((await request(atlas + "status", { headers: owner })).status).toBe(404);
  expect((await request(privateBase + "status", { headers: decision })).status).toBe(404);
  expect((await post(privateBase + "command", decision, { action: "pause" })).status).toBe(404);
  expect((await request(world + "status", { headers: { ...owner, Origin: "https://other.example" } })).status).toBe(403);
  expect((await post(world + "status", owner, {})).status).toBe(405);
  expect(upstream).not.toHaveBeenCalled();
});

test("accepts five distinct markers in any order, including an explorer awaiting a choice", () => {
  const data = fixture();
  data.actors.reverse();
  Object.assign(data.actors[0], { action: "waiting", source: "waiting", decisionId: "", result: "waiting" });
  Object.assign(data.actors[1], { action: "forage", source: "rules", result: "pending" });
  Object.assign(data.actors[2], { action: "eat", source: "rules", decisionId: "", food: 0 });
  expect(publicFeed(data)).toEqual(data);
});

test("allows only survival action names and intact nonnegative supplies", () => {
  const data = fixture();
  const marker = data.actors[0];
  for (const action of ["explore", "chop", "mine", "forage", "eat", "shelter", "rest", "waiting"]) {
    marker.action = action;
    expect(publicFeed(data)).toEqual(data);
  }
  for (const key of ["food", "wood", "stone"]) {
    const original = marker[key];
    for (const value of [null, undefined, "7", -1, .5, Number.MAX_SAFE_INTEGER + 1, ...(key === "food" ? [21] : [])]) {
      marker[key] = value;
      expect(() => publicFeed(data)).toThrow(InvalidFeed);
    }
    marker[key] = original;
  }
  for (const action of ["petition", "survey", "gather", "stock", "build", "light", "deliver"]) {
    marker.action = action;
    expect(() => publicFeed(data)).toThrow(InvalidFeed);
  }
});

test("rejects malformed, out-of-bounds and duplicate feed data", () => {
  for (const change of [
    f => f.time = "now", f => f.time = -1, f => f.paused = 0, f => f.modelOff = "false",
    f => f.actors.pop(), f => f.actors[0] = f.actors[1], f => f.actors[0].id = "player",
    f => f.actors[0].x = NaN, f => f.actors[0].y = "1", f => f.actors[0].z = 1e20,
    f => f.actors[0].action = "walk", f => f.actors[0].source = "prompt", f => f.actors[0].result = "private",
    f => f.actors[0].decisionId = "norm:1", f => f.actors[0].decisionId = "juniper:0",
    f => f.actors[0].decisionId = "juniper:1:private",
  ]) {
    const data = fixture();
    change(data);
    expect(() => publicFeed(data)).toThrow(InvalidFeed);
  }
});

const stub = () => env.CROSSING.getByName("survival-v1");
const advance = (refresh = false) => runInDurableObject(stub(), (_, ctx) => {
  const { kv } = ctx.storage;
  kv.put("markers", { ...kv.get("markers"), received: 0 });
  if (refresh) kv.put("controls", { ...kv.get("controls"), next: 0 });
});

test("a new world never reads the prior scenario's cached snapshots or controls", async () => {
  const legacy = env.CROSSING.getByName("millbrook-crossing");
  const cache = await caches.open("millbrook-crossing-feed-v2");
  try {
    await legacy.sync(fixture());
    await legacy.remember({ paused: false, modelOff: false });
    await cache.put(atlas + "feed", Response.json({ depot: { wheat: 10 } },
      { headers: { "Cache-Control": "max-age=60" } }));
    expect((await request(atlas + "feed")).status).toBe(404);
    expect((await request(world + "feed", { headers: owner })).status).toBe(404);
    expect(await (await post(sync, plugin, fixture())).json()).toEqual(desired);
    expect(upstream).toHaveBeenCalledTimes(1);
  } finally {
    await cache.delete(atlas + "feed");
    await runInDurableObject(legacy, (_, ctx) => ctx.storage.deleteAll());
  }
});

test("persists only the projected snapshot, with a canonical public cache and fresh private reads", async () => {
  const data = fixture();
  const raw = structuredClone(data);
  raw.players = raw.actors[0].notes = "not public";
  expect((await post(sync, plugin, {})).status).toBe(400);
  expect(await (await post(sync, plugin, raw)).json()).toEqual(desired);
  expect((await post(sync, plugin, raw)).status).toBe(429);
  await evictDurableObject(stub());
  const first = await request(atlas + "feed");
  expect(first.headers.get("Cache-Control")).toContain("s-maxage=2");
  expect(await first.json()).toEqual(data);
  await advance();
  expect((await post(sync, plugin, { ...data, time: data.time - 1 })).status).toBe(409);
  const next = { ...data, paused: true };
  expect(await (await post(sync, plugin, next)).json()).toEqual(desired);
  expect(upstream).toHaveBeenCalledTimes(1);
  expect(upstream.mock.calls[0][0].url).toBe(internal + "status");
  expect(await (await request(atlas + "feed?cache-bust")).json()).toEqual(data);
  const latest = await request(world + "feed", { headers: owner });
  expect(latest.headers.get("Cache-Control")).toBe("no-store");
  expect(await latest.json()).toEqual(next);
  expect((await request(atlas + "feed", { method: "HEAD" })).body).toBeNull();
});

test("forwards only authenticated decision and outcome bodies, never cookies or bearer tokens", async () => {
  const observation = { world: crypto.randomUUID(), actor: "mei", version: 1, x: -1, z: 5, stock: 2 };
  const outcome = { ...observation, choice: "rest", decisionId: "mei:1", source: "rules", result: "success" };
  const survival = { y: -38, food: 18, wood: 2, stone: 7, night: true };
  const decide = { ...observation, choices: ["rest", "shelter"], periodSeconds: 300, survival };
  for (const [path, input] of [["decide", decide], ["outcome", outcome]]) {
    const url = privateBase + path;
    for (const base of [world, atlas]) {
      expect((await post(base + path, { ...owner, ...decision }, input)).status).toBe(405);
    }
    for (const headers of [plugin, owner, {}, { Authorization: "Bearer wrong" }]) {
      expect((await post(url, headers, input)).status).toBe(403);
    }
    expect((await request(url, { headers: decision })).status).toBe(405);
    expect((await post(url + "?debug", decision, input)).status).toBe(404);
    expect((await post(url, decision, "x".repeat(4096))).status).toBe(413);
    const result = { decisionId: "mei:1" };
    upstream.mockReturnValueOnce(Response.json(result, { headers: { "Set-Cookie": "private" } }));
    const response = await post(url, { ...owner, ...decision, Cookie: "private", "cf-container-target-port": "8084" }, input);
    expect(await response.json()).toEqual(result);
    expect(response.headers.has("Set-Cookie")).toBe(false);
    expect(response.headers.get("Cache-Control")).toBe("no-store");
    const [forwarded] = upstream.mock.lastCall;
    expect(forwarded.method).toBe("POST");
    expect(forwarded.url).toBe(internal + path);
    expect(Object.fromEntries(forwarded.headers)).toEqual({ "content-type": "application/json" });
    expect(await forwarded.json()).toEqual(input);
  }
  expect(upstream).toHaveBeenCalledTimes(2);
});

test("only the owner sees whispers; successful commands immediately update just the desired flags", async () => {
  const status = await request(world + "status", { headers: owner });
  expect(await status.json()).toEqual(state);
  expect(status.headers.get("Cache-Control")).toBe("no-store");
  expect(upstream.mock.lastCall[0].method).toBe("GET");
  expect(upstream.mock.lastCall[0].url).toBe(internal + "status");
  for (const command of [
    { action: "pause" }, { action: "resume" }, { action: "model-on" }, { action: "model-off" },
    { action: "whisper", actor: "mei", voice: "Gaia", message: "private advice" },
    { action: "cancel_whisper", actor: "mei", id: 1 },
  ]) {
    const response = await post(world + "command", owner, command);
    expect(response.headers.get("Cache-Control")).toBe("no-store");
    expect(await response.json()).toEqual(state);
    const [sent] = upstream.mock.lastCall;
    expect(sent.method).toBe("POST");
    expect(sent.url).toBe(internal + "command");
    expect(Object.fromEntries(sent.headers)).toEqual({ "content-type": "application/json" });
    expect(await sent.json()).toEqual(command);
  }
  upstream.mockReturnValueOnce(Response.json({ error: "refused" }, { status: 409 }));
  expect((await post(world + "command", owner, { action: "resume" })).status).toBe(409);
  expect(await (await post(sync, plugin, fixture())).json()).toEqual(desired);
  expect(upstream).toHaveBeenCalledTimes(8);
  const cached = await runInDurableObject(stub(), (_, ctx) => [...ctx.storage.kv.list()]);
  expect(JSON.stringify(cached)).not.toMatch(/whispers|evidence|private advice|private receipt/);
  await advance(true);
  upstream.mockReturnValueOnce(Response.json({ ...state, paused: false }));
  expect(await (await post(sync, plugin, fixture())).json()).toEqual({ ...desired, paused: false });
  expect(upstream).toHaveBeenCalledTimes(9);
});

test("an in-flight refresh cannot overwrite an owner command", async () => {
  const { refresh } = await stub().sync(fixture());
  await post(world + "command", owner, { action: "pause" });
  expect(await stub().remember({ paused: false, modelOff: false }, refresh)).toEqual(desired);
});

test("shares only structured journal facts on the existing refresh, never private notes or receipts", async () => {
  const entry = { agent: "mei", turn: 51, text: "chop success at (212451, -654321); wood: 125" };
  const activity = [
    { ...entry, turn: 48, agent: "player" },
    { ...entry, turn: 49, text: "whisper success at (0, 1); wood: 0" },
    { ...entry, turn: 50, text: "mine blocked at (-4, 0); wood: 2" },
    { ...entry, from: "Vulcan" }, { ...entry, from: "private name", note: "secret" },
    { ...entry, turn: 52, text: entry.text + ". secret" },
    { ...entry, turn: 53, text: "explore success at (30000001, 2); wood: 0" },
    { ...entry, turn: "secret" },
  ];
  const evidence = { mei: [{ survivalAtSelection: { food: 5, wood: 6, stone: 7, night: true }, reason: "secret" }] };
  upstream.mockReturnValueOnce(Response.json({ ...state, activity, evidence }));
  const data = fixture();
  expect(await (await post(sync, plugin, { ...data, journal: ["injected"], depot: { wheat: 6 } })).json()).toEqual(desired);
  await evictDurableObject(stub());
  const journal = [
    { turn: 51, id: "mei", action: "chop", result: "success", x: 212451, z: -654321, wood: 125 },
    { turn: 50, id: "mei", action: "mine", result: "blocked", x: -4, z: 0, wood: 2 },
  ];
  expect(await (await request(atlas + "feed")).json()).toEqual({ ...data, journal });
  expect(upstream).toHaveBeenCalledTimes(1);
  await post(world + "command", owner, { action: "model-off" });
  expect(await stub().latest()).toEqual({ ...data, journal });
  const saved = await runInDurableObject(stub(), (_, ctx) => [...ctx.storage.kv.list()]);
  expect(JSON.stringify(saved)).not.toMatch(/secret|private|injected|evidence|whisper|Vulcan|survivalAtSelection|depot/);
});

test("backs off on status outages, preserving confirmed flags without inventing defaults", async () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  upstream.mockRejectedValueOnce(new Error("private"));
  expect((await post(sync, plugin, fixture())).status).toBe(503);
  await advance();
  expect((await post(sync, plugin, fixture())).status).toBe(503);
  expect(upstream).toHaveBeenCalledTimes(1);
  await advance(true);
  expect(await (await post(sync, plugin, fixture())).json()).toEqual(desired);
  await advance(true);
  upstream.mockReturnValueOnce(new Response("private", { status: 500 }));
  expect(await (await post(sync, plugin, fixture())).json()).toEqual(desired);
  expect(JSON.stringify(warn.mock.calls)).not.toContain("private");
  warn.mockRestore();
});

test("gates owner maps, keeps spectator maps read-only and preserves map CSP", async () => {
  expect((await request(world + "map/")).status).toBe(403);
  expect((await post(atlas + "map/a", plugin, {})).status).toBe(405);
  expect((await post(world + "map/a", owner, {})).status).toBe(405);
  for (const base of [atlas, world]) {
    const response = await request(base + "map/", { headers: base === world ? owner : {} });
    expect(response.headers.get("Content-Security-Policy")).toContain("frame-ancestors 'self'");
    expect(await response.text()).toContain("map-container");
  }
  for (const headers of [plugin, decision, owner]) {
    expect((await request(privateBase + "map/changes.json", { method: "PUT", headers })).status).toBe(403);
  }
  expect(upstream).not.toHaveBeenCalled();
});
