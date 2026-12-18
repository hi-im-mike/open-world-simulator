import { aim, follow, framing } from "./camera.js";
import { avatars } from "./avatars.js";
import { crew, decisionLabel, portrait, showProfile, supplies } from "./explorers.js";

const $ = id => document.getElementById(id);
let frame = $("map");
let feed, selected, manifest, viewer, api, drawCrew;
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

for (const [id, person] of crew) {
  const row = el("button", "", "explorer");
  const details = el("span", "", "details");
  person.source = el("span", "waiting", "source");
  person.action = el("span", "Awaiting first position");
  person.supplies = el("span", "", "supplies");
  details.append(el("strong", person.name), person.source, person.action, person.supplies);
  row.append(portrait(id, person), details);
  row.disabled = true;
  row.onclick = () => select(id);
  row.style.setProperty("--color", person.color);
  person.row = row;
  $("roster").append(row);
}

function select(id) {
  const prior = selected;
  selected = id;
  $("all").hidden = !id;
  $("profile").hidden = !id;
  $("roster").hidden = $("hint").hidden = Boolean(id);
  $("panel-title").textContent = id ? "Explorer" : "Explorers";
  $("profile").scrollTop = 0;
  lastView = null;
  render();
  if (id) {
    void positions();
    $("all").focus({ preventScroll: true });
    if (matchMedia("(max-width: 860px)").matches) $("panel-title").scrollIntoView({ block: "center" });
  } else if (prior) crew.get(prior).row.focus({ preventScroll: true });
}

document.addEventListener("keydown", event => {
  if (event.key === "Escape" && !$("all").hidden) select(null);
});

function tracked() {
  return selected ? feed.actors.filter(a => a.id === selected) : feed.actors;
}

function focusCrew() {
  if (!viewer?.map || !feed || !frame.clientHeight || !frame.clientWidth) return;
  const view = follow(tracked(), frame.clientWidth / frame.clientHeight, viewer.controlsManager, lastView);
  if (!view) return;
  aim(frame.contentWindow.bluemap, view);
  lastView = view;
}

new ResizeObserver(focusCrew).observe(frame.parentElement);

$("all").onclick = $("home").onclick = () => select(null);
$("follow").onclick = () => {
  lastView = null;
  focusCrew();
  frame.scrollIntoView({ block: "nearest" });
};
$("closer").onclick = () => viewer.controlsManager.distance *= 0.7;
$("farther").onclick = () => viewer.controlsManager.distance *= 1.4;
$("orbit").onclick = () => viewer.controlsManager.rotation += Math.PI / 4;

function render() {
  if (!feed) return;
  $("mode").textContent = `${feed.paused ? "Paused" : "Active"} · ${feed.modelOff ? "Model off" : "Model enabled"}`;
  for (const actor of feed.actors) {
    const person = crew.get(actor.id);
    const active = selected === actor.id;
    person.row.disabled = false;
    person.row.setAttribute("aria-pressed", String(active));
    person.action.textContent = `${actor.action} · ${actor.result === "pending" ? "in progress" : actor.result}`;
    person.source.textContent = actor.source;
    person.source.dataset.source = actor.source;
    person.supplies.textContent = supplies(actor);
    const coords = [actor.x, actor.y, actor.z].map(Math.floor).join(", ");
    person.row.title = `Follow ${person.name} at ${coords} · ${decisionLabel(actor)}`;
  }
  if (selected) showProfile(selected, feed);
  focusCrew();
  if (viewer && api) drawCrew ??= avatars(frame, crew, select);
  drawCrew?.(feed.actors, selected);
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
        !data.actors.every(a => crew.has(a.id) && [a.x, a.y, a.z].every(Number.isFinite) &&
          [a.food, a.wood, a.stone].every(n => Number.isSafeInteger(n) && n >= 0) && a.food <= 20))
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
  api = null;
  drawCrew = null;
  $("tools").hidden = true;
  $("notice").hidden = false;
  $("map-title").textContent = "Opening the live world";
  $("map-copy").textContent = "Loading BlueMap’s 3D terrain.";
  const view = feed && framing(tracked(), frame.clientWidth / frame.clientHeight || 1);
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
    if (child.bluemap?.updateLoop && child.bluemap.mapViewer.map?.isLoaded) {
      // The feed can arrive after the map shell. Load the actual region
      // before waiting for tiles; the default map center may be unrendered.
      if (!viewer) {
        viewer = child.bluemap.mapViewer;
        lastView = null;
      }
      focusCrew();
      if (!viewer.map.hiresTileManager.scene.children.length) continue;
      api = child.BlueMap;
      viewer.map.data.voidColor.copy(viewer.map.data.skyColor);
      render();
      $("tools").hidden = false;
      $("notice").hidden = true;
      return;
    }
    if (frame.contentDocument.querySelector("#bm-app-err")) break;
  }
  viewer = null;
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
if (location.origin === "https://world.mikegulik.com") {
  const { ownerControls } = await import("./owner.js");
  ownerControls({ $, el, json, crew, poll });
}
