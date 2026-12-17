import {player} from "./player.js";
import {renderAnalytics} from "./analytics.js";
import {deliverySample, ferryTotal, projectText} from "./town-text.js";

const $ = selector => document.querySelector(selector);
const query = new URLSearchParams(location.search);
const integrated = document.body.hasAttribute("data-live");
const spectator = document.body.hasAttribute("data-spectator");
const live = spectator || (integrated && !query.has("replay") && !query.has("turn"));
const canControl = live && !spectator;
const mobile = matchMedia("(max-width: 880px)");
const gods = new Set(["Gaia", "Aurum", "Vulcan", "Chronos", "Fortuna"]);
const panel = $("#panel"), details = $("#details"), directory = $("dialog");
let frame, atlas, chronicle, region = "home", tab = "agents", profile = "Journal", archive = "Counsel";
let selected = /^[a-z][a-z0-9-]{0,63}$/.test(query.get("agent")) ? query.get("agent") : null;
const requestedProject = query.get("project");
let projectId = !selected && /^\d+$/.test(requestedProject) && Number.isSafeInteger(Number(requestedProject))
  ? Number(requestedProject) : null;
if (projectId !== null) tab = "projects";
let following = !!selected, nearby = false, globe = false, flat = query.get("view") === "2d";

function el(tag, text = "", cls = "") {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  return node;
}

function icon(id) {
  if (["shelter", "waystation", "inn", "festival-hall", "bridge", "road", "lighthouse"].includes(id)) id = "flag";
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", `#i-${id}`);
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}

function group(cls, ...children) {
  const node = el("div", "", cls);
  node.append(...children);
  return node;
}

function button(text, click, cls = "link", symbol) {
  const node = el("button", text, cls);
  if (symbol) node.prepend(icon(symbol));
  node.onclick = click;
  return node;
}

function pressed(button, state) {
  button.setAttribute("aria-pressed", state);
}

function swatch(color) {
  const box = el("span", "", "swatch");
  if (/^#[a-f\d]{6}$/i.test(color)) box.style.backgroundColor = color;
  return box;
}

const name = id => frame.agents[id]?.name ?? id;
const place = id => atlas.regions[id]?.name ?? id;
const tier = r => ["", "Shelter · Tier 1", "Waystation · Tier 2", "Inn · Tier 3"][r.tier ?? 0];
const material = id => atlas.materials[id]?.name ?? id;
const divider = title => el("h3", title, "divider");
const note = text => el("p", text, "muted");
const number = value => value.toLocaleString("en-US");
const money = gold => group("gold", icon("coin"), number(gold));
const here = () => frame.order.filter(id => atlas.people[id].region === region);
const hasOffer = id => atlas.people[id]?.offer?.expires > frame.turn;
const offers = () => frame.order.filter(hasOffer);
const divine = event => gods.has(event.from) || event.from === "Architect";

if (spectator) {
  $("#architect").remove();
  $('[data-tab="architect"]').remove();
  $('[data-tab="gods"]').remove();
  $('[data-tab="chronicle"]').hidden = false;
  $("#spectating").hidden = false;
  const mode = $("#mode");
  mode.href = "/admin";
  mode.title = "Owner sign-in";
  mode.replaceChildren(icon("lock"), el("span", mode.title));
  $(".transport").setAttribute("aria-label", "World status");
}

// Tiny painted sprites keep portraits legible at both map and inspector scales.
function portrait(id) {
  const agent = frame.agents[id], avatar = agent.avatar || id;
  const canvas = el("canvas", "", "portrait");
  canvas.width = canvas.height = 20;
  canvas.setAttribute("aria-hidden", "true");
  const ctx = canvas.getContext("2d");
  const [skin, shade, hair, light, accent] = ({
    juniper: ["#ffd5a2", "#dd8760", "#773c24", "#d77736", "#f95849"],
    mei: ["#ffcf9a", "#da8c57", "#282334", "#524057", "#679cff"],
    okafor: ["#af6443", "#82412e", "#362629", "#645051", "#43c499"],
    tasha: ["#cc8259", "#994f39", "#44283a", "#80424b", "#ffc568"],
  })[avatar] ?? ["#f3bd8c", "#ba704d", "#493429", "#996646", agent.color || "#76afab"];
  function paint(color, x, y, w = 1, h = 1) {
    ctx.fillStyle = color;
    ctx.fillRect(x, y, w, h);
  }
  const gold = "#ffdf83", ink = "#281d22";
  paint(accent, 0, 0, 20, 20);
  paint("#15213599", 0, 0, 20, 20);
  paint("#11172935", 0, 0, 20, 6);
  paint("#ffffff60", 2, 5);
  paint("#ffffff60", 17, 3);
  paint(hair, 4, 5, 12, 11);
  paint(hair, 6, 3, 8, 2);
  paint(light, 5, 5, 9, 2);
  paint(light, 7, 4, 4);
  paint(hair, 3, 8, 2, 7);
  paint(hair, 15, 7, 2, 8);
  paint(shade, 5, 8, 10, 6);
  paint(skin, 6, 9, 9, 5);
  paint(skin, 8, 8, 5);
  paint(skin, 4, 11, 2, 2);
  paint(shade, 6, 14, 8, 2);
  paint(skin, 7, 14, 7);
  paint(ink, 7, 10, 1, 2);
  paint(ink, 13, 10, 1, 2);
  paint(shade, 6, 12, 2);
  paint(shade, 13, 12, 2);
  paint("#873d39", 10, 13, 2);
  paint(agent.color || accent, 4, 16, 12, 4);
  paint(agent.color || accent, 2, 18, 16, 2);
  paint(accent, 5, 16, 10);
  paint(accent, 3, 18, 3);
  paint(gold, 10, 18);
  if (avatar === "juniper") {
    paint("#a72c33", 5, 4, 10, 2);
    paint(accent, 6, 3, 8, 2);
    paint(accent, 7, 2, 5);
    paint(gold, 4, 6, 12);
    paint(light, 4, 8, 2, 3);
    paint(light, 4, 13, 2, 4);
    paint("#fff1ca", 7, 16, 6);
  } else if (avatar === "mei") {
    paint(hair, 5, 1, 5, 3);
    paint(light, 6, 1, 3);
    paint(gold, 4, 4, 4);
    paint(hair, 6, 8, 4);
    paint(hair, 14, 8, 2, 3);
    paint(gold, 4, 13, 1, 2);
    paint("#cae6ff", 8, 16, 2);
    paint("#cae6ff", 10, 17);
  } else if (avatar === "okafor") {
    paint(hair, 5, 12, 1, 3);
    paint(hair, 6, 14, 9, 2);
    paint(hair, 8, 16, 5);
    paint(light, 9, 15, 4);
    paint("#ffe1a0", 5, 10, 2);
    paint("#ffe1a0", 8, 10, 5);
    paint("#ffe1a0", 14, 10);
    for (const x of [6, 12]) {
      paint(gold, x, 9, 3);
      paint(gold, x, 12, 3);
      paint("#bb643f", x, 17, 2, 3);
    }
  } else if (avatar === "tasha") {
    for (const x of [2, 14]) {
      paint(hair, x, 4, 4, 5);
      paint(light, x + 1, 3, 3, 2);
      paint(gold, x, 8, 4);
    }
    paint(accent, 5, 5, 10);
    paint("#ffebc3", 5, 16, 9);
    paint("#ffebc3", 6, 17, 2, 3);
  }
  return canvas;
}

// The map, directory and visitor book share the same live landmark records.
const peek = $("#peek"), landmark = $("#landmark");
let hovering, inspected;
const purposes = {
  inn: "Lodging for travelers at the start of an expedition.",
  workshop: "The inventor’s home workshop.",
  pantry: "Deliveries wait here until the builder collects them.",
  library: "Explorers publish one field guide each after mapping the world. Visitors can study up to three guides by others.",
  postbox: "The village mail stop. Personal mail stays private.",
};
const books = () => atlas.containers?.["place:library"] ?? [];
const wishes = () => atlas.containers?.["feature:well"] ?? [];
const balance = () => wishes().reduce((total, w) => total + w.gold, 0);
const topic = book => `${material(book.material)} in ${place(book.region)}`;
const commons = {library: "place:library", well: "feature:well", computer: "feature:computer"};

function contentsLabel(id) {
  if (id === commons.library) return `${books().length} field guide${books().length === 1 ? "" : "s"}`;
  if (id === commons.well) return `${balance()} gold waiting`;
  return "";
}

function landmarks(area) {
  const r = atlas.regions[area], list = new Map(), book = atlas.landmarks ?? {};
  const plans = atlas.inventions ?? [];
  function add(id, title, kind, description, x, z, extras = {}) {
    const entry = book[id.startsWith("block:") ? `block:${area}:${id.slice(6)}` : id];
    list.set(id, {title, kind, description, x, z, entry, ...extras});
  }
  if (area === "home") {
    for (const [key, p] of Object.entries(frame.places)) {
      const plan = key === "pantry" && plans.find(p => inProgress(p) && !p.collected);
      add(`place:${key}`, p.name, "Village building", purposes[key], p.at[0] * .43, p.at[1] * .43,
        {plan, stored: plan ? plan.contributions : []});
    }
    add("feature:mill", "Old windmill", "Landmark", "The windmill above Millbrook’s fields.", -5, -4);
    add(commons.well, "Wishing Well", "Community fund",
      "Authors leave one gold for a reader still mapping the world. The first eligible reader of their guide receives the coin. Each reader can earn one grant.", -3.1, 3.5);
    add(commons.computer, "Town computer", "Millbrook Press",
      "Browse the free Newsstand or commission a website for 20 gold. Proofs need editor approval.", 3.1, 3.5);
  } else if (r.settlement) {
    add(`town:${area}`, r.settlement.name, "Settlement", `Founded by ${name(r.settlement.founder)}`, 0, 0);
  }
  if (r.settlement) add("feature:bridge", "River bridge", "Crossing", `A footbridge at ${r.settlement.name}.`, 0, 5);
  for (const o of Object.values(frame.objects)) {
    if (o.region !== area || o.removed) continue;
    const plan = plans.find(p => p.object === o.id);
    const stored = o.function === "exchange" ? atlas.market.filter(s => s.region === area) : [];
    const kind = ["shelter", "waystation", "inn"].includes(o.function) ? tier(r) : o.function;
    add(`object:${o.id}`, o.name ?? o.design.name, o.function === "lamp" ? "Beacon" : kind,
      plan ? projectText(plan.effect) : "A lit beacon for returning expeditions.", o.x, Math.min(o.z, 5), {o, plan, stored});
  }
  for (const [key, colors] of Object.entries(r.blocks)) {
    const [x, z] = key.split(",").map(Number);
    add(`block:${key}`, `Monument · ${key}`, "Block stack", `${colors.length} of 5 layers`, x, z, {colors});
  }
  return list;
}

function visitLabel({entry, o}) {
  if (entry?.agent) return `${name(entry.agent)} · Turn ${entry.turn} · ${entry.activity}`;
  if (o?.creator) return `${name(o.creator)} · Turn ${o.created} · Built here`;
  return "No recorded visit";
}

function fieldNote(id) {
  const thought = atlas.people[id].thought;
  const last = thought ?? chronicle.find(e => e.agent === id && !divine(e));
  if (!last) return note("No field notes yet.");
  return group("field-note", el("small", `${thought ? "Last thought" : "Last action"} · Turn ${last.turn}`),
    el("p", thought ? `“${last.text}”` : projectText(last.text)));
}

function feeling(id) {
  const mood = atlas.people[id].mood;
  const badge = el("span", mood?.label ?? "Calm", "feeling");
  if (mood) {
    badge.title = `${mood.reason} · Turn ${mood.turn}`;
    if (["Wary", "Frustrated", "Disappointed", "Competitive"].includes(mood.label)) badge.classList.add("tense");
  }
  return badge;
}

function hover(id, x, y) {
  if (!id || landmark.open || directory.open || dashboard.open) {
    hovering = null;
    peek.hidden = true;
    return;
  }
  if (hovering?.id !== id || hovering.turn !== frame.turn || hovering.region !== region) {
    if (id.startsWith("agent:")) {
      const key = id.slice(6);
      if (!atlas.people[key]) return hover(null);
      peek.replaceChildren(group("peek-title", portrait(key), el("strong", name(key)), feeling(key)), fieldNote(key),
        el("small", "Click to follow →"));
    } else {
      const item = landmarks(region).get(id);
      if (!item) return hover(null);
      peek.replaceChildren(el("span", item.kind, "eyebrow"), el("h3", item.title),
        note(visitLabel(item)), el("small", "Click to inspect →"));
      if (contentsLabel(id)) peek.append(el("strong", contentsLabel(id)));
    }
    peek.hidden = false;
  }
  hovering = {id, x, y, turn: frame.turn, region};
  const position = (pos, size, limit) => Math.max(8, pos + size + 24 < limit ? pos + 16 : pos - size - 16);
  peek.style.left = `${position(x, peek.offsetWidth, innerWidth)}px`;
  peek.style.top = `${position(y, peek.offsetHeight, innerHeight)}px`;
}

function attachPeek(btn, id) {
  btn.onpointermove = e => { if (e.pointerType !== "touch") hover(id, e.clientX, e.clientY); };
  btn.onpointerleave = btn.onpointerdown = () => hover(null);
  return btn;
}

function renderContents(info, id) {
  const library = id === commons.library;
  info.append(divider(contentsLabel(id)));
  if (library) {
    if (!books().length) info.append(note("No published guides yet."));
    for (const book of [...books()].reverse()) {
      const item = atlas.materials[book.material];
      const readers = book.readers.map(r => `${name(r.agent)} · ${r.turn}`);
      info.append(group("summary volume", group("line heading", swatch(item.colors[0]), el("strong", topic(book))),
        el("small", `By ${name(book.author)} · Published turn ${book.turn}`),
        el("p", `${book.biome} · ${item.rarity} · ${item.property}`),
        note(`Survey started on turn ${book.survey}. Recorded stock: ${book.stock} units at prospecting.`),
        note(readers.length ? `Readers by turn: ${readers.join(", ")}` : "No readers yet.")));
    }
  } else {
    if (!wishes().length) info.append(note("No wishes yet."));
    for (const wish of [...wishes()].reverse()) {
      const book = books().find(b => b.turn === wish.book);
      info.append(group("summary volume", group("line", el("strong", name(wish.author)), money(wish.gold)),
        el("small", `Turn ${wish.turn} · “May a new explorer learn about ${topic(book)}.”`),
        note(wish.recipient ? `Granted 1 gold to ${name(wish.recipient)} · Turn ${wish.granted}` : "Waiting for a reader")));
    }
  }
  info.append(button(library ? "Visit the wishing well" : "Browse Millbrook Library",
    () => openLandmark(library ? commons.well : commons.library), "link", library ? "coin" : "book"));
}

function renderLandmark() {
  const {area, id} = inspected;
  const item = landmarks(area).get(id), info = $("#landmark-info");
  if (!item) return landmark.close();
  const {o, plan, entry, colors, stored} = item;
  $("#landmark-title").textContent = item.title;
  info.replaceChildren(el("p", `${item.kind} · ${place(area)}`, "eyebrow"), el("p", item.description),
    divider("Last recorded visit"), el("p", visitLabel(item)));
  if (o) info.append(note(`Built by ${name(o.creator)} · Turn ${o.created} · ${o.size.join(" × ")} m`));
  if (plan?.kind === "ferry" && o) info.append(manifest(plan));
  if (plan?.wood && o) info.append(projectImpact(plan));
  if (entry?.created) info.append(note(`Established turn ${entry.created}`));
  if (colors) {
    info.append(divider("Layers · base to top"));
    colors.forEach((color, i) => {
      const layer = entry?.layers?.[i];
      info.append(group("line", group("line", swatch(color), material(layer?.material) ?? color),
        note(layer ? `${name(layer.creator)} · Turn ${layer.turn}` : "Unknown builder")));
    });
  }
  if (o?.material || entry?.material) info.append(note(`Built with 2 × ${material(o?.material ?? entry.material)}`));
  if (plan && o) info.append(divider("Construction"), el("p", plan.modules.join(" · ")),
    ...plan.contributions.map(c => group("line", group("line", swatch(c.color), material(c.material)), note(name(c.agent)))));
  if (id === commons.computer) {
    const count = (atlas.sites ?? []).filter(s => s.status === "published").length;
    info.append(note(`${count} published · Two commissions per explorer`));
    if (live) info.append(button("Open Newsstand & websites", () => {
      landmark.close();
      openDashboard("computer");
    }, "secondary"));
    return;
  }
  if (contentsLabel(id)) return renderContents(info, id);
  info.append(divider("Stored here"));
  if (!stored?.length) info.append(note("No stored goods recorded."));
  else for (const c of stored) info.append(group("line", group("line", swatch(c.color), material(c.material)),
    note(c.seller ? `Listed by ${name(c.seller)}` : `Sent by ${name(c.agent)} · Turn ${c.turn}`)));
  if (plan) info.append(button(plan.site ? `Supply site · ${plan.title}` : "Project board", () => {
    landmark.close();
    show("projects", plan.id);
  }, "link", "projects"));
}

function openLandmark(id) {
  hover(null);
  inspected = {area: region, id};
  renderLandmark();
  if (!landmark.open) landmark.showModal();
  const key = Object.keys(commons).find(k => commons[k] === id);
  if (key) {
    const url = new URL(location.href);
    url.searchParams.set("landmark", key);
    history.replaceState(null, "", url);
  }
  landmark.scrollTop = 0;
}
$("#landmark button").onclick = () => landmark.close();
landmark.onclose = () => {
  const url = new URL(location.href);
  url.searchParams.delete("landmark");
  history.replaceState(null, "", url);
};
function openCommons(key) {
  if (dashboard.open) dashboard.close();
  visit("home");
  openLandmark(commons[key]);
}
window.addEventListener("scroll", () => hover(null), true);

// Compact, interactive cartography for machines without a WebGL context.
function createChart(host) {
  const chart = group("chart");
  const canvas = el("canvas"), ctx = canvas.getContext("2d");
  canvas.width = 1000;
  canvas.height = 800;
  chart.append(canvas);
  host.append(chart);
  function marker(x, y, btn, active) {
    btn.style.left = `${x / 10}%`;
    btn.style.top = `${y / 8}%`;
    pressed(btn, active);
    chart.append(btn);
  }
  function world() {
    const point = r => [500 + (r.lon + 30) * 2.25, 396 - r.lat * 2.8];
    ctx.strokeStyle = "#addfda50";
    ctx.lineWidth = 2;
    ctx.setLineDash([6, 6]);
    for (const [a, b] of atlas.routes) {
      const from = point(atlas.regions[a]), to = point(atlas.regions[b]);
      if (Math.abs(from[0] - to[0]) > 500) continue;
      ctx.beginPath();
      ctx.moveTo(...from);
      ctx.lineTo(...to);
      ctx.stroke();
    }
    for (const [id, r] of Object.entries(atlas.regions)) {
      const [x, y] = point(r);
      ctx.fillStyle = r.discovered == null ? "#2a5a6a" : "#6d9b7d";
      ctx.beginPath();
      ctx.arc(x, y, 54, 0, 2 * Math.PI);
      ctx.fill();
      marker(x, y, button(r.name + (r.tier ? ` · ${tier(r)}` : ""), () => visit(id), "marker"), id === region);
    }
  }
  function local() {
    const r = atlas.regions[region];
    const grass = {tundra: "#c1dfe7", alpine: "#acc3ba", forest: "#619467", desert: "#d9b370", islands: "#86bb88"};
    const point = (x, z) => [500 + (x - z) * 38, 400 + (x + z) * 24];
    const tile = (x, y, color) => {
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.moveTo(x, y - 25);
      ctx.lineTo(x + 39, y);
      ctx.lineTo(x, y + 25);
      ctx.lineTo(x - 39, y);
      ctx.fill();
    };
    let seed = r.seed;
    for (let x = -5; x <= 5; x++) {
      for (let z = -4; z <= 4; z++) {
        const [u, v] = point(x, z);
        seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
        tile(u, v + 22, "#715944");
        tile(u, v + 11, "#416b55");
        tile(u, v, grass[r.biome] || "#92bd75");
        tile(u, v, `rgba(255,255,230,${(seed % 5) / 25})`);
        if (seed % 4 === 1 && (Math.abs(x) > 4 || Math.abs(z) > 3)) {
          ctx.fillStyle = "#795037";
          ctx.fillRect(u - 5, v - 32, 10, 32);
          for (let i = 1; i <= 3; i++) {
            ctx.fillStyle = ["", "#25654e", "#308262", "#65a66b"][i];
            ctx.fillRect(u - 25 + i * 4, v - i * 18 - 15, 50 - i * 8, 18);
          }
        }
        (r.blocks[`${x},${z}`] ?? []).forEach((color, i) => {
          tile(u, v - i * 20, "#453829");
          tile(u, v - i * 20 - 14, color);
        });
      }
    }
    if (r.settlement) {
      ctx.fillStyle = "#fff0cc";
      ctx.fillRect(462, 328, 76, 70);
      ctx.fillStyle = "#63453c";
      ctx.fillRect(487, 357, 24, 41);
      ctx.fillStyle = r.settlement.color;
      for (let i = 0; i < 6; i++) ctx.fillRect(451 + i * 8, 322 - i * 10, 98 - i * 16, 10);
    }
    for (const [id, item] of landmarks(region)) {
      const btn = button(["shelter", "waystation", "inn"].includes(item.o?.function) ? tier(r) : "", () => openLandmark(id), "marker landmark-pin",
        item.plan && item.o ? item.plan.kind : item.colors ? "block" : "flag");
      btn.setAttribute("aria-label", item.title);
      marker(...point(item.x, item.z), attachPeek(btn, id), false);
    }
    const residents = here();
    residents.forEach((id, i) => {
      const angle = (i / residents.length + .06) * 2 * Math.PI;
      const btn = button(name(id).split(" ")[0], () => select(id), "marker");
      btn.prepend(portrait(id));
      attachPeek(btn, `agent:${id}`);
      marker(500 + 235 * Math.cos(angle), 405 + 132 * Math.sin(angle), btn, following && selected === id);
    });
  }
  return {
    update() {
      chart.replaceChildren(canvas);
      ctx.clearRect(0, 0, 1000, 800);
      if (globe) world();
      else local();
    },
    dispose() { chart.remove(); },
  };
}

// Scene imports can finish out of order when switching maps quickly.
let scene, sceneGeneration = 0;
const host = $("#scene");
function drawMap() {
  if (!scene || !frame) return;
  try {
    scene.update(frame, region, following ? selected : null);
  } catch (error) {
    if (flat) throw error;
    fallback(error);
  }
}

function fallback(error) {
  console.warn("Map renderer unavailable", error);
  flat = true;
  loadScene();
  notify("Using the 2D map. Choose 3D to try WebGL again.");
}

async function loadScene() {
  hover(null);
  const generation = ++sceneGeneration;
  scene?.dispose();
  scene = null;
  host.replaceChildren();
  pressed($("#local"), !globe);
  pressed($("#globe"), globe);
  pressed($("#flat"), flat);
  $("#flat").textContent = flat ? "3D" : "2D";
  $("#flat").title = `Switch to ${flat ? "3D" : "2D"} view`;
  $("#hint").hidden = flat;
  if (flat) {
    scene = createChart(host);
  } else {
    try {
      const module = await (globe ? import("./globe.js") : import("./terrain.js?berths=1"));
      if (generation !== sceneGeneration) return;
      scene = globe ? module.createGlobe(host, {onRegion: visit}) :
        module.createTerrain(host, {onSelect: select, onCell: pickCell, onHoverObject: hover, onSelectObject: openLandmark});
    } catch (error) {
      if (generation === sceneGeneration) fallback(error);
      return;
    }
  }
  drawMap();
  stackHeight();
}

host.addEventListener("webglcontextlost", event => {
  if (!flat) fallback(event.type);
}, true);

function mapMode(world) {
  if (globe === world) return drawMap();
  globe = world;
  loadScene();
}

function expand(wide) {
  $("main").classList.toggle("wide", wide);
  $("#expand").replaceChildren(icon(wide ? "collapse" : "expand"));
  $("#expand").setAttribute("aria-label", wide ? "Show inspector" : "Expand map");
}

$("#expand").onclick = () => expand(!$("main").classList.contains("wide"));
$("#local").onclick = () => mapMode(false);
$("#globe").onclick = () => mapMode(true);
$("#flat").onclick = () => { flat = !flat; loadScene(); };
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && !directory.open && !landmark.open) expand(false);
});

function coordinates(r) {
  return `${Math.abs(r.lat)}°${r.lat < 0 ? "S" : "N"}  ${Math.abs(r.lon)}°${r.lon < 0 ? "W" : "E"}`;
}

function openDirectory() {
  const regions = Object.entries(atlas.regions);
  const count = regions.filter(([, r]) => r.discovered != null).length;
  $("#discovery").textContent = `${count} of ${regions.length} discovered · World seed ${atlas.seed}`;
  $("#regions").replaceChildren(...regions.map(([id, r]) => {
    const row = button("", () => visit(id), "region", r.settlement ? "flag" : "local");
    const caption = el("span", r.name);
    caption.append(el("small", `${r.biome} · ${coordinates(r)}${r.tier ? ` · ${tier(r)}` : ""}`));
    row.append(caption, el("small", r.discovered == null ? "Uncharted" : `Turn ${r.discovered}`), icon("right"));
    pressed(row, id === region);
    return row;
  }));
  directory.showModal();
  directory.scrollTop = 0;
}

$("#directory").onclick = openDirectory;
if (canControl) $("#target").onclick = openDirectory;
$("#close").onclick = () => directory.close();

function visit(id) {
  if (!atlas?.regions[id]) return;
  directory.close();
  following = false;
  region = id;
  mapMode(false);
  show(tab === "architect" ? tab : "region");
  if (mobile.matches) window.scrollTo(0, 0);
}

function select(id) {
  if (!frame?.order.includes(id)) return;
  selected = id;
  following = true;
  profile = "Journal";
  region = atlas.people[id].region;
  mapMode(false);
  show("agents");
  if (frame.agent !== selected) {
    if (live) refresh();
    else replay.seek(frame.turn);
  }
}

function track() {
  following = !following;
  if (following) {
    region = atlas.people[selected].region;
    mapMode(false);
  } else drawMap();
  updateHUD();
  inspect();
}

$("#tracking").onclick = track;

function updateHUD() {
  const weather = {Snow: "snow", Rain: "rain", Aurora: "gods"}[atlas.weather] || "sun";
  $("#directory").disabled = false;
  $("#region-name").textContent = place(region);
  $("#climate").replaceChildren(icon(weather), `${atlas.season} · ${atlas.weather} · ${atlas.regions[region].biome}`);
  $("#tracking").hidden = !following;
  if (following) $("#tracking").replaceChildren(icon("follow"), `Following ${name(selected)}`, icon("close"));
  const event = chronicle[0];
  $("#recent").hidden = !event;
  if (event) {
    $("#event").textContent = `${event.from} · ${projectText(event.text)}`;
    $("#when").textContent = `Turn ${event.turn}`;
  }
  const url = new URL(location.href);
  if (projectId !== null) url.searchParams.set("project", projectId);
  else url.searchParams.delete("project");
  if (selected && following && projectId === null) url.searchParams.set("agent", selected);
  else url.searchParams.delete("agent");
  if (url.href !== location.href) window.history.replaceState(null, "", url);
}

// Inspector. Keep the live forms mounted so polling never clears an unfinished edit.
function show(next, project = null) {
  if (!frame || (spectator && (next === "gods" || next === "architect"))) return;
  tab = next;
  projectId = project;
  if (tab === "architect" && following) {
    following = false; // Don't retarget a pending intervention when an agent travels.
    drawMap();
  }
  expand(false);
  updateHUD();
  inspect();
  stackHeight();
  panel.scrollTop = 0;
  if (mobile.matches && (tab === "projects" || $("aside").getBoundingClientRect().top < $("header").offsetHeight)) {
    $("aside").scrollIntoView();
  }
}

function back() {
  following = false;
  selected = null;
  drawMap();
  show("agents");
}

document.querySelectorAll("[data-tab]").forEach(btn => {
  btn.onclick = () => {
    if (tab === "agents" && btn.dataset.tab === tab && selected) return back();
    show(btn.dataset.tab);
  };
});

function tabs(labels, value, change) {
  return group("tabs", ...labels.map(label => {
    const btn = button(label, () => { change(label); inspect(); }, "");
    pressed(btn, value === label);
    return btn;
  }));
}

function council(section) {
  archive = section;
  show("gods");
  if (mobile.matches) $("aside").scrollIntoView();
}
$("#recent").onclick = () => spectator ? show("chronicle") : council("Chronicle");

function person(id) {
  const agent = frame.agents[id], p = atlas.people[id];
  const row = button("", () => select(id), "person");
  row.append(portrait(id), group("copy",
    group("line", el("strong", agent.name), money(p.gold)),
    group("line", el("small", agent.role), feeling(id)),
    group("line", group("location", icon("pin"), place(p.region)),
      hasOffer(id) ? group("gold", icon("gods"), "Offer") : icon("right"))));
  return attachPeek(row, `agent:${id}`);
}

function roster() {
  const ids = nearby ? here() : frame.order;
  const filter = button(nearby ? "Here only" : "All regions", () => {
    nearby = !nearby;
    inspect();
  }, "link", nearby ? "pin" : "globe");
  filter.title = nearby ? "Show every region" : `Only agents in ${place(region)}`;
  pressed(filter, nearby);
  const active = (atlas.inventions ?? []).filter(inProgress);
  const board = button("", () => show("projects"), "board-link", "projects");
  const caption = el("span", "Project board");
  caption.append(el("small", active.length ? `${active.length} underway · ${active.at(-1).title}` :
    "Public plans & supply notices"));
  board.append(caption, icon("right"));
  details.append(group("line heading", el("h2", "Residents"), el("span", ids.length, "count"), filter),
    board, ids.length ? group("roster", ...ids.map(person)) : note(`No agents are in ${place(region)}.`));
  if (spectator) return;
  const latest = chronicle.find(divine);
  const advice = button("", () => council("Counsel"), "advice");
  advice.append(group("eyebrow", icon("gods"), "Divine council", icon("right")));
  if (latest) {
    advice.append(el("p", latest.text), el("small", `${latest.from} · Turn ${latest.turn}`));
  } else {
    advice.append(el("p", "The gods are listening."), el("small", "Petitions and divine advice will appear here."));
  }
  details.append(advice);
}

// The board and the residents' published notices use the same turn's deliveries.
const inProgress = p => p.stage !== "complete" && p.stage !== "expired";
const projectPath = id => `${location.pathname}?project=${id}`;

function projectStage(p) {
  const steps = ["design", "publish", "collect", "build", "complete"];
  const current = steps.indexOf(p.stage);
  const labels = ["In design", "Preparing notice", "Collecting supplies", "Under construction", "Complete"];
  const stamp = p.stage === "complete" ? (p.completed != null ? `Turn ${p.completed}` : "") :
    `${p.stage === "expired" ? "Turn" : "Due turn"} ${p.expired ?? p.deadline}`;
  const row = group("line", el("span", labels[current] ?? "Expired", "stage-label"), el("small", stamp));
  const stages = group("stages", ...steps.map((step, i) => {
    const item = el("span", step === "complete" ? "Done" : step, i < current ? "done" : "");
    if (i === current) item.setAttribute("aria-current", "step");
    return item;
  }));
  const status = group("project-stage", row);
  if (current >= 0) status.append(stages);
  else status.classList.add("expired");
  return status;
}

function projectRoute(p) {
  const pin = id => button(place(id), () => visit(id), "link", "pin");
  const route = group("project-route", pin(p.region));
  if (p.target) route.append(icon("right"), pin(p.target));
  return route;
}

function participant(id) {
  const link = button(name(id), () => select(id), "link", "follow");
  link.title = `Follow ${name(id)}`;
  return link;
}

function projectTeam(p) {
  const team = group("project-team");
  for (const [role, id] of [["Proposer", p.proposer], ["Designer", p.designer], ["Publisher", p.publisher]]) {
    team.append(group("", el("small", role), participant(id)));
  }
  return team;
}

function supplies(p) {
  const list = group("supplies");
  for (const [key, needed] of Object.entries(p.requires)) {
    const delivered = p.contributions.filter(c => c.material === key).length;
    const meter = el("meter");
    meter.max = needed;
    meter.value = delivered;
    meter.setAttribute("aria-label", `${material(key)} delivered`);
    list.append(group("", group("line",
      group("line", swatch(atlas.materials[key]?.colors?.[0] ?? p.color), el("span", material(key))),
      el("strong", `${delivered} / ${needed}`)), meter));
  }
  return list;
}

function manifest(plan) {
  const entry = atlas.landmarks?.[`object:${plan.object}`];
  const count = entry?.crossings ?? 0;
  const list = group("manifest", el("strong", ferryTotal(count)));
  if (!count) list.append(note("Open for travel · No crossings yet."));
  for (const trip of entry?.trips ?? []) {
    list.append(group("", el("span", `${name(trip.agent)} · Turn ${trip.turn}`),
      note(`${place(trip.origin)} → ${place(trip.destination)} · ${trip.energy} energy`)));
  }
  if (count > 5) list.append(note("Showing the latest five crossings."));
  return list;
}

function projectImpact(p) {
  const level = ["shelter", "waystation", "inn"].indexOf(p.kind) + 1;
  const status = p.retired ? `Replaced by ${tier({tier: level + 1})}` : p.stage;
  const stats = group("ledger-row", el("small", `${level ? tier({tier: level}) : p.kind} · ${status}`));
  if (p.opens) stats.append(note(`Three-day build · ${Math.min(72, Math.floor(((p.finishedAt ?? frame.town?.clock ?? p.startedAt) - p.startedAt) / 2))}/72h · ${new Set(p.contributions.map(c => c.agent)).size} suppliers`));
  stats.append(note(`${p.uses} uses · ${p.saved}h saved · +${p.benefit} ${p.need}`));
  if (p.ratings.length) {
    const latest = new Map(p.ratings.map(r => [r.person, r.stars]));
    stats.append(el("small", `Latest ratings · ${[...latest].slice(-3).map(([person, stars]) => `${person} ${stars}/5`).join(" · ")}`));
  }
  return stats;
}

function projectCard(p) {
  const card = el("article", "", "project-card");
  const title = group("project-title", icon(p.kind), el("h3", p.title));
  card.append(title, projectRoute(p), projectStage(p), el("p", projectText(p.purpose)), supplies(p), projectTeam(p));
  const donors = new Set(p.contributions.map(c => c.agent));
  if (donors.size) card.append(group("suppliers", el("small", "Suppliers"), ...[...donors].map(participant)));
  card.append(group("project-effect", swatch(p.color), el("p", `Effect · ${projectText(p.effect)}`)));
  if (p.wood) card.append(projectImpact(p));
  if (p.kind === "ferry" && p.object) card.append(manifest(p));
  if (p.site) {
    const link = el("a", "Open supply site", "site-link");
    link.href = projectPath(p.id);
    link.setAttribute("aria-label", `Open supply site for ${p.title}`);
    link.prepend(icon("mail"));
    link.append(icon("right"));
    link.onclick = event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      show("projects", p.id);
    };
    card.append(link);
  } else if (inProgress(p)) card.append(note("Supply site not yet published."));
  return card;
}

async function copyProject(id) {
  const url = new URL(projectPath(id), location.origin).href;
  try {
    await navigator.clipboard.writeText(url);
    notify("Supply site link copied.");
  } catch {
    window.prompt("Copy supply site link", url);
  }
}

function supplySite(p) {
  const paper = el("article", "", "supply-site");
  const {headline, body, turn} = p.site;
  paper.append(group("masthead", icon(p.kind), el("span", "Millbrook · Supply notice")),
    el("h2", headline), projectRoute(p), el("p", projectText(body), "notice-body"),
    group("byline", "Posted by", participant(p.publisher), `· Turn ${turn}`),
    el("h3", p.title), projectStage(p), supplies(p),
    el("h3", "Supply updates"));
  if (p.stage === "complete") paper.append(el("p", `Complete · ${projectText(p.effect)}`, "outcome"));
  if (p.kind === "ferry" && p.object) paper.append(manifest(p));
  if (p.stage === "expired") paper.append(el("p", "This request has closed.", "outcome"));
  if (!p.contributions.length) paper.append(note("No deliveries recorded."));
  for (const c of [...p.contributions].reverse()) {
    paper.append(group("delivery", el("small", `Turn ${c.turn}`), participant(c.agent),
      group("line", swatch(c.color), el("span", `+1 ${material(c.material)}`))));
  }
  if (p.stage !== "complete") paper.append(el("p", `Planned effect · ${projectText(p.effect)}`, "outcome"));
  paper.append(projectTeam(p));
  return paper;
}

function projectsPanel() {
  const projects = atlas.inventions ?? [];
  if (projectId !== null) {
    // Keep the link open across polls and replay seeks, even before publication.
    const project = projects.find(p => p.id === projectId);
    const bar = group("line", button("Project board", () => show("projects"), "link", "back"));
    details.append(bar);
    if (project?.site) {
      bar.append(button("Copy link", () => copyProject(project.id), "link", "link"));
      details.append(supplySite(project));
    } else if (project) details.append(projectCard(project));
    else details.append(note(`Project #${projectId} is not on the board at turn ${frame.turn}.`));
    return;
  }
  const recent = [...projects].reverse();
  const active = recent.filter(inProgress);
  details.append(group("line heading", el("h2", "Project board"), el("span", `${active.length} active`, "count")),
    note("Residents publish supply sites here to gather materials from one another."));
  if (!projects.length) details.append(group("summary", el("h3", "No proposals yet"),
    note("The first project will appear here when a resident proposes it.")));
  for (const p of active) details.append(projectCard(p));
  const past = recent.filter(p => !inProgress(p));
  if (past.length) details.append(divider("Project archive"), ...past.map(projectCard));
}

function turnLink(turn) {
  return live ? el("small", `Turn ${turn}`) : button(`Turn ${turn}`, () => replay.seek(turn));
}

function timeline(events, empty) {
  if (!events.length) return note(empty);
  const list = el("div");
  for (const event of events) {
    const article = el("article", "", divine(event) ? "entry divine" : "entry");
    const actor = gods.has(event.from) ? `${event.from} → ${name(event.agent)}` : event.from;
    article.append(group("line", el("strong", actor), turnLink(event.turn)), el("p", projectText(event.text)));
    if (event.article) article.append(sourceLink(event.article));
    const meta = [];
    if (event.region) meta.push(button(place(event.region), () => visit(event.region), "link", "pin"));
    if (event.decision) meta.push(el("small", event.decision));
    if (meta.length) article.append(group("line", ...meta));
    list.append(article);
  }
  return list;
}

function offerText(o) {
  return `${o.quantity} × ${material(o.material)} · ${o.cost} gold each · Expires turn ${o.expires}`;
}

function offerCard(id) {
  const p = atlas.people[id], o = p.offer;
  const card = group("offer", group("line", el("strong", name(id)), el("small", place(p.region))),
    el("p", offerText(o)), group("line", group("chips", ...o.colors.map(swatch)), el("small", p.god)));
  if (o.message) card.append(el("p", o.message));
  if (canControl) card.append(button("Override offer", () => {
    show("architect");
    answer.elements.agent.value = id;
    fillOffer();
    $("#answer").open = true;
    $("#answer").scrollIntoView({block: "nearest"});
  }, "link", "mail"));
  return card;
}

function godsPanel() {
  const active = offers();
  details.append(el("h2", "Divine council"),
    tabs(["Counsel", "Chronicle"], archive, value => archive = value));
  if (archive === "Counsel") {
    if (canControl) {
      const hold = el("input");
      hold.type = "checkbox";
      hold.checked = frame.pauseOnOffer;
      hold.onchange = () => command(hold.checked ? "hold" : "auto");
      const label = el("label", "Pause on offer", "line");
      label.title = "Stop the live clock when the council answers. Resume to let the agent decide.";
      label.append(hold);
      details.append(label);
    }
    const pending = frame.order.filter(id => atlas.people[id].petition);
    for (const id of pending) {
      const p = atlas.people[id];
      details.append(group("summary", el("span", "Petition", "eyebrow"),
        el("p", `${name(id)} is asking ${p.god} about ${material(p.petition)}.`)));
    }
    details.append(divider(`Active offers · ${active.length}`));
    for (const id of active) details.append(offerCard(id));
    if (!active.length) details.append(note("No offers are open this turn."));
    details.append(divider("Divine responses"), timeline(chronicle.filter(divine), "No responses yet."));
  } else {
    details.append(timeline(chronicle, "The world chronicle begins with the first action."));
  }
}

function resource(key, stock, color) {
  const item = atlas.materials[key];
  return group("resource", group("line",
    group("line", swatch(color ?? item.colors[0]), el("strong", `${item.name}${stock}`)),
    money(item.price)), el("small", `${item.rarity} · ${item.property}`));
}

function bondCard(id, other) {
  const b = atlas.people[id].bonds?.[other];
  const card = group("summary bond", group("line", participant(other), el("strong", b?.status ?? "Unmet")));
  const scores = group("fields");
  for (const key of ["trust", "warmth"]) {
    const value = b?.[key] ?? 50;
    const label = key === "trust" ? "Trust" : "Warmth";
    const meter = el("meter");
    meter.max = 100;
    meter.value = value;
    meter.setAttribute("aria-label", `${name(id)} → ${name(other)} · ${label}`);
    scores.append(group("", el("small", `${label} · ${value}`), meter));
  }
  card.append(scores);
  for (const memory of b?.recent ?? []) card.append(note(`Turn ${memory.turn} · ${memory.reason}`));
  if (canControl) card.append(button("Manage relationship", () => {
    show("architect");
    gathering.elements.agent.value = id;
    updatePair();
    gathering.elements.other.value = other;
    updatePair();
    $("#relationships").open = true;
    $("#relationships").scrollIntoView({block: "start"});
  }, "link", "agents"));
  return card;
}

function agentPanel() {
  const id = selected, agent = frame.agents[id], p = atlas.people[id];
  details.append(button("All agents", back, "link", "back"),
    group("person-info", portrait(id), group("", el("h2", agent.name), note(agent.role), money(p.gold))),
    group("line", button(place(p.region), () => visit(p.region), "link", "pin"),
      button(following ? "Unfollow" : "Follow", track, following ? "secondary" : "primary", "follow")),
    group("summary", el("p", `Ambition · ${p.ambition}`, "eyebrow"), el("p", agent.goal),
      note(`Energy ${agent.energy}/${frame.maxEnergy} · ${agent.note || agent.waiting || (agent.next ? `Next: ${agent.next}` : agent.role)}`)));
  if (hasOffer(id)) details.append(offerCard(id));
  if (p.mood) {
    const intensity = p.mood.strength ? ` · ${p.mood.strength}%` : "";
    details.append(group("mood", feeling(id), note(`${p.mood.reason} · Turn ${p.mood.turn}${intensity}`)));
  }
  if (canControl) details.append(button("Whisper to " + name(id), () => openWhispers(id), "link", "lock"));
  if (p.mind) details.append(goalSummary(id));
  if (p.thought) details.append(fieldNote(id));
  details.append(tabs(["Journal", "Inventory", "Bonds", "Surveys"], profile, value => profile = value));
  if (profile === "Journal") {
    if (frame.agent !== id) return details.append(note("Opening journal…"));
    const events = [...frame.journal].reverse().map(e => ({
      ...e, turn: e.version, from: e.architect ? "Architect" : e.action.type.replaceAll("_", " "),
    }));
    details.append(timeline(events, "No journal entries yet."));
  } else if (profile === "Inventory") {
    const inventory = Object.entries(p.inventory).filter(([, qty]) => qty > 0);
    if (!inventory.length) details.append(note("No materials in the pack."));
    for (const [key, qty] of inventory) details.append(resource(key, ` × ${qty}`, p.colors?.[key]));
    if (inventory.length) details.append(note("Prices are per unit at the current exchange rate."));
  } else if (profile === "Bonds") {
    details.append(note(`${name(id)}’s perspective · Scores start at 50 out of 100. Select a name to follow them.`));
    for (const other of frame.order) if (other !== id) details.append(bondCard(id, other));
    if (!spectator && frame.agent === id && frame.inbox.length) {
      details.append(divider("Inbox"), timeline([...frame.inbox].reverse().map(e => ({...e, from: name(e.from)}))));
    }
  } else {
    const known = Object.entries(p.known);
    const lessons = books().filter(book => book.readers.some(reader => reader.agent === id));
    if (lessons.length) details.append(divider("Library studies"),
      ...lessons.map(b => button(`${topic(b)} · ${name(b.author)}`, () => openCommons("library"), "link", "book")),
      divider("Personal surveys"));
    if (!known.length) details.append(note("No regions surveyed yet."));
    for (const [key, survey] of known) {
      const seams = Object.entries(survey.seams || {}).map(([k, qty]) => `${qty} ${material(k)}`);
      details.append(group("summary", button(place(key), () => visit(key), "link", "region"),
        note(seams.length ? seams.join(" · ") : "Deposits unknown")));
    }
  }
}

function regionPanel() {
  const r = atlas.regions[region], town = r.settlement;
  details.append(group("line", el("h2", r.name), button("Directory", openDirectory, "link", "region")),
    note(`${r.biome} · ${coordinates(r)} · ${r.discovered == null ? "Uncharted" : `Discovered turn ${r.discovered}`}`));
  if (town) details.append(group("summary",
    group("line heading", swatch(town.color), el("strong", town.name)), note(`Founded by ${name(town.founder)}`)));
  if (r.tier) details.append(note(`Lodging · ${tier(r)}`));
  const residents = here();
  if (residents.length) details.append(group("chips", ...residents.map(id => button(name(id), () => select(id), "", "agents"))));
  const features = landmarks(region);
  if (features.size) {
    details.append(divider("Landmarks"));
    for (const [id, item] of features) {
      const row = button(item.title, () => openLandmark(id), "region landmark-row",
        item.o && item.plan ? item.plan.kind : item.colors ? "block" : "flag");
      if (contentsLabel(id)) row.append(el("small", contentsLabel(id)));
      row.append(icon("right"));
      details.append(attachPeek(row, id));
    }
  }
  details.append(divider("Natural resources"));
  if (r.discovered == null) details.append(note(spectator ? "No discoveries here yet." :
    "Architect view · these deposits are still unknown to the explorers."));
  for (const [key, d] of Object.entries(r.deposits)) {
    const row = resource(key, ` · ${d.stock}/${d.capacity}`);
    const meter = el("meter");
    meter.max = d.capacity;
    meter.value = d.stock;
    meter.setAttribute("aria-label", `${material(key)} stock`);
    row.append(meter);
    details.append(row);
  }
  const neighbors = atlas.routes.filter(pair => pair.includes(region)).flat().filter(id => id !== region);
  details.append(divider("Connected regions"),
    group("chips", ...neighbors.map(id => button(place(id), () => visit(id), "", "pin"))));
  details.append(divider("World exchange"), group("line", note("Treasury"), money(atlas.treasury)));
  for (const [key, item] of Object.entries(atlas.materials)) {
    details.append(group("line", group("line", swatch(item.colors[0]), item.name), money(item.price)));
  }
  if (atlas.market?.length) {
    details.append(divider("Listed goods"));
    for (const sale of atlas.market) details.append(group("line",
      group("line", swatch(sale.color), `${material(sale.material)} · ${name(sale.seller)}`), money(sale.cost)));
  }
  details.append(divider("Local chronicle"), timeline(chronicle.filter(e => e.region === region), "No activity here yet."));
}

function inspect() {
  document.querySelectorAll("[data-tab]").forEach(btn => pressed(btn, tab === btn.dataset.tab));
  if (canControl) $("#council-whispers").hidden = tab !== "gods";
  details.hidden = tab === "architect";
  if (!spectator) $("#architect").hidden = !details.hidden;
  if (details.hidden) return updateForms();
  const active = document.activeElement;
  const position = [...details.querySelectorAll("button, a")].indexOf(active);
  const top = panel.scrollTop;
  details.replaceChildren();
  if (tab === "region") regionPanel();
  else if (tab === "projects") projectsPanel();
  else if (tab === "chronicle") details.append(el("h2", "World chronicle"),
    timeline(chronicle, "The world chronicle begins with the first action."));
  else if (tab === "gods") godsPanel();
  else if (selected) agentPanel();
  else roster();
  panel.scrollTop = top;
  if (position >= 0) {
    const next = details.querySelectorAll("button, a")[position];
    if (next?.textContent === active.textContent) next.focus({preventScroll: true});
  }
}

// A draft stays addressed to the same agent and offer, even if that offer expires.
const answer = $("#answer form");
const whisper = $("#whispers form");
const gathering = $("#relationships form");
const blocks = $('[data-action="block"]');
let offerId, busy = false, noticeTimer;

function notify(text, error = false) {
  const notice = $("#notice");
  notice.hidden = false;
  notice.classList.toggle("error", error);
  notice.textContent = text;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => notice.hidden = true, error ? 6500 : 3500);
}

function openWhispers(id) {
  show("architect");
  const fields = whisper.elements;
  // Keep an unfinished draft addressed to its original recipient.
  if (id && !fields.message.value.trim()) fields.agent.value = id;
  $("#whispers").open = true;
  describeWhisper();
  $("#whispers").scrollIntoView({block: "start"});
  if (id && fields.agent.value !== id) notify("Your draft is still addressed to " + name(fields.agent.value) + ".");
}

function describeWhisper() {
  const {agent, voice} = whisper.elements;
  const recipient = agent.value, last = frame.whispers?.[recipient];
  const pending = last && last.resolved == null;
  $("#voice-description").textContent = voice.value === "ghost" ? "An idea without a sender or divine attribution." :
    voice.value === "direct" ? "They will hear this as advice from the Architect." :
    `They will hear ${voice.value} speaking in their own domain.`;
  const status = $("#whisper-status");
  status.replaceChildren();
  whisper.querySelector("button").disabled = busy || !recipient || !!pending;
  if (!last) return;
  const title = last.voice === "direct" ? "Architect" : last.voice === "ghost" ? "Ghost" : last.voice;
  const card = group("summary", el("p", `${title} → ${name(recipient)} · Turn ${last.turn}`, "eyebrow"),
    el("p", last.message));
  if (pending) {
    card.append(note(frame.paused ? "Queued · Resume to let them decide." : "Queued for the next choice."),
      button("Withdraw whisper", () => command("architect", {type: "cancel_whisper", agent: recipient, id: last.id}), "link"));
  } else if (last.cancelled) {
    card.append(note(`Withdrawn · Turn ${last.resolved}`));
  } else {
    const label = /^(Foundry|Ollama) · /.test(last.decision) ? "Considered" : "No model response · Rules used";
    card.append(note(`${label} · Turn ${last.resolved}`), el("p", last.outcome));
  }
  status.append(card);
}

function fillOffer() {
  const fields = answer.elements;
  const offer = atlas.people[fields.agent.value]?.offer;
  offerId = offer?.id;
  if (offer) {
    fields.quantity.value = offer.quantity;
    fields.cost.value = offer.cost;
    fields.color.value = offer.colors[0];
  }
  describeOffer();
}

function describeOffer() {
  const id = answer.elements.agent.value;
  const o = atlas.people[id]?.offer;
  const changed = o && offerId !== o.id;
  $("#offer-description").textContent = !id ? "Select an agent with an active offer." :
    !hasOffer(id) ? "No active offer for this agent." :
    changed ? "This offer changed. Select the agent again to review the new terms." : offerText(o);
  $("#answer button").disabled = busy || !hasOffer(id) || changed;
}

function pickCell(x, z) {
  if (!canControl) return;
  blocks.elements.x.value = x;
  blocks.elements.z.value = z;
  stackHeight();
}

function stackHeight() {
  if (!canControl || !atlas) return;
  const {x, z} = blocks.elements;
  const stack = atlas.regions[region].blocks[`${x.value},${z.value}`];
  const active = tab === "architect" && blocks.parentElement.open;
  scene?.selectCell?.(active ? {x: x.valueAsNumber, z: z.valueAsNumber} : null);
  $("#stack").textContent = `Current height: ${stack?.length ?? 0} ${stack?.length === 1 ? "block" : "blocks"}.`
    + (scene?.selectCell ? " Pick a square on the highlighted grid or enter coordinates." : "");
}

function explorerChoices(select, exclude) {
  const choices = frame.order.filter(id => id !== exclude);
  if (select.length !== choices.length || choices.some((id, i) =>
    id !== select.options[i].value || name(id) !== select.options[i].text)) {
    const prior = select.value;
    select.replaceChildren(...choices.map(id => new Option(name(id), id)));
    if (choices.includes(prior)) select.value = prior;
  }
}

function updatePair() {
  const {agent, other} = gathering.elements;
  explorerChoices(other, agent.value);
  gathering.querySelector("button").disabled = busy || !other.value;
  const perspective = (from, to) => {
    const b = atlas.people[from].bonds?.[to];
    return group("summary", group("line", el("strong", name(from)), feeling(from)),
      note(`${b?.status ?? "Unmet"} · Trust ${b?.trust ?? 50} · Warmth ${b?.warmth ?? 50}`));
  };
  $("#pair").replaceChildren(...(other.value ? [perspective(agent.value, other.value),
    perspective(other.value, agent.value)] : [note("Two explorers are needed.")]));
}

function updateForms() {
  $("#target").replaceChildren(icon("pin"), `Region · ${place(region)}`, icon("down"));
  explorerChoices(whisper.elements.agent);
  explorerChoices(gathering.elements.agent);
  updatePair();
  describeWhisper();
  const picker = answer.elements.agent;
  const current = picker.value;
  const choices = frame.order.map(id => new Option(`${name(id)}${hasOffer(id) ? " · Active offer" : ""}`, id));
  const options = [new Option("Choose agent", ""), ...choices];
  if (options.length !== picker.length || options.some((o, i) => picker.options[i].text !== o.text)) {
    picker.replaceChildren(...options);
    picker.value = current;
  }
  describeOffer();
  stackHeight();
}

if (canControl) {
  $("#council-whispers").onclick = () => openWhispers();
  whisper.onchange = describeWhisper;
  gathering.onchange = updatePair;
  answer.elements.agent.onchange = fillOffer;
  blocks.oninput = stackHeight;
  blocks.parentElement.ontoggle = () => {
    if (blocks.parentElement.open) mapMode(false);
    stackHeight();
  };
} else $("#council-whispers").remove();
for (const form of document.querySelectorAll("#architect form")) {
  form.onsubmit = event => {
    event.preventDefault();
    const type = form.dataset.action;
    const action = {type};
    for (const [key, value] of new FormData(form)) {
      if (!value.trim()) return notify("Enter a name or message before submitting.", true);
      action[key] = form.elements[key].type === "number" ? Number(value) : value.trim();
    }
    if (!["weather", "answer", "whisper", "gathering"].includes(type)) action.region = region;
    if (event.submitter?.value === "remove") action.color = null;
    command("architect", action);
  };
}

// The overview uses the existing live feed. Configuration is mounted only for owners.
const dashboard = $("#dashboard"), editor = $("#editor"), picker = $("#choose-profile");
const transfer = $("#transfer");
const autonomy = $("#autonomy");
let dashboardPage, savedProfile, profileRevision, rulesVersion;
let policyVersion;
if (!canControl) {
  transfer.remove();
  $("#press-kit").remove();
  $("#configuration").remove();
  $("#config-tab").remove();
}

function overviewCard(id) {
  const agent = frame.agents[id], p = atlas.people[id];
  const follow = button(agent.name, () => { dashboard.close(); select(id); }, "link", "follow");
  const card = el("article", "", "summary resident");
  card.append(group("person-info", portrait(id), group("", follow, note(agent.role), feeling(id))),
    group("line", group("line", icon("pin"), place(p.region)), money(p.gold)),
    group("line", note(`Energy ${agent.energy}/${frame.maxEnergy}`), note(`${p.completed.length} regions surveyed`)));
  const plan = atlas.inventions?.find(item => inProgress(item) && [item.proposer, item.designer, item.publisher,
    ...item.contributions.map(c => c.agent)].includes(id));
  if (plan) card.append(note(`${plan.title} · ${plan.stage}`));
  else if (agent.waiting) card.append(note(agent.waiting));
  if (p.mind) card.append(goalSummary(id));
  card.append(el("span", "Top activities", "eyebrow"));
  const items = frame.activities?.[id] ?? [];
  if (!items.length) card.append(note("No qualifying activity in this window."));
  for (const item of items) {
    const bar = el("meter");
    bar.max = items[0].count;
    bar.value = item.count;
    const title = item.type.replaceAll("_", " ");
    bar.setAttribute("aria-label", title);
    card.append(group("activity", group("line", el("strong", title), el("span", `× ${item.count}`)),
      bar, el("small", `Turn ${item.turn} · ${projectText(item.example)}`)));
  }
  return card;
}

function goalSummary(id) {
  const goal = atlas.people[id].mind.goals.at(-1);
  const label = goal ? `${goal.status} · ${goal.title}` : "Considering a new goal";
  if (!live) return note(label);
  return button(label, () => {
    openDashboard("life");
    $(`#plan-${id}`).scrollIntoView({block: "center"});
  }, "link", "agents");
}

function motionCard(owner) {
  const motion = atlas.motion;
  if (!motion) return note("No wage proposals yet.");
  const box = group("summary", el("span", `Wage proposal · ${motion.status}`, "eyebrow"),
    el("strong", `${name(motion.agent)} · ${motion.title}`),
    note(`Base wage of ${motion.wage} gold for future hires. Only the owner can approve a change.`));
  if (owner && motion.status === "pending") {
    for (const approve of [true, false]) {
      const choice = button(approve ? "Approve" : "Decline", () =>
        command("architect", {type: "review_rule", id: motion.id, approve}), "secondary");
      choice.type = "button";
      box.append(choice);
    }
  }
  return box;
}

function sourceLink(item) {
  const link = el("a", `${item.source} ↗`, "link");
  if (!/^https:\/\/(www\.goodnewsnetwork\.org|reasonstobecheerful\.world)\/[a-zA-Z0-9-]{1,240}\/?$/.test(item.url)) {
    return note(item.source);
  }
  link.href = item.url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

function renderMission(card, m) {
  const observed = m.observed ?? Object.keys(m.observations).length;
  card.append(el("span", "Long-term mission", "eyebrow"), el("strong", m.aim),
    note(`${observed} regions observed · ${m.helped} of ${m.tested} concluded trials showed a benefit`));
  if (m.lesson) card.append(note(m.lesson));
  if (Object.keys(m.findings ?? {}).length) {
    card.append(el("span", "Evidence · as host and visitor across all chapters", "eyebrow"));
  }
  for (const row of Object.values(m.findings ?? {})) {
    card.append(group("ledger-row", el("small", row.partners.length > 1 ? "Repeated with different partners" : "Needs more evidence"),
      el("strong", `${row.title} · ${row.uses} ${row.uses === 1 ? "test" : "tests"} · ${row.impact} ${row.unit}`),
      note(row.partners.length ? `Benefit with ${row.partners.map(name).join(", ")}` : "No observed benefit yet.")));
  }
  if (m.trip) card.append(el("strong", `${m.trip.host ? `Testing ${name(m.trip.host)}’s` : "Investigating"} ${m.trip.title} · ${place(m.trip.region)}`));
  for (const t of [m.trial, ...[...m.history].reverse()].filter(Boolean)) {
    const row = group("ledger-row", el("small", `Chapter ${t.chapter} · ${t.verdict ?? "Open for testing"}`),
      el("strong", `${t.title} · ${place(t.region)}`), note(t.evidence),
      note(`${t.uses} ${t.uses === 1 ? "visit" : "visits"}${t.uses ? ` (${t.visitors.map(name).join(", ")})` : ""} · ${t.impact} ${t.unit}`));
    if (t.inspiration) row.append(note(`Inspired by “${t.inspiration.title}”`), sourceLink(t.inspiration));
    card.append(row);
  }
  if (m.readings?.length) {
    const item = m.readings.at(-1);
    card.append(el("span", "Latest reading", "eyebrow"), note(item.title), sourceLink(item));
  }
}

function renderLife() {
  const life = atlas.life;
  $("#chapter").textContent = life ? `Chapter ${life.number} · Millbrook` : "Life after the expedition";
  $("#chapter-status").textContent = life ?
    `Began on turn ${number(life.turn)} · ${frame.settled ? "Between chapters" : "Live plans and agreements"} · Recent memories and outcomes` :
    "Residents gather evidence on the first survey. After mapping the world they revisit places, run trials and decide whether to volunteer.";
  if (frame.town?.active) {
    $("#chapter").textContent = `Independent goals · Watch ${frame.town.watch}`;
    $("#chapter-status").textContent = "Requests and personal goals run independently. Chapters summarize activity without holding up the town.";
  }
  const plans = $("#plans");
  plans.replaceChildren();
  for (const id of frame.order) {
    const mind = atlas.people[id].mind;
    const card = group("summary resident", group("person-info", portrait(id),
      group("", el("h3", name(id)), note(frame.agents[id].role), feeling(id))));
    card.id = `plan-${id}`;
    const agenda = frame.town?.agendas[id];
    if (agenda) card.append(note(`${agenda.wait} · ${agenda.served} fulfilled · ${agenda.hours ?? 0}h travelled · ${agenda.saved ?? 0}h saved`));
    const mission = atlas.people[id].mission;
    if (mission) renderMission(card, mission);
    else card.append(note(frame.agents[id].goal));
    plans.append(card);
    if (!mind) continue;
    const drives = Object.entries(mind.drives).sort((a, b) => b[1] - a[1]);
    card.append(group("chips", ...drives.map(([key, value]) => el("small", `${key} ${value}`, "drive"))));
    for (const debt of mind.loans ?? []) {
      card.append(note(`Owes ${name(debt.lender)} 8 gold · due chapter ${debt.due}`));
    }
    if (!mind.goals.length) card.append(note("Considering a first plan…"));
    for (const [i, goal] of [...mind.goals].reverse().entries()) {
      const row = group("ledger-row", el("small", `Chapter ${goal.chapter} · ${goal.status} · ${goal.progress}/${goal.steps.length}`),
        el("strong", goal.title));
      if (!i || !goal.ended) {
        row.append(note(goal.purpose));
        if (goal.partner) row.append(note(`With ${name(goal.partner)}${goal.steps.includes("hire") ? ` · ${goal.wage} gold wage` : ""}`));
        for (const [n, step] of goal.steps.entries()) {
          row.append(el("span", goal.results[n] ? `✓ ${goal.results[n]}` : `${n + 1}. ${step}`, goal.results[n] ? "done" : ""));
        }
      }
      if (goal.status === "abandoned") row.append(note(goal.outcome));
      card.append(row);
    }
    if (mind.memories.length) {
      card.append(el("span", "Recent memories", "eyebrow"));
      for (const memory of mind.memories.slice(-3).reverse()) card.append(note(`${memory.turn} · ${memory.text}`));
    }
  }
  const ventures = $("#ventures");
  ventures.replaceChildren();
  if (!atlas.ventures?.length) ventures.append(note("No venues open right now."));
  for (const v of [...(atlas.ventures ?? [])].reverse()) {
    ventures.append(group("summary", el("small", `Chapter ${v.chapter} · ${v.services.join(" + ")}`),
      el("strong", v.title), note(v.owners.map(name).join(" & ")),
      note(`${v.fee ? `${v.fee} gold admission` : "Free entry"} · ${v.visits} ${v.visits === 1 ? "visit" : "visits"} · ${v.income} gold earned`)));
  }
  $("#council-motion").replaceChildren(motionCard(false));
}

function loadProfile() {
  const fields = editor.elements, id = picker.value;
  const person = frame.agents[id];
  fields.agent.readOnly = !!id;
  fields.agent.value = id;
  for (const key of ["name", "role", "goal"]) fields.namedItem(key).value = person?.[key] ?? "";
  fields.ambition.value = atlas.people[id]?.ambition ?? "discover";
  profileRevision = atlas.people[id]?.edited ?? 0;
  $("#editor-result").textContent = "";
  $("#editor button").textContent = id ? "Save explorer" : "Add explorer";
  explainAbilities();
}

function explainAbilities() {
  const ambition = editor.elements.ambition.value;
  const ability = ambition === "invent" ? "Can place blocks and craft." :
    ambition === "settle" ? "Can place blocks and found settlements." :
    ambition === "prosper" ? "Can list goods for other explorers." : "Prioritizes new discoveries.";
  $("#ability").textContent = ability + (picker.value ? " Existing building skills are retained." :
    " New explorers start at Millbrook with 120 gold and can generate new model usage.");
}

function renderConfiguration() {
  const config = frame.configuration;
  if (!config) return;
  const settings = config.autonomy;
  const switches = $("#town-switches");
  switches.hidden = !frame.town;
  if (frame.town) {
    switches.replaceChildren(el("h3", "Town systems"), note("Turning off sandbox restores chapter scheduling. Accepted deliveries can finish. Turning off an app withdraws its public view."));
    const labels = {sandbox: "Sandbox", needs: "Household needs", storms: "Severe weather", board: "Request board", routes: "Route planner"};
    for (const [feature, enabled] of Object.entries(frame.town.settings)) {
      switches.append(group("line", el("strong", labels[feature]), button(enabled ? "Turn off" : "Turn on", () => {
        if (confirm(`${enabled ? "Disable" : "Enable"} ${labels[feature]}?`)) command("architect", {type: "set_town", feature, enabled: !enabled});
      }, "secondary")));
    }
  }
  if (policyVersion !== JSON.stringify(settings)) {
    for (const [key, value] of Object.entries(settings)) {
      const field = autonomy.elements.namedItem(key);
      if (field.type === "checkbox") field.checked = value;
      else field.value = String(value);
    }
    policyVersion = JSON.stringify(settings);
  }
  $("#begin-chapter").disabled = !config.chapterReady || !frame.settled || busy;
  $("#chapter-timing").textContent = !settings.enabled ? "Personal goals are on hold." :
    frame.town?.active ? "Independent scheduling is on. One watch is three simulated days or 20 active minutes at 1×, whichever comes first." :
    !frame.settled ? "Finish the current work before opening a chapter." :
    !settings.hours ? "Manual start only." : atlas.life ?
    `Next chapter eligible ${new Date((atlas.life.started + settings.hours * 3600) * 1000)
      .toLocaleString("en-US", {timeZone: "America/New_York", timeZoneName: "short"})}.` :
    "The first chapter will begin when the clock is running.";
  $("#review-motion").replaceChildren(note(`Base wage · ${atlas.wage ?? 4} gold`), motionCard(true));
  const ids = frame.order;
  if (!picker.length || ids.length + 1 !== picker.length || savedProfile ||
      ids.some((id, i) => picker.options[i].text !== name(id))) {
    const current = picker.value, initial = !picker.length;
    const add = new Option("+ Add explorer", "");
    add.disabled = ids.length >= config.limit;
    picker.replaceChildren(...ids.map(id => new Option(name(id), id)), add);
    picker.value = savedProfile ?? (initial ? ids[0] : current);
    if (initial) editor.elements.ambition.replaceChildren(...config.ambitions.map(k => new Option(k, k)));
    if (initial || savedProfile) loadProfile();
    if (savedProfile) $("#editor-result").textContent = `Saved ${name(savedProfile)} · Turn ${frame.turn}`;
    savedProfile = null;
  }
  const rules = $("#rules");
  const version = JSON.stringify(config);
  if (rulesVersion === version) return;
  rulesVersion = version;
  rules.replaceChildren(el("h3", "Current rules"), note(`${config.speed}× speed · ${frame.maxEnergy} max energy · ${config.limit} explorer limit for live additions`),
    note(`New offers last ${config.offerLifetime} turns. One build at a time, ${config.projectGap} turns between proposals. New sites open after the original tour.`),
    el("h3", "Project recipes"));
  for (const [kind, costs] of Object.entries(config.recipes)) {
    rules.append(group("line", group("line", icon(kind), kind),
      note(Object.entries(costs).map(([k, n]) => `${n} × ${material(k)}`).join(" · "))));
  }
  rules.append(el("h3", "Divine council"));
  for (const [god, domain] of Object.entries(config.gods)) rules.append(group("", el("strong", god), note(domain)));
  for (const [title, tabName] of [["Open Gods", "gods"], ["Open Architect", "architect"]]) {
    rules.append(button(title, () => { dashboard.close(); show(tabName); }, "secondary", tabName));
  }
}

function renderTransfer() {
  const {agent, other, asset, amount} = transfer.elements;
  explorerChoices(agent);
  explorerChoices(other, agent.value);
  const sender = atlas.people[agent.value], recipient = atlas.people[other.value];
  const assets = ["gold", ...Object.keys(sender.inventory).filter(k => sender.inventory[k])];
  // Never silently substitute gold for a material that just ran out.
  if (asset.value && !assets.includes(asset.value)) assets.push(asset.value);
  if (asset.length !== assets.length || assets.some((k, i) => asset.options[i].value !== k)) {
    const prior = asset.value;
    asset.replaceChildren(...assets.map(k => new Option(k === "gold" ? "Gold" : material(k), k)));
    if (assets.includes(prior)) asset.value = prior;
  }
  const stock = p => asset.value === "gold" ? p.gold : p.inventory[asset.value] ?? 0;
  const qty = amount.valueAsNumber;
  amount.max = Math.min(stock(sender), 9999);
  const valid = !!recipient && Number.isInteger(qty) && qty > 0 && qty <= Number(amount.max);
  $("#transfer-balances").textContent = !recipient ? "Two explorers are needed." :
    valid ? `${name(agent.value)}: ${stock(sender)} → ${stock(sender) - qty} · ${name(other.value)}: ${stock(recipient)} → ${stock(recipient) + qty}` :
    `${stock(sender)} available · ${stock(recipient)} held by ${name(other.value)}`;
  transfer.querySelector("button").disabled = busy || !valid;
}

function renderLedger() {
  if (canControl) renderTransfer();
  const rows = frame.transactions ?? [];
  const labels = {trade: "Purchase", gift: "Gift", grant: "Well grant", transfer: "Owner transfer",
    wage: "Wage", supply: "Delivery", loan: "Loan", repayment: "Repayment", admission: "Admission share"};
  const list = $("#ledger");
  list.replaceChildren();
  if (!rows.length) list.append(note("No transactions in this window."));
  for (const row of rows) {
    const title = row.kind === "trade" ? `${name(row.sender)} bought from ${name(row.recipient)}` :
      `${name(row.sender)} → ${name(row.recipient)}`;
    const description = row.kind === "trade" ? `1 ${material(row.asset)} · ${row.paid} gold including freight` :
      `${row.amount} ${row.asset === "gold" ? "gold" : material(row.asset)}`;
    list.append(group("ledger-row", el("small", `${labels[row.kind]} · Turn ${row.turn}`),
      el("strong", title), el("span", description)));
  }
}

function renderNewsstand() {
  const news = atlas.newsstand;
  $("#newsstand").hidden = !news;
  if (!news) return;
  const reader = $("#news-reader");
  const selectedReader = reader.value;
  const roster = frame.order.map(id => new Option(name(id), id));
  if (roster.some((o, i) => reader.options[i + 1]?.text !== o.text || reader.options[i + 1]?.value !== o.value)) {
    reader.replaceChildren(new Option("All publications", ""), ...roster);
    reader.value = selectedReader;
  }
  const favorites = atlas.people[reader.value]?.mission?.favorites ?? [];
  const query = $("#news-query").value.toLowerCase().trim();
  const list = $("#headlines");
  const stamp = seconds => new Date(seconds * 1000).toLocaleDateString("en-US",
    {timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric"});
  const filter = reader.value ? `${name(reader.value)}’s favorites: ${favorites.join(" and ") || "none yet"}` : "Shared edition";
  $("#edition-time").textContent = `${filter} · ${stamp(news.fetched)} · Headlines only. Links open the original publications.`;
  list.replaceChildren();
  for (const item of news.items) {
    if (reader.value && !favorites.includes(item.source)) continue;
    if (![item.source, item.title, item.topic].some(s => s.toLowerCase().includes(query))) continue;
    const readers = frame.order.filter(id => atlas.people[id].mission?.readings?.some(r => r.url === item.url));
    const card = group("ledger-row", el("small", `${reader.value ? "★ " : ""}${item.topic} · ${stamp(item.published)}`),
      el("strong", item.title), sourceLink(item));
    if (readers.length) card.append(note(`Read by ${readers.map(name).join(", ")}`));
    list.append(card);
  }
  if (!list.childElementCount) list.append(note("No matches in this edition."));
}
$("#news-query").oninput = $("#news-reader").onchange = renderNewsstand;

function renderTown() {
  const t = frame.town, h = t.health, s = t.stats, root = $("#town");
  const works = (atlas.inventions ?? []).filter(p => p.wood);
  const metric = (title, value, caption) => group("summary town-stat", el("small", title), el("strong", value), note(caption));
  const due = t.due ? `${Math.round(100 * t.onTime / t.due)}%` : "—";
  root.replaceChildren(group("line", el("h3", `Millbrook · Day ${Math.floor(t.clock / 48) + 1}`),
    el("small", `Watch ${t.watch} · ${t.storm ? "Severe storm" : atlas.weather}`)),
    group("analytics-grid",
      metric("Town wellbeing", `${h.score} / 100`, `${t.people} townsfolk · ${h.critical} with a need below 25`),
      metric("Requests on time", due, `${t.onTime} of ${t.due} due this season · ${t.service.late} overdue`),
      metric("Requests fulfilled", s.served, `${t.open} outstanding · ${s.claims} claims · ${s.reopened} reopened`),
      metric("Public works", `${works.filter(p => p.completed).length} / ${works.length}`, "Completed / started"),
      metric("Travel time saved", `${s.saved}h`, `${s.hours}h travelled · same trips without improvements: ${s.hours + s.saved}h`),
      metric("Storm recovery", `${s.storms} storms`, `${s.repairs} repairs · ${s.outageWatches} watches lost to resolved outages`)),
    note(`Wellbeing averages all five needs for every townsperson. Lowest: ${place(h.lowest)} (${h.places[h.lowest]}). Elves ${h.communities.Elf} · Humans ${h.communities.Human}.`),
    note(`Recent watch scores · ${t.trend.slice(-8).join(" → ")}`));
  for (const d of t.damage) root.append(el("strong", `${d.asset} out of service at ${place(d.region)} since watch ${d.watch}`, "town-alert"));
  const needs = group("analytics-grid");
  for (const [key, value] of Object.entries(h.categories)) {
    const bar = el("meter");
    bar.max = 100;
    bar.value = value;
    bar.setAttribute("aria-label", key);
    needs.append(group("summary", group("line", el("strong", key), el("small", value)), bar));
  }
  root.append(needs, note(`Median wait: ${t.service.wait ?? "—"} ${t.service.wait === 1 ? "watch" : "watches"}. ${deliverySample(s.served)}`));
  if (t.depots) {
    root.append(note(`Season ratings: ${t.service.stars == null ? "Awaiting results" : `${t.service.stars}/5`} · ${t.service.rated} rated · ${t.service.pending} pending. One star plus one per watch of shortage prevented across four watches, less any late watches.`));
    root.append(el("h3", "Standing supply routes"), note(`${t.chained} nearby jobs claimed before returning home.`));
    const routes = group("analytics-grid");
    for (const d of t.depots) {
      routes.append(metric(`${place(d.region)} · ${d.need === "food" ? "Food exchange" : "Heating depot"}`,
        `${d.uses} local uses · +${d.gain} ${d.need}`,
        `Opened after ${d.demand} deliveries · ${d.shipped} units shipped · ${d.stock} in stock`));
    }
    root.append(t.depots.length ? routes : note("No recurring food or heating shortages have qualified yet."));
  } else root.append(note(`After follow-up: ${t.service.stars ?? "—"}/5.`));
  if (t.seasons.length) root.append(note(`Past seasons · on time / due: ${t.seasons.slice(-4).map(r => `${r.onTime}/${r.due}`).join(" · ")}`));
  for (const [key, app] of Object.entries(t.apps)) {
    root.append(button(`${app.title} →`, () => openDashboard(key), "secondary"));
  }
  if (works.length) root.append(el("h3", "Expected vs. measured benefits"));
  const list = group("analytics-grid");
  for (const p of works.reverse()) {
    list.append(group("summary resident", el("strong", p.title), note(projectText(p.effect)), projectImpact(p),
      button("Inspect project", () => { dashboard.close(); show("projects", p.id); })));
  }
  root.append(list);
}

const appFilters = {};
function filterField(key, label, options, refresh) {
  const select = el("select");
  select.append(...options.map(([value, text]) => new Option(text, value)));
  if (options.some(o => o[0] === appFilters[key])) select.value = appFilters[key];
  appFilters[key] = select.value;
  select.onchange = () => { appFilters[key] = select.value; refresh(); };
  const field = el("label", label);
  field.append(select);
  return field;
}

function renderBoard(root, t) {
  const list = group("requests analytics-grid");
  const rows = [...t.requests, ...t.history.slice().reverse()];
  function refreshBoard() {
    list.replaceChildren();
    for (const r of rows) {
      if (appFilters.urgency === "urgent" && (!r.urgent || r.finished != null)) continue;
      if (appFilters.urgency === "open" && r.finished != null) continue;
      if (appFilters.urgency === "done" && r.finished == null) continue;
      if (appFilters.region && appFilters.region !== r.region) continue;
      if (appFilters.supply && appFilters.supply !== (r.supply ?? "service")) continue;
      const done = r.finished != null;
      const state = done ? (r.finished <= r.due ? "On time" : "Late") : r.urgent ? "Urgent" : "Open";
      const card = group("ledger-row", el("small", `#${r.id} · ${state} · ${place(r.region)}`, !done && r.urgent ? "town-alert" : ""),
        el("strong", `${r.person} · ${r.asset ?? r.need}`),
        note(`${r.lead ? name(r.lead) : "Unclaimed"}${r.helper ? ` + ${name(r.helper)}` : ""} · due watch ${r.due}`));
      if (r.supply) card.append(note(`${r.delivered}/${r.quantity} ${r.supply} delivered`));
      if (r.destination) card.append(note(`To ${place(r.destination)}`));
      if (done) card.append(el("small", `+${r.gain} ${r.need} · ${r.rating ? `${r.rating}/5` : "Awaiting follow-up"}${r.observed == null ? "" : ` · Shortage prevented in ${r.prevented} of ${r.observed} watches observed`}`));
      list.append(card);
    }
    if (!list.childElementCount) list.append(note("No matching requests."));
  }
  root.append(group("fields",
    filterField("urgency", "Requests", [["", "All"], ["open", "Outstanding"], ["urgent", "Urgent"], ["done", "Fulfilled"]], refreshBoard),
    filterField("region", "Destination", [["", "Everywhere"], ...[...new Set(rows.map(r => r.region))].map(k => [k, place(k)])], refreshBoard),
    filterField("supply", "Supply", [["", "Any"], ["meal", "Meals"], ["pine", "Pine"], ["service", "Service only"]], refreshBoard)), list);
  refreshBoard();
}

// Local read-only route comparisons over the same directed, surveyed edges as Frostlight.
function itinerary(network, origin, target, metric) {
  const queue = [{at: origin, steps: [], energy: 0, hours: 0, hops: 0}], seen = new Set();
  while (queue.length) {
    queue.sort((a, b) => a[metric] - b[metric]);
    const current = queue.shift();
    if (current.at === target) return current;
    if (seen.has(current.at)) continue;
    seen.add(current.at);
    for (const [from, to, energy, hours] of network) {
      if (from !== current.at || seen.has(to)) continue;
      queue.push({at: to, energy: current.energy + energy, hours: current.hours + hours,
        steps: [...current.steps, to], hops: current.hops + 1});
    }
  }
}

function renderRoutes(root, t) {
  const result = group("analytics-grid");
  const places = [...new Set(["home", ...t.network.map(edge => edge[0])])].map(k => [k, place(k)]);
  function refreshRoutes() {
    result.replaceChildren();
    for (const [metric, label] of [["hops", "Fewest legs"], ["energy", "Least energy"], ["hours", "Fastest"]]) {
      const first = itinerary(t.network, appFilters.from, appFilters.pickup || appFilters.to, metric);
      const second = itinerary(t.network, appFilters.pickup || appFilters.to, appFilters.to, metric);
      if (!first || !second) return result.replaceChildren(note("No open surveyed route."));
      result.append(group("ledger-row", el("small", label), el("strong", `${first.hours + second.hours}h · ${first.energy + second.energy} energy`),
        note([appFilters.from, ...first.steps, ...second.steps].map(place).join(" → "))));
    }
  }
  const s = t.stats;
  root.append(note(`${s.searches} searches · ${s.adopted} energy-saving choices · ${s.routed} completed · ${s.rests} rests · ${s.failed} interrupted`),
    note(`${s.energy} energy spent on routed trips vs. ${s.baseline} estimated at departure by fewest legs. Weather can change.`));
  if (places.length < 2) return root.append(note("Waiting for a second surveyed place."));
  if (!appFilters.to) appFilters.to = places[1][0];
  root.append(group("fields", filterField("from", "From", places, refreshRoutes),
    filterField("pickup", "Pickup", [["", "No pickup"], ...places], refreshRoutes),
    filterField("to", "Destination", places, refreshRoutes)), result);
  refreshRoutes();
}

function renderApps(page) {
  const t = frame.town, root = $("#civic-apps");
  root.hidden = !t || !Object.keys(t.apps).length;
  if (root.hidden) return root.replaceChildren();
  const stamp = `${frame.turn}:${page}`;
  if (root.dataset.stamp === stamp) return;
  root.dataset.stamp = stamp;
  root.replaceChildren();
  for (const [key, app] of Object.entries(t.apps)) {
    if (page !== "computer" && key !== page) continue;
    const box = group("summary town-stack", group("line", el("h3", app.title), el("small", name(app.author), "app-author")), note(app.access));
    if (canControl) {
      const publish = !app.published;
      const review = button(publish ? "Approve & publish" : "Withdraw public view", () => {
        if (confirm(`${review.textContent} · ${app.title} (${app.version})?`)) {
          command("architect", {type: "publish_app", app: key, version: app.version, publish});
        }
      }, "secondary");
      review.disabled = !t.settings[key];
      box.append(group("line", note(`${app.version} · ${!t.settings[key] ? "Off" : app.published ? "Public" : "In-world only"}`), review));
    }
    if (page === "computer") box.append(button("Open app →", () => openDashboard(key)));
    else {
      box.append(button("← Town computer", () => openDashboard("computer")));
      if (key === "board") renderBoard(box, t);
      else renderRoutes(box, t);
    }
    root.append(box);
  }
}

function renderComputer() {
  renderApps(dashboardPage);
  for (const child of $("#computer").children) {
    if (child.id !== "civic-apps" && child.id !== "computer-result") {
      child.hidden = dashboardPage !== "computer" || (child.id === "press-kit" && !canControl);
    }
  }
  if (dashboardPage !== "computer") return;
  renderNewsstand();
  const list = $("#editions");
  list.replaceChildren();
  const sites = [...(atlas.sites ?? [])].reverse();
  if (!sites.length) list.append(note(canControl ? "No commissions yet." : "No approved editions yet."));
  for (const site of sites) {
    const card = group("summary resident", el("span", `Turn ${site.id} · ${site.status}`, "eyebrow"),
      el("h3", site.page?.title ?? site.brief?.title ?? site.title), note(site.author));
    if (canControl) card.append(note(site.brief.purpose));
    if (site.status === "published" || site.page) {
      const link = el("a", site.status === "published" ? "Read edition ↗" : "Preview private proof ↗", "link");
      link.href = `/${site.status === "published" ? "sites" : "computer"}/${site.id}.html`;
      link.target = "_blank";
      link.rel = "noopener";
      card.append(link);
    }
    if (canControl && ["pending", "published"].includes(site.status)) {
      const options = site.status === "pending" ? ["publish", "decline"] : ["unpublish"];
      for (const decision of options) {
        const action = button({publish: "Approve & publish", decline: "Decline", unpublish: "Withdraw"}[decision], () => {
          if (confirm(`${action.textContent} “${site.page.title}” by ${site.author}?`)) {
            command("architect", {type: "review_site", id: site.id, decision});
          }
        }, decision === "publish" ? "primary" : "secondary");
        card.append(action);
      }
    }
    list.append(card);
  }
}

function renderDashboard() {
  $("#dashboard-turn").textContent = `${$("#state").textContent} · Turn ${number(frame.turn)} · ${atlas.season}`;
  const pending = canControl && (atlas.sites ?? []).filter(s => s.status === "pending").length;
  $("#computer-tab").textContent = pending ? `Computer (${pending})` : "Computer";
  if (dashboardPage === "town") return renderTown();
  if (["board", "routes"].includes(dashboardPage) && !frame.town?.apps[dashboardPage]) return openDashboard("computer");
  if (["computer", "board", "routes"].includes(dashboardPage)) return renderComputer();
  if (dashboardPage === "config") return renderConfiguration();
  if (dashboardPage === "life") return renderLife();
  if (dashboardPage === "analytics") return renderAnalytics($("#analytics"), frame.analytics, name);
  if (dashboardPage === "transactions") return renderLedger();
  const span = frame.turn ? `Turns ${number(Math.max(1, frame.turn - 499))}–${number(frame.turn)}` : "No turns yet";
  $("#overview-caption").textContent = `${span} · Top five activities per explorer over the last 500 world turns, by count. Excludes rest, waiting, council and administrative events.`;
  const cards = $("#overview-cards");
  $("#dashboard-library").textContent = `Library · ${contentsLabel(commons.library)}`;
  $("#dashboard-well").textContent = `Wishing well · ${contentsLabel(commons.well)}`;
  const focused = [...cards.querySelectorAll("button")].indexOf(document.activeElement);
  cards.replaceChildren(...frame.order.map(overviewCard));
  if (focused >= 0) cards.querySelectorAll("button")[focused]?.focus({preventScroll: true});
}

function openDashboard(page = "overview") {
  if (!live || !frame) return;
  hover(null);
  const pages = ["overview", "life", "analytics", "computer", "transactions"];
  if (frame.town) pages.push("town");
  if (canControl) pages.push("config");
  dashboardPage = pages.includes(page) || ["board", "routes"].includes(page) && frame.town?.apps[page] ? page : "overview";
  for (const key of pages) {
    const current = key === dashboardPage || (key === "computer" && ["board", "routes"].includes(dashboardPage));
    $(key === "config" ? "#configuration" : `#${key}`).hidden = !current;
    pressed($(`#${key}-tab`), current);
  }
  renderDashboard();
  if (!dashboard.open) dashboard.showModal();
  dashboard.scrollTop = 0;
  const url = new URL(location.href);
  url.searchParams.set("dashboard", dashboardPage === "overview" ? "1" : dashboardPage);
  history.replaceState(null, "", url);
}

$("#dashboard-open").hidden = !live;
$("#dashboard-library").onclick = () => openCommons("library");
$("#dashboard-well").onclick = () => openCommons("well");
$("#dashboard-open").onclick = $("#overview-tab").onclick = () => openDashboard();
$("#transactions-tab").onclick = () => openDashboard("transactions");
$("#life-tab").onclick = () => openDashboard("life");
$("#town-tab").onclick = () => openDashboard("town");
$("#analytics-tab").onclick = () => openDashboard("analytics");
$("#computer-tab").onclick = () => openDashboard("computer");
$("#dashboard-close").onclick = () => dashboard.close();
dashboard.onclose = () => {
  const url = new URL(location.href);
  url.searchParams.delete("dashboard");
  history.replaceState(null, "", url);
};
if (canControl) {
  $("#config-tab").hidden = false;
  $("#config-tab").onclick = () => openDashboard("config");
  $("#begin-chapter").onclick = () => command("architect", {type: "open_chapter"});
  autonomy.onsubmit = event => {
    event.preventDefault();
    const fields = autonomy.elements;
    const settings = {enabled: fields.enabled.value === "true", hours: Number(fields.hours.value),
      goals: Number(fields.goals.value)};
    for (const key of ["collaboration", "invention", "business", "proposals", "computer"]) settings[key] = fields[key].checked;
    command("architect", {type: "set_autonomy", settings});
  };
  transfer.oninput = event => {
    if (event.target !== transfer.elements.amount) transfer.elements.amount.value = "";
    $("#transfer-result").textContent = "";
    renderTransfer();
  };
  transfer.onsubmit = event => {
    event.preventDefault();
    const action = Object.fromEntries(new FormData(transfer));
    command("architect", {...action, type: "transfer", amount: Number(action.amount)});
  };
  picker.onchange = loadProfile;
  editor.elements.ambition.onchange = explainAbilities;
  editor.onsubmit = event => {
    event.preventDefault();
    const action = {type: picker.value ? "edit_explorer" : "add_explorer"};
    if (picker.value) action.revision = profileRevision;
    for (const [key, value] of new FormData(editor)) action[key] = value.trim();
    command("architect", action);
  };
}

// Live updates and replay share the same renderer but never share write controls.
const play = $("#play"), scrub = $("#scrub"), status = $("#status");
const speeds = spectator ? [] : live ? [1, 4, 12] : [1];
if (canControl) $('[data-tab="architect"]').hidden = false;
$("#prev").hidden = $("#next").hidden = scrub.hidden = live;
$("#mode").hidden = !integrated;
if (!live) {
  $("#mode").href = "/";
  $("#mode span").textContent = "Go live";
}
$("#mode").setAttribute("aria-label", $("#mode span").textContent);
const speedButtons = speeds.map(value => {
  const btn = button(`${value}×`, () => {
    if (!live) replay.faster();
    else if (frame.speed !== value) command("architect", {type: "speed", value});
  }, "");
  btn.title = live ? `Set speed to ${value}×` : "Change replay speed";
  btn.disabled = true;
  return btn;
});
$("#speed").append(...speedButtons);

function playback(paused) {
  play.replaceChildren(icon(paused ? "play" : "pause"));
  play.title = paused ? live ? "Resume world" : "Play" : live ? "Pause world" : "Pause";
  play.setAttribute("aria-label", play.title);
}

function watchStatus(next) {
  if (!live || next.paused || !next.settled || !Number.isFinite(next.watchIn)) return;
  const seconds = String(next.watchIn % 60).padStart(2, "0");
  $("#state").textContent = `Idle · Next watch ${Math.floor(next.watchIn / 60)}:${seconds}`;
}

function draw(next, playing, speed) {
  const first = !frame;
  frame = next;
  atlas = frame.atlas;
  chronicle = [...atlas.log].reverse();
  if (selected && !frame.order.includes(selected)) {
    // A replay can rewind to before this agent joined.
    following = false;
    selected = null;
  }
  if (following) region = atlas.people[selected].region;
  status.hidden = true;
  $("#town-tab").hidden = !frame.town;
  $("#state").textContent = !live ? "Replay" : frame.paused ? "Paused" : frame.settled ? (frame.town?.active ? "Idle" : "Settled") : "Live";
  $("#state").classList.toggle("still", !live || frame.paused || frame.settled);
  watchStatus(next);
  $("#turn").textContent = number(frame.turn);
  $("#treasury b").textContent = number(atlas.treasury);
  play.disabled = spectator || busy || (!live && !frame.total);
  playback(live ? frame.paused : !playing);
  for (const [i, btn] of speedButtons.entries()) {
    btn.disabled = play.disabled;
    if (live) pressed(btn, frame.speed === speeds[i]);
    else btn.textContent = `${speed}×`;
  }
  if (!live) {
    scrub.max = frame.total;
    scrub.value = frame.turn;
    scrub.disabled = !frame.total;
    $("#total").textContent = ` / ${number(frame.total)}`;
    $("#prev").disabled = frame.turn === 0;
    $("#next").disabled = frame.turn === frame.total;
  }
  updateHUD();
  inspect();
  if (landmark.open) renderLandmark();
  if (first && query.has("dashboard")) openDashboard(query.get("dashboard"));
  else if (first && Object.hasOwn(commons, query.get("landmark"))) openCommons(query.get("landmark"));
  else if (dashboard.open) renderDashboard();
  if (hovering) hover(hovering.id, hovering.x, hovering.y);
  if (first && tab === "projects" && mobile.matches) $("aside").scrollIntoView();
  if (first) loadScene();
  else drawMap();
}

async function read(path, signal) {
  const suffix = selected ? `?agent=${encodeURIComponent(selected)}` : "";
  const result = await fetch(path + suffix, {signal, cache: "no-store"});
  if (!result.ok) throw new Error("Frame unavailable");
  return result.json();
}

const replay = player((n, signal) => read(`/replay/${n}`, signal), draw, () => {
  status.hidden = false;
  status.textContent = "Couldn’t load this turn. Check the local player and refresh.";
  playback(true);
});
$("#prev").onclick = () => replay.step(-1);
$("#next").onclick = () => replay.step(1);
scrub.oninput = () => replay.seek(scrub.valueAsNumber);
play.onclick = () => live ? command(frame.paused ? "resume" : "pause") : replay.toggle();

let timer, generation = 0;
async function refresh() {
  if (busy) return;
  const id = ++generation;
  clearTimeout(timer);
  try {
    const next = await read(spectator ? "/spectator/live" : "/live");
    if (id !== generation) return;
    if (!frame || next.turn !== frame.turn || next.agent !== frame.agent || next.paused !== frame.paused ||
        next.analytics?.current?.at !== frame.analytics?.current?.at ||
        next.speed !== frame.speed || next.pauseOnOffer !== frame.pauseOnOffer || next.whisperRevision !== frame.whisperRevision ||
        next.atlas.inventions?.length !== atlas.inventions?.length ||
        Object.values(next.objects).some(obj => obj.meshStatus !== frame.objects[obj.id]?.meshStatus)) draw(next);
    else watchStatus(next);
    status.hidden = true;
  } catch (error) {
    if (id !== generation) return;
    console.warn(error);
    status.hidden = false;
    status.textContent = "Live atlas unavailable. Retrying…";
  } finally {
    if (id === generation) timer = setTimeout(refresh, spectator ? (document.hidden ? 15000 : 2500) : 900);
  }
}

async function command(path, action) {
  if (!canControl || busy || !frame) return;
  busy = true;
  ++generation;
  clearTimeout(timer);
  const buttons = [play, ...speedButtons, ...document.querySelectorAll("form button, #whisper-status button")];
  for (const btn of buttons) btn.disabled = true;
  const editing = ["add_explorer", "edit_explorer"].includes(action?.type);
  const reviewing = ["review_site", "publish_app"].includes(action?.type);
  if (reviewing) $("#computer-result").textContent = "Saving…";
  const form = editing ? editor : action?.type === "transfer" ? transfer :
    ["open_chapter", "review_rule", "set_autonomy"].includes(action?.type) ? autonomy : null;
  if (form) {
    $(`#${form.id}-result`).textContent = "Saving…";
    for (const field of form.elements) field.disabled = true;
  }
  const headers = {"X-Simulator": "live"};
  const request = {method: "POST", headers};
  if (action) {
    headers["Content-Type"] = "application/json";
    request.body = JSON.stringify({version: frame.turn, action});
  }
  try {
    const response = await fetch(`/live/${path}`, request);
    const result = await response.json();
    if (reviewing) {
      $("#computer-result").textContent = response.ok && result.ok ?
        `Editorial decision recorded · Turn ${frame.turn + 1}` : result.error || "Review not saved.";
    } else if (form === autonomy) {
      $("#autonomy-result").textContent = response.ok && result.ok ?
        `Saved · Turn ${frame.turn + 1}` : result.error || "Couldn’t apply this change.";
    } else if (form === transfer) {
      if (response.ok && result.ok) {
        transfer.elements.amount.value = "";
        $("#transfer-result").textContent = `Transfer recorded · Turn ${frame.turn + 1}`;
      } else $("#transfer-result").textContent = result.error || "Transfer declined.";
    } else if (editing) {
      if (response.ok && result.ok) savedProfile = action.agent;
      else $("#editor-result").textContent = result.error || "Could not save the profile.";
    } else if (response.status === 409 && /stale/i.test(result.error)) {
      notify("The world advanced. Check the latest turn and retry, or pause first.", true);
    } else if (!response.ok || result.error) {
      notify(result.error || "The world declined this change.", true);
    } else if (action?.type === "whisper") {
      const fields = whisper.elements;
      if (fields.agent.value === action.agent && fields.message.value.trim() === action.message) fields.message.value = "";
      notify(`Whisper queued for ${name(action.agent)}.`);
    } else if (action?.type === "cancel_whisper") {
      notify("Whisper withdrawn.");
    } else if (typeof result.paused === "boolean") {
      draw({...frame, paused: result.paused, pauseOnOffer: result.pauseOnOffer});
    } else if (action && action.type !== "speed") {
      notify(`Saved · Turn ${frame.turn + 1}`);
    }
  } catch {
    if (reviewing) $("#computer-result").textContent = "Couldn’t confirm the decision. Check the site status before retrying.";
    else if (form) $(`#${form.id}-result`).textContent = "Couldn’t confirm the change. Check the dashboard before retrying.";
    else notify("Couldn’t confirm this change. Check the chronicle before retrying.", true);
  } finally {
    busy = false;
    if (form) for (const field of form.elements) field.disabled = false;
    for (const btn of buttons) btn.disabled = false;
    if (form === transfer) renderTransfer();
    if (tab === "architect") {
      describeOffer();
      describeWhisper();
    }
    refresh();
  }
}

if (live) {
  refresh();
} else {
  const requestedAgent = selected;
  await replay.seek(0);
  const requested = projectId !== null && !query.has("turn") ? frame?.total : Number(query.get("turn"));
  if (frame && Number.isInteger(requested) && requested > 0 && requested <= frame.total) {
    selected = requestedAgent;
    following = !!selected;
    await replay.seek(requested);
  }
}
