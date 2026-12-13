// Reports contain only cumulative counts and public IDs. Resolve names at display
// time so an explorer rename never requires rewriting a report.
const number = n => n.toLocaleString("en-US");
const stamp = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/New_York", month: "short", day: "numeric", year: "numeric",
  hour: "numeric", minute: "2-digit", timeZoneName: "short",
});

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text) node.textContent = text;
  return node;
}

function group(cls, ...children) {
  const node = el("div", "", cls);
  node.append(...children);
  return node;
}

function card(title, ...rows) {
  const node = el("article", "", "summary resident");
  node.append(el("h3", title), ...rows);
  return node;
}

function totals(report) {
  const result = {...report.totals};
  for (const person of Object.values(report.explorers)) {
    for (const [key, value] of Object.entries(person)) {
      if (typeof value === "number") result[key] = (result[key] ?? 0) + value;
    }
  }
  return result;
}

function metrics(current, previous) {
  return (label, key, max) => {
    const value = current[key], count = el("span", number(value), "gold");
    const increase = previous && value - (previous[key] ?? 0);
    if (increase > 0) count.append(el("small", `+${number(increase)}`, "feeling"));
    const row = group("line", el(max === undefined ? "span" : "strong", label), count);
    if (max === undefined) return row;
    const bar = el("meter");
    bar.max = Math.max(1, max);
    bar.value = value;
    bar.setAttribute("aria-label", label);
    return group("activity", row, bar);
  };
}

const achievements = {
  surveys: "Surveys", trades: "Trades", settlements: "Settlements", beacons: "Beacons",
  blocks: "Blocks", guides: "Field guides", proposed: "Proposals", designed: "Designs",
  published: "Supply pages", supplied: "Supplies", built: "Builds", commissions: "Site commissions",
};
const ambitions = {discover: "Discovery", prosper: "Trade", invent: "Invention", settle: "Settlement"};

export function renderAnalytics(root, data, name) {
  if (!data?.current) {
    delete root.dataset.report;
    root.replaceChildren(el("p", "The daily report isn’t available yet. Updates at 6 PM Eastern.", "muted"));
    return;
  }
  const {current, previous} = data;
  const people = Object.entries(current.explorers).sort((a, b) => b[1].actions - a[1].actions);
  const names = people.map(([id]) => name(id));
  // The Atlas polls continuously, even when nothing in this tab has changed.
  const version = JSON.stringify([current.at, current.turn, names]);
  if (root.dataset.report === version && root.childElementCount) return;

  const t = totals(current), before = previous && totals(previous);
  const row = metrics(t, before);
  const closed = t.completed + t.unsuccessful + t.built + t.expired;
  const won = t.completed + t.built;
  const open = t.goals + t.proposed - closed;
  const caption = previous
    ? `All-time totals · + marks gains since ${stamp.format(previous.at * 1000)} · ${number(current.turn - previous.turn)} new turns`
    : "First report · All turns since the beginning";
  const heading = group("summary bond",
    el("span", "Daily report · 6 PM Eastern", "eyebrow"),
    el("h3", `${stamp.format(current.at * 1000)} · Turn ${number(current.turn)}`),
    el("p", caption, "muted"));
  if (closed || open) {
    heading.append(el("p", `Goals & projects · ${number(won)} completed · ${number(closed - won)} unsuccessful · ${number(open)} open`));
  }

  const decisions = t.foundry + t.rules + t.ollama + t.other;
  const sources = card("Decision sources", row("Foundry", "foundry", decisions), row("Rules", "rules", decisions));
  if (t.ollama) sources.append(row("Ollama", "ollama", decisions));
  if (t.other) sources.append(row("Unattributed", "other", decisions));
  sources.append(row("Rules fallbacks", "fallbacks"),
    el("small", "Includes council and required steps. Fallbacks count toward rules."),
    el("span", "Owner interventions", "eyebrow"), row("Total", "owner"),
    row("Offer overrides", "overrides"), row("Autonomy edits", "settings"));

  const goals = card("Personal goals", row("Chapters", "chapters"), row("Goals set", "goals"),
    row("Terms accepted", "accepted"), row("Counteroffers", "countered"), row("Steps taken", "steps"),
    row("Completed", "completed"), row("Declined", "declined"), row("Abandoned", "abandoned"));
  const projects = card("Shared projects", row("Proposed", "proposed"), row("Designed", "designed"),
    row("Pages published", "published"), row("Supplies sent", "supplied"), row("Built", "built"),
    row("Expired", "expired"));
  const rules = card("Council & rules", row("Petitions", "petitions"), row("Gaia terms", "gaia"),
    row("Aurum terms", "aurum"), row("Harvests", "harvests"), row("Offers declined", "passes"),
    row("Renegotiated", "bargains"), el("span", "Owner review", "eyebrow"), row("Rule proposals", "motions"),
    row("Approved", "approved"), row("Rejected", "rejected"));
  const work = group("analytics-grid", goals, projects, sources, rules);
  if (t.hires || t.loans || t.visits) projects.append(el("span", "Local economy", "eyebrow"),
    row("Hires", "hires"), row("Venture visits", "visits"), row("Loans made", "loans"),
    row("Repaid", "repaid"), row("Deferred", "deferred"));

  const explorers = group("analytics-grid");
  people.forEach(([id, p], i) => {
    const metric = metrics(p, previous && (previous.explorers[id] ?? {}));
    const person = card(names[i], el("small", ambitions[p.ambition] ?? "Explorer"),
      metric("Activities", "actions", people[0][1].actions));
    if (p.goals) person.append(metric("Goals completed", "completed"), metric("Unsuccessful", "unsuccessful"));
    for (const [key, label] of Object.entries(achievements)) {
      if (p[key]) person.append(metric(label, key));
    }
    if (!p.actions) person.append(el("small", "No activity recorded yet."));
    explorers.append(person);
  });
  root.replaceChildren(heading, work, el("h3", "Explorer achievements", "divider"), explorers,
    el("small", "Activity excludes rest, idle turns, council rulings and owner actions. Bars compare explorers with the most active resident."));
  root.dataset.report = version;
}
