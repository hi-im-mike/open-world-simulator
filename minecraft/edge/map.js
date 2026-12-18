// BlueMap 5.16 Paper. The upload credential may publish terrain, not new same-origin code.
const SYNC = "https://crossing-sync.mikegulik.com";
const PUBLIC = "https://atlas.mikegulik.com";
const OWNER = "https://world.mikegulik.com";
const ROOT = "/minecraft/map/";
const MAP = "maps/crossing/";
const SETTINGS = MAP + "settings.json";
const TEXTURES = MAP + "textures.json";
const MANIFEST = "changes.json";
const WINDOW = "window.bin";
const HEADER = 24 * 1024;
const SCRIPT = "assets/index-Pvo3QD2A.js";
const STYLE = "assets/index-BgiqB2rB.css";
const PINNED = new Map([
  [SCRIPT, ["text/javascript", "e465894d789d484d63c5de3179b76d6a27c4f1140e2bb6cb9eccf8a27bb61952"]],
  [STYLE, ["text/css", "616e6975e51cf2fbc65396ec94b1268ce130b6715edc0551f60560ab9f8a2b77"]],
  ["assets/Quicksand-BuVPtn-J.ttf", ["font/ttf", "06927fae113c34dca0a33a2bc522da1f4cccc6dda735858090dcf48b0f280535"]],
  ["assets/logo.png", ["image/png", "74695a2859c6598c24d25d64e8af279c8d02ad1c652612ad56d48d2b242ba1d8"]],
  ["lang/en.conf", ["text/plain", "85e6951f16d5211c0f8027e4356e8e62da94904dbaa4e17a03b4ebd54a5f0261"]],
]);
const TILE = /^maps\/crossing\/tiles\/(\d)\/x(-?\d(?:\/\d){0,5})\/z(-?\d(?:\/\d){0,5})\.(prbm|png)$/;
const MIB = 1024 * 1024;
const MAX_KEYS = 128;
const CSP = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; " +
  "connect-src 'self'; img-src 'self' data:; font-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'";

// Keep the viewer in its own document so all of BlueMap's relative URLs stay under /map/.
// Vue i18n's AST interpreter avoids unsafe-eval. Disable both built-in live data sources
// before BlueMap's asynchronous language/settings load completes.
const GENERATED = new Map([
  ["", ["text/html; charset=utf-8", `<!doctype html><html lang="en"><head>
    <!-- BlueMap, MIT License
    Copyright (c) Blue (Lukas Rieger) <https://bluecolored.de>
    Copyright (c) contributors

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in
    all copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
    THE SOFTWARE. -->
    <meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Frontier · BlueMap</title>
    <link rel="stylesheet" href="./${STYLE}"><style>#app { display:none }</style>
    <script type="module" src="./boot.js"></script></head>
    <body><div id="map-container"></div><div id="app"></div></body></html>`]],
  ["boot.js", ["text/javascript", `
    window.__INTLIFY_JIT_COMPILATION__ = true;
    await import("./${SCRIPT}");
    if (window.bluemap) {
      window.bluemap.initPlayerMarkerManager = window.bluemap.initMarkerFileManager = () => {};
    }`]],
  ["lang/settings.conf", ["text/plain", JSON.stringify({
    default: "en", useBrowserLanguage: false, languages: [{ locale: "en", name: "English" }],
  })]],
  ["settings.json", ["application/json", JSON.stringify({
    version: "5.16", maps: ["crossing"], useCookies: false, maxZoomDistance: 128,
    hiresSliderDefault: 80, lowresSliderDefault: 160,
  })]],
]);

function typeOf(key) {
  if (PINNED.has(key)) return PINNED.get(key)[0];
  if ([SETTINGS, TEXTURES, MANIFEST].includes(key)) return "application/json";
  const tile = TILE.exec(key);
  if (tile && (tile[1] === "0") === (tile[4] === "prbm"))
    return tile[1] === "0" ? "application/octet-stream" : "image/png";
}

function reply(status, body = null, type = "text/plain", cache = "no-store") {
  return new Response(body, { status, headers: {
    "Content-Type": type, "Cache-Control": cache, "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
  } });
}

async function authorized(request, secret) {
  const header = request.headers.get("Authorization");
  if (!secret?.trim() || !header) return false;
  const digest = text => crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return crypto.subtle.timingSafeEqual(await digest(header), await digest(`Bearer ${secret}`));
}

// Reserve BEFORE writing, including on failure. R2 conditional writes serialize restarts
// and concurrent requests. One single writer; never retry contention inside the Worker.
async function reserve(bucket, key) {
  const prior = await bucket.get("_quota");
  const quota = prior ? await prior.json() : { keys: [], next: 0 };
  const now = Date.now();
  if (quota.next > now) return false;
  const day = Math.floor(now / 86400000);
  if (quota.day !== day) Object.assign(quota, { day, count: 0 });
  if (++quota.count > 4000) return false;
  if (key !== MANIFEST && !quota.keys.includes(key)) quota.keys.push(key);
  if (quota.keys.length > MAX_KEYS) return false;
  quota.next = now + 1000;
  return bucket.put("_quota", JSON.stringify(quota), {
    onlyIf: prior ? { etagMatches: prior.etag } : { etagDoesNotMatch: "*" },
  });
}

function validWindow({ files, ranges }, size) {
  if (!files || typeof files !== "object" || !ranges || typeof ranges !== "object") return false;
  const keys = Object.keys(files);
  const tileKeys = keys.filter(key => TILE.test(key));
  if (tileKeys.length !== Object.keys(ranges).length || !tileKeys.every(key => {
    const pair = ranges[key];
    return Array.isArray(pair) && pair.length === 2 && pair.every(Number.isSafeInteger) &&
      pair[0] >= HEADER && pair[1] > 0 && pair[0] + pair[1] <= size;
  })) return false;
  return keys.length <= MAX_KEYS && keys.some(key => key.endsWith(".prbm")) &&
    [SETTINGS, TEXTURES, ...PINNED.keys()].every(key => keys.includes(key)) &&
    keys.every(key => key !== MANIFEST && typeOf(key) && typeof files[key] === "string" &&
      /^[a-f0-9]{64}$/.test(files[key]) && (!PINNED.has(key) || files[key] === PINNED.get(key)[1]));
}

async function upload(request, bucket, key) {
  const length = Number(request.headers.get("Content-Length"));
  const limit = key === SETTINGS ? 8192 : key === TEXTURES ? 16 * MIB : 4 * MIB;
  if (!request.body || !Number.isSafeInteger(length) || length <= 0 || request.headers.has("Content-Encoding"))
    return reply(400);
  if (length > limit) return reply(413);
  let body = request.body;
  if (key === WINDOW) {
    // Replace the old manifest atomically with the index and its tile data.
    if (length <= HEADER) return reply(400);
    body = await request.arrayBuffer();
    try {
      const index = JSON.parse(new TextDecoder().decode(new Uint8Array(body, 0, HEADER)));
      if (body.byteLength !== length || !validWindow(index, length)) return reply(400);
    } catch { return reply(400); }
    key = MANIFEST;
  }
  if (!await reserve(bucket, key)) return reply(429);
  // With a fixed Content-Length, Workers can stream straight to R2 and enforce the checksum.
  const pin = PINNED.get(key)?.[1];
  try {
    await bucket.put(key, body, pin ? { sha256: pin } : { customMetadata: { path: key } });
  } catch {
    return reply(pin ? 422 : 503);
  }
  return reply(204);
}

async function current(bucket, ctx, owner) {
  const cacheKey = PUBLIC + ROOT + MANIFEST;
  const cache = owner ? null : await caches.open("frontier-bluemap-516");
  const cached = await cache?.match(cacheKey);
  if (cached) return cached.json();
  const object = await bucket.get(MANIFEST, { range: { offset: 0, length: HEADER } });
  if (!object) return null;
  const index = await object.json().catch(() => null);
  if (!index || !validWindow(index, object.size)) return null;
  const data = { time: object.uploaded.getTime(), files: index.files, ranges: index.ranges, etag: object.etag };
  if (cache) ctx.waitUntil(cache.put(cacheKey, Response.json(data, { headers: { "Cache-Control": "max-age=5" } })));
  return data;
}

// worker.js verifies Access and exact identity *before* routing owner requests here.
export async function mapRequest(request, env, ctx) {
  const { origin, pathname, search } = new URL(request.url);
  if (!pathname.startsWith(ROOT) || search) return reply(404);
  const key = pathname.slice(ROOT.length);
  const type = typeOf(key);
  if (origin === SYNC) {
    if (request.method !== "PUT") return reply(405);
    if (!await authorized(request, env.CROSSING_MAP_SECRET)) return reply(403);
    return PINNED.has(key) || [SETTINGS, TEXTURES, WINDOW].includes(key)
      ? upload(request, env.MAP_BUCKET, key) : reply(404);
  }
  const owner = origin === OWNER;
  if (!owner && origin !== PUBLIC) return reply(404);
  const head = request.method === "HEAD";
  if (!head && request.method !== "GET") return reply(405);
  const generated = GENERATED.get(key);
  if (generated) return reply(200, head ? null : generated[1], generated[0]);
  if (!type) return reply(404);
  if (!PINNED.has(key)) {
    const manifest = await current(env.MAP_BUCKET, ctx, owner);
    if (!manifest) return reply(404);
    const { time, files, ranges, etag } = manifest;
    if (key === MANIFEST) return reply(200, head ? null : JSON.stringify({ time, files }), type);
    if (!Object.hasOwn(files, key)) return reply(404);
    if (TILE.test(key)) {
      if (head) return reply(200, null, type);
      const [offset, length] = ranges[key];
      const tile = await env.MAP_BUCKET.get(MANIFEST, { range: { offset, length }, onlyIf: { etagMatches: etag } });
      if (!tile?.body) return reply(404);
      return reply(200, tile.body.pipeThrough(new DecompressionStream("gzip")), type);
    }
  }
  const object = head ? await env.MAP_BUCKET.head(key) : await env.MAP_BUCKET.get(key);
  if (!object || (!PINNED.has(key) && object.customMetadata?.path !== key)) return reply(404);
  const cache = !owner && PINNED.has(key) ? "public, max-age=86400" : "no-store";
  return reply(200, head ? null : object.body, type, cache);
}
