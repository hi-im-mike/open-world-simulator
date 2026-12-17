import { env } from "cloudflare:workers";
import { createExecutionContext, waitOnExecutionContext } from "cloudflare:test";
import { afterEach, expect, test } from "vitest";
import { mapRequest } from "./map.js";

const base = "https://atlas.mikegulik.com/minecraft/map/";
const owner = base.replace("atlas.", "world.");
const sync = base.replace("atlas.", "crossing-sync.");
const secret = crypto.randomUUID();
const bucket = env.MAP_BUCKET;
const tile = "maps/crossing/tiles/0/x-1/3/z0.prbm";
const hash = "f".repeat(64);
const files = {
  [tile]: hash,
  "maps/crossing/textures.json": hash,
  "maps/crossing/settings.json": hash,
  "assets/index-Pvo3QD2A.js": "e465894d789d484d63c5de3179b76d6a27c4f1140e2bb6cb9eccf8a27bb61952",
  "assets/index-BgiqB2rB.css": "616e6975e51cf2fbc65396ec94b1268ce130b6715edc0551f60560ab9f8a2b77",
  "assets/Quicksand-BuVPtn-J.ttf": "06927fae113c34dca0a33a2bc522da1f4cccc6dda735858090dcf48b0f280535",
  "assets/logo.png": "74695a2859c6598c24d25d64e8af279c8d02ad1c652612ad56d48d2b242ba1d8",
  "lang/en.conf": "85e6951f16d5211c0f8027e4356e8e62da94904dbaa4e17a03b4ebd54a5f0261",
};

async function request(url, init = {}) {
  const ctx = createExecutionContext();
  const response = await mapRequest(new Request(url, init), { MAP_BUCKET: bucket, CROSSING_MAP_SECRET: secret }, ctx);
  await waitOnExecutionContext(ctx);
  expect(response.headers.get("X-Content-Type-Options")).toBe("nosniff");
  expect(response.headers.get("Content-Security-Policy")).toContain("frame-ancestors 'self'");
  return response;
}

const put = (url, body = "tile", token = secret) => request(url, {
  method: "PUT", headers: { Authorization: `Bearer ${token}`, "Content-Length": String(body.length) }, body,
});

afterEach(async () => {
  await bucket.delete(["_quota", "changes.json", tile, "assets/index-Pvo3QD2A.js"]);
  await (await caches.open("crossing-bluemap-516")).delete(base + "changes.json");
});

test("isolates the upload role; never publishes player files, extra maps, scripts or quota", async () => {
  expect((await put(sync + tile, "tile", "wrong")).status).toBe(403);
  expect((await request(sync + tile, { method: "PUT" })).status).toBe(403);
  expect((await request(sync + tile)).status).toBe(405);
  for (const origin of [base, owner]) expect((await put(origin + tile)).status).toBe(405);
  for (const key of ["maps/crossing/live/players.json", "maps/crossing/live/markers.json", "_quota",
    "maps/crossing/assets/playerheads/name.png", tile.replace("crossing", "private"), tile + "?other",
    "assets/other.js", "assets/index-Pvo3QD2A.js.map", "sql.php", "index.html", "assets/%2Fname"]) {
    expect((await put(sync + key)).status, key).toBe(404);
    expect((await request(base + key)).status, key).toBe(404);
  }
  for (const key of ["", "boot.js", "settings.json"]) expect((await put(sync + key)).status).toBe(404);
  expect((await put(sync + "assets/index-Pvo3QD2A.js", "malicious()")).status).toBe(422);
  expect(await bucket.get("assets/index-Pvo3QD2A.js")).toBeNull();
});

test("publishes only a completed scan, including nested negative coordinates, and expires deleted tiles", async () => {
  expect((await put(sync + tile)).status).toBe(204);
  expect((await request(base + tile)).status).toBe(404);
  await bucket.delete("_quota"); // simulate the next allowed upload slot
  expect((await put(sync + "changes.json", JSON.stringify(files))).status).toBe(204);
  const manifest = await (await request(base + "changes.json")).json();
  expect(manifest.time).toBeGreaterThan(0);
  expect(manifest.files).toEqual(files);
  const response = await request(base + tile);
  expect(response.headers.get("Content-Type")).toBe("application/octet-stream");
  expect(new TextDecoder().decode(await response.arrayBuffer())).toBe("tile");
  const head = await request(owner + tile, { method: "HEAD" });
  expect(head.status).toBe(200);
  expect(head.body).toBeNull();
  expect(head.headers.get("Cache-Control")).toBe("no-store");
  await bucket.put("changes.json", "{}");
  expect((await request(owner + tile)).status).toBe(404);
});

test("bounds writes across publisher restarts, including rejected manifests and oversized files", async () => {
  expect((await put(sync + "changes.json", JSON.stringify({ ...files, player: hash }))).status).toBe(400);
  expect((await put(sync + "maps/crossing/settings.json", "x".repeat(8193))).status).toBe(413);
  expect((await put(sync + tile)).status).toBe(204);
  expect((await put(sync + tile)).status).toBe(429);
  await bucket.put("_quota", JSON.stringify({ day: Math.floor(Date.now() / 86400000), count: 4000, keys: [], next: 0 }));
  expect((await put(sync + tile)).status).toBe(429);
});

test("one request wins a concurrent first-write reservation; storage has a lifetime key cap", async () => {
  const responses = await Promise.all([put(sync + tile), put(sync + tile)]);
  expect(responses.map(r => r.status).sort()).toEqual([204, 429]);
  await bucket.put("_quota", JSON.stringify({ keys: Array.from({ length: 128 }, (_, i) => String(i)), next: 0 }));
  expect((await put(sync + tile)).status).toBe(429);
});

test("serves the pinned 5.16 bootstrap without dynamic scripts, player or marker sources", async () => {
  const html = await request(base);
  expect(html.headers.get("Content-Security-Policy")).not.toContain("unsafe-eval");
  expect(await html.text()).toContain("map-container");
  expect(await (await request(base + "boot.js")).text()).toContain("index-Pvo3QD2A.js");
  const settings = await (await request(base + "settings.json")).json();
  expect(settings.maps).toEqual(["crossing"]);
  expect(settings.scripts).toBeUndefined();
});
