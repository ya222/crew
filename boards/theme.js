"use strict";
// Light and the dark looks, for every board design. Load this in the head, so the page is right from its first paint:
//
//   <script src="/theme.js" data-design="transit" data-looks="bone black"></script>
//
//   data-looks                 The dark looks of the design, in the order of the control. Light is always last.
//   CrewTheme.mount(element)   Builds the control inside an element that the page never redraws. Needs words.js.
//
// It sets data-theme on the root element to "light" or "dark", and data-look to the name of the look. Rules for every dark
// look go by data-theme, and the rules of one look by data-look. Each design has its own looks, so each remembers its own
// choice. Until someone chooses, it follows the system: light, or the first dark look. Choosing that same one makes it
// follow again. To restyle the control, set the --crew-theme-* variables on its element.
const CrewTheme = (() => {
  const { design, looks } = document.currentScript.dataset,
    LOOKS = [...looks.split(" "), "light"];
  const STORE = `crew-theme-${design}`,
    root = document.documentElement,
    system = matchMedia("(prefers-color-scheme: dark)");
  const STYLE = `
.crew-theme {
  appearance: none;
  box-sizing: border-box;
  flex: none;
  display: inline-grid;
  grid-auto-flow: column;
  grid-auto-columns: 24px;
  height: var(--crew-theme-height, 26px);
  margin: 0;
  padding: 0;
  overflow: hidden;
  cursor: pointer;
  color: var(--crew-theme-ink, currentColor);
  background: var(--crew-theme-paper, transparent);
  border: var(--crew-theme-border, 1px) solid var(--crew-theme-line, currentColor);
  border-radius: var(--crew-theme-radius, 3px);
}
.crew-theme:focus-visible,
.crew-theme:has(:focus-visible) {
  outline: 2px solid var(--crew-theme-focus, currentColor);
  outline-offset: 2px;
}
.crew-theme > * {
  position: relative;
  display: grid;
  place-items: center;
  cursor: pointer;
}
.crew-theme > label:not(.on):hover {
  background: color-mix(in srgb, currentColor 16%, transparent);
}
.crew-theme > .on {
  background: var(--crew-theme-on, currentColor);
  color: var(--crew-theme-on-ink, Canvas);
}
.crew-theme input {
  appearance: none !important;
  position: absolute !important;
  inset: 0 !important;
  width: 100% !important;
  min-width: 0 !important;
  height: 100% !important;
  margin: 0 !important;
  padding: 0 !important;
  border: 0 !important;
  background: none !important;
  outline: none !important;
  cursor: pointer;
}
.crew-theme svg {
  width: 14px;
  height: 14px;
  fill: currentColor;
  stroke: currentColor;
  stroke-width: 1.6;
  stroke-linecap: round;
}
@media (forced-colors: active) {
  .crew-theme > .on {
    forced-color-adjust: none;
    background: Highlight;
    color: HighlightText;
  }
}
`;
  const tile = (fill, edge = "#8c8c8c") => [
    "rect",
    { x: 0.75, y: 0.75, width: 14.5, height: 14.5, rx: 2.5, fill, stroke: edge, "stroke-width": 1.5 },
  ];
  const line = (d, stroke, width = 2) => ["path", { d, fill: "none", stroke, "stroke-width": width }];
  // Each look has a picture. Those of the dark looks are small samples, in the colours of the look itself.
  const PICTURES = {
    light: [
      ["path", { d: "M8 5a3 3 0 1 0 0 6 3 3 0 0 0 0-6z" }],
      [
        "path",
        {
          d: "M8 1v1.2M8 13.8V15M1 8h1.2M13.8 8H15M3.05 3.05l.85.85M12.1 12.1l.85.85M3.05 12.95l.85-.85M12.1 3.9l.85-.85",
        },
      ],
    ],
    dark: [["path", { d: "M13.4 9.9A6 6 0 0 1 6.1 2.6a6 6 0 1 0 7.3 7.3z" }]],
    bone: [
      tile("#12110f"),
      ["circle", { cx: 8, cy: 8, r: 3.6, fill: "none", stroke: "#dbd8cf", "stroke-width": 2.4 }],
      line("M2 8H14", "#dbd8cf", 2.4),
    ],
    black: [
      tile("#000000"),
      ["path", { d: "M2 2H14V5.6H2z", fill: "#ffffff", stroke: "none" }],
      line("M4 10.5H12", "#ffffff", 1.6),
    ],
    watch: [
      ["circle", { cx: 8, cy: 8, r: 7.2, fill: "#171513", stroke: "#8c8c8c", "stroke-width": 1.5 }],
      line("M8 3.8V8L11 9.8", "#fbf0da", 1.8),
    ],
    negative: [tile("#000000"), ["path", { d: "M1.5 14.5V1.5H8V14.5z", fill: "#ffffff", stroke: "none" }]],
    dial: [
      tile("#161412"),
      ["circle", { cx: 8, cy: 8, r: 4.6, fill: "#eda600", stroke: "none" }],
      line("M8 5.4V8L9.8 9", "#161412", 1.3),
    ],
    blue: [tile("#1a63c6", "#ffffff"), line("M4.5 8H11.5", "#ffffff", 2)],
    sheets: [
      tile("#000000"),
      ["path", { d: "M4.2 3H11.8V13H4.2z", fill: "#f0f0ee", stroke: "none" }],
      line("M6 6.2H10M6 8.8H10", "#000000", 1.1),
    ],
  };
  let control;

  const followed = () => (system.matches ? LOOKS[0] : "light");
  function inUse() {
    const chosen = localStorage.getItem(STORE);
    return LOOKS.includes(chosen) ? chosen : followed();
  }
  function apply() {
    const look = inUse();
    root.dataset.theme = look === "light" ? "light" : "dark";
    root.dataset.look = look;
    if (!control) return;
    LOOKS.forEach((name, i) => control.children[i].classList.toggle("on", name === look));
    if (LOOKS.length > 2) control.querySelector(`[value="${look}"]`).checked = true;
    else {
      control.setAttribute("aria-checked", String(look !== "light"));
      control.setAttribute("title", CrewWords.switchTo(LOOKS.find(name => name !== look)));
    }
  }
  function choose(look) {
    if (look === followed()) localStorage.removeItem(STORE);
    else localStorage.setItem(STORE, look);
    apply();
  }
  function make(tag, attributes, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    node.append(...children);
    return node;
  }
  function picture(look) {
    const draw = (tag, attributes) => {
      const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
      for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
      return node;
    };
    const svg = draw("svg", { viewBox: "0 0 16 16", "aria-hidden": "true" });
    svg.append(...PICTURES[look].map(([tag, attributes]) => draw(tag, attributes)));
    return svg;
  }
  // Two looks make a switch. More make a row of radio buttons, which the browser already works by keyboard.
  function mount(element) {
    document.head.prepend(make("style", {}, STYLE)); // First in the head, so the page's own rules win.
    if (LOOKS.length > 2) {
      control = make(
        "span",
        { class: "crew-theme", role: "radiogroup", "aria-label": CrewWords.label.theme },
        ...LOOKS.map(look =>
          make(
            "label",
            { title: CrewWords.look[look] },
            make("input", {
              type: "radio",
              name: "crew-theme",
              value: look,
              "aria-label": CrewWords.look[look],
              autocomplete: "off",
            }),
            picture(look),
          ),
        ),
      );
      control.addEventListener("change", event => choose(event.target.value));
    } else {
      control = make(
        "button",
        { type: "button", class: "crew-theme", role: "switch", "aria-label": CrewWords.look[LOOKS[0]] },
        ...LOOKS.map(look => make("span", {}, picture(look))),
      );
      control.addEventListener("click", () => choose(LOOKS.find(name => name !== inUse())));
    }
    element.append(control);
    apply();
  }

  system.addEventListener("change", apply);
  addEventListener("storage", event => {
    if (event.key === STORE || event.key === null) apply();
  }); // Another tab's choice.
  apply();
  return { mount };
})();
