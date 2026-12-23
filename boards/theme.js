"use strict";
// Light or dark, for every board design. Load this in the head, so the page is right from its first paint.
//
//   CrewTheme.mount(element)   Builds the switch inside an element that the page never redraws.
//
// It sets data-theme on the root element to "light" or "dark", and the designs style themselves by that. The board
// follows the system until someone uses the switch. Switching back to what the system uses makes it follow again.
// To restyle the switch, set the --crew-theme-* variables on its element.
const CrewTheme = (() => {

const STORE = "crew-theme", root = document.documentElement, system = matchMedia("(prefers-color-scheme: dark)");
const STYLE = `
.crew-theme { appearance: none; box-sizing: border-box; flex: none; display: inline-grid; grid-template-columns: 1fr 1fr; width: 50px; height: var(--crew-theme-height, 26px); margin: 0; padding: 0; overflow: hidden; cursor: pointer;
  color: var(--crew-theme-ink, currentColor); background: var(--crew-theme-paper, transparent); border: var(--crew-theme-border, 1px) solid var(--crew-theme-line, currentColor); border-radius: var(--crew-theme-radius, 3px); }
.crew-theme:focus-visible { outline: 2px solid var(--crew-theme-focus, currentColor); outline-offset: 2px; }
.crew-theme > span { display: grid; place-items: center; }
.crew-theme[aria-checked=false] > :first-child, .crew-theme[aria-checked=true] > :last-child { background: var(--crew-theme-on, currentColor); color: var(--crew-theme-on-ink, Canvas); }
.crew-theme svg { width: 14px; height: 14px; fill: currentColor; stroke: currentColor; stroke-width: 1.6; stroke-linecap: round; }
@media (forced-colors: active) { .crew-theme[aria-checked=false] > :first-child, .crew-theme[aria-checked=true] > :last-child { forced-color-adjust: none; background: Highlight; color: HighlightText; } }
`;
const SUN = ["M8 5a3 3 0 1 0 0 6 3 3 0 0 0 0-6z", "M8 1v1.2M8 13.8V15M1 8h1.2M13.8 8H15M3.05 3.05l.85.85M12.1 12.1l.85.85M3.05 12.95l.85-.85M12.1 3.9l.85-.85"];
const MOON = ["M13.4 9.9A6 6 0 0 1 6.1 2.6a6 6 0 1 0 7.3 7.3z"];
let control;

const inUse = () => localStorage.getItem(STORE) || (system.matches ? "dark" : "light");
function apply() {
  root.dataset.theme = inUse();
  control?.setAttribute("aria-checked", String(root.dataset.theme === "dark"));
  control?.setAttribute("title", root.dataset.theme === "dark" ? "Switch to light" : "Switch to dark");
}
function flip() {
  const next = inUse() === "dark" ? "light" : "dark";
  if (next === (system.matches ? "dark" : "light")) localStorage.removeItem(STORE);
  else localStorage.setItem(STORE, next);
  apply();
}
function half(paths) {
  const span = document.createElement("span"), svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("aria-hidden", "true");
  for (const d of paths) {
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  span.append(svg);
  return span;
}
function mount(element) {
  const style = document.createElement("style");
  style.textContent = STYLE;
  document.head.prepend(style);  // First in the head, so the page's own rules win.
  control = document.createElement("button");
  for (const [name, value] of [["type", "button"], ["class", "crew-theme"], ["role", "switch"], ["aria-label", "Dark theme"]]) control.setAttribute(name, value);
  control.append(half(SUN), half(MOON));
  control.addEventListener("click", flip);
  element.append(control);
  apply();
}

system.addEventListener("change", apply);
addEventListener("storage", event => { if (event.key === STORE || event.key === null) apply(); });  // Another tab's switch.
apply();
return { mount };
})();
