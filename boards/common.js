"use strict";
// What every board design does the same way. Load this in the head, after theme.js, words.js and time.js. A design then only
// draws:
//
//   startBoard({ design: "transit", draw, offline })
//
//   design     Its name, as in the address.
//   draw       Draws everything from the state below. Called after every change, and at least every 15 seconds.
//   offline    Called when the board cannot be reached or drawn. `failure` says why.
//   fresh      Optional: shows a text such as "Live, 12:04". Without it, that goes in #fresh.
//   leave      Optional: called when a task or agent opens or closes, before that is drawn.
//   arrive     Optional: called after that is drawn and the focus has moved.
//   every      Optional: the seconds between redraws when nothing changed, if not 15.
//   narrow     Optional: at this width in pixels or less, opening something scrolls to it. If not given, 1000.
//
// The page needs elements with these ids: filter, design, theme, fresh, tip. These attributes have a meaning everywhere:
//
//   data-key       Keeps a node with its item when a list changes order. Unique among its siblings, and in the page for links.
//   data-tip       A tooltip.
//   data-scroll    The name of something that scrolls, to bring its position back. With data-end it starts at the far right.
//   data-head      The heading that gets the focus when a task or an agent opens.
//   data-own       The design fills this node itself, so fill leaves its children alone.
//
// Everything here is global, so a design cannot use these names for anything else at its top level.

const {
  state: STATE,
  outcome: OUTCOME,
  label: LABEL,
  none: NONE,
  figure: FIGURE,
  one: ONE,
  span,
  clock,
  day,
} = CrewWords;

// The state. poll sets data and failure, and redraw works out the rest before every draw.
let data = null; // What /api/state said last.
let now = 0; // The time of that, in seconds.
let range = 0; // How many seconds the timelines show.
let failure = null; // Why the board cannot be reached or drawn, or null.
let tasks = new Map(); // Every task by its id.
let children = new Map(); // The subtasks of each task that has some, by its id.

// Building the page
// Agents write the titles, notes and reasons, so those only ever enter the page as text nodes, never as HTML.

const $ = id => document.getElementById(id);
const isShown = child => child !== null && child !== undefined && child !== false && child !== "";

function build(node, props, children) {
  for (const [name, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (name !== "style") {
      node.setAttribute(name, value);
      continue;
    }
    for (const [property, size] of Object.entries(value)) {
      if (size !== null) node.style.setProperty(property, typeof size === "number" ? `${size}px` : size);
    }
  }
  node.append(...children.flat(Infinity).filter(isShown));
  return node;
}
// An HTML or an SVG element. In a style, a number is a number of pixels, so anything without a unit must be text.
const h = (tag, props, ...children) => build(document.createElement(tag), props, children);
const s = (tag, props, ...children) =>
  build(document.createElementNS("http://www.w3.org/2000/svg", tag), props, children);

const keyOf = node => (node.nodeType === Node.ELEMENT_NODE ? node.getAttribute("data-key") : null);

// Makes the content of a node equal to a list of nodes and texts. It changes only what differs, so scroll position, focus,
// hover, animations and selected text survive.
function fill(parent, list) {
  const wanted = [list]
    .flat(Infinity)
    .filter(isShown)
    .map(x => (x instanceof Node ? x : new Text(x)));
  const old = new Map([...parent.children].filter(keyOf).map(node => [keyOf(node), node]));
  const keep = new Set(wanted.map(keyOf).filter(Boolean));
  let at = parent.firstChild;
  const drop = () => {
    const next = at.nextSibling;
    at.remove();
    at = next;
  };
  for (const want of wanted) {
    while (at && keyOf(at) && !keep.has(keyOf(at))) drop();
    const key = keyOf(want);
    const have = key ? old.get(key) : at && !keyOf(at) ? at : null;
    if (!have || have.nodeName !== want.nodeName) {
      parent.insertBefore(want, at);
      continue;
    }
    if (have === at) at = at.nextSibling;
    else parent.insertBefore(have, at);
    patch(have, want);
  }
  while (at) drop();
}
function patch(have, want) {
  if (have.nodeType === Node.TEXT_NODE) {
    if (have.data !== want.data) have.data = want.data;
    return;
  }
  if (keyOf(want) && have.isEqualNode(want)) return;
  for (const name of have.getAttributeNames()) if (!want.hasAttribute(name)) have.removeAttribute(name);
  for (const name of want.getAttributeNames()) {
    if (have.getAttribute(name) !== want.getAttribute(name)) have.setAttribute(name, want.getAttribute(name));
  }
  if (!want.hasAttribute("data-own")) fill(have, [...want.childNodes]);
}

// Words

const lower = text => text[0].toLowerCase() + text.slice(1);
const upper = text => text[0].toUpperCase() + text.slice(1);
const count = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
// The items of a sentence, with a comma or the last word between them.
const listed = (items, last = ", ") =>
  items.flatMap((item, i) => (i ? [i === items.length - 1 ? last : ", ", item] : [item]));
// Commands in a sentence from CrewWords.none, set as code.
const coded = text =>
  text.split(/(\.crew\/crew (?:join|add "Title"))/).map((part, i) => (i % 2 ? h("code", {}, part) : part));
const when = at => CrewWords.when(at, now);
const time = at =>
  h(
    "time",
    { "data-tip": `${day(at)}, ${clock(at)}, ${span(now - at)} ago` },
    CrewWords.recent(at, now) ? clock(at) : day(at),
  );

// The filter

const filterText = () => $("filter").value.trim().toLowerCase();
const matches = (...text) => text.join(" ").toLowerCase().includes(filterText());
// The tasks above a task, the topmost first.
const parentsOf = t => (t.parent ? [...parentsOf(tasks.get(t.parent)), tasks.get(t.parent)] : []);
// A task is also found by the titles of what it is part of.
const taskText = t =>
  `#${t.id} ${t.owner || ""} ${t.title} ${parentsOf(t)
    .map(p => p.title)
    .join(" ")}`;

// What is open, from the address: { task }, { agent }, { missing } with a sentence about a task that does not exist, or {}.

const taskHref = id => `#task-${id}`;
const agentHref = name => `#agent-${name}`;
function route() {
  const [, kind, value] = location.hash.match(/^#(task|agent)-([a-z0-9-]+)$/) || [];
  if (kind === "agent") return { agent: value };
  if (kind !== "task") return {};
  const task = tasks.get(Number(value));
  return task ? { task } : { missing: NONE.task(value) };
}

// Facts about the team

const isBoss = name => Object.hasOwn(CrewWords.boss, name); // The lead and a person at the terminal claim no tasks.
const isKnown = name => isBoss(name) || data.agents.some(a => a.name === name); // Whether there is a page about them.
// Whether someone is on a task right now: working on it, reviewing it or landing it.
const isActive = t => ["claimed", "landing"].includes(t.state) || (t.state === "review" && t.owner !== null);
const stopFor = name => data.stops.find(x => x.target === name) || data.stops.find(x => x.target === "*");
const lastClaim = name => data.claims.findLast(c => c.agent === name);
// The task that an agent works on or reviews. The lead can review several, and this is the first. An expired task keeps its
// owner until someone takes it, so it only counts while it is the agent's latest claim.
const taskOf = name =>
  data.tasks.find(t => t.owner === name && (isActive(t) || (t.state === "expired" && lastClaim(name)?.task === t.id)));
// How an agent is doing: a name in CrewWords.agent.
function condition(agent) {
  if (!agent.active) return "left";
  if (stopFor(agent.name)) return "stopped";
  const task = taskOf(agent.name);
  return !task ? "idle" : ({ claimed: "working", review: "reviewing" }[task.state] ?? task.state);
}
// Stopping an agent releases its task and leaves a note, which is what tells it from an agent releasing its own.
const wasStopped = c =>
  c.outcome === "release" &&
  data.notes.some(
    n =>
      isBoss(n.agent) &&
      n.task === c.task &&
      Math.abs(n.at - c.end) < 3 &&
      n.body.startsWith(`${c.agent} was stopped;`),
  );
// How a claim or a review ended, or that it did not: a name in CrewWords.outcome.
const endOf = c =>
  wasStopped(c) ? "stop" : c.outcome === "live" && c.kind === "review" ? tasks.get(c.task).state : c.outcome;
// The ids of what a task waits for besides its own subtasks.
const outside = t => t.waiting_for.filter(id => tasks.get(id).parent !== t.id);
// Whose work a reviewer returned or landed: whoever had sent it to review last.
const authorOf = e => data.claims.findLast(c => c.task === e.task && c.outcome === "submit" && c.end <= e.at)?.agent;
// The agent, or "team", that a stop, resume, renewal, assignment, departure or returned task was aimed at. The lead or a
// person also releases a task for an agent that is stopped or has left.
function targetOf(e) {
  if (e.action === "return") return authorOf(e);
  if (e.action === "stop" || e.action === "renew") return e.detail.split(":")[0];
  if (e.action === "release" && isBoss(e.agent)) return e.detail.match(/^([a-z0-9-]+) (was stopped|left)(;|$)/)?.[1];
  const aimed = ["resume", "assign"].includes(e.action) || (e.action === "leave" && e.detail !== e.agent);
  return aimed ? e.detail : null;
}

// The notes, newest first, without those that only repeat an event: finishing, releasing or returning a task leaves a note
// with the same words.
function freshNotes() {
  const said = new Set(
    data.events
      .filter(e => ["done", "release", "return"].includes(e.action))
      .flatMap(e => [`${e.task} ${e.detail}`, `${e.task} Released: ${e.detail}`, `${e.task} Returned: ${e.detail}`]),
  );
  return data.notes.filter(n => !said.has(`${n.task} ${n.body}`));
}
// How many tasks an agent did, the median time that took, how many reviews it did, and which part of its time on the team
// it held a task or a review. A task is its author's, whoever landed it, and one that was returned took several claims.
function figuresOf(agent) {
  const length = c => (c.end || now) - c.start,
    claims = data.claims.filter(c => c.agent === agent.name);
  const work = claims.filter(c => c.kind === "work"),
    landed = data.landed.filter(l => l.agent === agent.name),
    done = new Set([...landed, ...work.filter(c => c.outcome === "done")].map(x => x.task));
  const spent = [...done]
    .map(id =>
      work
        .filter(c => c.task === id && ["submit", "land", "done"].includes(c.outcome))
        .reduce((sum, c) => sum + length(c), 0),
    )
    .sort((a, b) => a - b);
  const from = Math.min(agent.joined_at, ...claims.map(c => c.start)),
    to = agent.active ? now : agent.seen_at;
  return {
    done: spent.length,
    median: spent.length ? (spent[(spent.length - 1) >> 1] + spent[spent.length >> 1]) / 2 : null,
    reviewed: claims.filter(c => c.kind === "review" && ["land", "return"].includes(c.outcome)).length,
    busy: claims.reduce((sum, c) => sum + length(c), 0) / Math.max(1, to - from),
  };
}

// Links to GitHub, which open beside the board. Without a repo there, they are only text.

const outLink = (path, props, ...text) =>
  data.repo
    ? h("a", { ...props, href: `${data.repo}/${path}`, target: "_blank", rel: "noopener noreferrer" }, ...text)
    : h("span", props, ...text);
const branchLink = (branch, props, text = branch) =>
  outLink(`tree/${branch.split("/").map(encodeURIComponent).join("/")}`, props, text);
const prLink = (number, props, text = CrewWords.pullRequest(number)) => outLink(`pull/${number}`, props, text);
const commitLink = (sha, props, text = sha.slice(0, 10)) => outLink(`commit/${sha}`, props, text);

// Timelines

// The buttons for how much time to show.
const rangeButtons = () =>
  CrewTime.choices(data).map(([value, label, on]) =>
    h(
      "button",
      { type: "button", "data-range": value, "aria-pressed": String(on), "data-key": `range-${value}` },
      label,
    ),
  );
// The moments between two times that are a whole number of steps after midnight, in local time.
function ticksOf(start, end, step) {
  const offset = new Date(now * 1000).getTimezoneOffset() * 60,
    ticks = [];
  for (let t = Math.ceil((start - offset) / step) * step + offset; t < end; t += step) ticks.push(t);
  return ticks;
}

// The server

async function getJson(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}
const fetchHistory = (kind, value) => getJson(`/api/history?${kind}=${encodeURIComponent(value)}`);

// All events and notes of one task or agent, newest first. The state has only the latest, so this gives those straight away
// and draws again when the rest arrives. `full` says whether it has, and `error` why it could not. The next poll tries again.
const histories = new Map();
function record(kind, value) {
  const key = `${kind}-${value}`,
    own = row => row[kind] === value;
  const events = data.events.filter(own).reverse(),
    notes = data.notes.filter(own);
  const stamp = `${events[0]?.id}/${notes[0]?.id}`;
  if (!histories.has(key)) histories.set(key, { stamp: null, full: null, error: null });
  const entry = histories.get(key);
  if (entry.stamp !== stamp) {
    entry.stamp = stamp;
    const settle = change => {
      if (entry.stamp !== stamp) return; // Something newer is already on its way.
      Object.assign(entry, change);
      redraw();
    };
    fetchHistory(kind, value).then(
      full => settle({ full, error: null }),
      error => {
        console.error(error);
        settle({ error: error.message });
      },
    );
  }
  return { ...(entry.full || { events, notes }), full: Boolean(entry.full), error: entry.error };
}

// The record of an agent, together with what others did to it, alone or with the whole team since it joined. Only the lead or
// a person can stop, resume or assign one agent, and they or a reviewer return and land its work, so that is in their
// records. Any agent can stop the team, so the latest events are searched as well.
function agentHistory(agent) {
  const reviewers = data.agents.filter(a => a.role === "reviewer").map(a => a.name);
  const own = record("agent", agent.name),
    bosses = [...Object.keys(CrewWords.boss), ...reviewers].map(name => record("agent", name));
  const aimed = e =>
    targetOf(e) === agent.name ||
    (targetOf(e) === "team" && e.at >= agent.joined_at) ||
    (e.action === "land" && authorOf(e) === agent.name);
  const others = [...data.events.filter(e => e.action === "stop"), ...bosses.flatMap(boss => boss.events)].filter(
    aimed,
  );
  const events = [...new Map([...own.events, ...others].map(e => [e.id, e])).values()];
  events.sort((a, b) => b.at - a.at || b.id - a.id);
  return { ...own, events, error: own.error || bosses.find(boss => boss.error)?.error };
}

// Who made a stop. The stop does not say, so this finds the event that does, and draws again if that took a request.
const stoppers = new Map();
function stopper(stop) {
  const key = `${stop.target}@${stop.at}`,
    detail = `${stop.target === "*" ? "team" : stop.target}: ${stop.reason}`;
  const find = events =>
    events.filter(e => e.action === "stop" && e.detail === detail).sort((a, b) => b.id - a.id)[0]?.agent;
  const recent = find(data.events);
  if (recent) return recent;
  if (!stoppers.has(key)) {
    stoppers.set(key, null);
    (async () => {
      for (const name of [...Object.keys(CrewWords.boss), ...data.agents.map(a => a.name)]) {
        const found = find((await fetchHistory("agent", name)).events);
        if (!found) continue;
        stoppers.set(key, found);
        redraw();
        return;
      }
    })().catch(error => {
      stoppers.delete(key);
      console.error(error);
    });
  }
  return stoppers.get(key);
}

// Keeping it live

let page = null,
  lastBody = "",
  drawnAt = 0;
const scrolls = new Map(),
  placed = new WeakMap();
const withKey = key => document.querySelector(`[data-key="${CSS.escape(key)}"]`);

function redraw() {
  if (!data) return;
  drawnAt = Date.now();
  now = data.now;
  range = CrewTime.shown(data);
  tasks = new Map(data.tasks.map(t => [t.id, t]));
  children = new Map();
  for (const t of data.tasks) if (t.parent) children.set(t.parent, [...(children.get(t.parent) || []), t]);

  const { task, agent } = route(),
    focused = document.activeElement,
    key = focused?.dataset?.key;
  document.title = CrewWords.title(data.project, agent || (task && `#${task.id}`));
  fill(
    $("design"),
    data.designs.map(d => h("option", { value: d.name, selected: d.name === page.design && "" }, d.label)),
  );
  page.draw();
  for (const node of document.querySelectorAll("[data-scroll]")) {
    if (placed.get(node) === node.dataset.scroll) continue;
    placed.set(node, node.dataset.scroll);
    const start = [node.hasAttribute("data-end") ? node.scrollWidth : 0, 0];
    [node.scrollLeft, node.scrollTop] = scrolls.get(node.dataset.scroll) || start;
  }
  if (key && document.activeElement !== focused) withKey(key)?.focus({ preventScroll: true });
}

async function poll() {
  try {
    const next = await getJson("/api/state"),
      body = JSON.stringify({ ...next, now: 0 });
    const retry = [...histories.values()].filter(entry => entry.error);
    for (const entry of retry) entry.stamp = null;
    // Ages and the time left must stay right, even when nothing happens.
    const stale = failure || retry.length || Date.now() - drawnAt > page.every * 1000;
    data = next;
    failure = null;
    dispatchEvent(new CustomEvent("crewstate", { detail: next }));
    if (body !== lastBody || stale) {
      lastBody = body;
      redraw();
    }
    page.fresh(`${LABEL.live}, ${clock(Date.now() / 1000)}`);
  } catch (error) {
    console.error(error);
    failure = error.message;
    page.fresh(LABEL.notLive);
    page.offline();
  }
  setTimeout(poll, 2000);
}

function showTip(event) {
  const target = event.target.closest?.("[data-tip]"),
    tip = $("tip");
  tip.textContent = target ? target.dataset.tip : "";
  if (!target) return;
  const box = target.getBoundingClientRect(),
    own = tip.getBoundingClientRect();
  const x = event.type === "focusin" ? box.left : event.clientX,
    above = box.bottom + own.height + 6 > innerHeight;
  tip.style.left = `${Math.max(4, Math.min(x, innerWidth - own.width - 8))}px`;
  tip.style.top = `${above ? Math.max(4, box.top - own.height - 4) : box.bottom + 4}px`;
}

function startBoard(options) {
  page = {
    every: 15,
    narrow: 1000,
    fresh: text => {
      $("fresh").textContent = text;
    },
    ...options,
  };
  $("filter").ariaLabel = LABEL.filter;
  $("design").ariaLabel = LABEL.design;
  page.fresh(CrewWords.loading);
  CrewTheme.mount($("theme"));
  CrewTime.mount(redraw);

  $("filter").addEventListener("input", redraw);
  addEventListener("resize", redraw);
  // What is open is in the address, so it stays open in the next design. Coming back with the back button must not show
  // the design that was picked when leaving.
  $("design").addEventListener("change", event => {
    location.href = `/${event.target.value}${location.hash}`;
  });
  addEventListener("pageshow", () => {
    if (data) $("design").value = page.design;
  });

  // Coming back returns the focus to what had it. Going in moves it to the new heading.
  const lastFocus = new Map(),
    view = () => location.hash || "#board";
  let from = view();
  addEventListener("hashchange", () => {
    if (!data) return;
    lastFocus.set(from, document.activeElement?.dataset?.key);
    if (from === "#board") lastFocus.delete(view()); // Opening from the board is going in, not coming back.
    from = view();
    for (const [key, entry] of histories) if (entry.error) histories.delete(key); // Asked for again if still needed.
    $("tip").textContent = "";
    page.leave?.();
    // A list that was hidden can have lost its position, so all of them get it back.
    for (const node of document.querySelectorAll("[data-scroll]")) placed.delete(node);
    redraw();
    const key = lastFocus.get(from),
      heads = [...document.querySelectorAll("[data-head]")];
    const target = (key && withKey(key)) || heads.find(node => node.checkVisibility());
    target?.focus({ preventScroll: innerWidth > page.narrow });
    page.arrive?.();
  });
  addEventListener("keydown", event => {
    if (event.key !== "Escape" || event.target.matches("input:not([type=radio]), select")) return;
    if (/^#(task|agent)-/.test(location.hash)) location.hash = "board";
  });

  document.addEventListener(
    "scroll",
    ({ target }) => {
      if (target.dataset?.scroll) scrolls.set(target.dataset.scroll, [target.scrollLeft, target.scrollTop]);
    },
    true,
  );
  document.addEventListener("pointermove", showTip);
  document.addEventListener("focusin", event => {
    if (event.target.matches(":focus-visible")) showTip(event);
  });
  document.addEventListener("focusout", () => {
    $("tip").textContent = "";
  });
  poll();
}
