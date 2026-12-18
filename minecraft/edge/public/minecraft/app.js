import { aim, framing } from "./camera.js";

const $ = id => document.getElementById(id);
const crew = new Map([
  ["juniper", { name: "Juniper", color: "#ba473b", hair: "#a34a2b", skin: "#ffc599", shirt: "#d85d46" }],
  ["mei", { name: "Mei", color: "#305da5", hair: "#27263c", skin: "#ffce9e", shirt: "#578ee6" }],
  ["okafor", { name: "Mr. Okafor", color: "#177453", hair: "#e5dfcb", skin: "#945639", shirt: "#46a184" }],
  ["tasha", { name: "Tasha", color: "#995211", hair: "#49302c", skin: "#c77b4e", shirt: "#ffa94c" }],
  ["norm", { name: "Norm", color: "#8445a2", hair: "#603b31", skin: "#edaa82", shirt: "#ae75cb" }],
]);
let frame = $("map");
let feed, selected, manifest, viewer, api;
let feedError = false, terrainError = false, lastView;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function json(path, init) {
  const response = await fetch("./" + path, {
    cache: "no-store", redirect: "error", signal: AbortSignal.timeout(8000), ...init,
  });
  if (!response.ok) throw new Error("Request failed");
  return response.json();
}

// Small pixel portraits double as a color key for the markers in the world.
function portrait(id, person) {
  const canvas = el("canvas");
  canvas.width = canvas.height = 16;
  canvas.setAttribute("aria-hidden", "true");
  const context = canvas.getContext("2d");
  const rect = (color, ...box) => {
    context.fillStyle = color;
    context.fillRect(...box);
  };
  rect(person.shirt, 1, 13, 14, 3);
  rect(person.hair, 2, 3, 12, id === "juniper" ? 11 : 8);
  rect(person.hair, 4, 1, 8, 3);
  if (id === "mei") rect(person.hair, 10, 0, 5, 4);
  if (id === "tasha") rect(person.hair, 1, 2, 14, 6);
  if (id === "norm") rect(person.shirt, 3, 1, 10, 2);
  rect(person.skin, 3, 6, 10, 6);
  rect(person.skin, 5, 5, 7, 8);
  rect(person.skin, 6, 12, 4, 2);
  for (const x of [5, 10]) rect("#2a2224", x, 8, 1, 2);
  rect(id === "okafor" ? person.hair : "#884433", 7, 11, 2, 1);
  if (id === "okafor") rect(person.hair, 5, 12, 6, 1);
  return canvas;
}

for (const [id, person] of crew) {
  const row = el("button", "", "explorer");
  const details = el("span", "", "details");
  person.source = el("span", "waiting", "source");
  person.action = el("span", "Awaiting first position");
  person.event = el("code");
  details.append(el("strong", person.name), person.source, person.action, person.event);
  row.append(portrait(id, person), details);
  row.disabled = true;
  row.onclick = () => select(id);
  row.style.setProperty("--color", person.color);
  person.row = row;
  $("roster").append(row);
}

function select(id) {
  selected = id;
  $("all").hidden = !id;
  lastView = null;
  render();
}

function focusCrew() {
  if (!viewer?.map || !feed || !frame.clientHeight || !frame.clientWidth) return;
  // Follow movement and resizes until someone pans, zooms or orbits.
  const controls = viewer.controlsManager;
  if (lastView && (controls.position.x !== lastView.x || controls.position.z !== lastView.z ||
      ["angle", "rotation", "distance"].some(key => controls[key] !== lastView[key]))) return;
  const actors = feed.actors.filter(a => !selected || a.id === selected);
  const view = framing(actors, frame.clientWidth / frame.clientHeight);
  if (lastView && Object.keys(view).every(key => view[key] === lastView[key])) return;
  aim(frame.contentWindow.bluemap, view);
  lastView = view;
}

window.addEventListener("resize", focusCrew);

$("all").onclick = $("home").onclick = () => select(null);
$("closer").onclick = () => viewer.controlsManager.distance *= 0.7;
$("farther").onclick = () => viewer.controlsManager.distance *= 1.4;
$("orbit").onclick = () => viewer.controlsManager.rotation += Math.PI / 4;

function markerFor(id, person) {
  const marker = new api.HtmlMarker(id);
  // BlueMap HtmlMarker accepts raw HTML. Keep feed fields out of that parser.
  const pin = frame.contentDocument.createElement("button");
  const point = frame.contentDocument.createElement("span");
  Object.assign(point.style, {
    position: "absolute", width: "9px", height: "9px", borderRadius: "50%",
    background: person.color, border: "2px solid white", transform: "translate(-50%, -50%)",
    boxShadow: "0 1px 3px #11251e99", pointerEvents: "none",
  });
  pin.addEventListener("click", () => select(id));
  Object.assign(pin.style, {
    pointerEvents: "auto", cursor: "pointer", background: person.color, color: "white",
    border: "2px solid white", borderRadius: "14px", padding: "4px 9px",
    font: "bold 13px system-ui", whiteSpace: "nowrap", transform: "translate(-50%,calc(-100% - 9px))",
    boxShadow: "0 2px 6px #11251e77",
  });
  marker.element.append(point, pin);
  viewer.markers.add(marker);
  return { marker, pin };
}

function render() {
  if (!feed) return;
  $("mode").textContent = `${feed.paused ? "Paused" : "Active"} · ${feed.modelOff ? "Model off" : "Model enabled"}`;
  for (const actor of feed.actors) {
    const person = crew.get(actor.id);
    const active = selected === actor.id;
    person.row.disabled = false;
    person.row.setAttribute("aria-pressed", String(active));
    person.action.textContent = `${actor.action} · ${actor.result}`;
    person.source.textContent = actor.source;
    person.source.dataset.source = actor.source;
    person.event.textContent = actor.decisionId || "No decision yet";
    const coords = [actor.x, actor.y, actor.z].map(Math.floor).join(", ");
    person.row.title = `Locate ${person.name} at ${coords}`;
    if (!viewer?.map) continue;
    person.point ??= markerFor(actor.id, person);
    const { marker, pin } = person.point;
    marker.position.set(actor.x, actor.y, actor.z);
    pin.textContent = active ? `${person.name} · ${actor.action}` : person.name;
    pin.title = `${person.name} · ${coords}\n${actor.action} · ${actor.source} · ${actor.result}\n${actor.decisionId}`;
    pin.style.outline = active ? "3px solid #ffc85f" : "";
    pin.style.opacity = selected && !active ? ".65" : "1";
  }
  focusCrew();
  arrangeLabels();
}

let arranging = false;
function arrangeLabels() {
  if (!viewer || arranging) return;
  arranging = true;
  requestAnimationFrame(() => {
    arranging = false;
    const pins = [...crew.values()].map(p => p.point?.pin).filter(pin => pin?.isConnected);
    for (const pin of pins) pin.style.translate = "";
    const labels = pins.map(pin => ({ pin, box: pin.getBoundingClientRect() }))
      .sort((a, b) => b.box.top - a.box.top);
    const placed = [];
    for (const { pin, box } of labels) {
      let top = box.top;
      for (const other of placed) {
        if (box.left < other.right + 3 && box.right > other.left - 3 && top < other.bottom + 3 &&
            top + box.height > other.top - 3) top = other.top - box.height - 3;
      }
      if (top !== box.top) pin.style.translate = `0 ${top - box.top}px`;
      placed.push({ left: box.left, right: box.right, top, bottom: top + box.height });
    }
  });
}

function age(time) {
  const seconds = Math.max(0, Math.round((Date.now() - time) / 1000));
  return seconds < 60 ? `${seconds}s ago` : `${Math.floor(seconds / 60)}m ago`;
}

function freshness() {
  const stale = feedError || !feed || Math.abs(Date.now() - feed.time) > 10000;
  $("status").textContent = stale ? (feed ? "Stale positions" : "Waiting for feed") : feed.paused ? "Paused" : "Live";
  $("status").className = stale || feed?.paused ? "warn" : "live";
  $("age").textContent = feed ? age(feed.time) : "";
  const old = terrainError || !manifest || Math.abs(Date.now() - manifest.time) > 100000;
  $("terrain").textContent = manifest ? `${old ? "Stale terrain" : "Terrain sync"} · ${age(manifest.time)}` : "BlueMap 3D";
  $("terrain").className = old ? "warn" : "";
}

async function positions() {
  try {
    const data = await json("feed");
    if (!Number.isFinite(data.time) || data.actors.length !== crew.size ||
        new Set(data.actors.map(a => a.id)).size !== crew.size ||
        !data.actors.every(a => crew.has(a.id) && [a.x, a.y, a.z].every(Number.isFinite)))
      throw new Error("Incomplete feed");
    if (!feed || data.time >= feed.time) feed = data;
    feedError = false;
    render();
  } catch {
    feedError = true;
  }
  freshness();
}

async function connectMap() {
  viewer = null;
  $("tools").hidden = true;
  $("notice").hidden = false;
  $("map-title").textContent = "Opening the live world";
  $("map-copy").textContent = "Loading BlueMap’s 3D terrain.";
  const view = feed && framing(feed.actors, frame.clientWidth / frame.clientHeight || 1);
  const anchor = view ? `#crossing:${view.x}:${view.y}:${view.z}:${view.distance}:${view.rotation}:${view.angle}:0:0:perspective` : "";
  // A new texture table must get a fresh viewer even if only the URL fragment differs.
  const next = frame.cloneNode(false);
  next.src = "./map/" + anchor;
  frame.replaceWith(next);
  frame = next;
  const deadline = Date.now() + 20000;
  while (Date.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, 150));
    const child = frame.contentWindow;
    if (child.bluemap?.updateLoop && child.bluemap.mapViewer.map?.isLoaded &&
        child.bluemap.mapViewer.map.hiresTileManager.scene.children.length) {
      viewer = child.bluemap.mapViewer;
      api = child.BlueMap;
      viewer.map.data.voidColor.copy(viewer.map.data.skyColor);
      viewer.events.addEventListener("bluemapCameraMoved", arrangeLabels);
      lastView = null;
      for (const person of crew.values()) person.point = null;
      render();
      $("tools").hidden = false;
      $("notice").hidden = true;
      return;
    }
    if (frame.contentDocument.querySelector("#bm-app-err")) break;
  }
  throw new Error("BlueMap unavailable");
}

// BlueMap holds loaded meshes even after a file changes. Refresh only affected
// in-view tiles, preserving the camera, controls and the marker scene.
async function refreshTiles(files) {
  const map = viewer.map;
  const loads = [];
  let inFlight = false;
  viewer.clearTileCache();
  for (const [level, manager] of [map.hiresTileManager, ...map.lowresTileManager].entries()) {
    for (const tile of manager.tiles.values()) {
      const key = `maps/crossing/tiles/${level}/${api.pathFromCoords(tile.x, tile.z)}.${level ? "png" : "prbm"}`;
      if (!files[key] && !manifest.files[key]) continue;
      if (tile.loading) {
        if (files[key] !== manifest.files[key]) inFlight = true;
        continue;
      }
      if (!files[key]) tile.unload();
      else if (!tile.loaded || files[key] !== manifest.files[key]) {
        loads.push(tile.load(manager.tileLoader).then(() => {
          if (!tile.loaded && manager.tiles.get(api.hashTile(tile.x, tile.z)) === tile) inFlight = true;
        }));
      }
    }
  }
  await Promise.all(loads);
  if (inFlight) throw new Error("Terrain update incomplete");
}

async function terrain() {
  try {
    const next = await json("map/changes.json");
    if (!viewer || ["settings", "textures"].some(name => {
      const key = `maps/crossing/${name}.json`;
      return manifest?.files[key] !== next.files[key];
    })) {
      await connectMap();
    } else {
      await refreshTiles(next.files);
    }
    manifest = next;
    terrainError = false;
  } catch {
    terrainError = true;
    if (!viewer || !$("notice").hidden) {
      $("map-title").textContent = "Live terrain unavailable";
      $("map-copy").textContent = "Waiting for a complete BlueMap render. Check that WebGL2 is enabled.";
    }
  }
  freshness();
}

function ownerControls() {
  const panel = el("section", "", "panel owner");
  panel.innerHTML = `
    <div class="heading"><h2>Owner controls</h2><span class="label">Private</span></div>
    <fieldset disabled>
      <div class="actions"><button id="pause"></button><button id="model"></button></div>
      <form>
        <label>Explorer<select id="actor"></select></label>
        <label>Voice<select id="voice"></select></label>
        <label class="message">Private whisper<textarea id="message" required rows="2" maxlength="280"
          placeholder="Advice for their next eligible choice" autocomplete="off"></textarea></label>
        <button class="send">Send whisper</button>
      </form>
      <div class="actions"><p id="whisper"></p><button id="cancel">Withdraw</button></div>
    </fieldset>
    <p id="feedback" role="status">Checking owner access…</p>
    <details>
      <summary id="tally">Confirmed Foundry choices · last 35 minutes</summary>
      <div id="receipts"></div>
    </details>`;
  document.querySelector("main").append(panel);
  const fields = panel.querySelector("fieldset");
  const form = panel.querySelector("form");
  for (const [id, person] of crew) $("actor").add(new Option(person.name, id));
  for (const voice of ["direct", "ghost", "Gaia", "Aurum", "Vulcan", "Chronos", "Fortuna"])
    $("voice").add(new Option(voice, voice));
  let state, sending = false, revision = 0;
  const note = () => state?.whispers?.[$("actor").value];
  function update() {
    $("pause").textContent = state.paused ? "Resume explorers" : "Pause explorers";
    $("model").textContent = state.modelOff ? "Enable model" : "Turn model off";
    const last = note();
    const pending = !!last && !last.cancelled && last.resolved == null;
    $("cancel").hidden = !pending;
    form.querySelector(".send").disabled = pending;
    const status = pending ? "Pending" : last?.cancelled ? "Withdrawn" : last?.outcome || "Resolved";
    $("whisper").textContent = last ? `${status} · ${last.voice}: ${last.message}` : "No whisper for this explorer.";
    const counts = state.verified || {};
    const ready = [...crew.keys()].filter(id => counts[id] >= 2).length;
    $("tally").textContent = `${ready}/5 explorers with two confirmed Foundry choices · last 35 minutes`;
    const actor = $("actor").value;
    const rows = [...crew].map(([id, p]) => `${p.name}: ${counts[id] ?? 0}`);
    $("receipts").replaceChildren(el("p", rows.join(" · ")));
    for (const receipt of state.evidence?.[actor] || []) {
      $("receipts").append(el("p", `${receipt.decisionId} · ${receipt.options.join(", ")} → ` +
        `${receipt.choice} · ${receipt.source} · ${receipt.result}`));
    }
    const offer = state.offers?.[actor];
    if (offer) $("receipts").append(el("p", `Council offer: up to ${offer.quantity} permits, ${offer.cost} gold each.`));
    if (state.lessons?.[actor]) $("receipts").append(el("p", `Mission: ${state.lessons[actor]}`));
  }
  async function status(feedback = "") {
    if (sending) return;
    const request = ++revision;
    try {
      const data = await json("status");
      if (request !== revision) return;
      state = data;
      update();
      if (fields.disabled) $("feedback").textContent = feedback;
      fields.disabled = false;
    } catch {
      if (request !== revision) return;
      fields.disabled = true;
      $("whisper").textContent = "";
      $("receipts").replaceChildren();
      $("tally").textContent = "Private evidence unavailable";
      $("feedback").textContent = "Controls unavailable. Check your Access session.";
    }
  }
  async function command(body) {
    if (sending || fields.disabled) return;
    sending = fields.disabled = true;
    revision++;
    $("feedback").textContent = "Sending…";
    try {
      state = await json("command", {
        method: "POST", headers: { "Content-Type": "application/json", "X-Crossing": "owner" },
        body: JSON.stringify(body),
      });
      if (body.action === "whisper") $("message").value = "";
      update();
      $("feedback").textContent = "Accepted. Check the live feed for the server state.";
      sending = fields.disabled = false;
    } catch {
      sending = false;
      await status("Unconfirmed. Check the current state before sending again.");
    }
  }
  $("actor").onchange = () => {
    $("message").value = "";
    update();
  };
  $("pause").onclick = () => command({ action: state.paused ? "resume" : "pause" });
  $("model").onclick = () => command({ action: state.modelOff ? "model-on" : "model-off" });
  $("cancel").onclick = () => command({ action: "cancel_whisper", actor: $("actor").value, id: note().id });
  form.onsubmit = event => {
    event.preventDefault();
    const message = $("message").value.trim();
    if (message) command({ action: "whisper", actor: $("actor").value, voice: $("voice").value, message });
  };
  poll(status, 12000);
}

function poll(task, period) {
  let busy = false;
  async function tick() {
    if (document.hidden || busy) return;
    busy = true;
    try { await task(); } finally { busy = false; }
  }
  document.addEventListener("visibilitychange", tick);
  setInterval(tick, period);
  tick();
}

poll(positions, 4000);
poll(terrain, 20000);
setInterval(freshness, 1000);
if (location.origin === "https://world.mikegulik.com") ownerControls();
