"use strict";

const byId = id => document.getElementById(id);
const element = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", `#${name}`);
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}

let feed = null;
let selected = null;
let failure = "";
let replay = null;
let timer = null;

// Freeze the event window on seek: rolling feed updates must not move a
// historical frame underneath the viewer. Terrain always comes from feed.
const frames = () => replay?.frames ?? feed.frames;
const index = () => replay?.index ?? frames().length - 1;
const current = () => frames()[index()];

const metrics = [
  ["deck", "Deck blocks", "bridge", 20],
  ["lights", "Lanterns", "lamp", 2],
  ["crossed", "Explorers across", "steps", 5],
  ["delivered", "Supply delivery", "parcel", 1],
].map(([key, label, symbol, target]) => {
  const row = element("div", "metric");
  const badge = element("span", "icon");
  badge.append(icon(symbol));
  const value = element("output");
  const track = element("div", "track");
  const fill = element("i");
  track.append(fill);
  row.append(badge, element("span", "", label), value, track);
  byId("progress").append(row);
  return frame => {
    const count = frame ? Number(frame[key]) : null;
    value.textContent = count === null ? `Goal: ${target}` : `${count} / ${target}`;
    fill.style.width = `${100 * (count ?? 0) / target}%`;
  };
});
metrics.forEach(update => update(null));

function ink(color) {
  const [r, g, b] = color.slice(1).match(/../g).map(hex => {
    const c = parseInt(hex, 16) / 255;
    return c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
  });
  return .2126 * r + .7152 * g + .0722 * b > .179 ? "#111" : "#fff";
}

function avatar(agent) {
  const badge = element("span", "avatar", agent.id[0].toUpperCase());
  badge.style.backgroundColor = agent.color;
  badge.style.color = ink(agent.color);
  badge.setAttribute("aria-hidden", "true");
  return badge;
}

function select(id) {
  selected = selected === id ? null : id;
  byId("entries").scrollTop = 0;
  render();
}

function renderRoster(frame) {
  byId("crew-empty").hidden = true;
  byId("clear").hidden = !selected;
  const roster = byId("roster");
  feed.agents.forEach((agent, i) => {
    // Keep focus on the same control while scrubbing or receiving updates.
    const person = roster.children[i] || element("button", "person");
    if (!person.parentNode) {
      person.onclick = () => select(agent.id);
      roster.append(person);
    }
    const active = selected === agent.id;
    person.setAttribute("aria-pressed", active);
    person.replaceChildren(avatar(agent), element("strong", "", agent.name),
      element("small", "", agent.role), icon("chevron"));
    if (active) {
      person.append(element("span", "goal", agent.goal));
      if (frame) {
        const [x, z] = frame.positions[i];
        person.append(element("span", "goal", `X ${x} · Z ${z}`));
      }
    }
  });
}
byId("clear").onclick = () => select(null);

function renderJournal() {
  const people = new Map(feed.agents.map(agent => [agent.id, agent]));
  byId("filter").textContent = people.get(selected)?.name ?? "";
  const list = byId("entries");
  const items = [];
  for (let i = index(); i >= 0; i--) {
    const event = frames()[i];
    if (!event.journal || (selected && event.actor !== selected)) continue;
    const actor = people.get(event.actor);
    const item = element("li");
    const button = element("button", "entry");
    const headline = element("strong", "", actor.name);
    headline.append(element("span", "action", ` · ${event.action}`));
    button.append(avatar(actor), headline, element("small", "", `Tick ${event.tick}`),
      element("span", "text", event.journal));
    button.title = `Replay tick ${event.tick}`;
    button.onclick = () => {
      seek(i);
      byId("timeline").focus();
      list.scrollTop = 0;
    };
    item.append(button);
    items.push(item);
  }
  list.replaceChildren(...items);
  byId("journal-empty").hidden = items.length > 0;
  byId("journal-empty").textContent = selected
    ? "No entries from this explorer through this frame."
    : "No journal entries received yet.";
}

function render() {
  const frame = current();
  metrics.forEach(update => update(frame));
  renderRoster(frame);
  renderJournal();
  byId("replay").hidden = !frame;
  if (frame) {
    const last = frames().length - 1;
    const timeline = byId("timeline");
    timeline.max = last;
    timeline.value = index();
    timeline.disabled = last === 0;
    timeline.setAttribute("aria-valuetext", `Tick ${frame.tick}, frame ${index() + 1} of ${last + 1}`);
    byId("tick").textContent = `Tick ${frame.tick}`;
    byId("prev").disabled = index() === 0;
    byId("next-frame").disabled = index() === last;
    byId("toggle").disabled = last === 0;
    byId("latest").disabled = !replay;
    byId("replay-note").hidden = !replay;
  }
  drawSoon();
}

function setPlaying(play) {
  clearInterval(timer);
  timer = null;
  if (play) {
    timer = setInterval(() => {
      replay.index++;
      if (index() >= frames().length - 1) setPlaying(false);
      render();
    }, 1400);
  }
  const toggle = byId("toggle");
  toggle.replaceChildren(icon(play ? "pause" : "play"));
  toggle.title = play ? "Pause replay" : "Play replay";
  toggle.setAttribute("aria-label", toggle.title);
}

function seek(i) {
  setPlaying(false);
  replay = i === null ? null : { frames: frames(), index: i };
  render();
}
byId("prev").onclick = () => seek(index() - 1);
byId("next-frame").onclick = () => seek(index() + 1);
byId("timeline").oninput = event => seek(Number(event.target.value));
byId("latest").onclick = () => seek(null);
byId("toggle").onclick = () => {
  if (timer) return setPlaying(false);
  if (index() === frames().length - 1) seek(0);
  setPlaying(true);
};

function age(ms) {
  if (ms < 5000) return "just now";
  for (const [unit, size] of [["d", 86400000], ["h", 3600000], ["m", 60000], ["s", 1000]]) {
    if (ms >= size) return `${Math.floor(ms / size)}${unit} ago`;
  }
}

function showEmpty(title, copy) {
  byId("empty").hidden = false;
  byId("empty-title").textContent = title;
  byId("empty-copy").textContent = copy;
  byId("map").hidden = byId("map-tools").hidden = true;
}

function updateStatus() {
  const status = byId("status");
  const warnings = [];
  if (!feed) {
    if (!failure) return;
    const waiting = failure === "missing";
    status.textContent = waiting ? "Awaiting data" : "Offline";
    status.dataset.state = waiting ? "idle" : "warn";
    showEmpty(waiting ? "Waiting for the first survey" : "The feed is unavailable",
      waiting ? "The map and journals will appear here when the world checks in."
        : "We’ll try again automatically. You can also refresh the feed above.");
    return;
  }
  const now = Date.now();
  const activityLate = now - feed.updated >= 60000;
  const terrainLate = now - feed.terrainAt >= 600000;
  status.textContent = failure ? "Offline" : activityLate ? "Delayed" : feed.paused ? "Paused" : "Live";
  status.dataset.state = failure || activityLate ? "warn" : feed.paused ? "idle" : "live";
  const activity = byId("activity-age");
  activity.textContent = `Activity · ${age(now - feed.updated)}`;
  activity.title = new Date(feed.updated).toLocaleString();
  const surface = byId("terrain-age");
  surface.textContent = `Latest terrain · ${age(now - feed.terrainAt)}`;
  surface.parentNode.title = new Date(feed.terrainAt).toLocaleString();
  surface.parentNode.classList.toggle("stale", terrainLate);
  if (failure) warnings.push("Feed unavailable. Showing the last received snapshot and retrying automatically.");
  if (activityLate) warnings.push("Activity is stale. Explorer positions and progress may be out of date.");
  if (terrainLate) warnings.push("The surface survey is over 10 minutes old.");
  byId("notice").hidden = warnings.length === 0;
  byId("notice").textContent = warnings.join(" ");
}

// The edge validates the full schema; reject incomplete snapshots here so a
// bad refresh cannot replace the last usable view.
function usable(data) {
  const ids = ["juniper", "mei", "okafor", "tasha", "norm"];
  return Number.isFinite(data?.updated) && Number.isFinite(data.terrainAt) &&
    typeof data.paused === "boolean" && data.agents?.length === ids.length &&
    ids.every((id, i) => {
      const agent = data.agents[i];
      return agent.id === id && /^#[\da-f]{6}$/i.test(agent.color) &&
        [agent.name, agent.role, agent.goal].every(value => typeof value === "string");
    }) &&
    Array.isArray(data.terrain) && data.terrain.every(([x, y, z, kind]) =>
      [x, y, z].every(Number.isFinite) && typeof kind === "string") &&
    Array.isArray(data.frames) && data.frames.every(f =>
      ids.includes(f.actor) && typeof f.action === "string" && typeof f.journal === "string" &&
      [f.tick, f.deck, f.lights, f.crossed].every(Number.isInteger) &&
      typeof f.delivered === "boolean" && f.positions.length === ids.length &&
      f.positions.every(p => p.length === 2 && p.every(Number.isFinite)));
}

async function refresh() {
  const button = byId("refresh-feed");
  if (button.disabled || document.hidden) return;
  button.disabled = true;
  try {
    const response = await fetch("./feed", { cache: "no-store", signal: AbortSignal.timeout(12000) });
    if (!response.ok) {
      failure = response.status === 404 ? "missing" : "offline";
      return;
    }
    const next = await response.json();
    if (!usable(next)) throw new Error("Incomplete snapshot");
    feed = next;
    failure = "";
  } catch {
    failure = "offline";
  } finally {
    button.disabled = false;
    updateStatus();
  }
  if (!failure) render();
}

function addOwnerControls() {
  const panel = element("section", "panel owner");
  panel.append(element("h2", "", "Owner controls"),
    element("p", "", "Commands affect the running world, even during replay."));
  const message = element("p");
  message.setAttribute("role", "status");
  const commands = [
    ["pause", "Pause"], ["resume", "Resume"], ["reassign", "Reassign"], ["model-off", "Turn model off"],
  ];
  const buttons = commands.map(([action, label]) => {
    const button = element("button", "", label);
    button.onclick = async () => {
      buttons.forEach(b => b.disabled = true);
      message.textContent = "Sending command…";
      try {
        const response = await fetch("./command", {
          method: "POST", redirect: "error", cache: "no-store", signal: AbortSignal.timeout(12000),
          headers: { "Content-Type": "application/json", "X-Crossing": "owner" },
          body: JSON.stringify({ action }),
        });
        message.textContent = response.ok ? `${label} queued. Waiting for the world to process it.`
          : response.status === 429 ? "Command queue busy. Try again shortly."
          : "The command was declined.";
      } catch {
        message.textContent = "Could not confirm delivery. Check the world before retrying.";
      } finally {
        buttons.forEach(b => b.disabled = false);
      }
    };
    return button;
  });
  panel.append(...buttons, message);
  document.querySelector("main").append(panel);
}

if (location.hostname === "world.mikegulik.com") addOwnerControls();

// Orthographic surface renderer. Each reported column has one top face;
// exposed sides give the survey relief without reconstructing old blocks.
const canvas = byId("map");
const ctx = canvas.getContext("2d");
const clamp = (v, min, max) => Math.min(max, Math.max(min, v));
const defaults = { yaw: -.38, pitch: .66, zoom: 1 };
let camera = { ...defaults };
let pins = [];
let scheduled = false;

const palette = {
  grass_block: ["#94c969", "#77b35b", "#85c064", "#9dcc70"],
  water: ["#56b8cd", "#4faec8", "#52b4c9", "#62bfd1"],
  oak_log: ["#cc995b"], oak_planks: ["#edbb79", "#e4ac67", "#dda562"],
  lantern: ["#ffe490"], chest: ["#cc813b"], dirt: ["#b28465"],
  cobblestone: ["#99a6a0", "#a7afa6", "#889e98"],
};

// Draw in local block coordinates. Surface details are deterministic so a
// stationary patch of grass or water never flickers as the camera turns.
function paintTop(kind, seed, size) {
  const colors = Object.hasOwn(palette, kind) ? palette[kind] : ["#adb5ac"];
  ctx.fillStyle = colors[seed % colors.length];
  ctx.fillRect(-.013, -.013, 1.026, 1.026);
  if (kind === "grass_block") {
    ctx.fillStyle = "#4b8f4844";
    ctx.fillRect(.12 + seed % 6 / 10, .24, .12, .15);
    ctx.fillStyle = "#fafba65c";
    ctx.fillRect(.15 + seed % 7 / 10, .45 + seed % 4 / 10, .16, .12);
  } else if (kind === "water") {
    if (seed % 3 === 0) {
      ctx.fillStyle = "#c8f7f899";
      ctx.fillRect(.12, .2 + seed % 5 / 10, .56, .07);
      ctx.fillRect(.58, .37 + seed % 5 / 10, .27, .06);
    }
  } else {
    ctx.lineWidth = 1 / size;
    ctx.strokeStyle = "#49382770";
    ctx.strokeRect(0, 0, 1, 1);
    if (kind.endsWith("_planks")) {
      ctx.fillStyle = "#955b397f";
      ctx.fillRect(.48, 0, .035, 1);
      ctx.fillRect(.18, .1, .04, .42);
      ctx.fillRect(.8, .62, .045, .26);
    } else if (kind.endsWith("_log")) {
      ctx.strokeRect(.14, .14, .72, .72);
      ctx.strokeRect(.32, .32, .36, .36);
    } else if (kind === "lantern" || kind === "chest") {
      ctx.lineWidth = .1;
      ctx.strokeStyle = "#604632";
      ctx.strokeRect(.05, .05, .9, .9);
      ctx.fillStyle = "#604632";
      ctx.fillRect(.39, .37, .22, .26);
    }
  }
}

function drawTerrain(width, height) {
  const { yaw, pitch, zoom } = camera;
  const c = Math.cos(yaw), s = Math.sin(yaw);
  const rise = Math.cos(pitch), tilt = Math.sin(pitch);
  const horizontal = (x, z) => x * c - z * s;
  const depth = (x, z) => x * s + z * c;
  const tiles = feed.terrain.slice().sort((a, b) => depth(a[0] - b[0], a[2] - b[2]));
  const heights = new Map(tiles.map(([x, y, z]) => [`${x},${z}`, y]));
  const floor = Math.min(...heights.values()) - 1.4;
  const level = (x, z) => heights.get(`${x},${z}`) ?? floor;
  const half = (Math.abs(c) + Math.abs(s)) / 2;
  const left = Math.min(...tiles.map(([x, , z]) => horizontal(x, z))) - half;
  const right = Math.max(...tiles.map(([x, , z]) => horizontal(x, z))) + half;
  const top = Math.min(...tiles.map(([x, y, z]) => (depth(x, z) - half) * tilt - y * rise));
  const bottom = Math.max(...tiles.map(([x, , z]) => (depth(x, z) + half) * tilt - floor * rise));
  const unit = Math.min((width - 38) / (right - left), (height - 106) / (bottom - top)) * zoom;
  const focus = current()?.positions[feed.agents.findIndex(a => a.id === selected)];
  let centerX = (left + right) / 2, centerY = (top + bottom) / 2;
  if (focus && zoom > 1) {
    const [x, z] = focus;
    const weight = 1 - 1 / zoom;
    centerX += weight * (horizontal(x, z) - centerX);
    centerY += weight * (depth(x, z) * tilt - level(x, z) * rise - centerY);
  }
  const point = (x, y, z) => [
    width / 2 + unit * (horizontal(x, z) - centerX),
    height / 2 + unit * (depth(x, z) * tilt - y * rise - centerY),
  ];
  document.querySelector(".compass").style.setProperty("--north", `${Math.atan2(s, c * tilt)}rad`);

  // A shadow follows the footprint, not the camera's bounding rectangle.
  ctx.save();
  ctx.translate(...point(-8.5, floor - .32, -7.5));
  ctx.transform(c * unit, s * unit * tilt, -s * unit, c * unit * tilt, 0, 0);
  ctx.fillStyle = "#234e4740";
  ctx.shadowColor = "#35635855";
  ctx.shadowBlur = 16;
  ctx.fillRect(0, 0, 26, 15);
  ctx.restore();

  for (const [x, y, z, kind] of tiles) {
    const seed = ((x + 10) * 773 + (z + 9) * 257 + x * z * 23) % 137;
    // Project a vertical strip along each camera-facing edge and clip it
    // against its neighbor. The two remaining sides are always hidden.
    function side(dx, dz) {
      const drop = y - level(x + dx, z + dz);
      if (drop <= 0) return;
      ctx.save();
      ctx.translate(...point(x + (dx - Math.abs(dz)) / 2, y, z + (dz - Math.abs(dx)) / 2));
      ctx.transform((dx ? -s : c) * unit, (dx ? c : s) * tilt * unit, 0, rise * unit, 0, 0);
      ctx.fillStyle = kind === "water" ? "#3397b4" : "#a36f50";
      ctx.fillRect(-.01, 0, 1.02, drop);
      const sideColors = {
        grass_block: "#6ba252", oak_planks: "#bf844a", oak_log: "#825237",
        cobblestone: "#7e8984", chest: "#ab622c", lantern: "#ffae3f",
      };
      if (Object.hasOwn(sideColors, kind)) {
        ctx.fillStyle = sideColors[kind];
        ctx.fillRect(-.01, 0, 1.02, Math.min(drop, kind === "grass_block" ? .27 : 1));
      }
      if (kind === "lantern" || kind === "chest") {
        ctx.fillStyle = "#634532";
        ctx.fillRect(0, .04, 1, .12);
        ctx.fillRect(0, .8, 1, .2);
        ctx.fillStyle = "#fff2a2";
        ctx.fillRect(.31, .21, .38, kind === "lantern" ? .52 : .2);
      }
      ctx.fillStyle = dx ? "#27304045" : "#35212613";
      ctx.fillRect(0, 0, 1, drop);
      ctx.restore();
    }
    if (Math.abs(s) > .001) side(Math.sign(s), 0);
    if (Math.abs(c) > .001) side(0, Math.sign(c));
    ctx.save();
    ctx.translate(...point(x - .5, y, z - .5));
    ctx.transform(c * unit, s * unit * tilt, -s * unit, c * unit * tilt, 0, 0);
    paintTop(kind, seed, unit);
    ctx.restore();
  }
  return (x, z) => point(x, level(x, z), z);
}

function disc(x, y, radius, color) {
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, 2 * Math.PI);
  ctx.fill();
}

function drawPins(width, height, project) {
  pins = [];
  if (!current()) return;
  const radius = 16;
  // Fan out crowded labels while leaving each anchor on its recorded cell.
  current().positions.forEach(([x, z], i) => {
    const agent = feed.agents[i];
    const [ax, ay] = project(x, z);
    if (ax < 0 || ax > width || ay < 0 || ay > height) return;
    let best = Infinity, px, py;
    const spacing = 2 * radius + 13;
    for (let row = -3; row <= 2; row++) {
      for (let col = -3; col <= 3; col++) {
        const tx = clamp(ax + col * spacing, radius + 5, width - radius - 5);
        const ty = clamp(ay - spacing + row * spacing, 75, height - 78);
        const crowded = pins.some(p => Math.hypot(tx - p.px, ty - p.py) < spacing - 1);
        const score = (crowded ? 1000 : 0) + Math.hypot(tx - ax, ty - ay + spacing)
          + (Math.hypot(tx - ax, ty - ay) < radius * 2 ? 200 : 0);
        if (score < best) { best = score; px = tx; py = ty; }
      }
    }
    pins.push({ agent, px, py });
    ctx.beginPath();
    ctx.moveTo(ax, ay);
    ctx.lineTo(px, py);
    ctx.lineWidth = 4;
    ctx.strokeStyle = "#fffefa";
    ctx.stroke();
    ctx.lineWidth = 2;
    ctx.strokeStyle = agent.color;
    ctx.stroke();
    disc(ax, ay, 6, "#fffefa");
    disc(ax, ay, 4, agent.color);
  });
  ctx.font = `bold ${radius}px system-ui, sans-serif`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  for (const { agent, px, py } of pins) {
    ctx.shadowBlur = 6;
    ctx.shadowColor = "#14353570";
    if (selected === agent.id) disc(px, py, radius + 6, "#153a30");
    disc(px, py, radius + 3, "#fffefa");
    ctx.shadowBlur = 0;
    disc(px, py, radius, agent.color);
    ctx.fillStyle = ink(agent.color);
    ctx.fillText(agent.id[0].toUpperCase(), px, py + .5);
  }
}

function drawSoon() {
  if (scheduled || !feed) return;
  scheduled = true;
  requestAnimationFrame(() => {
    scheduled = false;
    if (!ctx || !feed.terrain.length) {
      showEmpty("Map unavailable", "You can still follow the crossing in the explorer list and journal.");
      return;
    }
    byId("empty").hidden = true;
    canvas.hidden = byId("map-tools").hidden = false;
    const { clientWidth: width, clientHeight: height } = canvas;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    ctx.scale(ratio, ratio);
    const project = drawTerrain(width, height);
    drawPins(width, height, project);
  });
}

function orbit(yaw, pitch) {
  camera.yaw += yaw;
  camera.pitch = clamp(camera.pitch + pitch, .3, 1.32);
  drawSoon();
}
function zoom(factor) {
  camera.zoom = clamp(camera.zoom * factor, .65, 2.5);
  drawSoon();
}
function reset() {
  camera = { ...defaults };
  drawSoon();
}
byId("zoom-in").onclick = () => zoom(1.2);
byId("zoom-out").onclick = () => zoom(1 / 1.2);
byId("reset").onclick = reset;
canvas.onkeydown = event => {
  switch (event.key) {
    case "ArrowLeft": orbit(.15, 0); break;
    case "ArrowRight": orbit(-.15, 0); break;
    case "ArrowUp": orbit(0, .1); break;
    case "ArrowDown": orbit(0, -.1); break;
    case "+": case "=": zoom(1.2); break;
    case "-": zoom(1 / 1.2); break;
    case "Home": reset(); break;
    default: return;
  }
  event.preventDefault();
};
let drag = null;
const hit = event => pins.find(p => Math.hypot(event.offsetX - p.px, event.offsetY - p.py) < 22);
canvas.onpointerdown = event => {
  if (event.button !== 0 || !event.isPrimary) return;
  canvas.setPointerCapture(event.pointerId);
  drag = { x: event.clientX, y: event.clientY, moved: false };
};
canvas.onpointermove = event => {
  if (!event.isPrimary) return;
  if (!drag) {
    const agent = hit(event)?.agent;
    canvas.style.cursor = agent ? "pointer" : "";
    canvas.title = agent?.name ?? "";
    return;
  }
  const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
  if (!drag.moved && Math.hypot(dx, dy) < 4) return;
  orbit(-dx * .009, dy * .006);
  drag = { x: event.clientX, y: event.clientY, moved: true };
};
canvas.onpointerup = event => {
  if (!event.isPrimary || !drag) return;
  const pin = hit(event);
  if (!drag.moved && pin) select(pin.agent.id);
  drag = null;
};
canvas.onlostpointercapture = () => { drag = null; };
window.addEventListener("resize", drawSoon);

byId("refresh-feed").onclick = refresh;
document.addEventListener("visibilitychange", () => {
  if (document.hidden) setPlaying(false);
  else refresh();
});
setInterval(() => { if (!document.hidden) updateStatus(); }, 5000);
setInterval(refresh, 30000);
refresh();
