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
const sync = "https://crossing-sync.mikegulik.com/minecraft/sync";
const issuer = "https://test-team.cloudflareaccess.com";
const email = "owner@example.invalid";
const audience = "crossing-test";
const secret = crypto.randomUUID();
const plugin = { Authorization: `Bearer ${secret}` };
const bindings = {
  ASSETS: env.ASSETS,
  CROSSING: env.CROSSING,
  CROSSING_ACCESS_ISSUER: issuer,
  CROSSING_ACCESS_AUD: audience,
  CROSSING_OWNER_EMAIL: email,
  CROSSING_SYNC_SECRET: secret,
};
const owner = { Origin: new URL(world).origin, "X-Crossing": "owner" };
let keys, jwk;

function signed(claims = {}, key = keys.privateKey) {
  return new SignJWT({ iss: issuer, email, aud: [audience], exp: Math.floor(Date.now() / 1000) + 300, ...claims })
    .setProtectedHeader({ alg: "RS256", kid: "local" }).sign(key);
}

beforeAll(async () => {
  keys = await generateKeyPair("RS256");
  jwk = { ...await exportJWK(keys.publicKey), kid: "local", alg: "RS256" };
  owner["Cf-Access-Jwt-Assertion"] = await signed();
});

beforeEach(() => {
  vi.stubGlobal("fetch", async url => {
    if (String(url) !== `${issuer}/cdn-cgi/access/certs`) throw new Error("Unexpected network request");
    return Response.json({ keys: [jwk] });
  });
});

afterEach(async () => {
  vi.unstubAllGlobals();
  await sql("DELETE FROM pending; DELETE FROM snapshot;");
  await (await caches.open("millbrook-crossing-feed-v1")).delete(atlas + "feed");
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
    updated: Date.now(), terrainAt: Date.now(), paused: false,
    agents: ["juniper", "mei", "okafor", "tasha", "norm"].map(id =>
      ({ id, name: id, role: "tester", goal: "test", color: "#ffab00" })),
    frames: [{
      tick: 1, actor: "mei", action: "walk", journal: "",
      positions: [[-8, -7], [17, 7], [2, 1], [0, 0], [0, 2]],
      deck: 20, lights: 2, crossed: 5, delivered: true,
    }],
    terrain: Array.from({ length: 390 }, (_, i) =>
      [Math.floor(i / 15) - 8, i % 11 - 2, i % 15 - 7, "grass_block"]),
  };
}

test("serves only the allowlisted assets, protects all owner reads, and handles HEAD", async () => {
  for (const path of ["", "index.html", "app.js", "styles.css"]) {
    const asset = await request(atlas + path);
    expect(asset.status, path).toBe(200);
    expect(asset.headers.get("Content-Security-Policy")).toContain("script-src 'self'; style-src 'self' 'unsafe-inline'");
    expect((await request(world + path)).status).toBe(403);
    const head = await request(world + path, { method: "HEAD", headers: owner });
    expect(head.status).toBe(200);
    expect(head.headers.get("Cache-Control")).toBe("no-store");
    expect(await head.text()).toBe("");
  }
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
    await signed({ aud: ["other"] }), await signed({ iss: issuer + ".invalid" }),
    await signed({ exp: 1 }), await signed({ exp: undefined }), await signed({ nbf: 9e9 }),
  ];
  for (const token of invalid) {
    const headers = { ...owner, "Cf-Access-Jwt-Assertion": token, "Cf-Access-Authenticated-User-Email": email };
    expect((await post(world + "command", headers, { action: "pause" })).status).toBe(403);
  }
  expect((await request(world, { headers: owner }, { ...bindings, CROSSING_OWNER_EMAIL: "" })).status).toBe(403);
});

test("separates plugin, public and owner capabilities and bounds JSON requests", async () => {
  for (const base of [atlas, world]) {
    expect((await post(base + "sync", { ...owner, ...plugin }, fixture())).status).toBe(405);
  }
  expect((await post(atlas + "command", owner, { action: "resume" })).status).toBe(405);
  expect((await request(sync)).status).toBe(405);
  for (const headers of [owner, {}, { Authorization: "Bearer wrong" }]) {
    expect((await post(sync, headers, fixture())).status).toBe(403);
  }
  for (const headers of [plugin, { ...owner, Origin: new URL(atlas).origin }, { ...owner, "X-Crossing": "" }]) {
    expect((await post(world + "command", headers, { action: "resume" })).status).toBe(403);
  }
  for (const bad of [null, { action: "console" }, { action: "pause", extra: true }]) {
    expect((await post(world + "command", owner, bad)).status).toBe(400);
  }
  expect((await post(sync, { ...plugin, "Content-Type": "text/plain" }, fixture())).status).toBe(415);
  expect((await post(sync, plugin, "x".repeat(131072))).status).toBe(413);
});

test("accepts a complete replay including walking frames without journal entries", () => {
  const data = fixture();
  data.frames = Array.from({ length: 100 }, (_, tick) => ({ ...data.frames[0], tick }));
  expect(publicFeed(data)).toEqual(data);
});

test("rejects malformed, out-of-bounds and duplicate feed data", () => {
  for (const change of [
    f => f.agents.reverse(), f => f.agents[0].color = "red", f => f.updated = "now",
    f => f.terrainAt = -1, f => f.paused = 0, f => f.frames = Array(101).fill(f.frames[0]),
    f => f.frames[0].tick = 1.5, f => f.frames[0].actor = "other", f => f.frames[0].deck = 21,
    f => f.frames[0].journal = {}, f => f.frames[0].positions.pop(), f => f.frames[0].positions[0] = [18, 7],
    f => f.terrain.pop(), f => f.terrain[0] = f.terrain[1], f => f.terrain[0][1] = 9,
    f => f.terrain[0][3] = "BAD", f => f.terrain[0].push("hidden"),
  ]) {
    const data = fixture();
    change(data);
    expect(() => publicFeed(data)).toThrow(InvalidFeed);
  }
});

const stub = () => env.CROSSING.getByName("millbrook-crossing");
const sql = query => runInDurableObject(stub(), (_, state) => state.storage.sql.exec(query).toArray());

test("persists only the projected snapshot, with a canonical public cache and fresh private reads", async () => {
  const data = fixture();
  const raw = structuredClone(data);
  raw.private = raw.agents[0].notes = raw.frames[0].chat = "not public";
  expect(await (await post(sync, plugin, raw)).json()).toEqual({ action: null });
  await evictDurableObject(stub());
  const first = await request(atlas + "feed");
  expect(first.headers.get("Cache-Control")).toContain("s-maxage=30");
  expect(await first.json()).toEqual(data);
  await sql("UPDATE snapshot SET received = 0");
  const next = { ...data, paused: true };
  expect((await post(sync, plugin, next)).status).toBe(200);
  expect(await (await request(atlas + "feed?cache-bust")).json()).toEqual(data);
  const latest = await request(world + "feed", { headers: owner });
  expect(latest.headers.get("Cache-Control")).toBe("no-store");
  expect(await latest.json()).toEqual(next);
  expect(await sql("SELECT count(*) AS n FROM snapshot")).toEqual([{ n: 1 }]);
  expect((await request(atlas + "feed", { method: "HEAD" })).body).toBeNull();
});

test("queues only expiring controls, delivering one per accepted sync without replay", async () => {
  for (const action of ["pause", "resume", "reassign", "model-off"]) {
    const response = await post(world + "command", owner, { action });
    expect(response.status).toBe(202);
    expect(response.headers.get("Cache-Control")).toBe("no-store");
  }
  expect((await post(world + "command", owner, { action: "pause" })).status).toBe(429);
  await sql("UPDATE pending SET expires = 0 WHERE action = 'pause'");
  expect((await post(sync, plugin, {})).status).toBe(400);
  expect(await (await post(sync, plugin, fixture())).json()).toEqual({ action: "resume" });
  expect((await post(sync, plugin, fixture())).status).toBe(429);
  for (const action of ["reassign", "model-off", null]) {
    await sql("UPDATE snapshot SET received = 0");
    const response = await post(sync, plugin, fixture());
    expect(response.headers.get("Cache-Control")).toBe("no-store");
    expect(await response.json()).toEqual({ action });
  }
});
