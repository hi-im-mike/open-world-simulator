const platform = document.querySelector(".platform");
const choices = platform.querySelectorAll("button");
const commands = document.querySelectorAll("pre code");

// Keep the commands readable without JavaScript; only enhance them with controls.
for (const code of commands) {
  const bar = document.createElement("span");
  bar.className = "command-bar";
  const label = document.createElement("span");
  label.className = "shell";
  const copy = document.createElement("button");
  copy.type = "button";
  copy.textContent = "Copy";
  copy.setAttribute("aria-live", "polite");
  let reset;
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(code.textContent);
      copy.textContent = "Copied!";
    } catch {
      const range = document.createRange();
      range.selectNodeContents(code);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      copy.textContent = "Selected — copy manually";
    }
    clearTimeout(reset);
    reset = setTimeout(() => { copy.textContent = "Copy"; }, 2500);
  });
  bar.append(label, copy);
  code.before(bar);
}

function selectPlatform(choice) {
  const windows = choice.textContent === "Windows";
  for (const button of choices) button.setAttribute("aria-pressed", button === choice);
  for (const item of document.querySelectorAll(".windows")) item.hidden = !windows;
  for (const item of document.querySelectorAll(".unix")) item.hidden = windows;
  for (const label of document.querySelectorAll(".shell")) {
    label.textContent = windows ? "PowerShell" : "Terminal";
  }
  for (const code of commands) {
    code.textContent = code.textContent.replace(/^(python3|py -3) /gm, windows ? "py -3 " : "python3 ");
  }
}

for (const button of choices) button.addEventListener("click", () => selectPlatform(button));
selectPlatform(choices[0]);
platform.hidden = false;

const links = [...document.querySelectorAll(".contents a")];
const sections = links.map(link => document.querySelector(link.hash));
function updateContents() {
  let active = 0;
  sections.forEach((section, index) => {
    if (section.getBoundingClientRect().top <= 80) active = index;
  });
  if (window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 1) {
    // At the bottom, more than one anchor can land at the same scroll position.
    const selected = links.findIndex(link => link.hash === location.hash);
    active = selected >= 0 && sections[selected].getBoundingClientRect().top >= 0
      ? selected : sections.length - 1;
  }
  links.forEach((link, index) => {
    if (index === active && !link.hasAttribute("aria-current")) link.setAttribute("aria-current", "location");
    else if (index !== active) link.removeAttribute("aria-current");
  });
}
window.addEventListener("hashchange", updateContents);
window.addEventListener("scroll", updateContents);
window.addEventListener("resize", updateContents);
updateContents();
