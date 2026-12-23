"use strict";
// How much time the board shows, for every board design. Load this in the head, after words.js:
//
//   <script src="/time.js"></script>
//
//   CrewTime.mount(redraw)      Starts it. It calls redraw when someone chooses another length of time.
//   CrewTime.shown(state)       How many seconds to show, up to now.
//   CrewTime.choices(state)     A button for each choice: [value for data-range, words, whether it is in use].
//   CrewTime.last(state)        The choice in use, for a button that opens the panel: Last 4 hours, All time.
//   CrewTime.within(state)      The same after a count: in the last 4 hours, in total.
//   CrewTime.landed(state)      What a count of landings in that time is called: landed in the last 4 hours.
//   CrewTime.step(seconds, most), CrewTime.mark(at, step)
//                               Seconds between the times on a timeline, so there are at most so many, and what to write at one.
//
// A click on anything with data-range="SECONDS" or "all" chooses that. "other" opens a panel to type a length of time, and
// "pick" the same panel with the usual choices too. All designs share one choice, which the browser remembers. Until
// someone chooses, a team that has just started gets the last hour, and every other team four hours.
// The panel takes its colours from the --crew-sound-* variables on its class, crew-time.
const CrewTime = (() => {
  const STORE = "crew-time",
    UNITS = { minutes: 60, hours: 3600, days: 86400 };
  const STEPS = [
    60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800, 1209600, 2592000,
  ];
  const STYLE = `
.crew-time {
  position: fixed;
  inset: auto;
  box-sizing: border-box;
  margin: 0;
  padding: 10px 12px 12px;
  max-width: calc(100vw - 16px);
  font-size: 13px;
  line-height: 1.35;
  border: 1px solid var(--crew-sound-line);
  border-radius: var(--crew-sound-radius);
  box-shadow: 0 8px 28px rgb(0 0 0 / 0.28);
  background: var(--crew-sound-paper);
  color: var(--crew-sound-ink);
}
.crew-time :focus-visible {
  outline: 2px solid var(--crew-sound-accent);
  outline-offset: 1px;
}
.crew-time-usual {
  display: flex;
  flex-direction: column;
  margin: 0 -7px 9px;
  padding-bottom: 7px;
  border-bottom: 1px solid var(--crew-sound-line);
}
.crew-time-usual[hidden] {
  display: none;
}
.crew-time-usual button {
  font: inherit;
  color: inherit;
  text-align: left;
  background: none;
  border: 0;
  border-radius: var(--crew-sound-radius);
  margin: 0;
  padding: 4px 7px;
  cursor: pointer;
}
.crew-time-usual button:hover {
  background: var(--crew-sound-hover);
}
.crew-time-usual button[aria-pressed="true"] {
  font-weight: 700;
}
.crew-time form {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  white-space: nowrap;
}
.crew-time form > * {
  font: inherit;
  color: inherit;
  box-sizing: border-box;
  height: 26px;
  margin: 0;
  padding: 2px 6px;
  background-color: transparent;
  border: 1px solid var(--crew-sound-line);
  border-radius: var(--crew-sound-radius);
}
.crew-time form > span {
  height: auto;
  padding: 0;
  border: 0;
}
.crew-time input {
  width: 62px;
}
.crew-time option {
  background: var(--crew-sound-paper);
  color: var(--crew-sound-ink);
}
.crew-time form button {
  padding: 2px 10px;
  font-weight: 700;
  cursor: pointer;
}
.crew-time form button:hover {
  background: var(--crew-sound-hover);
}
`;
  let panel,
    usual,
    number,
    unit,
    opener = null,
    known;

  function chosen() {
    const saved = localStorage.getItem(STORE),
      seconds = Number(saved);
    return saved === "all" ? "all" : seconds >= 60 ? seconds : null;
  }
  function current(state) {
    known = state;
    return chosen() ?? (state.claims.length && state.claims[0].start > state.now - 3300 ? 3600 : 14400);
  }
  function shown(state) {
    const choice = current(state);
    if (choice !== "all") return choice;
    const first = Math.min(state.now, ...state.agents.map(a => a.joined_at), ...state.tasks.map(t => t.created_at));
    return Math.max(60, Math.ceil((state.now - first) * 1.01)); // The first moment is not right at the edge.
  }
  function choices(state) {
    const choice = current(state),
      usual = CrewWords.ranges.includes(choice) || choice === "all";
    return [
      ...CrewWords.ranges.map(seconds => [seconds, CrewWords.amount(seconds), seconds === choice]),
      ["all", CrewWords.label.allTime, choice === "all"],
      ["other", usual ? CrewWords.label.otherTime : CrewWords.amount(choice), !usual],
    ];
  }
  const last = state => CrewWords.lastTime(current(state)),
    within = state => CrewWords.within(current(state)),
    landed = state => `${CrewWords.outcome.land.toLowerCase()} ${within(state)}`;
  const step = (seconds, most) =>
    STEPS.find(s => seconds / s <= most) || Math.ceil(seconds / most / STEPS.at(-1)) * STEPS.at(-1);
  // Whole days start an hour off after the clocks change, so those look a little ahead for the day they mean.
  const mark = (at, step) =>
    step >= 86400
      ? CrewWords.day(at + 7200)
      : CrewWords.clock(at) === "00:00"
        ? CrewWords.day(at)
        : CrewWords.clock(at);

  function make(tag, attributes, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    node.append(...children);
    return node;
  }
  const isOpen = () => panel.matches(":popover-open");
  function close() {
    if (!isOpen()) return;
    panel.hidePopover();
    opener = null;
  }
  // Under the button if there is room, and always inside the window.
  function place() {
    const box = opener.getBoundingClientRect(),
      { width, height } = panel.getBoundingClientRect();
    panel.style.left = `${Math.max(8, Math.min(box.left, document.documentElement.clientWidth - width - 8))}px`;
    panel.style.top = `${Math.max(8, box.bottom + 6 + height > innerHeight ? box.top - 6 - height : box.bottom + 6)}px`;
  }
  function open(button) {
    const choice = current(known),
      seconds = choice === "all" ? 14400 : choice,
      [name, size] = Object.entries(UNITS).findLast(([, size]) => seconds % size === 0);
    opener = button;
    usual.hidden = button.dataset.range !== "pick";
    usual.replaceChildren(
      ...CrewWords.ranges
        .concat("all")
        .map(value =>
          make(
            "button",
            { type: "button", "data-range": value, "aria-pressed": value === choice },
            CrewWords.lastTime(value),
          ),
        ),
    );
    number.value = seconds / size;
    unit.value = name;
    panel.showPopover();
    place();
    number.select();
  }
  function mount(redraw) {
    const choose = value => {
      localStorage.setItem(STORE, value);
      const from = opener;
      close();
      from?.focus();
      redraw();
    };
    number = make("input", {
      type: "number",
      min: 1,
      max: 9999,
      step: "any",
      required: "",
      "aria-label": CrewWords.label.howMany,
      autocomplete: "off",
    });
    unit = make(
      "select",
      { "aria-label": CrewWords.label.unit, autocomplete: "off" },
      ...Object.keys(UNITS).map(name => make("option", { value: name }, CrewWords.unit[name])),
    );
    usual = make("div", { class: "crew-time-usual" });
    const form = make(
      "form",
      {},
      make("span", {}, CrewWords.label.last),
      number,
      unit,
      make("button", {}, CrewWords.label.show),
    );
    panel = make(
      "div",
      { class: "crew-time", popover: "manual", role: "dialog", "aria-label": CrewWords.label.range },
      usual,
      form,
    );
    document.head.prepend(make("style", {}, STYLE)); // First in the head, so the page's own rules win.
    document.body.append(panel);
    form.addEventListener("submit", event => {
      event.preventDefault();
      choose(Math.max(1, Math.round((number.value * UNITS[unit.value]) / 60)) * 60);
    });
    document.addEventListener("click", event => {
      const button = event.target.closest?.("[data-range]"),
        value = button?.dataset.range;
      if (!button) return;
      if (value !== "other" && value !== "pick") choose(value);
      else if (button === opener) close();
      else open(button);
    });
    // Captured first, so that Escape closes only the panel and not also what the page has open.
    addEventListener(
      "keydown",
      event => {
        if (event.key !== "Escape" || !isOpen()) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        opener.focus();
        close();
      },
      true,
    );
    const outside = node => isOpen() && !panel.contains(node) && !opener.contains(node);
    addEventListener(
      "pointerdown",
      event => {
        if (outside(event.target)) close();
      },
      true,
    );
    panel.addEventListener("focusout", event => {
      if (event.relatedTarget && outside(event.relatedTarget)) close();
    });
    addEventListener("resize", close);
    addEventListener("hashchange", close);
    addEventListener("storage", event => {
      if (event.key === STORE || event.key === null) redraw();
    }); // Another tab's choice.
  }

  return { mount, shown, choices, last, within, landed, step, mark };
})();
