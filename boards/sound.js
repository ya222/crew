"use strict";
// Notification sounds for every board design.
//
//   CrewSound.mount(design, element)   Builds the sound control inside an element that the page never redraws.
//   CrewSound.update(state)            Takes the answer of /api/state after every poll and plays what is new in it.
//
// Neither throws into the page. If sound cannot work, the control says so and the error is in the console.
// To restyle the control, set the --crew-sound-* variables on .crew-sound, or override its class names.
// Each sound that plays also fires a "crewsound" event on the element, with the name of the sound as its detail.
const CrewSound = (() => {
  // The sounds, most important first. When a lot happens at once they play in this order.
  const SOUNDS = {
    teamStopped: ["problems", "The whole team was stopped"],
    stopped: ["problems", "An agent was stopped"],
    failed: ["problems", "A landing failed"],
    expired: ["problems", "A claim expired"],
    expiring: ["problems", "A claim has under 5 minutes left"],
    allDone: ["progress", "Every task is done"],
    finished: ["progress", "A task landed or is done"],
    resumed: ["progress", "An agent or the team was resumed"],
    announced: ["activity", "An announcement was posted"],
    joined: ["activity", "An agent joined or left"],
    landing: ["activity", "A landing started"],
    ready: ["activity", "A task became ready or was sent to review"],
    back: ["activity", "A task was released, returned or split"],
    claimed: ["activity", "A task was claimed"],
  };
  const GROUPS = { problems: "Problems", progress: "Progress", activity: "Activity" };
  const LEVELS = { problems: "Problems only", progress: "Problems and progress", activity: "Everything" };
  const AT_ONCE = 3,
    GAP = 0.14,
    SOFTEST = 0.35;

  // The recordings are beside this script, in sounds/DESIGN/NAME.mp3. All of them follow one grammar, so a design can be
  // switched without learning anything new: progress rises and settles, problems fall and stay open, activity is one short
  // soft sound. Where each recording comes from is in docs/sounds.md in the crew repo.
  const DESIGNS = ["transit", "lineage", "layers", "headquarters", "tower", "classic"];
  const FOLDER = new URL("sounds/", document.currentScript.src);

  const MAKEUP = 0.816; // Undoes the gain that a DynamicsCompressorNode adds by itself.
  // The path to the speakers: volume, and a limiter that only acts on pile-ups.
  function buildRig(ctx) {
    const volume = ctx.createGain();
    volume
      .connect(new DynamicsCompressorNode(ctx, { threshold: -4, knee: 3, ratio: 20, attack: 0.002, release: 0.15 }))
      .connect(new GainNode(ctx, { gain: MAKEUP }))
      .connect(ctx.destination);
    return { ctx, volume, sounds: null };
  }
  async function loadSounds(ctx, design) {
    return Object.fromEntries(
      await Promise.all(
        Object.keys(SOUNDS).map(async name => {
          const response = await fetch(new URL(`${design}/${name}.mp3`, FOLDER));
          if (!response.ok) throw new Error(`${design}/${name}.mp3 did not load (HTTP ${response.status})`);
          return [name, await ctx.decodeAudioData(await response.arrayBuffer())];
        }),
      ),
    );
  }
  // Plays one sound at `start`.
  function perform(rig, name, start, { ease = 1 } = {}) {
    const source = new AudioBufferSourceNode(rig.ctx, { buffer: rig.sounds[name] }),
      out = new GainNode(rig.ctx, { gain: ease });
    source.connect(out).connect(rig.volume);
    source.start(start);
    return { out, end: start + source.buffer.duration };
  }

  // What changed. Most changes are events. Some are facts without an event at the time: a claim expiring, a claim
  // about to expire, a task becoming ready, and everything being done.

  const SOON = 300,
    SLEPT = 20,
    SLEPT_HIDDEN = 90; // A browser may slow a hidden tab down to one poll a minute.

  // Returns a function that takes each new state and gives { late, found }. `found` holds [sound, key] pairs, and a key
  // names one fact, so that every tab gives the same fact the same key.
  function watcher() {
    let before = null,
      warned = new Set();
    return (state, hidden = false) => {
      const last = state.events.at(-1),
        known = before && state.events.find(e => e.id === before.event?.id);
      // A replaced or restored database is a new board, not news.
      const fresh =
        !before ||
        state.project !== before.project ||
        (last?.id || 0) < (before.event?.id || 0) ||
        (known && known.at !== before.event.at);
      const found = fresh ? [] : changes(before, state),
        warn = new Set();
      for (const task of state.tasks.filter(t => t.state === "claimed")) {
        // A claim that the lead gave more time can come to its end once more.
        const more = state.events.findLast(e => e.action === "renew" && e.task === task.id)?.id || 0,
          key = `${task.id} ${task.owner} ${task.since} ${more}`;
        const due = task.lease_until - state.now < Math.min(SOON, task.minutes * 30); // A short claim is not already about to expire when it starts.
        if (due && !fresh && !warned.has(key)) found.push(["expiring", key]);
        if (due || warned.has(key)) warn.add(key);
      }
      warned = warn;
      const late = !fresh && state.now - before.now > (hidden ? SLEPT_HIDDEN : SLEPT);
      before = {
        now: state.now,
        project: state.project,
        event: last,
        stops: new Map(state.stops.map(s => [s.target, s.at])),
        tasks: new Map(
          state.tasks.map(t => [
            t.id,
            { state: t.state, owner: t.owner, lease_until: t.lease_until, waiting_for: t.waiting_for },
          ]),
        ),
      };
      return { late, found };
    };
  }

  function changes(before, state) {
    const found = [],
      add = (name, key) => found.push([name, key]);
    const batch = state.events.filter(e => e.id > (before.event?.id || 0)),
      of = (...actions) => batch.filter(e => actions.includes(e.action));
    if (of("restore").length) return found;
    const addEvents = (name, events) => events.forEach(e => add(name, `${e.id} ${e.at}`));
    const ended = new Set(of("land", "done").map(e => e.task)),
      split = new Set(of("split").map(e => e.task));

    const stops = new Map(state.stops.map(s => [s.target, s.at])),
      stopped = [...stops].filter(([target, at]) => before.stops.get(target) !== at);
    for (const [target, at] of stopped) add(target === "*" ? "teamStopped" : "stopped", `${target} ${at}`);
    for (const [target, at] of before.stops) if (!stops.has(target)) add("resumed", `${target} ${at}`);

    // What came to an end within the same poll is one sound, that of the end: a claim, a landing, and a failed landing
    // that has since succeeded. A landing refused because of a stop belongs to that stop.
    const lasting = (events, ...ends) => events.filter(e => !of(...ends).some(x => x.task === e.task && x.id > e.id));
    addEvents("finished", of("land", "done"));
    addEvents(
      "failed",
      lasting(of("land-failed"), "land").filter(e => !/^(you are|the team is) stopped: /.test(e.detail)),
    );
    addEvents("landing", lasting(of("land-start"), "land", "land-failed"));

    // Stopping or removing an agent also releases its task, which is part of the same thing.
    const removed = [
      ...stopped.map(([target]) => `${target} was stopped;`),
      ...of("leave").map(e => `${e.detail} left`),
    ];
    addEvents("back", [
      ...of("split", "return"),
      ...of("release").filter(e => !removed.some(text => e.detail.startsWith(text))),
    ]);
    addEvents("ready", lasting(of("submit"), "review", "return", "land"));
    addEvents("claimed", lasting(of("claim"), "submit", "done", "release", "split", "expire"));
    addEvents("announced", of("announce"));
    addEvents("joined", of("join", "leave"));

    // The expire event is written when someone takes the task over, often long after the claim expired.
    for (const e of of("expire")) {
      const was = before.tasks.get(e.task);
      if (!(was?.state === "expired" && was.lease_until === e.at)) add("expired", `${e.task} ${e.agent} ${e.at}`);
    }
    const rule = state.events.findLast(e => e.action === "after")?.id || 0; // A changed rule can make the same task ready again.
    for (const task of state.tasks) {
      const was = before.tasks.get(task.id);
      if (task.state === "expired" && !(was?.state === "expired" && was.lease_until === task.lease_until))
        add("expired", `${task.id} ${task.owner} ${task.lease_until}`);
      // A task made ready by a landing or a split belongs to that. One released was ready before it was claimed.
      if (
        task.state === "ready" &&
        (was ? was.state === "waiting" && !was.waiting_for.some(id => ended.has(id)) : !split.has(task.parent))
      )
        add("ready", `${task.id} ${task.since} ${rule}`);
    }
    const done = tasks => tasks.length > 0 && tasks.every(t => t.state === "done");
    if (done(state.tasks) && !done([...before.tasks.values()]))
      add("allDone", `${Math.max(...state.tasks.map(t => t.since))}`);
    return found;
  }

  // The few sounds that stand for all of it, most important first.
  function choose(names, level, late) {
    const heard = new Set(names),
      groups = Object.keys(GROUPS);
    if (heard.has("teamStopped")) heard.delete("stopped");
    if (heard.has("allDone")) heard.delete("finished");
    const loud = Object.keys(SOUNDS).filter(
      name => heard.has(name) && groups.indexOf(SOUNDS[name][0]) <= groups.indexOf(level),
    );
    return late ? loud.filter(name => SOUNDS[name][0] === "problems").slice(0, 1) : loud.slice(0, AT_ONCE);
  }

  // With several tabs open, the first to see a fact plays it. It writes the key down for tabs that come later, even hours
  // later or after this one is closed. Another process may not see that note at once, so it also holds a lock for a while.
  const reserve = key =>
    new Promise((resolve, reject) => {
      navigator.locks
        .request(`${STORE} ${key}`, { ifAvailable: true }, lock => {
          resolve(lock !== null);
          return lock && new Promise(release => setTimeout(release, 180000));
        })
        .catch(reject);
    });
  // One tab at a time, so that what happened in one poll is also played by one tab.
  const firstToHear = found =>
    navigator.locks.request(STORE, async () => {
      const heard = new Set(JSON.parse(localStorage.getItem(HEARD) || "[]")),
        mine = [];
      for (const [name, key] of found)
        if (!heard.has(`${name} ${key}`) && (await reserve(`${name} ${key}`))) mine.push([name, `${name} ${key}`]);
      localStorage.setItem(HEARD, JSON.stringify([...heard, ...mine.map(([, fact]) => fact)].slice(-500)));
      return mine.map(([name]) => name);
    });

  // Playing

  const STORE = "crew-sound",
    HEARD = "crew-sound-heard";
  let settings = { on: false, volume: 70, level: "progress" },
    design = null,
    root = null,
    parts = {},
    problem = null;
  const played = new Map(); // The last time each sound played.
  let rig = null,
    free = 0,
    preview = null,
    starting = false,
    hidden = false;
  const watch = watcher();

  const running = () => Boolean(rig?.sounds) && rig.ctx.state === "running";
  const loudness = () => (settings.volume / 100) ** 2; // Feels even along the slider.

  function fail(error) {
    console.error(error);
    problem = error.message || String(error);
    if (root) refresh();
  }
  // Runs a step so that a failure ends up in the control, never in the page.
  function guard(step) {
    return (...args) => {
      try {
        const result = step(...args);
        if (result instanceof Promise) result.catch(fail);
      } catch (error) {
        fail(error);
      }
    };
  }

  function openAudio() {
    if (rig) return;
    if (!globalThis.AudioContext) throw new Error("this browser has no Web Audio");
    const ctx = new AudioContext({ latencyHint: "interactive" });
    ctx.addEventListener("statechange", guard(refresh));
    ctx.addEventListener("error", () => fail(new Error("the sound device failed")));
    const mine = (rig = buildRig(ctx));
    mine.volume.gain.value = loudness();
    mine.ready = loadSounds(ctx, design).then(sounds => {
      mine.sounds = sounds;
    });
    mine.ready.then(refresh, error => {
      if (rig !== mine) return; // Sound was turned off while the recordings were loading.
      closeAudio(); // So that the next click loads them again.
      fail(error);
    });
    free = 0;
    played.clear();
  }
  // Needs a click or key press, unless the browser already allows this page to play.
  async function startAudio() {
    if (running()) return;
    starting = true;
    const slow = setTimeout(() => fail(new Error("the browser did not start audio")), 4000);
    try {
      openAudio();
      refresh();
      await Promise.all([rig.ctx.resume(), rig.ready]);
      problem = null;
    } finally {
      clearTimeout(slow);
      starting = false;
      refresh();
    }
  }
  function closeAudio() {
    if (!rig) return;
    const { ctx, volume } = rig;
    rig = preview = null;
    volume.gain.setTargetAtTime(0, ctx.currentTime, 0.015);
    setTimeout(
      guard(() => ctx.close()),
      120,
    );
  }

  function playNews(names) {
    for (const name of names) {
      const now = rig.ctx.currentTime,
        start = Math.max(now + 0.03, free),
        problem = SOUNDS[name][0] === "problems",
        last = played.get(name);
      // Three sounds from each of several polls in a row must not turn into a backlog of old news.
      if (start - now > 3 && (!problem || last?.start > now)) continue;
      // Good news and activity get softer while they keep coming, by up to 9 dB, and then come at most every 8 seconds. A
      // pause of 15 seconds makes them new again.
      if (!problem && last?.ease === SOFTEST && start - last.start < 8) continue;
      const ease = problem || !last || start - last.start > 15 ? 1 : Math.max(SOFTEST, last.ease * 0.75);
      played.set(name, { start, ease });
      free = perform(rig, name, start, { ease }).end + GAP;
      root.dispatchEvent(new CustomEvent("crewsound", { detail: name }));
    }
  }
  async function playSample(name) {
    await startAudio();
    const now = rig.ctx.currentTime;
    preview?.gain.setTargetAtTime(0, now, 0.012); // A new sample replaces the one before it.
    const { out, end } = perform(rig, name, now + 0.03);
    preview = out;
    free = Math.max(free, end + GAP);
  }

  async function news(state) {
    const { late, found } = watch(state, hidden || document.hidden);
    hidden = document.hidden;
    if (!root || !settings.on || !running()) return;
    if (problem) {
      problem = null;
      refresh();
    } // Whatever it was, this poll went well.
    if (!found.length) return;
    const mine = await firstToHear(found);
    if (settings.on && running()) playNews(choose(mine, settings.level, late));
  }

  // The control. It is built from DOM calls, and every colour is a variable that a design can set.

  const STYLE = `
.crew-sound {
  --crew-sound-paper: #ffffff;
  --crew-sound-ink: #1b1f24;
  --crew-sound-dim: #59626c;
  --crew-sound-line: #d3d8de;
  --crew-sound-hover: #eef1f4;
  --crew-sound-accent: #1b1f24;
  --crew-sound-radius: 4px;
  --crew-sound-font: inherit;
  display: inline-flex;
  flex: none;
  align-items: stretch;
}
:where([data-theme="dark"]) .crew-sound {
  --crew-sound-paper: #161616;
  --crew-sound-ink: #f2f2f2;
  --crew-sound-dim: #a6a6a6;
  --crew-sound-line: #4a4a4a;
  --crew-sound-hover: #2a2a2a;
  --crew-sound-accent: #f2f2f2;
}
.crew-sound-toggle,
.crew-sound-more {
  font: inherit;
  color: inherit;
  background: none;
  border: 1px solid color-mix(in srgb, currentColor 45%, transparent);
  padding: 4px 8px;
  margin: 0;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}
.crew-sound-toggle {
  border-radius: var(--crew-sound-radius) 0 0 var(--crew-sound-radius);
}
.crew-sound-more {
  border-radius: 0 var(--crew-sound-radius) var(--crew-sound-radius) 0;
  border-left: 0;
  padding: 4px 6px;
}
.crew-sound-toggle:hover,
.crew-sound-more:hover,
.crew-sound-more[aria-expanded="true"] {
  background: color-mix(in srgb, currentColor 14%, transparent);
}
.crew-sound-icon {
  width: 16px;
  height: 16px;
  flex: none;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.6;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.crew-sound-icon .crew-sound-solid {
  fill: currentColor;
}
.crew-sound-more .crew-sound-icon {
  width: 10px;
  height: 10px;
  stroke-width: 2.6;
}
.crew-sound-toggle:focus-visible,
.crew-sound-more:focus-visible {
  outline: 2px solid currentColor;
  outline-offset: 2px;
}
.crew-sound-panel {
  position: fixed;
  inset: auto;
  box-sizing: border-box;
  margin: 0;
  width: min(310px, calc(100vw - 16px));
  overflow: hidden auto;
  padding: 12px;
  border: 1px solid var(--crew-sound-line);
  border-radius: var(--crew-sound-radius);
  box-shadow: 0 8px 28px rgb(0 0 0 / 0.28);
  background: var(--crew-sound-paper);
  color: var(--crew-sound-ink);
  font-family: var(--crew-sound-font);
  font-size: 13px;
  line-height: 1.35;
  text-align: left;
  accent-color: var(--crew-sound-accent);
}
.crew-sound-panel :focus-visible {
  outline: 2px solid var(--crew-sound-accent);
  outline-offset: 1px;
}
.crew-sound-problem {
  margin: 0 0 10px;
  font-weight: 700;
  overflow-wrap: anywhere;
}
.crew-sound-problem:empty {
  display: none;
}
.crew-sound-volume {
  display: grid;
  grid-template-columns: auto 1fr 4ch;
  gap: 10px;
  align-items: center;
  min-height: 24px;
}
.crew-sound-volume input {
  width: 100%;
  min-width: 0;
  margin: 0;
}
.crew-sound-volume output {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.crew-sound-levels {
  border: 0;
  margin: 10px 0 0;
  padding: 0;
  min-width: 0;
}
.crew-sound-levels legend,
.crew-sound-heading {
  font-size: inherit;
  font-weight: 700;
  padding: 0;
  margin: 0 0 2px;
}
.crew-sound-levels label {
  display: flex;
  gap: 7px;
  align-items: center;
  padding: 4px 0;
  cursor: pointer;
}
.crew-sound-levels input {
  margin: 0;
}
.crew-sound-group {
  margin-top: 10px;
  padding-top: 9px;
  border-top: 1px solid var(--crew-sound-line);
}
.crew-sound-heading {
  display: flex;
  justify-content: space-between;
  gap: 10px;
}
.crew-sound-silent {
  font-weight: 400;
  color: var(--crew-sound-dim);
}
.crew-sound-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.crew-sound-play {
  font: inherit;
  color: inherit;
  background: none;
  border: 0;
  border-radius: var(--crew-sound-radius);
  display: flex;
  gap: 8px;
  align-items: center;
  width: 100%;
  padding: 4px 5px;
  margin: 0;
  text-align: left;
  cursor: pointer;
}
.crew-sound-play:hover {
  background: var(--crew-sound-hover);
}
.crew-sound-play .crew-sound-icon {
  width: 11px;
  height: 11px;
}
`;
  const ICONS = {
    on: ["M2 6h2.5L8 3v10L4.5 10H2z", "M10.5 5.8a3.2 3.2 0 0 1 0 4.4", "M12.6 3.8a6 6 0 0 1 0 8.4"],
    off: ["M2 6h2.5L8 3v10L4.5 10H2z", "M10.8 6l4 4", "M14.8 6l-4 4"],
    more: ["", "M3 6l5 5 5-5"],
    play: ["M4 2.5v11l9-5.5z"],
  };
  function el(tag, props, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props))
      if (key.startsWith("on")) node.addEventListener(key.slice(2), guard(value));
      else node.setAttribute(key, value);
    node.append(...children);
    return node;
  }
  function icon(name) {
    const make = (tag, props) => {
      const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
      for (const [key, value] of Object.entries(props)) node.setAttribute(key, value);
      return node;
    };
    const svg = make("svg", { class: "crew-sound-icon", viewBox: "0 0 16 16", "aria-hidden": "true" });
    svg.append(...ICONS[name].map((d, i) => make("path", i ? { d } : { d, class: "crew-sound-solid" })));
    return svg;
  }

  function save(changed) {
    Object.assign(settings, changed);
    localStorage.setItem(STORE, JSON.stringify(settings));
    refresh();
  }
  function load() {
    const saved = localStorage.getItem(STORE);
    if (saved) settings = { ...settings, ...JSON.parse(saved) };
  }

  function refresh() {
    if (!parts.toggle) return;
    const waiting = settings.on && !running() && !starting;
    const [state, label, title] = problem
      ? ["unavailable", "Sound unavailable", `Sound cannot play: ${problem}. Click to try again.`]
      : waiting
        ? [
            "waiting",
            "Click for sound",
            "Browsers only allow sound after a click. It starts at your first click or key press anywhere on this page.",
          ]
        : settings.on
          ? ["on", "Sound on", "Turn sound off"]
          : ["off", "Sound off", "Turn sound on"];
    if (root.dataset.state !== state) {
      root.dataset.state = state;
      parts.toggle.replaceChildren(
        icon(state === "on" || state === "waiting" ? "on" : "off"),
        el("span", { class: "crew-sound-label" }, label),
      );
    }
    parts.toggle.title = title;
    parts.problem.textContent = problem ? `Sound cannot play: ${problem}.` : "";
    parts.volume.value = settings.volume;
    parts.percent.textContent = `${settings.volume}%`;
    for (const input of parts.levels) input.checked = input.value === settings.level;
    const groups = Object.keys(GROUPS);
    for (const [group, note] of parts.silent)
      note.textContent = groups.indexOf(group) > groups.indexOf(settings.level) ? "not played" : "";
  }

  async function toggle() {
    if (settings.on && running() && !problem) {
      save({ on: false });
      closeAudio();
      return;
    }
    if (problem) {
      problem = null;
      closeAudio();
    }
    save({ on: true });
    await playSample("resumed");
  }

  const isOpen = () => parts.panel.matches(":popover-open");
  // Below the button if there is room, and always inside the window.
  function place() {
    const { panel } = parts,
      scale = panel.getBoundingClientRect().width / parseFloat(getComputedStyle(panel).width); // A page can be zoomed with CSS.
    const box = root.getBoundingClientRect(),
      space = innerHeight - box.bottom - 14,
      above = box.top - 14;
    const below = space >= Math.min((panel.scrollHeight + 2) * scale, 320) || space >= above;
    panel.style.maxHeight = `${Math.max(120, below ? space : above) / scale}px`;
    const { width, height } = panel.getBoundingClientRect();
    panel.style.left = `${Math.max(8, Math.min(box.left, document.documentElement.clientWidth - width - 8)) / scale}px`;
    panel.style.top = `${Math.max(8, below ? box.bottom + 6 : box.top - 6 - height) / scale}px`;
  }
  function show(open) {
    if (open === isOpen()) return;
    parts.panel.togglePopover(open);
    parts.more.setAttribute("aria-expanded", open);
    if (open) place();
    else if (!settings.on) closeAudio(); // Samples can be played while sound is off.
  }

  function mount(name, element) {
    if (!DESIGNS.includes(name)) throw new Error(`no sounds for a design called ${name}`);
    design = name;
    root = element;
    root.classList.add("crew-sound");
    document.head.prepend(el("style", {}, STYLE)); // First, so that the page's own rules win.
    parts = { silent: new Map(), levels: [] };
    parts.toggle = el("button", { type: "button", class: "crew-sound-toggle", onclick: toggle });
    parts.more = el(
      "button",
      {
        type: "button",
        class: "crew-sound-more",
        "aria-label": "Sound settings",
        "aria-expanded": "false",
        onclick: () => show(!isOpen()),
      },
      icon("more"),
    );
    parts.problem = el("p", { class: "crew-sound-problem", role: "status" });
    parts.volume = el("input", {
      type: "range",
      min: 0,
      max: 100,
      step: 5,
      "aria-label": "Volume",
      oninput: () => {
        save({ volume: Number(parts.volume.value) });
        rig?.volume.gain.setTargetAtTime(loudness(), rig.ctx.currentTime, 0.02);
      },
      onchange: () => playSample("finished"),
    });
    parts.percent = el("output", {});
    parts.levels = Object.keys(LEVELS).map(level =>
      el("input", { type: "radio", name: "crew-sound-level", value: level, onchange: () => save({ level }) }),
    );
    const group = key => {
      const silent = el("span", { class: "crew-sound-silent" });
      parts.silent.set(key, silent);
      return el(
        "section",
        { class: "crew-sound-group", "aria-label": GROUPS[key] },
        el("h3", { class: "crew-sound-heading" }, GROUPS[key], silent),
        el(
          "ul",
          { class: "crew-sound-list" },
          ...Object.entries(SOUNDS)
            .filter(([, [of]]) => of === key)
            .map(([sound, [, label]]) =>
              el(
                "li",
                {},
                el(
                  "button",
                  {
                    type: "button",
                    class: "crew-sound-play",
                    "aria-label": `Play: ${label}`,
                    "data-sound": sound,
                    onclick: () => playSample(sound),
                  },
                  icon("play"),
                  label,
                ),
              ),
            ),
        ),
      );
    };
    parts.panel = el(
      "div",
      { class: "crew-sound-panel", popover: "manual", role: "group", "aria-label": "Sound settings" },
      parts.problem,
      el("label", { class: "crew-sound-volume" }, "Volume", parts.volume, parts.percent),
      el(
        "fieldset",
        { class: "crew-sound-levels" },
        el("legend", {}, "Play"),
        ...parts.levels.map(input => el("label", {}, input, LEVELS[input.value])),
      ),
      ...Object.keys(GROUPS).map(group),
    );
    root.replaceChildren(parts.toggle, parts.more, parts.panel);

    const on = (target, type, step, options) => target.addEventListener(type, guard(step), options);
    // Captured first, so that Escape closes only the panel and not also what the page has open.
    on(
      window,
      "keydown",
      event => {
        if (event.key !== "Escape" || !isOpen()) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        show(false);
        parts.more.focus();
      },
      true,
    );
    on(
      window,
      "pointerdown",
      event => {
        if (isOpen() && !root.contains(event.target)) show(false);
      },
      true,
    );
    on(root, "focusout", event => {
      if (isOpen() && event.relatedTarget && !root.contains(event.relatedTarget)) show(false);
    });
    on(window, "resize", () => {
      if (isOpen()) place();
    });
    on(
      window,
      "scroll",
      event => {
        if (isOpen() && event.target !== parts.panel) place();
      },
      true,
    );
    // The first click or key press anywhere starts sound that was on last time. The toggle starts it by itself.
    for (const type of ["pointerdown", "pointerup", "keydown", "click"])
      on(
        window,
        type,
        async event => {
          if (
            settings.on &&
            !running() &&
            !problem &&
            navigator.userActivation.isActive &&
            !parts.toggle.contains(event.target)
          )
            await startAudio();
        },
        true,
      );
    on(window, "storage", async event => {
      if (event.key !== STORE) return;
      load();
      if (settings.on) openAudio();
      else closeAudio();
      if (rig) rig.volume.gain.value = loudness();
      refresh();
    });
    on(document, "visibilitychange", () => {
      hidden ||= document.hidden;
    });

    load();
    refresh();
    if (settings.on) openAudio();
  }

  return { mount: guard(mount), update: guard(news) };
})();
