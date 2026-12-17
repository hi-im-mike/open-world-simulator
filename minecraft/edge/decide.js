import atlas from "./atlas-menu.json";
import cast from "../src/main/resources/cast.json";

const encoder = new TextEncoder();
const patrons = { juniper: "Fortuna", mei: "Aurum", okafor: "Vulcan", tasha: "Gaia", norm: "Chronos" };
const text = (value, max) => typeof value === "string" && value.length > 0 && value.length <= max
  && !/[\x00-\x1f\x7f]/.test(value);
const pair = (value, field) => value && Object.keys(value).length === 2 && text(value[field], 100);

export function observation(obs, world) {
  const person = cast.find(p => p.id === obs?.actor);
  if (!person || !/^minecraft:[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/.test(world)
      || obs.world !== world || !Number.isSafeInteger(obs.version) || obs.version < 1
      || Object.keys(obs).length !== 11 || obs.name !== person.name || obs.role !== person.role
      || obs.goal !== person.goal || obs.energy !== 5 || typeof obs.location !== "string"
      || !/^-?\d{1,2},-?\d{1,2}$/.test(obs.location)
      || !text(obs.task, 256) || !Array.isArray(obs.choices) || !Array.isArray(obs.recent)) return false;
  const keys = obs.choices.map(c => c?.key);
  return ["work,explore", "handoff,work", "handoff,work,explore"].includes(keys.join(","))
    && obs.choices.every(c => pair(c, "label") && typeof c.key === "string" && !c.key.includes(","))
    && obs.recent.length <= 3 && obs.recent.every(o => pair(o, "result")
      && ["work", "explore", "handoff"].includes(o.key));
}

async function prepaid(config, sealed) {
  const { payload, signature } = JSON.parse(sealed);
  if (!/^[0-9a-f]{64}$/.test(signature) || !/^[\w-]{43}$/.test(config.signing)) return null;
  const key = await crypto.subtle.importKey("raw", encoder.encode(config.signing),
    { name: "HMAC", hash: "SHA-256" }, false, ["verify"]);
  const mac = Uint8Array.from(signature.match(/../g), pair => parseInt(pair, 16));
  if (!await crypto.subtle.verify("HMAC", key, mac, encoder.encode(payload))) return null;
  const grant = JSON.parse(payload);
  if (grant.world !== config.world || grant.max_nusd !== atlas.max_nusd
      || ![grant.calls, grant.start, grant.end].every(Number.isSafeInteger)
      || grant.calls < 1 || grant.calls * atlas.max_nusd > 7_990_000_000
      || grant.end - grant.start > 7 * 86_400_000
      || !/^https:\/\/[a-z0-9][a-z0-9-]{1,62}\.openai\.azure\.com$/.test(grant.origin)
      || !/^[a-zA-Z0-9_.-]{1,64}$/.test(grant.deployment) || !text(grant.key, 256)) return null;
  return { ...grant, signature };
}

function inWindow(grant) {
  const now = Date.now();
  return grant.start <= now && now + 10_000 < grant.end
    && grant.month === new Date(now + 10_000).toISOString().slice(0, 7)
    && grant.month === new Date(now).toISOString().slice(0, 7);
}

// The instruction, history format, schema and council domains are exported from
// world_adapter.Policy + Atlas Foundry. Only a bounded index can leave the model.
function menu(obs, config, deployment) {
  const { name, role, goal, location, energy } = obs;
  const recent = obs.recent.map(o => `${o.key}: ${o.result}`).join(", ");
  const task = recent ? atlas.history.replace("{task}", () => obs.task).replace("{recent}", () => recent) : obs.task;
  const from = patrons[obs.actor];
  const inspiration = { from, domain: atlas.domains[from] };
  const note = config.guidance?.[obs.world]?.[obs.actor];
  if (text(note, 280)) inspiration.advice = note;
  const labels = obs.choices.map(c => c.label);
  const content = JSON.stringify({ name, role, goal, location, energy, task, labels, inspiration });
  if (encoder.encode(content).length > 8192) throw new Error("Context too large");
  const body = structuredClone(atlas.request);
  body.model = deployment;
  body.messages[1].content = content;
  body.response_format.json_schema.schema.properties.choice.enum = labels.map((_, i) => i);
  return JSON.stringify(body);
}

async function select(obs, config, sealed, ledger, readJSON) {
  if (!sealed || sealed === "off") return ["off", 0];
  const grant = await prepaid(config, sealed);
  if (!grant || !inWindow(grant)) return ["inactive", 0];
  const body = menu(obs, config, grant.deployment);
  // Never send provider credentials, advice or observations to the storage object.
  const { signature, calls, end } = grant;
  if (!await ledger.reserve(signature, calls, end, obs.version) || !inWindow(grant)) return ["budget", 0];
  const response = await fetch(grant.origin + "/openai/v1/chat/completions", {
    method: "POST", redirect: "manual", signal: AbortSignal.timeout(6000),
    headers: { "Content-Type": "application/json", "api-key": grant.key }, body,
  });
  if (response.status !== 200) return ["provider", 0];
  const reply = await readJSON(response, 16384);
  const answer = reply?.choices?.[0];
  if (typeof reply?.model !== "string" || !/^gpt-5\.4-nano(?:-\d{4}-\d\d-\d\d)?$/.test(reply.model)
      || answer?.finish_reason !== "stop" || answer.message?.refusal
      || typeof answer.message?.content !== "string") return ["provider", 0];
  // Reject extra or duplicate keys, floats, booleans and invented commands.
  const match = /^\s*\{\s*"choice"\s*:\s*([012])\s*\}\s*$/.exec(answer.message?.content);
  return match && Number(match[1]) < obs.choices.length ? ["foundry", Number(match[1])] : ["invalid", 0];
}

export async function decide(obs, config, sealed, ledger, readJSON) {
  let source = "unavailable", index = 0;
  try {
    [source, index] = await select(obs, config, sealed, ledger, readJSON);
  } catch {
    // No inference retries, untrusted response text, exceptions or private guidance in logs.
  }
  console.log(JSON.stringify({ event: "crossing-decision", source }));
  return new Response(`${obs.world} ${obs.version} ${obs.actor} ${obs.choices[index].key} ${source}`);
}
