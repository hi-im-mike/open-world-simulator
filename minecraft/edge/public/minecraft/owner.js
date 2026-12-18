export function ownerControls({ $, el, json, crew, poll }) {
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
      const stats = receipt.survivalAtSelection;
      const context = stats ? ` · ${stats.night ? "Night" : "Day"} at Y ${stats.y} · ` +
        `Food ${stats.food}/20 · Wood ${stats.wood} · Stone ${stats.stone}` : "";
      $("receipts").append(el("p", `${receipt.decisionId} · ${receipt.options.join(", ")} → ` +
        `${receipt.choice} · ${receipt.source} · ${receipt.result}${context}`));
    }
    if (state.lessons?.[actor]) $("receipts").append(el("p", `Last success: ${state.lessons[actor]}`));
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
