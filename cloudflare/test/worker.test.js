import { beforeAll, beforeEach, expect, it, vi } from "vitest";
import { createExecutionContext } from "cloudflare:test";
import { exportJWK, generateKeyPair, SignJWT } from "jose";
import worker, { Atlas, Minecraft } from "../src/index";

const origin = "https://world.mikegulik.com";
const spectator = "https://atlas.mikegulik.com";
const issuer = "https://example.cloudflareaccess.com";
const upstream = vi.fn();
const env = {
  RELEASE: { id: "current" },
  ACCESS_TEAM: "example",
  ACCESS_AUD: "atlas",
  OWNER_EMAIL: "Owner@example.org",
  OWS_AZURE_CONTAINER_URL: "https://example.blob.core.windows.net/world",
  OWS_AZURE_SAS: "synthetic",
  OWS_FOUNDRY_ENDPOINT: "https://example.openai.azure.com",
  OWS_FOUNDRY_DEPLOYMENT: "atlas-decisions",
  OWS_FOUNDRY_KEY: "synthetic-model",
  VIEWER: { fetch: vi.fn(() => new Response("module")) },
  WORLD: { getByName: vi.fn(() => ({ fetch: upstream })) },
};

let privateKey, owner;
function sign(claims = {}, key = privateKey) {
  return new SignJWT({
    iss: issuer, aud: ["atlas"], type: "app", email: "owner@example.org",
    exp: Math.floor(Date.now() / 1000) + 300, ...claims,
  }).setProtectedHeader({ alg: "RS256", kid: "test" }).sign(key);
}

beforeAll(async () => {
  const pair = await generateKeyPair("RS256");
  privateKey = pair.privateKey;
  const key = { ...await exportJWK(pair.publicKey), kid: "test" };
  vi.stubGlobal("fetch", async (url) => {
    expect(String(url)).toBe(`${issuer}/cdn-cgi/access/certs`);
    return Response.json({ keys: [key] });
  });
  owner = await sign();
});

beforeEach(() => {
  vi.clearAllMocks();
  upstream.mockImplementation(() => new Response("viewer", { headers: { "Cache-Control": "public" } }));
});

function visit(token, { url = `${origin}/live?agent=mei`, headers, ...init } = {}, bindings = env) {
  return worker.fetch(new Request(url, {
    ...init, headers: { "Cf-Access-Jwt-Assertion": token, ...headers },
  }), bindings);
}

function runtime(bindings = env) {
  const port = { fetch: vi.fn(async () => new Response("ok")) };
  const container = {
    running: false, images: { base: "image" },
    start: vi.fn(() => { container.running = true; }),
    destroy: vi.fn(() => { container.running = false; }),
    inspect: vi.fn(async () => ({ labels: { release: "previous" } })),
    setInactivityTimeout: vi.fn(),
    getTcpPort: vi.fn(() => port),
  };
  // Workerd's native DurableObject constructor only accepts runtime-owned state.
  const atlas = Object.create(Atlas.prototype, { ctx: { value: { container } }, env: { value: bindings } });
  return { atlas, container, port };
}

it("shares startup, pins 8081, and passes only simulator settings to the container", async () => {
  const { atlas, port, container } = runtime();
  const visit = () => atlas.fetch(new Request(`${origin}/live?agent=mei`));
  await Promise.all([visit(), visit()]);
  expect(container.getTcpPort.mock.calls.every(([p]) => p === 8081)).toBe(true);
  expect(container.start).toHaveBeenCalledTimes(1);
  expect(container.setInactivityTimeout).toHaveBeenCalledWith(1200000);
  expect(port.fetch).toHaveBeenCalledTimes(3);
  expect(port.fetch.mock.calls[0][0]).toBe("http://container/live/status");
  expect(port.fetch.mock.calls[1][0].url).toBe("http://container/live?agent=mei");
  expect(container.start.mock.calls[0][0].env).toEqual({
    OWS_WORLD: "millbrook-atlas", OWS_STORAGE: "azure", OWS_MODEL: "foundry",
    OWS_PUBLIC_ORIGIN: origin, OWS_AZURE_CONTAINER_URL: env.OWS_AZURE_CONTAINER_URL,
    OWS_AZURE_SAS: env.OWS_AZURE_SAS,
    OWS_FOUNDRY_ENDPOINT: env.OWS_FOUNDRY_ENDPOINT, OWS_FOUNDRY_DEPLOYMENT: env.OWS_FOUNDRY_DEPLOYMENT,
    OWS_FOUNDRY_KEY: env.OWS_FOUNDRY_KEY, OWS_FOUNDRY_BUDGET_USD: "100",
  });
  container.running = false;
  await visit();
  expect(container.start).toHaveBeenCalledTimes(2);
});

it("passes the configured Paper UUID to the same writer, never Access credentials", async () => {
  const world = crypto.randomUUID();
  const { atlas, container } = runtime({ ...env, OWS_MINECRAFT_WORLD: world });
  await atlas.fetch(new Request(`${origin}/minecraft/status`));
  const settings = container.start.mock.calls[0][0].env;
  expect(settings.OWS_MINECRAFT_WORLD).toBe(world);
  expect(settings).not.toHaveProperty("OWNER_EMAIL");
});

it("only the named service entrypoint forwards Minecraft requests to the viewer", async () => {
  const binding = new Minecraft(createExecutionContext(), env);
  const headers = {
    Authorization: "Bearer private", Cookie: "private", "Cf-Access-Jwt-Assertion": owner,
    "cf-container-target-port": "8084", Origin: spectator, "X-Simulator": "live",
  };
  for (const name of ["decide", "outcome", "command", "status"]) {
    const path = `/minecraft/${name}`;
    const method = name === "status" ? "GET" : "POST";
    const body = method === "POST" ? '{"test":true}' : undefined;
    const response = await binding.fetch(new Request("https://minecraft.internal" + path, { method, body, headers }));
    expect(response.status).toBe(200);
    expect(response.headers.get("Cache-Control")).toBe("private, no-store");
    const [sent] = upstream.mock.lastCall;
    expect(sent.url).toBe(origin + path);
    expect(sent.method).toBe(method);
    expect(await sent.text()).toBe(body ?? "");
    for (const header of Object.keys(headers)) {
      expect(sent.headers.get(header)).toBe(name === "command" && header === "Origin" ? origin : null);
    }
    expect(sent.headers.get("X-Crossing")).toBe(name === "command" ? "owner" : null);
    expect(sent.headers.get("Content-Type")).toBe(body ? "application/json" : null);
    expect((await binding.fetch(new Request("https://minecraft.internal" + path, {
      method: method === "GET" ? "POST" : "GET",
    }))).status).toBe(405);
    for (const host of [origin, spectator]) {
      expect((await visit(owner, { url: host + path, method, headers })).ok).toBe(false);
      expect((await visit(owner, { url: host + "/" + path })).ok).toBe(false);
    }
  }
  for (const url of [origin + "/minecraft/status", "https://minecraft.internal/live",
                     "https://minecraft.internal/minecraft/status?x", "https://minecraft.internal/minecraft/other"]) {
    expect((await binding.fetch(new Request(url))).status).toBe(404);
  }
  expect(upstream).toHaveBeenCalledTimes(4);
  expect(env.WORLD.getByName).toHaveBeenCalledWith("millbrook-atlas");
});

it("replaces an old release and never retries an ambiguous command", async () => {
  const { atlas, port, container } = runtime();
  container.running = true;
  const log = vi.spyOn(console, "error").mockImplementation(() => {});
  port.fetch.mockResolvedValueOnce(new Response("ready")).mockRejectedValueOnce(new Error("disconnected"));
  const response = await atlas.fetch(new Request(`${origin}/live/architect`, { method: "POST", body: "{}" }));
  expect(container.destroy).toHaveBeenCalledTimes(1);
  expect(container.start).toHaveBeenCalledTimes(1);
  expect(port.fetch).toHaveBeenCalledTimes(2);
  expect(response.status).toBe(503);
  log.mockRestore();
});

it("retains only the named live writer on a viewer-only deployment", async () => {
  for (const tag of ["viewer-previous", "viewer-wrong"]) {
    const {atlas, container} = runtime({...env, RELEASE: {id: "current", tag}});
    container.running = true;
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    const result = await atlas.fetch(new Request(`${origin}/live/status`));
    expect(result.status).toBe(tag === "viewer-previous" ? 200 : 503);
    expect(container.destroy).not.toHaveBeenCalled();
    expect(container.start).not.toHaveBeenCalled();
    log.mockRestore();
  }
});

it("serves only the viewer modules from static assets after host and method checks", async () => {
  for (const path of ["/atlas.js", "/town-text.js"]) {
    expect((await visit("", {url: origin + path})).status).toBe(403);
    expect((await visit("", {url: spectator + path, method: "POST"})).status).toBe(405);
    for (const host of [spectator, origin]) {
      const response = await visit(owner, {url: host + path + "?version=1"});
      expect(await response.text()).toBe("module");
      expect(env.VIEWER.fetch).toHaveBeenLastCalledWith(origin + path);
      expect(response.headers.get("Cache-Control")).toBe("no-store");
    }
  }
  expect(env.VIEWER.fetch).toHaveBeenCalledTimes(4);
  expect(upstream).not.toHaveBeenCalled();
});

it("allows the injected, versioned Insights script only on the spectator homepage", async () => {
  const policy = "default-src 'none'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'";
  upstream.mockImplementation(() => new Response("viewer", {headers: {"Content-Security-Policy": policy}}));
  const csp = async url => (await visit(owner, {url})).headers.get("Content-Security-Policy");
  const script = "https://static.cloudflareinsights.com/beacon.min.js";
  expect(await csp(`${spectator}/?dashboard=town`)).toBe(
    policy.replace("script-src 'self'", `script-src 'self' ${script} ${script}/`));
  for (const url of [origin, `${origin}/computer/1.html`, `${spectator}/sites/`, `${spectator}/spectator/live`]) {
    expect(await csp(url)).toBe(policy);
  }
});

it("fails closed without a signed owner assertion for this exact app", async () => {
  const wrongKey = await generateKeyPair("RS256");
  const tokens = [
    "", "invalid", await sign({}, wrongKey.privateKey), await sign({ exp: 0 }),
    await sign({ exp: undefined }), await sign({ nbf: 4102444800 }),
    await sign({ iss: "https://other.cloudflareaccess.com" }), await sign({ aud: ["other"] }),
    await sign({ type: "org" }), await sign({ email: undefined }), await sign({ email: "guest@example.org" }),
  ];
  for (const token of tokens) {
    expect((await visit(token, { headers: { "Cf-Access-Authenticated-User-Email": env.OWNER_EMAIL } })).status).toBe(403);
  }
  for (const name of ["ACCESS_AUD", "ACCESS_TEAM", "OWNER_EMAIL"]) {
    expect((await visit(owner, {}, { ...env, [name]: undefined })).status).toBe(403);
  }
  expect((await visit(owner, { url: "https://preview.workers.dev/" })).status).toBe(403);
  expect(env.WORLD.getByName).not.toHaveBeenCalled();
});

it("serves signed-out spectators only the public page, assets and per-agent feed", async () => {
  const mesh = `/meshes/${"1".repeat(64)}.glb`;
  for (const [path, target] of [
    ["/?agent=mei", "/spectator"], ["/vendor/three.js", "/vendor/three.js"],
    ["/analytics.js", "/analytics.js"], ["/sites/", "/sites/"], ["/sites/catalog.json", "/sites/catalog.json"],
    ["/sites/10.html?preview=true", "/sites/10.html"],
    [mesh, mesh], ["/spectator/live?agent=mei&owner=true", "/spectator/live?agent=mei"],
    ["/spectator/live?agent=invalid/path", "/spectator/live"],
  ]) {
    const response = await worker.fetch(new Request(spectator + path, {headers: { Cookie: "private" }}), env);
    expect(response.status).toBe(200);
    const [request] = upstream.mock.lastCall;
    expect(request.method).toBe("GET");
    expect(request.url).toBe(origin + target);
    expect(request.headers.has("Cookie")).toBe(false);
    if (path.startsWith("/spectator/")) expect(response.headers.get("Cache-Control")).toBe("no-store");
  }
  const login = await worker.fetch(new Request(`${spectator}/admin`), env);
  expect(login.status).toBe(302);
  expect(login.headers.get("Location")).toBe(`${origin}/`);
});

it("never routes public writes or owner reads to the container, even with an owner token", async () => {
  for (const command of ["pause", "resume", "hold", "auto", "architect"]) {
    const url = `${spectator}/live/${command}`;
    for (const token of ["", owner]) {
      const response = await visit(token, {url, method: "POST", headers: {Origin: origin, "X-Simulator": "live"}});
      expect(response.status).toBe(405);
    }
  }
  for (const path of ["/live", "/live/status", "/worlds", "/replay/0", "/guide/", "/spectator", "/live/architect",
                      "/computer/10.html", "/computer/kit.zip", "/sites/draft.html"]) {
    expect((await visit(owner, {url: spectator + path})).status).toBe(404);
  }
  expect((await visit(owner, {url: `${origin}/live/pause`, method: "POST",
    headers: {Origin: spectator, "X-Simulator": "live"}})).status).toBe(403);
  expect(env.WORLD.getByName).not.toHaveBeenCalled();
});

it("allows both listed owner logins but does not infer other aliases", async () => {
  const bindings = { ...env, OWNER_EMAIL: "Owner+world@example.org, owner@example.org, " };
  const alias = await sign({ email: "owner+world@example.org" });
  const pause = {
    method: "POST", url: `${origin}/live/pause`, headers: { Origin: origin, "X-Simulator": "live" },
  };
  for (const token of [alias, owner]) {
    expect((await visit(token, {}, bindings)).status).toBe(200);
    expect((await visit(token, pause, bindings)).status).toBe(200);
  }
  expect((await visit(alias)).status).toBe(403);
  for (const email of ["", "owner+other@example.org", "o.wner@example.org", "owner@example.org.example"]) {
    expect((await visit(await sign({ email }), pause, bindings)).status).toBe(403);
  }
  expect(upstream).toHaveBeenCalledTimes(4);
});

it("serves a private response without forwarding credentials or allowing a port switch", async () => {
  const response = await visit(owner, {
    headers: { Cookie: "test", Authorization: "test", "cf-container-target-port": "8084" },
  });
  expect(await response.text()).toBe("viewer");
  expect(response.headers.get("Cache-Control")).toBe("private, no-store");
  const [request] = upstream.mock.calls[0];
  expect(request.url).toBe(`${origin}/live?agent=mei`);
  for (const header of ["Cookie", "Authorization", "Cf-Access-Jwt-Assertion", "cf-container-target-port"]) {
    expect(request.headers.has(header)).toBe(false);
  }
  expect(env.WORLD.getByName).toHaveBeenCalledWith("millbrook-atlas");
});

it("only forwards same-origin owner controls and preserves the command", async () => {
  const headers = { Origin: origin, "X-Simulator": "live", "Content-Type": "application/json" };
  const command = { method: "POST", url: `${origin}/live/architect`, headers, body: '{"action":"test"}' };
  for (const change of [
    { headers: { Origin: origin } }, { headers: { ...headers, Origin: "https://other.example" } },
    { url: `${origin}/worlds` },
  ]) {
    expect((await visit(owner, { ...command, ...change })).status).toBe(403);
  }
  expect((await visit(await sign({ email: "guest@example.org" }), command)).status).toBe(403);
  expect(upstream).not.toHaveBeenCalled();
  expect((await visit(owner, command)).status).toBe(200);
  const [request] = upstream.mock.calls[0];
  expect(request.method).toBe("POST");
  expect(await request.text()).toBe(command.body);
  for (const [name, value] of Object.entries(headers)) expect(request.headers.get(name)).toBe(value);
});

it("keeps the same named viewer alive without changing simulation state", async () => {
  await worker.scheduled({}, env);
  expect(env.WORLD.getByName).toHaveBeenCalledWith("millbrook-atlas");
  expect(upstream).toHaveBeenCalledWith(`${origin}/live/status`);
  upstream.mockResolvedValueOnce(new Response("failure", { status: 500 }));
  await expect(worker.scheduled({}, env)).rejects.toThrow("Atlas keepalive failed");
});

it("rejects unconfigured model or storage and hides internal failures", async () => {
  const log = vi.spyOn(console, "error").mockImplementation(() => {});
  for (const change of [
    { OWS_AZURE_SAS: "" }, { OWS_AZURE_CONTAINER_URL: "https://example.org/world" },
    { OWS_FOUNDRY_KEY: "" }, { OWS_FOUNDRY_DEPLOYMENT: "" }, { OWS_FOUNDRY_ENDPOINT: "https://example.org" },
  ]) {
    expect((await visit(owner, {}, { ...env, ...change })).status).toBe(503);
  }
  expect(upstream).not.toHaveBeenCalled();
  upstream.mockResolvedValueOnce(new Response("internal details", { status: 500 }));
  upstream.mockRejectedValueOnce(new Error("internal details"));
  for (let i = 0; i < 2; i++) expect(await (await visit(owner)).text()).toBe("Viewer unavailable");
  expect(JSON.stringify(log.mock.calls)).not.toMatch(/internal details|synthetic/);
  log.mockRestore();
});
