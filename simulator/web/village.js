// Village viewer: every agent comes from the frame's roster, so new personas appear without code.
import {player} from "./player.js";

const $ = selector => document.querySelector(selector);
const entries = $("#entries"), dialog = $("dialog"), scrub = $("#scrub");
const query = new URLSearchParams(location.search);
const integrated = document.body.hasAttribute("data-live");
const live = integrated && !query.has("turn") && !query.has("replay");
const PORTRAITS = new Set(["juniper", "tasha", "okafor", "mei"]);
const TINTS = ["#a33930", "#2f5d8a", "#27634f", "#d49a2a", "#6d4c8f", "#3f7f7a", "#8a5a3c", "#c05a7a"];
const ACTIVITY = {
  build: "Building", stock: "Stocking", collect: "Collecting from", repair: "Repairing at", light: "Lighting",
  play: "Playing with", sit: "Sitting at", read: "Reading", arrange: "Arranging", remove: "Taking down",
  report: "Writing home about",
};
$(".player").hidden = live;
$(".live-bar").hidden = !live;
$("#go-live").hidden = !integrated || live;
let view, tab = "journal", mode = query.get("view") === "2d" ? "2d" : "3d", scene3d = null, drawn2d = null, noGL = false;
let focus = /^[a-z][a-z0-9-]{0,63}$/.test(query.get("agent") ?? "") ? query.get("agent") : null;

function el(tag, text = "", cls = "") {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  return node;
}

function icon(id) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", `#i-${id}`);
  svg.append(use);
  return svg;
}

export function tint(agent) {
  if (agent.color) return agent.color;
  let hash = 0;
  for (const c of agent.name) hash = (hash * 31 + c.charCodeAt(0)) >>> 0;
  return TINTS[hash % TINTS.length];
}

// Where each agent stands: in a row along the front of their current plot, in roster order.
export function spots(frame) {
  const groups = {};
  for (const id of frame.order) (groups[frame.agents[id].location] ??= []).push(id);
  const out = {};
  for (const [key, ids] of Object.entries(groups)) {
    const place = frame.places[key];
    ids.forEach((id, i) => {
      out[id] = [place.at[0] + (i - (ids.length - 1) / 2) * 0.95, place.at[1] + place.size[1] / 2 + 0.9];
    });
  }
  return out;
}

function portrait(agent) {
  if (agent.avatar && PORTRAITS.has(agent.avatar)) {
    const img = new Image();
    img.src = `/${agent.avatar}.webp`;
    img.alt = "";
    return img;
  }
  const initial = el("strong", agent.name[0]);
  initial.style.background = tint(agent);
  initial.style.color = "#fff";
  return initial;
}

const name = id => view.agents[id]?.name ?? id;
const placeName = key => view.places[key]?.name ?? key;

function modal(title, ...nodes) {
  pause();
  $("#modal-title").textContent = title;
  $("#content").replaceChildren(...nodes);
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
}

function note(title, body) {
  const article = el("article", "", "entry");
  article.append(el("h3", title));
  if (body) article.append(el("p", body));
  return article;
}

function links(...buttons) {
  const row = el("div", "", "links");
  row.append(...buttons);
  return row;
}

function jump(turn, label = `Turn ${turn}`) {
  const button = el("button", label, "jump");
  if (live) {
    const moment = view.moments[turn] ?? view.journal.find(e => e.version === turn);
    button.disabled = !moment;
    button.onclick = () => modal(`Turn ${turn}`, note(`${name(moment.agent)} · ${placeName(moment.location)}`, moment.text));
    return button;
  }
  button.onclick = () => {
    dialog.close();
    replay.seek(turn);
  };
  return button;
}

// ---- 2D fallback map ----------------------------------------------------------------------

function map2d(container) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.classList.add("village-map");
  svg.setAttribute("role", "img");
  container.append(svg);
  const node = (tag, attrs, parent = svg) => {
    const n = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    parent.append(n);
    return n;
  };
  return {
    update(frame, current) {
      const xs = Object.values(frame.places).flatMap(p => [p.at[0] - p.size[0] / 2, p.at[0] + p.size[0] / 2]);
      const zs = Object.values(frame.places).flatMap(p => [p.at[1] - p.size[1] / 2, p.at[1] + p.size[1] / 2 + 2]);
      const [x0, x1, z0, z1] = [Math.min(...xs) - 3, Math.max(...xs) + 3, Math.min(...zs) - 3, Math.max(...zs) + 2];
      svg.setAttribute("viewBox", `${x0} ${z0} ${x1 - x0} ${z1 - z0}`);
      svg.setAttribute("aria-label", `Map of ${frame.worldName}`);
      svg.replaceChildren();
      node("rect", {x: x0, y: z0, width: x1 - x0, height: z1 - z0, class: "ground"});
      for (const [key, place] of Object.entries(frame.places)) {
        const [x, z] = place.at, [w, d] = place.size;
        node("rect", {x: x - w / 2, y: z - d / 2, width: w, height: d, rx: 0.4, class: place.crafting ? "plot crafting" : "plot"});
        const text = node("text", {x, y: z - d / 2 - 0.5, class: "plot-name"});
        text.textContent = place.name;
      }
      for (const obj of Object.values(frame.objects)) {
        if (obj.removed || !obj.place) continue;
        const place = frame.places[obj.place];
        const [w, d] = obj.footprint;
        const g = node("g", {transform: `translate(${place.at[0] + obj.x} ${place.at[1] + obj.z}) rotate(${-obj.rotation})`, class: "made"});
        node("rect", {x: -w / 2, y: -d / 2, width: w, height: d, rx: 0.08, fill: obj.design.parts.find(p => !p.cut).color}, g);
        const title = node("title", {}, g);
        title.textContent = `${obj.name} · ${obj.function}`;
      }
      for (const [id, [x, z]] of Object.entries(spots(frame))) {
        const agent = frame.agents[id];
        const g = node("g", {class: id === current ? "walker focus" : "walker", tabindex: 0, role: "button",
                              "aria-label": `Follow ${agent.name}`});
        node("circle", {cx: x, cy: z, r: 0.42, fill: tint(agent)}, g);
        const text = node("text", {x, y: z + 0.16, class: "initial"}, g);
        text.textContent = agent.name[0];
        const hint = node("title", {}, g);
        hint.textContent = `${agent.name} · ${agent.role}`;
        if (id === current) {
          const label = node("text", {x, y: z + 1.05, class: "walker-name"}, g);
          label.textContent = agent.name;
        }
        g.addEventListener("click", () => select(id));
        g.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") select(id); });
      }
    },
    dispose() { svg.remove(); },
  };
}

async function setMode(next) {
  mode = next;
  const host = $("#scene");
  scene3d?.dispose();
  drawn2d?.dispose();
  scene3d = drawn2d = null;
  if (mode === "3d") {
    try {
      const {createScene} = await import("./village3d.js");
      scene3d = createScene(host, {onSelect: select, spots, tint});
    } catch {
      mode = "2d";
      noGL = true;
    }
  }
  if (mode === "2d") drawn2d = map2d(host);
  const toggle = $("#view-toggle");
  toggle.textContent = mode === "3d" ? "Map view" : "3D view";
  toggle.hidden = noGL;
  if (noGL && !$(".map-note")) $(".map").append(el("p", "3D isn't available in this browser, so this is the map view.", "map-note"));
  if (view) (scene3d ?? drawn2d).update(view, view.agent);
}

// ---- panels ---------------------------------------------------------------------------------

function activity(agent) {
  if (agent.note) return agent.note;
  if (agent.claim) return `${ACTIVITY[agent.claim.kind] ?? "Working on"} the ${agent.claim.title.toLowerCase()}`;
  if (agent.waiting) return agent.waiting;
  return agent.next ? `Next: ${agent.next}` : "";
}

function rosterCard(id) {
  const agent = view.agents[id];
  const card = el("button", "", "villager-card");
  card.setAttribute("aria-pressed", id === view.agent);
  card.title = agent.goal;
  const face = el("div", "", "portrait");
  face.append(portrait(agent));
  const text = el("div", "", "villager-text");
  const head = el("strong", agent.name);
  text.append(head, el("span", `${agent.role} · ${placeName(agent.location)}`, "where"));
  const doing = el("span", activity(agent), agent.waiting && !agent.claim && !agent.note ? "doing idle" : "doing");
  text.append(doing);
  card.append(face, text);
  card.onclick = () => select(id);
  return card;
}

function rosterPanel() {
  let panel = $(".roster");
  if (!panel) {
    panel = el("section", "", "roster");
    panel.setAttribute("aria-label", "Villagers");
    $("#status").before(panel);
  }
  const busy = view.order.filter(id => !view.agents[id].waiting || view.agents[id].claim).length;
  const head = el("div", "", "roster-head");
  head.append(el("h2", `Villagers · ${view.order.length}`),
              el("span", view.settled ? "Everyone is waiting for news" : `${busy} busy`, "roster-state"));
  const list = el("div", "", "roster-list");
  list.append(...view.order.map(rosterCard));
  panel.replaceChildren(head, list);
}

function designNode(obj) {
  const box = el("div", "", "design");
  const [w, h, d] = obj.size;
  box.append(el("p", `${obj.function} · ${w} × ${h} × ${d} m · ${obj.design.parts.length} parts · mesh ${obj.meshStatus}`, "caption"));
  const list = el("ul", "", "parts");
  for (const part of obj.design.parts) {
    const item = el("li", `${part.id} — ${part.shape}${part.cut ? " (cut)" : ""}`);
    const swatch = el("span", "", "swatch");
    swatch.style.background = part.color;
    item.prepend(swatch);
    list.append(item);
  }
  box.append(list);
  if (scene3d && obj.place) {
    const look = el("button", "Look at it", "jump");
    look.onclick = () => { dialog.close(); scene3d.frameObject(obj.id); };
    box.append(look);
  }
  return box;
}

function showObject(id) {
  const obj = view.objects[id];
  if (!obj) return;
  modal(obj.name, el("p", `Made by ${name(obj.creator)} for ${view.tasks[obj.task]?.title ?? "the village"}.`), designNode(obj));
}

function journalEvent(event) {
  const {version, action, location, text} = event;
  const op = action.op;
  const title = {
    travel: "On the move", rest: "A little rest", request: "A new request", claim: "Taking it on",
    report: `Letter to ${view.recipient}`, publish: action.title, join: "Arrived",
    modify_world: {create: "Designed something new", place: "Put it in place", move: "Moved it", rotate: "Turned it",
                   use: "Put it to use", remove: "Took it down"}[op],
  }[action.type] ?? action.type;
  const article = note(title, action.type === "report" ? "I wrote home about what we did." : text);
  const meta = el("div", "", "meta");
  meta.append(el("span", `Turn ${version}`, "number"), icon("pin"), placeName(location));
  article.prepend(meta);
  if (live && event.decision) article.append(el("small", event.decision, "caption"));
  if (version === view.turn) article.classList.add("current");
  const row = links();
  if (!live && version !== view.turn) row.append(jump(version, "Return to this moment"));
  if (action.type === "report") {
    const open = el("button", "Read the letter", "jump");
    open.onclick = () => showLetter(event);
    row.append(open);
  }
  const objectId = action.object ?? (op === "create" ? view.tasks[action.task]?.object : null);
  if (objectId && view.objects[objectId]) {
    const open = el("button", op === "create" ? "See the design" : "See it", "jump");
    open.onclick = () => showObject(objectId);
    row.append(open);
  }
  if (row.childElementCount) article.append(row);
  return article;
}

function taskEntry(task) {
  const article = note(task.title);
  const meta = el("div", "", "meta");
  meta.append(el("span", `Turn ${task.opened}`, "number"), icon("pin"), placeName(task.place));
  article.prepend(meta);
  article.append(el("p", `${name(task.requester)} asked: ${task.brief}`));
  const steps = el("ol", "", "steps");
  task.steps.forEach((step, i) => {
    const state = step.done ? "done" : step.owner ? "claimed" : i === task.current ? "open" : "later";
    const who = step.done ? `${name(step.by)} · turn ${step.done}` : step.owner ? `${name(step.owner)} is on it` :
      i === task.current ? (task.waiting ?? "Open") : "Later";
    const item = el("li", "", state);
    item.append(el("b", step.kind), el("span", who));
    steps.append(item);
  });
  article.append(steps);
  if (task.object && view.objects[task.object]) {
    const open = el("button", `See ${view.objects[task.object].name}`, "jump");
    open.onclick = () => showObject(task.object);
    article.append(links(open));
  }
  return article;
}

function journal() {
  document.querySelectorAll("[data-tab]").forEach(button => {
    button.setAttribute("aria-pressed", button.dataset.tab === tab);
  });
  entries.replaceChildren();
  if (tab === "journal") {
    for (const event of [...view.journal].reverse()) entries.append(journalEvent(event));
    const start = note("A new day", view.goal);
    if (!view.journal.length) {
      start.classList.add("current");
      start.append(el("p", live ? "The village advances automatically. Select someone to follow them." :
        "Press play to follow along, or select someone in the village.", "hint"));
    } else if (live) {
      entries.append(note("Saved in this world", "Showing the latest 30 entries. Earlier turns stay in the local save."));
      return;
    }
    entries.append(start);
  } else if (tab === "tasks") {
    const tasks = Object.values(view.tasks).sort((a, b) => (a.done !== null) - (b.done !== null) || b.opened - a.opened);
    for (const task of tasks) entries.append(taskEntry(task));
    if (!tasks.length) entries.append(note("No requests yet", "Someone will ask the village for help soon."));
  } else {
    for (const m of [...view.inbox].reverse()) {
      const article = note(`From ${name(m.from)}`, m.text);
      const meta = el("div", "", "meta");
      meta.append(el("span", `Turn ${m.turn}`, "number"));
      article.prepend(meta);
      entries.append(article);
    }
    if (!view.inbox.length) entries.append(note("No messages yet", "Hand-offs and news addressed to this villager appear here."));
  }
  entries.scrollTop = 0;
}

function showSite() {
  const site = view.site;
  if (!site || !view.preview) return;
  const iframe = el("iframe");
  iframe.title = site.page.title;
  iframe.setAttribute("sandbox", "");
  iframe.referrerPolicy = "no-referrer";
  iframe.srcdoc = view.preview;
  modal(site.page.title, el("p", `Revision ${site.revision} · Turn ${site.turn} · Local sandbox`, "caption"), iframe);
}

function showLetter(event = view.letter) {
  if (!event) return;
  const letter = el("div", "", "letter");
  for (const line of event.text.split("\n")) letter.append(el("p", line.trim().replace(/ \[[#\d, ]+\]:/, ":")));
  modal(`Letter to ${view.recipient}`, letter, el("h3", "Moments behind the letter"), links(...event.sources.map(n => jump(n))));
}

function showRoster() {
  modal("Villagers", ...view.order.map(id => {
    const agent = view.agents[id];
    const row = el("button", "", "person-row");
    const face = el("div", "", "portrait");
    face.append(portrait(agent));
    const details = el("div");
    details.append(el("strong", agent.name), `${agent.role} · ${agent.goal}`);
    row.append(face, details, icon("arrow"));
    row.onclick = () => { dialog.close(); select(id); };
    return row;
  }));
}

function select(id) {
  if (!view?.agents[id] || id === view.agent) return;
  focus = id;
  const url = new URL(location.href);
  url.searchParams.set("agent", id);
  history.replaceState(null, "", url);
  if (live) refreshNow?.();
  else replay.seek(view.turn);
}

let initialized = false;
function init() {
  initialized = true;
  document.title = $("h1").textContent = `Watch ${view.worldName}`;
  $(".brand p").textContent = "A village that builds what it needs";
  $("#letter span").textContent = `Letter to ${view.recipient}`;
  const [, tasks, messages] = document.querySelectorAll("[data-tab]");
  tasks.dataset.tab = "tasks";
  tasks.textContent = "Tasks";
  messages.dataset.tab = "messages";
  messages.textContent = "Messages";
  const toggle = el("button", "", "view-toggle");
  toggle.id = "view-toggle";
  toggle.onclick = () => setMode(mode === "3d" ? "2d" : "3d");
  $(".map").append(toggle);
  if (!live) {
    $("#total").textContent = scrub.max = view.total;
    $("#play").disabled = scrub.disabled = view.total === 0;
  }
  const mobile = matchMedia("(max-width: 900px)");
  function orderControls() {
    const bar = $(live ? ".live-bar" : ".player");
    if (mobile.matches) $("aside").before(bar);
    else $(".spread").after(bar);
  }
  orderControls();
  mobile.addEventListener("change", orderControls);
  setMode(mode);
}

function draw(frame, playing, speed) {
  view = frame;
  if (!initialized) init();
  $("#status").textContent = "";
  const word = view.name.split(" ")[0];
  const first = word.endsWith(".") ? view.name : word;
  $("#journal-title").textContent = `${first}’s journal`;
  $("#agent-avatar").replaceChildren(portrait(view.agents[view.agent]));
  $("#website span").textContent = `${first}’s board`;
  $("#website").hidden = !view.canPublish;
  $("#website").disabled = !view.site;
  $("#letter").disabled = !view.letter;
  $("#site-card").hidden = !view.site;
  $("#site-card span").replaceChildren();
  if (view.site) $("#site-card span").append(view.site.page.title, el("small", `View local board · Revision ${view.site.revision}`));
  const {turn, total, energy, maxEnergy, minutes} = view;
  $("#clock").textContent = `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
  if (live) {
    $(".live-bar").dataset.paused = view.paused;
    $("#live-state").textContent = view.paused ? "Paused" : view.settled ? "Settled" : "Live";
    $("#live-turn").textContent = turn;
    $("#live-toggle").replaceChildren(icon(view.paused ? "play" : "pause"), view.paused ? "Resume world" : "Pause world");
    const latest = view.latest;
    $("#decision").textContent = latest ? `${name(latest.agent)} · ${latest.decision ?? "Saved action"}` :
      "Waiting for first turn";
  } else {
    $("#turn").textContent = scrub.value = turn;
    scrub.style.setProperty("--fraction", `${total ? 100 * turn / total : 0}%`);
    $("#prev").disabled = turn === 0;
    $("#next").disabled = turn === total;
    $("#speed").textContent = `${speed}×`;
    playButton(playing);
  }
  $("#hearts").replaceChildren();
  $("#hearts").setAttribute("aria-label", `${energy} of ${maxEnergy} energy`);
  for (let i = 0; i < maxEnergy; i++) {
    const heart = icon("heart");
    if (i >= energy) heart.classList.add("empty-heart");
    $("#hearts").append(heart);
  }
  (scene3d ?? drawn2d)?.update(view, view.agent);
  rosterPanel();
  journal();
}

// ---- replay and live ------------------------------------------------------------------------

const replay = player(async (n, signal) => {
  const response = await fetch(`/replay/${n}${focus ? `?agent=${focus}` : ""}`, {signal, cache: "no-store"});
  if (!response.ok) throw new Error("Replay unavailable");
  return response.json();
}, draw, () => {
  $("#status").textContent = "Couldn’t load this moment. Check the local player and refresh.";
  playButton(false);
});

function playButton(playing) {
  $("#play").replaceChildren(icon(playing ? "pause" : "play"));
  $("#play").setAttribute("aria-label", playing ? "Pause" : "Play");
}

function pause() {
  replay.pause();
  playButton(false);
}

$("#close").onclick = () => dialog.close();
dialog.onclose = () => $("#content").replaceChildren();
$("#villagers").onclick = showRoster;
$("#website").onclick = $("#site-card").onclick = showSite;
$("#letter").onclick = () => showLetter();
$("#prev").onclick = () => replay.step(-1);
$("#next").onclick = () => replay.step(1);
$("#play").onclick = replay.toggle;
$("#speed").onclick = replay.faster;
scrub.oninput = () => replay.seek(scrub.valueAsNumber);
document.querySelectorAll("[data-tab]").forEach(button => {
  button.onclick = () => {
    pause();
    tab = button.dataset.tab;
    journal();
  };
});

let refreshNow = null;
async function follow() {
  const toggle = $("#live-toggle");
  let timer, generation = 0, seen = "";
  async function refresh(command) {
    const id = ++generation;
    clearTimeout(timer);
    try {
      if (command) {
        toggle.disabled = true;
        const result = await fetch(`/live/${command}`, {method: "POST", headers: {"X-Simulator": "live"}});
        if (!result.ok) throw new Error();
      }
      const response = await fetch(`/live${focus ? `?agent=${focus}` : ""}`, {cache: "no-store"});
      if (!response.ok) throw new Error();
      const next = await response.json();
      if (id !== generation) return;
      const key = JSON.stringify([next.turn, next.paused, next.agent, next.designing,
                                  Object.values(next.agents).map(a => a.note),
                                  Object.values(next.objects).map(o => o.meshStatus)]);
      if (key !== seen) {
        seen = key;
        draw(next, false, 1);
      }
      const designing = next.designing.length ? ` · designing: ${next.designing.map(name).join(", ")}` : "";
      $("#model").textContent = `Local Ollama: ${next.thinking ? "deciding…" : next.model}${designing} · Saved automatically`;
      $("#status").textContent = "";
      toggle.disabled = false;
    } catch {
      if (id === generation) $("#status").textContent = "Live village unavailable. Retrying…";
    } finally {
      if (id === generation) timer = setTimeout(refresh, 900);
    }
  }
  refreshNow = () => refresh();
  toggle.onclick = () => refresh(view.paused ? "resume" : "pause");
  await refresh();
}

if (live) {
  follow();
} else {
  await replay.seek(0);
  const requested = Number(query.get("turn"));
  if (view && Number.isInteger(requested) && requested > 0 && requested <= view.total) await replay.seek(requested);
}
