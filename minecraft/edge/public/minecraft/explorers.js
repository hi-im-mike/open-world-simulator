// Field-guide copy and original colors, based on the public roster.
// This module never reads the private simulation, memories or owner status.
export const crew = new Map([
  ["juniper", { name: "Juniper", role: "Cartographer", color: "#ba473b", hair: "#a34a2b", skin: "#ffc599", shirt: "#d85d46",
    bio: "Juniper Pinecone reads the shape of the land. She charts routes and shares her finds with the crew.",
    goal: "Find safe routes to food, timber and shelter." }],
  ["mei", { name: "Mei", role: "Trading guild steward", color: "#305da5", hair: "#27263c", skin: "#ffce9e", shirt: "#578ee6",
    bio: "Mei keeps a careful eye on supplies. She spots shortages before the rest of the crew does.",
    goal: "Gather enough food to last through the night." }],
  ["okafor", { name: "Mr. Okafor", role: "Inventor", color: "#177453", hair: "#e5dfcb", skin: "#945639", shirt: "#46a184",
    bio: "Mr. Okafor studies the stone underfoot and looks for useful materials in exposed rock.",
    goal: "Find a reliable source of stone and timber." }],
  ["tasha", { name: "Tasha", role: "Pioneer", color: "#995211", hair: "#49302c", skin: "#c77b4e", shirt: "#ffa94c",
    bio: "Tasha scouts places to camp. She’s just as happy laying the first blocks as choosing the site.",
    goal: "Find a safe place and make shelter before dark." }],
  ["norm", { name: "Norm", role: "Entertainer", color: "#8445a2", hair: "#603b31", skin: "#edaa82", shirt: "#ae75cb",
    bio: "Norm brings a sense of fun to the expedition. He likes to forage and swap stories after a long trek.",
    goal: "Stay fed and rested for the next adventure." }],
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
  explore: "Scouted a route", chop: "Chopped wood", mine: "Mined stone",
  forage: "Foraged for food", eat: "Ate", shelter: "Made shelter", rest: "Rested",
};

export function fieldNote({ action, result, x, z, wood }) {
  const task = result === "blocked" ? "Attempt blocked" : entries[action];
  return `${task} at X ${x}, Z ${z}. Wood: ${wood}.`;
}

export function supplies({ food, wood, stone }) {
  return `Food ${food}/20 · Wood ${wood} · Stone ${stone}`;
}

export function decisionLabel({ action, decisionId }) {
  return decisionId || (action === "waiting" ? "No decision yet" : "Local reflex");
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
  set("event", decisionLabel(actor));
  set("supplies", supplies(actor));
  set("position", `X ${Math.floor(actor.x)} · Y ${Math.floor(actor.y)} · Z ${Math.floor(actor.z)}`);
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
