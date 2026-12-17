import { env } from "cloudflare:workers";
import { evictDurableObject, runInDurableObject } from "cloudflare:test";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import cast from "../src/main/resources/cast.json";
import worker from "./worker.js";

const endpoint = "https://crossing-sync.mikegulik.com/minecraft/decide";
const world = `minecraft:${crypto.randomUUID()}`;
const random = () => (crypto.randomUUID() + crypto.randomUUID()).slice(0, 43);
const config = { world, token: random(), signing: random(), guidance: { [world]: { juniper: "private note" } } };
const sync = random();
const { id: actor, name, role, goal } = cast[0];
const observation = {
  world, version: 100, actor, name, role, goal, location: "-2,3", energy: 5, task: "Inspect the bridge.",
  choices: [{ key: "work", label: "Inspect" }, { key: "explore", label: "Scout" }],
  recent: [{ key: "work", result: "INSPECT blocked" }],
};
const pilot = env.CROSSING.getByName("millbrook-crossing");
const sql = query => runInDurableObject(pilot, (_, ctx) => ctx.storage.sql.exec(query).toArray());
let sealed, provider;

async function grant(update = {}) {
  const payload = JSON.stringify({
    start: Date.now() - 30_000, end: Date.now() + 600_000, month: new Date().toISOString().slice(0, 7),
    calls: 2, max_nusd: 3776800, world, key: random(), origin: "https://fixture.openai.azure.com",
    deployment: "test-nano", ...update,
  });
  const encode = text => new TextEncoder().encode(text);
  const key = await crypto.subtle.importKey("raw", encode(config.signing), { name: "HMAC", hash: "SHA-256" },
    false, ["sign"]);
  const signature = new Uint8Array(await crypto.subtle.sign("HMAC", key, encode(payload))).toHex();
  return JSON.stringify({ payload, signature });
}

function post(changes = {}, token = config.token, url = endpoint, model = sealed) {
  return worker.fetch(new Request(url, {
    method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({ ...observation, ...changes }),
  }), { CROSSING: env.CROSSING, CROSSING_SYNC_SECRET: sync,
    CROSSING_HOSTED: JSON.stringify(config), CROSSING_MODEL: model });
}

function modelResponse(content = '{"choice":1}') {
  return Response.json({ model: "gpt-5.4-nano-2026-03-17",
    choices: [{ finish_reason: "stop", message: { content } }] });
}

beforeEach(async () => {
  sealed = await grant();
  provider = vi.fn(async () => modelResponse());
  vi.stubGlobal("fetch", provider);
});
afterEach(async () => {
  vi.unstubAllGlobals();
  await sql("DELETE FROM pilot");
});

test("authorizes only a separate token on the exact private URL and validates menus", async () => {
  for (const token of [sync, "", random()]) expect((await post({}, token)).status).toBe(403);
  for (const url of [endpoint + "?x", endpoint.replace("https:", "http:"), endpoint.replace("crossing-sync", "atlas")]) {
    expect((await post({}, config.token, url)).ok).toBe(false);
  }
  for (const bad of [{ world: "custom:ridge" }, { version: -1 }, { actor: "mei" },
    { choices: [{ key: "pause", label: "Pause" }] }, { guidance: "hidden" }, { recent: [null] }]) {
    expect((await post(bad)).status).toBe(400);
  }
  expect((await post({ task: "a".repeat(8200) })).status).toBe(413);
  expect(provider).not.toHaveBeenCalled();
});

test("sends only bounded inspired Atlas context; no private tokens, notes or generated text in response or feed", async () => {
  const response = await post();
  expect(response.headers.get("Cache-Control")).toBe("no-store");
  expect(await response.text()).toBe(`${world} 100 juniper explore foundry`);
  const [url, options] = provider.mock.calls[0];
  expect(url).toBe("https://fixture.openai.azure.com/openai/v1/chat/completions");
  expect(options.redirect).toBe("manual");
  const body = JSON.parse(options.body);
  expect(body.max_completion_tokens).toBe(400);
  expect(body.response_format.json_schema.schema.properties.choice.enum).toEqual([0, 1]);
  const view = JSON.parse(body.messages[1].content);
  expect(view).toMatchObject({ name, goal, role, inspiration: { from: "Fortuna", advice: "private note" } });
  expect(view.task).toContain("INSPECT blocked");
  expect(Object.keys(view)).toEqual(["name", "role", "goal", "location", "energy", "task", "labels", "inspiration"]);
  expect(await pilot.latest()).toBeNull();
});

test("off, modified, wrong world, expired, wrong rate and untrusted grants cannot spend", async () => {
  for (const invalid of ["off", sealed.replace("test-nano", "modified"), await grant({ world: "custom" }),
    await grant({ end: Date.now() }), await grant({ month: "1900-01" }), await grant({ max_nusd: 1 }),
    await grant({ origin: "https://example.invalid" }), await grant({ calls: 0 })]) {
    expect(await (await post({}, config.token, endpoint, invalid)).text()).toContain("juniper work ");
  }
  expect(provider).not.toHaveBeenCalled();
  expect(await sql("SELECT * FROM pilot")).toEqual([]);
});

test("declines provider redirects, oversized replies and non-index output without forwarding or retrying", async () => {
  for (const response of [Response.redirect("https://example.invalid"), modelResponse('{"choice":2}'),
    modelResponse('{"choice":0,"thought":"hidden"}'), modelResponse(['{"choice":1}']),
    modelResponse("x".repeat(16384))]) {
    await sql("DELETE FROM pilot");
    provider.mockResolvedValueOnce(response);
    expect(await (await post()).text()).toMatch(/juniper work (provider|invalid|unavailable)$/);
  }
  expect(provider).toHaveBeenCalledTimes(5);
});

test("atomic debit survives races, duplicate observations, eviction, malformed replies and timeouts", async () => {
  provider.mockImplementationOnce(async () => modelResponse('{"choice":1,"choice":0}'));
  const responses = await Promise.all([post(), post()]);
  expect((await Promise.all(responses.map(r => r.text()))).sort()).toEqual([
    `${world} 100 juniper work budget`, `${world} 100 juniper work invalid`,
  ]);
  await evictDurableObject(pilot);
  expect(await (await post({ version: 110 })).text()).toContain("work budget");
  await sql("UPDATE pilot SET next_at = 0");
  expect(await (await post()).text()).toContain("work budget");
  expect(await (await post({ version: 110 }, config.token, endpoint, await grant())).text()).toContain("work budget");
  provider.mockRejectedValueOnce(new Error("provider timeout"));
  expect(await (await post({ version: 110 })).text()).toContain("work unavailable");
  await sql("UPDATE pilot SET next_at = 0");
  expect(await (await post({ version: 120 })).text()).toContain("work budget");
  expect(await sql("SELECT used FROM pilot")).toEqual([{ used: 2 }]);
  expect(provider).toHaveBeenCalledTimes(2);
});
