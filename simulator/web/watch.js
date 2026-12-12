import {player} from "./player.js";
import {millbrook} from "./millbrook.js";

const $ = selector => document.querySelector(selector);
const entries = $("#entries"), dialog = $("dialog"), scrub = $("#scrub");
const query = new URLSearchParams(location.search);
const integrated = document.body.hasAttribute("data-live");
const live = integrated && !query.has("turn") && !query.has("replay");
$(".player").hidden = live;
$(".live-bar").hidden = !live;
$("#go-live").hidden = !integrated || live;
let view, theme, tab = "journal";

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

function generic(scene) {
  scene.className = "directory";
  return {
    subtitle: `A day with ${view.name}`,
    portrait: (_, name) => el("strong", name[0]),
    draw({location, places, people, name}) {
      scene.replaceChildren();
      for (const [key, place] of Object.entries(places)) {
        const block = el("div", "", key === location ? "here" : "");
        block.append(el("h3", place));
        if (key === location) block.append(el("strong", name));
        for (const [id, person] of Object.entries(people)) {
          if (person.meetAt !== key) continue;
          const button = el("button", person.name, "jump");
          button.onclick = () => meet(id);
          block.append(button);
        }
        scene.append(block);
      }
    }
  };
}

const replay = player(async (n, signal) => {
  const response = await fetch(`/replay/${n}`, {signal, cache:"no-store"});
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

function modal(title, ...nodes) {
  pause();
  $("#modal-title").textContent = title;
  $("#content").replaceChildren(...nodes);
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
}

function jump(turn, label = `Turn ${turn}`) {
  const button = el("button", label, "jump");
  if (live) {
    const moment = view.moments[turn] ?? view.journal.find(e => e.turn === turn);
    button.disabled = !moment;
    button.onclick = () => modal(`Turn ${turn}`, note(view.places[moment.location], moment.text));
    return button;
  }
  button.onclick = () => {
    dialog.close();
    tab = "journal";
    replay.seek(turn);
  };
  return button;
}

function links(...buttons) {
  const row = el("div", "", "links");
  row.append(...buttons);
  return row;
}

function note(title, body) {
  const article = el("article", "", "entry");
  article.append(el("h3", title), el("p", body));
  return article;
}

function memory(key, topic) {
  const item = view.memory[key];
  const heading = topic === "promises" ? (item.helped ? "Promise kept" : "Open promise") : "Lesson";
  const article = note(`${view.people[key].name} · ${heading}`, topic === "promises" ? item.request : item.lesson);
  const row = links(jump(item.heard, `Heard · ${item.heard}`));
  if (item.helped) {
    row.append(jump(item.helped, `Helped · ${item.helped}`));
    if (topic === "lessons") article.append(el("p", item.outcome));
  }
  if (item.reported) row.append(jump(item.reported, `Reported · ${item.reported}`));
  if (item.checked) row.append(jump(item.checked, `Check-in ${item.checks} · ${item.checked}`));
  article.append(row);
  return article;
}

function personRow(key, button) {
  const person = view.people[key];
  const row = el(button ? "button" : "div", "", button ? "person-row" : "portrait-row");
  const portrait = el("div", "", "portrait");
  portrait.append(theme.portrait(key, person.name));
  const details = el("div");
  details.append(el("strong", person.name), view.places[person.meetAt]);
  row.append(portrait, details);
  if (button) {
    row.append(icon("arrow"));
    row.onclick = () => meet(key);
  }
  return row;
}

function meet(key) {
  modal(view.people[key].name, personRow(key, false), ...(
    view.memory[key] ? [memory(key, "lessons"), memory(key, "promises")] :
      [note("Not yet met", "No conversation in the journal yet.")]
  ));
}

function showSite() {
  const site = view.site;
  if (!site || !view.preview) return;
  const iframe = el("iframe");
  iframe.title = site.page.title;
  iframe.setAttribute("sandbox", "");
  iframe.referrerPolicy = "no-referrer";
  iframe.srcdoc = view.preview;
  const details = `Revision ${site.revision} · Turn ${site.turn} · Local sandbox`;
  const revisions = view.journal.filter(entry => entry.action.type === "publish");
  const history = el("div", "", "revisions");
  history.append(...revisions.map((e, i) =>
    jump(e.turn, live ? `Turn ${e.turn} · v${site.revision - revisions.length + i + 1}` :
      `Go to turn ${e.turn} (v${i + 1})`)));
  modal($("#website span").textContent, el("p", details, "caption"), iframe, history);
}

function report() {
  return view.letter ?? view.journal.findLast(e => e.action.type === "report");
}

function showLetter(event = report()) {
  if (!event) return;
  const letter = el("div", "", "letter");
  for (const line of event.text.split("\n")) {
    letter.append(el("p", line.trim().replace(/ \[#\d+, #\d+\]:/, ":")));
  }
  modal(`Letter to ${view.recipient}`, letter,
        el("h3", "Moments behind the letter"), links(...event.sources.map(n => jump(n))));
}

function journalEvent(event) {
  const {turn, action, location, text} = event;
  const title = {
    travel:"On the move", listen:action.followUp ? "A follow-up visit" : "A new promise", help:"A promise kept",
    rest:"A little rest", report:`Letter to ${view.recipient}`,
    publish:action.title
  }[action.type] ?? action.type;
  const article = note(title, action.type === "report" ? "I wrote home about what I learned." : text);
  const meta = el("div", "", "meta");
  meta.append(el("span", `Turn ${turn}`, "number"), icon("pin"), view.places[location]);
  article.prepend(meta);
  if (live) article.append(el("small", event.decision ?? "Manual action", "caption"));
  if (turn === view.turn) article.classList.add("current");
  const row = links();
  if (!live && turn !== view.turn) row.append(jump(turn, "Return to this moment"));
  if (action.type === "report") {
    const open = el("button", "Read the letter", "jump");
    open.onclick = () => showLetter(event);
    row.append(open);
  }
  if (row.childElementCount) article.append(row);
  return article;
}

function journal() {
  document.querySelectorAll("[data-tab]").forEach(button => {
    button.setAttribute("aria-pressed", button.dataset.tab === tab);
  });
  entries.replaceChildren();
  if (tab === "journal") {
    for (const event of [...view.journal].reverse()) entries.append(journalEvent(event));
    const start = note("A new day", view.mission);
    const meta = el("div", "", "meta");
    meta.append(el("span", "Turn 0", "number"), icon("pin"), view.places[view.start]);
    start.prepend(meta);
    if (live && view.turn) {
      entries.append(note("Saved in this world", "Showing the latest 30 entries. Earlier turns stay in the local save."));
      return;
    } else if (view.turn) start.append(jump(0, "Back to the beginning"));
    else {
      start.classList.add("current");
      start.append(el("p", live ? "The world advances automatically. Select someone on the map." :
        "Press play to follow along, or select someone on the map.", "hint"));
    }
    entries.append(start);
  } else {
    for (const key of Object.keys(view.memory).reverse()) entries.append(memory(key, tab));
    if (!entries.childElementCount) entries.append(note(`No ${tab} yet`, "Follow the next conversation."));
  }
  entries.scrollTop = 0;
}

function init() {
  const first = view.name.split(" ")[0];
  const illustrated = view.world === "north-pole-millbrook" && view.agent === "juniper";
  theme = illustrated ? millbrook($("#scene"), meet) : generic($("#scene"));
  document.title = $("h1").textContent = `Watch ${view.worldName}`;
  $(".brand p").textContent = theme.subtitle;
  $("#journal-title").textContent = `${first}’s journal`;
  $("#agent-avatar").append(theme.portrait(view.agent, view.name));
  $("#website span").textContent = `${first}’s site`;
  $("#letter span").textContent = `Letter to ${view.recipient}`;
  $("#website").hidden = !view.canPublish;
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
}

function draw(frame, playing, speed) {
  view = frame;
  if (!theme) init();
  $("#status").textContent = "";
  const {turn, total, energy, maxEnergy, minutes, site} = view;
  theme.draw(view, speed);
  $("#clock").textContent = `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
  $("#clock").parentElement.title = "Elapsed simulation time";
  if (live) {
    $(".live-bar").dataset.paused = view.paused;
    $("#live-state").textContent = view.paused ? "Paused" : "Live";
    $("#live-turn").textContent = turn;
    $("#live-toggle").replaceChildren(icon(view.paused ? "play" : "pause"),
                                      view.paused ? "Resume world" : "Pause world");
    $("#decision").textContent = view.journal.at(-1)?.decision ?? (turn ? "Saved action" : "Waiting for first turn");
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
  $("#website").disabled = !site;
  $("#letter").disabled = !report();
  $("#site-card").hidden = !site;
  $("#site-card span").replaceChildren();
  if (site) {
    $("#site-card span").append(site.page.title, el("small", `View local site · Revision ${site.revision}`));
  }
  journal();
}

$("#close").onclick = () => dialog.close();
dialog.onclose = () => $("#content").replaceChildren();
$("#villagers").onclick = () => modal("Villagers", ...Object.keys(view.people).map(k => personRow(k, true)));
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
async function follow() {
  const toggle = $("#live-toggle");
  let timer, generation = 0;
  async function refresh(command) {
    const id = ++generation;
    clearTimeout(timer);
    try {
      if (command) {
        toggle.disabled = true;
        const result = await fetch(`/live/${command}`, {method:"POST", headers:{"X-Simulator":"live"}});
        if (!result.ok) throw new Error();
      }
      const response = await fetch("/live", {cache:"no-store"});
      if (!response.ok) throw new Error();
      const next = await response.json();
      if (id !== generation) return;
      if (view?.turn !== next.turn || view?.paused !== next.paused) draw(next, false, 1);
      $("#model").textContent = `Local Ollama: ${next.thinking ? "deciding…" : next.model} · Saved automatically`;
      $("#status").textContent = "";
      toggle.disabled = false;
    } catch {
      if (id === generation) $("#status").textContent = "Live world unavailable. Retrying…";
    } finally {
      if (id === generation) timer = setTimeout(refresh, 900);
    }
  }
  toggle.onclick = () => refresh(view.paused ? "resume" : "pause");
  await refresh();
}

if (live) {
  await follow();
} else {
  await replay.seek(0);
  const requested = Number(query.get("turn"));
  if (view && Number.isInteger(requested) && requested > 0 && requested <= view.total) {
    await replay.seek(requested);
  }
  if (view?.site && query.get("site") === "1") showSite();
  if (view && report() && query.get("letter") === "1") showLetter();
}
