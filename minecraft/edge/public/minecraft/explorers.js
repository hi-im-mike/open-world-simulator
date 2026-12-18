// Field-guide copy and original colors, based on the public Millbrook roster.
// This module never reads the private simulation, memories or owner status.
export const crew = new Map([
  ["juniper", { name: "Juniper", role: "Cartographer", color: "#ba473b", hair: "#a34a2b", skin: "#ffc599", shirt: "#d85d46",
    bio: "Juniper Pinecone sets out from the Pinecone Inn with a map in hand. She charts routes and shares her finds with the crew.",
    goal: "Map new lands and show the others where the rarest treasures lie." }],
  ["mei", { name: "Mei", role: "Trading guild steward", color: "#305da5", hair: "#27263c", skin: "#ffce9e", shirt: "#578ee6",
    bio: "Mei keeps track of what Millbrook has and what it lacks. The guild relies on her to spot a shortage before a project stalls.",
    goal: "Make a fortune bringing scarce materials to the exchange." }],
  ["okafor", { name: "Mr. Okafor", role: "Inventor", color: "#177453", hair: "#e5dfcb", skin: "#945639", shirt: "#46a184",
    bio: "The inventor behind Okafor’s Hardware turns unusual finds into tools and landmarks for fellow travelers.",
    goal: "Build mineral beacons so every expedition can find its way home." }],
  ["tasha", { name: "Tasha", role: "Pioneer", color: "#995211", hair: "#49302c", skin: "#c77b4e", shirt: "#ffa94c",
    bio: "Tasha scouts places where a settlement could take root. She’s just as happy laying the first blocks as choosing the site.",
    goal: "Find promising places for communities and build colorful settlements." }],
  ["norm", { name: "Norm", role: "Entertainer", color: "#8445a2", hair: "#603b31", skin: "#edaa82", shirt: "#ae75cb",
    bio: "Norm brings Millbrook’s sense of fun to the expedition. He pitches in on group builds and looks for reasons to celebrate.",
    goal: "Spread cheer and find ways to make others happy." }],
]);

// Small pixel portraits double as a color key for the markers in the world.
export function portrait(id, person) {
  const canvas = document.createElement("canvas");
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

const entries = {
  explore: "Scouted a route", survey: "Surveyed the river", rest: "Took a break",
  petition: "Asked the council for timber", gather: "Gathered a log",
  stock: "Stocked the shared chest", build: "Placed a block", light: "Installed a lantern",
  deliver: "Delivered supplies",
};

export function fieldNote({ action, result, project, x, z }) {
  const where = x < 0 ? "west bank" : x >= 10 ? "east bank" : "crossing";
  if (result === "blocked") return `Couldn’t ${action} on the ${where}. The route was blocked.`;
  const task = project && action === "build"
    ? `Placed ${project === "bridge" ? "a plank" : "a hay bale"} for the ${project}`
    : entries[action];
  return `${task} at the ${where} (${x}, ${z}).`;
}

export function showProfile(id, feed) {
  const panel = document.getElementById("profile");
  const person = crew.get(id);
  const actor = feed.actors.find(a => a.id === id);
  if (!person || !actor) return;
  const notes = (feed.journal ?? []).filter(entry => entry.id === id).slice(0, 4);
  panel.style.setProperty("--color", person.color);
  const set = (key, text) => { panel.querySelector(`[data-field="${key}"]`).textContent = text; };
  if (panel.dataset.actor !== id) {
    panel.dataset.actor = id;
    panel.querySelector(".picture").replaceChildren(portrait(id, person));
    set("name", person.name);
    set("role", person.role);
    set("bio", person.bio);
    set("goal", person.goal);
  }
  set("decision", actor.action === "waiting" ? "Waiting for a decision" : `${actor.action} · ${actor.result}`);
  set("source", actor.source);
  panel.querySelector(".source").dataset.source = actor.source;
  const list = panel.querySelector("ol");
  list.replaceChildren();
  for (const note of notes) {
    const row = document.createElement("li");
    const turn = document.createElement("small");
    turn.textContent = `Turn ${note.turn} · ${note.action}`;
    const text = document.createElement("p");
    text.textContent = fieldNote(note);
    row.append(turn, text);
    list.append(row);
  }
  panel.querySelector(".empty").hidden = notes.length > 0;
}
