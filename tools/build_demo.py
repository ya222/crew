#!/usr/bin/env python3
"""Builds the live demo: a static site in site/ where all six boards play the run from tools/demo.py.

    python3 tools/build_demo.py                 build everything (needs Chrome for the pictures)
    python3 tools/build_demo.py --keep-images   keep the pictures of the last build, which is faster
    python3 -m http.server -d site              then open http://localhost:8000

Every board page is a copy of the real one from boards/. The few lines that need crew's own server are
exchanged by exact match, and the build stops if one of them is not there. What the site adds:

    replay.json, replay.js   the run, and the code that gives the board's state at any moment of it
    board.js                 answers a board's requests from the replay, and gives it the replay's clock
    NAME/board.html          the board itself
    NAME/index.html          that board in a frame, with the replay bar under it
    index.html               the front page

To get one moment for a picture or a video, see the notes at the top of REPLAY_JS.
"""

import argparse
import functools
import json
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.dont_write_bytecode = True  # Keeps a __pycache__ folder out of tools/.
import demo

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
REPO = "https://github.com/ya222/crew"
POST = "https://claude.dev/blog/safely-scaling-multi-agent-teams-with-fable-5-2/"
URL = "https://ya222.github.io/crew/"  # Previews on other sites need full addresses.
PICTURED = "1:49:30"  # The moment in the pictures: one agent stopped, and reviews waiting, going on and landing.
PICTURED_SMALL = "2:13:00"  # The moment in the picture for other sites.
DARK_LOOKS = {"lineage": "negative"}  # Which dark look a design has in the pictures, if not its first.
RANGE = 3600  # A board shows four hours at first, more than twice as long as the run is old where the demo opens.
CREW = '<span class="crew">crew</span>'  # The name, wherever the front page says it. Set like the command that it is, in the colour of the first line on the map.
CREW_CSS = """.crew { font: 400 1.14em/0 "Nimbus Mono PS", Courier, "Courier New", monospace; letter-spacing: -.08em; color: var(--name, #4d8dff); }"""
SENTENCE = f"Give one agent a goal. Get a whole {CREW}."

DESIGNS = {  # In the order of the picker in crew. What the front page says about each, and its line colour on the map.
    "transit": ("Main is the trunk and every agent is a line. Work goes from its author’s line to a reviewer’s, and from there to main.", 1),
    "classic": ("The most on one page: every agent with its timeline, and a column for each state.", 7),
    "lineage": ("One line from each goal, through its subtasks, to the agent that is working on it and the one that reviews it.", 6),
    "layers": ("Work that can start now is on top. Blocked work lies beneath whatever it waits for.", 3),
    "tower": ("Flight strips move from bay to bay, and planes show who is short of time or has gone quiet.", 4),
    "headquarters": ("Every agent is a pixel-art character with a task in hand, next to a tree of all the work.", 8),
}

# Exchanges that a static site needs, as (text in the file, its replacement). First those for every page.
SWAPS = [
    # The script goes first in the page, so that it is there before the board asks for anything.
    ('<meta charset="utf-8" />', '<meta charset="utf-8" />\n<script src="../replay.js"></script>\n<script src="../board.js"></script>'),
    *((f'<script src="/{name}.js"', f'<script src="../{name}.js"') for name in ("theme", "words", "time", "common", "sound")),
]
COMMON_SWAPS = [
    # Boards ask for news every two seconds. The replay runs faster than real time, so they ask more often.
    ("setTimeout(poll, 2000)", "crewDemo.next(poll)"),
    # Every board has its own folder, and the picker must change the page around the frame.
    ("location.href = `/${event.target.value}${location.hash}`", "top.location.href = `../${event.target.value}/${location.hash}`"),
]

HEARD = "crew-sound-heard"  # Where sound.js writes down what was played, which board.js has to clear.

REPLAY_JS = r"""
"use strict";
// The run from tools/demo.py as a function of time. The same moment always gives the same state.
//
//   const run = await Replay.load("replay.json");
//   run.state(7110)                     what /api/state answers 7,110 seconds into the run
//   run.history("agent", "ada", 7110)   what /api/history?agent=ada answers then
//   run.moments, run.length             the key moments and the length of the run, in seconds
//
// To film or photograph one board without the bar around it, open its board.html:
//
//   transit/board.html?at=1:58:30            stands still at 1 h 58 min 30 s
//   transit/board.html?at=1:58:30&speed=30   plays from there, 30 times as fast as real time
//   transit/board.html?at=1:58:30&range=3600 shows only the last hour, as if someone had pressed "1 hour"
//   transit/board.html?at=1:58:30&look=black shows one look of the board, by its name in theme.js
//   await crewDemo.show(7110)                in that page: goes to a moment and waits until it is drawn
//
// The run starts at 09:00 in the time zone of whoever looks at it.

class Replay {
  static async load(address) {
    const response = await fetch(address);
    if (!response.ok) throw new Error(`HTTP ${response.status} for ${address}`);
    return new Replay(await response.json());
  }
  static seconds(text) {
    const parts = String(text).split(":").map(Number);
    if (parts.some(Number.isNaN)) throw new Error(`not a time: ${text}`);
    return parts.length === 1 ? parts[0] : parts[0] * 3600 + parts[1] * 60 + (parts[2] || 0);
  }

  constructor(data) {
    this.shift = new Date(data.start * 1000).getTimezoneOffset() * 60;
    this.start = data.start + this.shift;
    Object.assign(this, { length: data.length, open: data.open, moments: data.moments, base: data.base, steps: data.steps });
    this.rewind();
  }
  rewind() {
    this.done = 0;
    this.stops = [];
    this.tables = Object.fromEntries(["tasks", "claims", "events", "agents", "announcements", "notes", "landed"].map(name => [name, new Map()]));
  }
  // Goes to the last step at or before a moment. Each step holds only what changed.
  go(at) {
    if (this.done && this.steps[this.done - 1][0] > at) this.rewind();
    for (; this.done < this.steps.length && this.steps[this.done][0] <= at; this.done++) {
      for (const [name, rows] of Object.entries(this.steps[this.done][1])) {
        if (name === "lease") { this.lease = rows; continue; }
        if (name === "stops") { this.stops = rows.map(row => this.local(row)); continue; }
        const table = this.tables[name];
        for (const [key, fields] of Object.entries(rows)) table.set(key, { ...table.get(key), ...this.local(fields) });
      }
    }
  }
  local(fields) {
    const moved = { ...fields };
    for (const name of ["at", "start", "end", "since", "lease_until", "created_at", "joined_at", "seen_at"]) if (moved[name]) moved[name] += this.shift;
    return moved;
  }
  state(at) {
    this.go(at);
    const rows = name => [...this.tables[name].values()], newest = name => rows(name).reverse();
    return {
      ...this.base, lease: this.lease, now: this.start + Math.floor(at), tasks: rows("tasks"), claims: rows("claims"), events: rows("events").slice(-300), stops: this.stops,
      agents: rows("agents").sort((a, b) => a.order - b.order).map(({ order, ...agent }) => agent),
      announcements: newest("announcements"), notes: newest("notes"), landed: newest("landed"),
    };
  }
  history(kind, value, at) {
    this.go(at);
    const own = name => [...this.tables[name].values()].filter(row => String(row[kind]) === value).reverse();
    return { events: own("events"), notes: own("notes") };
  }
}

// The clock of the replay. It fires "change" when someone plays, pauses, moves or changes the speed.
class Player extends EventTarget {
  constructor(run, { at, speed, playing }) {
    super();
    Object.assign(this, { run, speed, playing, from: at, since: performance.now() });
  }
  get at() { return this.playing ? Math.min(this.run.length, this.from + (performance.now() - this.since) / 1000 * this.speed) : this.from; }
  get over() { return this.at >= this.run.length; }
  set(change) {
    const at = Math.max(0, Math.min(this.run.length, change.at ?? this.at));
    Object.assign(this, { from: at, since: performance.now() }, change.speed && { speed: change.speed }, change.playing !== undefined && { playing: change.playing });
    this.dispatchEvent(new CustomEvent("change", { detail: { moved: change.at !== undefined } }));
  }
}
"""

BOARD_JS = r"""
"use strict";
// Stands in for `crew board`: answers the page's requests from the replay, and gives it the replay's clock.
const crewDemo = (() => {
  const query = new URLSearchParams(location.search), speed = Number(query.get("speed") || 0);
  // With the bar around it, the bar has the clock.
  const ready = query.has("bar") ? parent.crewPlayer
    : Replay.load("../replay.json").then(run => new Player(run, { at: query.has("at") ? Replay.seconds(query.get("at")) : run.open, speed: speed || 30, playing: speed > 0 }));
  // This script runs before theme.js, which then finds the look as if someone had chosen it.
  if (query.has("look")) localStorage.setItem(`crew-theme-${location.pathname.split("/").at(-2)}`, query.get("look"));
  // In the same way time.js finds how much time to show. With the bar around it, what a visitor chose earlier wins.
  if (query.has("range") && !(query.has("bar") && localStorage.getItem("crew-time"))) localStorage.setItem("crew-time", query.get("range"));
  let player = null, timer = 0, ask = null, again = false, moved = false, shown = [];

  ready.then(found => {
    player = found;
    player.addEventListener("change", event => { moved ||= event.detail.moved; hurry(); });
  });

  const load = self.fetch.bind(self);
  self.fetch = async path => {
    const url = new URL(path, "http://crew");
    if (!url.pathname.startsWith("/api/")) return load(path);  // The recordings of the sounds are ordinary files.
    await ready;
    const [query] = url.searchParams, at = player.at;
    const answer = url.pathname === "/api/state" ? player.run.state(at) : url.pathname === "/api/history" ? player.run.history(...query, at) : null;
    if (!answer) throw new Error(`the demo has no answer for ${path}`);
    return new Response(JSON.stringify(answer), { headers: { "Content-Type": "application/json" } });
  };

  const RealDate = Date, now = () => player ? (player.run.start + player.at) * 1000 : RealDate.now();
  self.Date = class Date extends RealDate {
    constructor(...parts) { if (parts.length) super(...parts); else super(now()); }
    static now() { return now(); }
  };

  // The board calls this after each answer, to be woken for the next one. Every 15 seconds of the run is often
  // enough for smooth movement, and close enough together that the sounds count it as one stretch of time.
  function next(poll) {
    ask = poll;
    clearTimeout(timer);
    if (!again) { const done = shown; shown = []; requestAnimationFrame(() => requestAnimationFrame(() => done.forEach(tell => tell()))); }
    timer = setTimeout(go, again ? 0 : player?.playing ? Math.max(100, Math.min(2000, 15000 / player.speed)) : 2000);
    again = false;
  }
  function go() { timer = 0; ask(); }
  function hurry() {
    if (!timer) { again = true; return; }
    clearTimeout(timer);
    timer = setTimeout(go, 0);
  }

  // The sounds take a gap of more than 20 seconds for a computer that slept, and leave most of it out. Here it only
  // means a slow computer or a fast replay, so they get the moments in between too. After a jump, what happened in
  // between is not news. To the sounds it is then a new board, so they stay silent.
  let heard = null;
  addEventListener("crewstate", event => {
    const now = event.detail.now - player.run.start;
    if (heard !== null && typeof CrewSound !== "undefined") {
      if (moved) CrewSound.update({ ...event.detail, project: "" });
      else for (heard += 15; heard < now; heard += 15) CrewSound.update(player.run.state(heard));
    }
    heard = now;
    moved = false;
  });
  // Tabs of a real board take turns, so that each thing is heard once and never again. Here every tab has a run of
  // its own, and the same thing happens each time someone plays it.
  addEventListener("crewstate", () => localStorage.removeItem("{{heard}}"));
  Object.defineProperty(navigator, "locks", { value: { request: async (name, ...rest) => rest.at(-1)({ name }) } });

  return { next, ready, show: at => new Promise(resolve => { shown.push(resolve); ready.then(() => player.set({ at, playing: false })); }) };
})();
"""

HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{title}}</title>
<meta name="description" content="{{description}}">
<link rel="canonical" href="{{address}}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="crew">
<meta property="og:title" content="{{title}}">
<meta property="og:description" content="{{description}}">
<meta property="og:url" content="{{address}}">
<meta property="og:image" content="{{url}}images/social.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="The transit map board of crew: agents as coloured lines, whose work goes to a reviewer’s line and from there to main.">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='6' fill='%2314172b'/%3E%3Ccircle cx='16' cy='16' r='8' fill='none' stroke='white' stroke-width='4'/%3E%3Cpath d='M4 16H28' stroke='white' stroke-width='4.5'/%3E%3C/svg%3E">
"""

LOGO = ('<svg class="logo" viewBox="0 0 26 26" aria-hidden="true"><circle cx="13" cy="13" r="9.5" fill="none" stroke="currentColor"'
        ' stroke-width="4.5"/><path d="M0 13H26" stroke="currentColor" stroke-width="5"/></svg>')

PLAYER_HTML = HEAD + r"""<style>
/* The frame and the bar belong to the demo, not to crew, so they look like the case around a screen. */
:root { color-scheme: dark; --case: #0a0a0a; --key: #1f1f1f; --edge: #3d3d3d; --text: #f4f4f4; --soft: #a8a8a8; --lit: #ffcf33; }
* { box-sizing: border-box; }
html, body { height: 100%; }
body { margin: 0; background: var(--case); color: var(--text); font: 12.5px/1.3 ui-monospace, "Ubuntu Sans Mono", "SF Mono", Menlo, Consolas, monospace; display: flex; flex-direction: column; overflow: hidden; }
a { color: inherit; }
:focus-visible { outline: 2px solid var(--lit); outline-offset: 2px; border-radius: 3px; }
#stage { flex: 1; min-height: 0; }
/* Without its own color-scheme, the board would take this page's dark one instead of the visitor's. */
#stage iframe { color-scheme: light dark; display: block; width: 100%; height: 100%; border: 0; border-radius: 0 0 9px 9px; background: #0a0a0a; }
#bar { flex: none; height: 54px; padding: 0 14px; display: flex; align-items: center; gap: 14px; }
#bar > a { text-decoration: none; white-space: nowrap; } #bar > a:hover { text-decoration: underline; text-underline-offset: 3px; }
#home { font-weight: 700; } #home span { font-weight: 400; color: var(--soft); }
#play { flex: none; width: 34px; height: 34px; border: 0; border-radius: 50%; background: var(--lit); color: #0a0a0a; cursor: pointer; padding: 0; display: grid; place-items: center; }
#play:hover { background: #ffe07a; } #play svg { width: 16px; height: 16px; fill: currentColor; }
#time { flex: none; width: 118px; white-space: nowrap; } #time b { font-size: 15px; font-variant-numeric: tabular-nums; } #time span { color: var(--soft); }
#track { flex: 1; min-width: 120px; position: relative; height: 40px; --r: 7px; }
#at { appearance: none; position: absolute; left: 0; top: 2px; width: 100%; height: 18px; margin: 0; background: none; cursor: pointer; }
#at::-webkit-slider-runnable-track { height: 4px; border-radius: 2px; background: linear-gradient(90deg, var(--lit) var(--part, 0%), var(--edge) var(--part, 0%)); }
#at::-moz-range-track { height: 4px; border-radius: 2px; background: linear-gradient(90deg, var(--lit) var(--part, 0%), var(--edge) var(--part, 0%)); }
#at::-webkit-slider-thumb { appearance: none; width: 14px; height: 14px; margin-top: -5px; border-radius: 50%; background: var(--text); border: 0; box-shadow: 0 0 0 3px var(--case); }
#at::-moz-range-thumb { width: 14px; height: 14px; border-radius: 50%; background: var(--text); border: 0; box-shadow: 0 0 0 3px var(--case); }
#moments { list-style: none; margin: 0; padding: 0; position: absolute; left: var(--r); right: var(--r); top: 0; height: 100%; pointer-events: none; }
#moments li { position: absolute; top: 16px; }
#moments button { pointer-events: auto; font: inherit; font-size: 11px; color: var(--soft); background: none; border: 0; padding: 7px 4px 1px 0; margin-left: -1px; cursor: pointer; white-space: nowrap; text-align: left; position: relative; min-width: 10px; height: 23px; }
#moments button::before { content: ""; position: absolute; left: 0; top: 0; width: 2px; height: 7px; background: var(--soft); }
#moments .end button { padding: 7px 0 1px 4px; } #moments .end { right: 0; } #moments .end button::before { left: auto; right: 0; }
#moments .bare button { color: transparent; width: 10px; overflow: hidden; padding-right: 0; }
#moments .past button::before { background: var(--lit); } #moments button:hover, #moments .on button { color: var(--text); } #moments .bare button { color: transparent; }
#moments button:hover::before, #moments .on button::before { background: var(--text); height: 9px; }
#about { position: absolute; bottom: 47px; width: max-content; max-width: 330px; padding: 8px 11px; border-radius: 6px; background: var(--case); border: 1px solid var(--edge); box-shadow: 0 6px 22px #0007; pointer-events: none; opacity: 0; transition: opacity .2s; }
#about.on { opacity: 1; } #about b { display: block; color: var(--lit); } #about time { color: var(--soft); font-weight: 400; }
#speed { font: inherit; color: var(--text); background: var(--key); border: 1px solid var(--edge); border-radius: 5px; padding: 6px 4px; cursor: pointer; flex: none; } #speed:hover { border-color: var(--soft); }
#small { display: none; }
@media (max-width: 1100px) { #home span { display: none; } #time span { display: none; } #time { width: auto; } #moments li:not(.end) button { color: transparent; width: 10px; overflow: hidden; padding-right: 0; } #moments .end { visibility: hidden; } #moments li.on button, #moments li:not(.end) button:hover { color: transparent; } }
@media (prefers-reduced-motion: reduce) { #about { transition: none; } }
/* Narrower than a board can be */
@media (max-width: 699px) {
  html, body { height: auto; } body { overflow: auto; display: block; font: 16px/1.5 "Helvetica Neue", Helvetica, "Nimbus Sans", Arial, sans-serif; }
  #stage, #bar { display: none; }
  #small { display: block; padding: 20px 18px 40px; } #small h1 { font-size: 34px; line-height: 1.05; letter-spacing: -.03em; margin: 26px 0 10px; } #small p { margin: 0 0 16px; color: #cccccc; }
  #small .picture { overflow: auto hidden; margin: 0 -18px 6px; } #small img { display: block; height: 62vh; width: auto; max-width: none; }
  #small ul { list-style: none; margin: 0 0 24px; padding: 0; } #small li a { display: block; padding: 11px 0; border-top: 1px solid var(--edge); font-weight: 700; } #small li:last-child a { border-bottom: 1px solid var(--edge); }
  #small .back { font-weight: 700; }
}
</style>
</head>
<body>
<main id="stage"></main>
<footer id="bar" aria-label="Replay">
  <a id="home" href="../">crew <span>live demo</span></a>
  <button id="play" type="button"></button>
  <div id="time"><b></b> <span></span></div>
  <div id="track"><input id="at" type="range" min="0" step="60" value="0" aria-label="Position in the run"><ol id="moments" aria-label="Key moments"></ol><div id="about"></div></div>
  <select id="speed" aria-label="Speed" title="How much faster than real time">
    <option value="10">10× speed</option><option value="30">30× speed</option><option value="60">60× speed</option><option value="120">120× speed</option>
  </select>
  <a href="{{repo}}">GitHub</a>
</footer>
<section id="small">
  <a class="back" href="../">crew live demo</a>
  <h1>{{label}} needs more room</h1>
  <p>The boards are made for screens at least 700 pixels wide. Open this page on a computer or tablet, or turn your phone sideways. Meanwhile, here is a picture. You can scroll it.</p>
  <div class="picture" tabindex="0" role="region" aria-label="Picture of the board"><picture><source media="(prefers-color-scheme: dark)" srcset="../images/{{name}}-dark.webp"><img src="../images/{{name}}-light.webp" width="1600" height="1000" loading="lazy" alt="{{about}}"></picture></div>
  <p>{{about}}</p>
  <ul>{{others}}</ul>
  <a class="back" href="{{repo}}">See the code on GitHub</a>
</section>
<script src="../replay.js"></script>
<script>
"use strict";
const $ = id => document.getElementById(id), STORE = "crew-demo", wide = matchMedia("(min-width: 700px)");
const ICONS = { play: "M3 1.5v13l11.5-6.5z", pause: "M2.5 1.5h4v13h-4zM9.5 1.5h4v13h-4z", again: "M8 2.2V0L3.6 3.4 8 6.8V4.4a4.3 4.3 0 1 1-4.3 4.3H1.5A6.5 6.5 0 1 0 8 2.2z" };
const elapsed = s => `${Math.floor(s / 3600)}h ${String(Math.floor(s / 60) % 60).padStart(2, "0")}m`;
let player = null, frame = null, passed = null, hiding = 0, dragging = false, held = false;

// The frame reads this. Going to another design keeps the place, the speed, and whether it plays.
var crewPlayer = Replay.load("../replay.json").then(run => {
  const saved = JSON.parse(sessionStorage.getItem(STORE) || "{}"), asked = new URLSearchParams(location.search).get("at");
  return player = new Player(run, { at: asked ? Replay.seconds(asked) : saved.at ?? run.open, speed: saved.speed ?? 30, playing: saved.playing ?? true });
});
const save = () => player && sessionStorage.setItem(STORE, JSON.stringify({ at: player.at, speed: player.speed, playing: player.playing }));

// The board, and the task or agent open in it, which is also in this page's address.
function mount() {
  if (frame || !wide.matches) return;
  frame = document.createElement("iframe");
  frame.title = "{{label}} board";
  frame.allow = "autoplay";
  frame.src = `board.html?bar&range={{range}}${location.hash}`;
  frame.addEventListener("load", () => {
    const board = frame.contentWindow, copy = () => { if (location.hash !== board.location.hash) history.replaceState(history.state, "", location.pathname + board.location.hash); };
    board.addEventListener("hashchange", copy);
    copy();
  });
  $("stage").append(frame);
}
addEventListener("hashchange", () => { const board = frame?.contentWindow; if (board && board.location.hash !== location.hash) board.location.replace(`board.html${board.location.search}${location.hash || "#board"}`); });

function drawButton() {
  const [icon, label] = player.over ? ["again", "Play from the start"] : player.playing ? ["pause", "Pause"] : ["play", "Play"];
  if ($("play").title === label) return;
  $("play").innerHTML = `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="${ICONS[icon]}"/></svg>`;
  $("play").title = label;
  $("play").setAttribute("aria-label", label);
}
function draw() {
  const at = player.at, { run } = player, clock = new Date((run.start + at) * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  $("time").firstChild.textContent = clock;
  $("time").lastChild.textContent = `${elapsed(at)} in`;
  if (!dragging) $("at").value = at;
  $("at").setAttribute("aria-valuetext", `${elapsed(at)} in`);
  $("at").style.setProperty("--part", `${at / run.length * 100}%`);
  drawButton();
  const last = run.moments.findLastIndex(m => m.at <= at);
  for (const [i, item] of [...$("moments").children].entries()) { item.classList.toggle("past", i <= last); item.classList.toggle("on", i === last); }
  // The note under a moment shows by itself when the replay gets there.
  if (passed !== null && last === passed + 1 && player.playing) { tell(last); hiding = setTimeout(hush, 7000); }
  passed = last;
}
function tell(i) {
  clearTimeout(hiding);
  const moment = player.run.moments[i], box = $("about"), name = document.createElement("b"), time = document.createElement("time"), room = $("track").clientWidth;
  time.textContent = `, ${elapsed(moment.at)} in`;
  name.append(moment.name, time);
  box.replaceChildren(name, moment.about);
  box.classList.add("on");
  box.style.left = `${Math.max(-60, Math.min(moment.at / player.run.length * room - 40, room - box.offsetWidth))}px`;
}
const hush = () => $("about").classList.remove("on");

function drawMoments() {
  const { run } = player;
  $("moments").replaceChildren(...run.moments.map((moment, i) => {
    const item = document.createElement("li"), button = document.createElement("button");
    if (i === run.moments.length - 1) item.className = "end"; else item.style.left = `${moment.at / run.length * 100}%`;
    button.type = "button";
    button.textContent = moment.name;
    button.setAttribute("aria-label", `Go to: ${moment.name}, ${elapsed(moment.at)} in. ${moment.about}`);
    // Playing starts a little before, so that you see it happen.
    button.addEventListener("click", () => { player.set({ at: moment.at - (player.playing ? 2.5 * player.speed : 0) }); passed = null; draw(); hush(); });
    for (const type of ["pointerenter", "focus"]) button.addEventListener(type, () => tell(i));
    for (const type of ["pointerleave", "blur"]) button.addEventListener(type, hush);
    item.append(button);
    return item;
  }));
  fit();
}
// Names the moments that have room. The others show their name when pointed at.
function fit() {
  const items = [...$("moments").children], end = items.at(-1);
  if (!end) return;
  items.forEach(item => item.classList.remove("bare"));
  let free = 0;
  const limit = end.offsetLeft, starts = items.map(item => item.offsetLeft), widths = items.map(item => item.offsetWidth);
  items.slice(0, -1).forEach((item, i) => {
    if (starts[i] < free || starts[i] + widths[i] > limit) item.classList.add("bare"); else free = starts[i] + widths[i] + 4;
  });
}

const toggle = () => player.set(player.over ? { at: 0, playing: true } : { playing: !player.playing });
$("play").addEventListener("click", () => { toggle(); passed = null; draw(); });
$("at").addEventListener("input", () => { passed = null; hush(); player.set({ at: Number($("at").value) }); draw(); });
$("at").addEventListener("pointerdown", () => { dragging = true; });
addEventListener("pointerup", () => { dragging = false; });
$("speed").addEventListener("change", () => player.set({ speed: Number($("speed").value) }));
addEventListener("keydown", event => { if (event.key === " " && event.target === document.body && player) { event.preventDefault(); toggle(); draw(); } });
// Nobody is watching a hidden tab, so the run waits.
document.addEventListener("visibilitychange", () => {
  if (!player) return;
  if (document.hidden && player.playing) { held = true; player.set({ playing: false }); }
  else if (!document.hidden && held) { held = false; player.set({ playing: true }); }
});
// Coming back with the back button continues from where the other design was.
addEventListener("pageshow", event => { if (event.persisted && player) { const { at, speed, playing } = JSON.parse(sessionStorage.getItem(STORE)); held = false; passed = null; player.set({ at, speed, playing }); $("speed").value = speed; } });
addEventListener("resize", () => player && fit());
wide.addEventListener("change", mount);

mount();
crewPlayer.then(() => {
  $("at").max = player.run.length;
  $("speed").value = player.speed;
  drawMoments();
  draw();
  setInterval(() => { if (wide.matches && !document.hidden) { draw(); save(); } }, 200);
});
</script>
</body>
</html>
"""

HOME_HTML = HEAD + r"""<style>
/* The page is a line on the map: main runs down the side, installing is the first station, and every design is one after it.
   Colours, type and shapes come from boards/transit.html. */
:root {
  color-scheme: light;
  --ground: #ffffff; --zone: #eff1f6; --rule: #d5dae5; --ink: #14172b; --ink-2: #565c74; --sign: #14172b; --on-sign: #ffffff; --sign-2: #b9bfd6; --alarm: #cf1020;
  --l1: #1c63e6; --l2: #dcae00; --l3: #c93388; --l4: #2fa9df; --l5: #6e3410; --l6: #08854a; --l7: #5a1f8f; --l8: #e06a00;
  --t1: #fff; --t2: #14172b; --t3: #fff; --t4: #14172b; --t5: #fff; --t6: #fff; --t7: #fff; --t8: #14172b;
  --side: clamp(18px, 4.4vw, 72px);
}
@media (prefers-color-scheme: dark) {
  :root {
    color-scheme: dark;
    --ground: #000000; --zone: #131313; --rule: #2e2e2e; --ink: #ffffff; --ink-2: #a3a3a3; --sign: #1a1a1a; --sign-2: #b0b0b0; --alarm: #ff3b30;
    --l1: #1f69f5; --l2: #f2c200; --l3: #d0388e; --l4: #2fa9df; --l5: #a8562a; --l6: #08854a; --l7: #8848be; --l8: #f07400;
    --t2: #000000; --t4: #000000; --t8: #000000;
  }
  :root header { background: var(--ground); box-shadow: inset 0 3px var(--ink), inset 0 -1px var(--rule); }
}
* { box-sizing: border-box; }
html { background: var(--ground); scroll-behavior: smooth; }
body { margin: 0; background: var(--ground); color: var(--ink); font: 18px/1.45 "Helvetica Neue", Helvetica, "Nimbus Sans", Arial, sans-serif; overflow-x: hidden; }
a { color: inherit; } h1, h2, h3, p, ol, figure { margin: 0; } h1, h2, h3 { text-wrap: balance; }
:focus-visible { outline: 3px solid var(--ink); outline-offset: 3px; border-radius: 3px; }
code, pre { font-family: "Ubuntu Sans Mono", ui-monospace, "SF Mono", Menlo, Consolas, monospace; }
.soft { color: var(--ink-2); }
{{crew_css}}
@media (prefers-color-scheme: light) { main { --name: var(--l1); } }

header { background: var(--sign); color: var(--on-sign); display: flex; align-items: center; gap: 6px 26px; padding: 13px var(--side); }
header a { text-decoration: none; } header a:hover { text-decoration: underline; text-underline-offset: 4px; } header :focus-visible { outline-color: var(--on-sign); }
.brand { display: flex; align-items: center; gap: 10px; font-size: 25px; font-weight: 700; letter-spacing: -.02em; line-height: 1; margin-right: auto; } .logo { width: 30px; height: 30px; } .brand .crew { line-height: 1; margin-top: 5px; }
header nav { display: flex; gap: 26px; font-size: 16px; }

.intro { padding: clamp(34px, 5.4vw, 84px) var(--side) clamp(28px, 3.2vw, 48px); }
h1 { font-size: clamp(43px, 6.35vw, 124px); line-height: .96; letter-spacing: -.05em; font-weight: 700; max-width: 20em; }
.lead { margin-top: clamp(22px, 2.6vw, 38px); }
.lead p { font-size: clamp(18px, 1.5vw, 23px); line-height: 1.4; max-width: 35em; text-wrap: pretty; }
/* A button is a train. Its nose points where it goes. */
.train { display: inline-block; background: var(--l, var(--l1)); color: var(--t, var(--t1)); font-weight: 700; text-decoration: none; letter-spacing: -.01em; white-space: nowrap; position: relative;
  font-size: var(--size, 22px); line-height: 1; padding: .62em 2.2em .68em .8em; border-radius: .2em 1.5em .3em .2em / .2em 1.7em .3em .2em; }
.train::after { content: ""; position: absolute; right: .36em; top: .36em; width: .82em; height: .72em; border-radius: .1em .85em .12em .12em / .1em .75em .12em .12em; background: currentColor; opacity: .9; transition: transform .2s; }
.actions { display: flex; flex-wrap: wrap; align-items: center; gap: 14px 18px; margin-top: clamp(22px, 2.2vw, 32px); } .small { display: none; }
a.train:hover { box-shadow: 0 0 0 3px var(--ground), 0 0 0 6px var(--l, var(--l1)); }

/* The map at the top is drawn from the same run that the boards play. */
#map { position: relative; height: var(--high, 470px); overflow: hidden; border-block: 1px solid var(--rule); background: var(--ground); }
#past { position: absolute; left: 0; top: 0; height: 100%; width: var(--now); overflow: hidden; } #past svg { position: absolute; left: 0; top: 0; will-change: transform; }
#map .trunk { position: absolute; left: 0; right: 0; height: 14px; background: var(--ink); }
#map .edge { position: absolute; left: var(--now); top: 0; bottom: 0; width: 2px; background: var(--ink); }
#map svg .z { fill: var(--zone); } #map svg text { font-size: 12px; fill: var(--ink); } #map svg .ax { fill: var(--ink-2); } #map svg .n { font-weight: 700; }
#map svg .case { stroke: var(--ground); } #map svg .rail { stroke: var(--l); } #map svg .core { stroke: var(--ground); } #map svg path { fill: none; }
#map svg .label { stroke: var(--ground); stroke-width: 4px; paint-order: stroke; stroke-linejoin: round; }
#map svg .idle { stroke: var(--l); stroke-width: 1.5; opacity: .45; } #map svg .stop { fill: var(--ground); stroke: var(--l); stroke-width: 3; }
#map svg .station { fill: var(--ground); stroke: var(--ink); stroke-width: 3; } #map svg .rim { stroke: var(--ink); } #map svg .over { stroke: var(--l); stroke-width: 3; } #map svg .over.wait { stroke-dasharray: 3 3; } #map svg .arrow { fill: var(--l); stroke: var(--ground); stroke-width: 1.5; paint-order: stroke; }
#map svg .cross { stroke: var(--alarm); stroke-width: 3.5; } #map svg .crossbg { fill: var(--ground); } #map svg .end { fill: var(--l); }
.seat { position: absolute; left: calc(var(--now) + 2px); right: 0; display: flex; align-items: center; gap: 14px; height: 26px; white-space: nowrap; font-size: 15px; }
.seat .train { --size: 15px; width: 112px; padding: 4px 0 5px 8px; border: 2.5px solid var(--l); border-radius: 3px; flex: none; } .seat .train::after { display: none; }
.seat.busy .train { border-radius: 3px 20px 5px 3px / 3px 22px 5px 3px; } .seat.busy .train::after { display: block; right: 4px; top: 4px; width: 11px; height: 10px; border-radius: 1px 11px 2px 2px / 1px 10px 2px 2px; }
.seat.cored .train { background: var(--ground); color: var(--ink); } .seat.cored .train::after { background: var(--l); }
.seat.desk .train { background: var(--ground); color: var(--ink); border: 3px double var(--ink); } .seat.desk .train::after { background: var(--l); } .seat.desk.boss .train { background: var(--ink); color: var(--ground); border-color: var(--ink); }
.seat.lost .train { border-style: dashed; } .seat .what { overflow: hidden; text-overflow: ellipsis; padding-right: 18px; } .seat.quiet .what { color: var(--ink-2); } .seat.halt .what { color: var(--alarm); font-weight: 700; }
.seat.group { padding-left: 10px; font-weight: 700; } .seat.main { font-weight: 700; } .seat.main span:first-child { background: var(--ink); color: var(--ground); width: 112px; padding: 5px 0 6px 10px; border-radius: 3px; line-height: 1; font-size: 18px; flex: none; }
#pause { position: absolute; right: 14px; bottom: 12px; font: inherit; font-size: 14px; font-weight: 700; color: var(--on-sign); background: var(--sign); border: 0; border-radius: 3px; padding: 6px 11px; cursor: pointer; }
#map noscript img { width: 100%; height: 100%; object-fit: cover; object-position: left top; }

.terms { padding: clamp(40px, 5vw, 78px) var(--side) 0; } .terms p { font-size: clamp(18px, 1.5vw, 23px); line-height: 1.4; max-width: 46em; text-wrap: pretty; }
.key { padding: clamp(40px, 5vw, 78px) var(--side) clamp(44px, 6vw, 96px); }
h2 { font-size: clamp(34px, 4.6vw, 76px); line-height: 1; letter-spacing: -.045em; }
.key ul { list-style: none; margin: clamp(24px, 3vw, 44px) 0 0; padding: 0; display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 38px clamp(24px, 3vw, 52px); }
.key svg { display: block; width: 100%; height: 48px; margin-bottom: 12px; } .key h3 { font-size: 23px; letter-spacing: -.02em; line-height: 1.2; margin-bottom: 3px; } .key p { color: var(--ink-2); max-width: 25em; }
.key svg path { fill: none; stroke: var(--l); stroke-width: 10; } .key svg .m { stroke: var(--ink); stroke-width: 13; } .key svg circle { fill: var(--ground); stroke: var(--l); stroke-width: 4; } .key svg .s { stroke: var(--ink); } .key svg .x { stroke: var(--alarm); stroke-width: 6; } .key svg .h { fill: var(--alarm); stroke: none; } .key svg .hb { stroke: var(--ground); stroke-width: 5; } .key svg .g { stroke: var(--ground); stroke-width: 5; } .key svg .thin { stroke-width: 6; } .key svg .later { opacity: .35; } .key svg .r { stroke: var(--ink); stroke-width: 16; } .key svg .t { stroke-width: 4; } .key svg .t.w { stroke-dasharray: 4 4; } .key svg .a { fill: var(--l); stroke: none; }

/* Main, going down */
.line { position: relative; padding: 0 var(--side) 0 calc(var(--side) + clamp(46px, 7vw, 116px)); }
.line::before { content: ""; position: absolute; left: var(--side); top: 0; bottom: 0; width: 14px; background: var(--ink); }
.line.first::before { border-radius: 3px 3px 0 0; }
.line > h2, .stop h2 { position: relative; }
.line .top { padding: 6px 0 clamp(26px, 3.4vw, 54px); } .line .top p { margin-top: 14px; max-width: 34em; font-size: clamp(18px, 1.5vw, 22px); color: var(--ink-2); }
.stop { position: relative; padding-bottom: clamp(46px, 6vw, 104px); }
.stop::before { content: ""; position: absolute; left: calc(-1 * clamp(46px, 7vw, 116px) - 8px); top: 7px; width: 30px; height: 30px; border-radius: 50%; border: 5px solid var(--ink); background: var(--ground); z-index: 1; }
/* The branch from the station to its board */
.stop > i { position: absolute; left: calc(-1 * clamp(46px, 7vw, 116px) + 21px); width: calc(clamp(46px, 7vw, 116px) - 21px); top: 17px; height: 10px; background: var(--l); }
.stop.core > i { background: linear-gradient(var(--l) 3px, var(--ground) 3px 7px, var(--l) 7px); }
.stop .name { display: flex; flex-wrap: wrap; align-items: center; gap: 14px 26px; margin-bottom: 18px; } .stop .name .train { --size: clamp(23px, 2.1vw, 34px); padding: .28em 1.7em .36em .5em; } .stop .name p { flex: 1 1 18em; max-width: 42em; line-height: 1.35; text-wrap: balance; }
.shot { display: block; border: 1px solid var(--rule); border-radius: 6px; overflow: hidden; position: relative; background: var(--zone); } .shot img { display: block; width: 100%; height: auto; }
.shot:hover { box-shadow: 0 0 0 5px var(--l); border-color: transparent; }
.shot span { position: absolute; right: 0; bottom: 0; background: var(--sign); color: var(--on-sign); font-weight: 700; font-size: 16px; padding: 9px 16px 10px; border-radius: 6px 0 0 0; }
.note { font-size: 16px; color: var(--ink-2); margin-top: 16px; display: none; }

.first .stop::before { top: calc(clamp(34px, 4.6vw, 76px) / 2 - 15px); }
.last { padding-bottom: 50px; } .last::before { bottom: 40px; } .last::after { content: ""; position: absolute; left: calc(var(--side) - 22px); bottom: 40px; width: 58px; height: 16px; border-radius: 3px; background: var(--ink); }
.first ol { list-style: none; counter-reset: n; padding: 0; margin-top: clamp(24px, 3vw, 44px); display: grid; grid-template-columns: minmax(0, 1fr); gap: 34px; max-width: 900px; } .first li { counter-increment: n; } .first li > p { margin-bottom: 10px; } .first li > p b::before { content: counter(n) ". "; }
pre { margin: 0; background: var(--sign); color: var(--on-sign); padding: 16px 20px 17px; border-radius: 5px; font-size: clamp(13.5px, 1.2vw, 17px); line-height: 1.6; overflow-x: auto; } .say { white-space: pre-wrap; }
.needs { margin-top: 14px; font-size: clamp(18px, 1.5vw, 22px); color: var(--ink-2); max-width: 36em; }
footer { border-top: 1px solid var(--rule); padding: 26px var(--side) 44px; color: var(--ink-2); font-size: 16px; display: flex; flex-wrap: wrap; gap: 10px 44px; } footer p { max-width: 46em; flex: 1 1 24em; } footer nav { display: flex; gap: 24px; }

@media (max-width: 1100px) { .key ul { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 699px) {
  body { font-size: 17px; } header nav { gap: 17px; font-size: 15px; } header .wide { display: none; } .brand { font-size: 22px; } .logo { width: 26px; height: 26px; }
  .key ul { grid-template-columns: minmax(0, 1fr); gap: 28px; }
  .seat .train, .seat.main span:first-child { width: 92px; } .seat .what { display: none; } #pause { font-size: 13px; padding: 5px 9px; right: auto; left: 12px; }
  .large { display: none; } .train.small { display: inline-block; } .small { display: inline; } .note { display: block; } .line { padding-left: calc(var(--side) + 36px); } .stop::before { left: -44px; width: 28px; height: 28px; } .stop > i { left: -16px; width: 16px; } .last::after { left: calc(var(--side) - 16px); width: 46px; height: 14px; }
  .shot { aspect-ratio: 5 / 4; } .shot img { width: 215%; max-width: none; } .stop .name { gap: 10px; } .stop .name p { flex-basis: 100%; } .shot span { font-size: 14px; padding: 7px 11px; }
}
@media (prefers-reduced-motion: reduce) { html { scroll-behavior: auto; } .train::after { transition: none; } }
</style>
</head>
<body>
<header>
  <a class="brand" href="./">{{logo}}{{crew}}</a>
  <nav><a href="#install">Install</a><a href="#designs">Designs</a><a class="wide" href="{{post}}">Background</a><a href="{{repo}}">GitHub</a></nav>
</header>
<main>
<section class="intro">
  <h1>{{sentence}}</h1>
  <div class="lead">
    <p>{{crew}} is a full swarm orchestration framework in one lightweight tool. The lead agent scopes the work, subagents build in parallel, reviewers check every PR, and the guardrails hold: one agent per task, and nothing on main until it’s reviewed and your tests pass. Watch the {{crew}} live, and correct or step in whenever you like.</p>
    <div class="actions"><a class="train large" href="transit/">Open the live demo</a><a class="train small" href="#designs">See the six boards</a><a class="train" href="#install" style="--l: var(--l6); --t: var(--t6)">Install Crew</a></div>
  </div>
</section>
<section id="map" aria-label="Map of the team in the live demo"><noscript><picture><source media="(prefers-color-scheme: dark)" srcset="images/transit-dark.webp"><img src="images/transit-light.webp" alt="The transit map board of crew"></picture></noscript></section>

<section class="terms"><p><b>Call it a swarm if you like.</b> What others call an orchestrator is the <em>lead</em> here, and its workers or subagents are <em>helpers</em> and <em>reviewers</em>. Whatever you call them, {{crew}} gets them working as one: a single agent plans, many work at the same time without getting in each other’s way, and only what’s reviewed and passes your tests lands on main.</p></section>

<section class="key" aria-labelledby="how">
  <h2 id="how">How to read the map</h2>
  <ul>
    <li style="--l: var(--l1)"><svg aria-hidden="true"><path class="thin later" d="M0 24H100"/><path d="M100 24H900"/><circle cx="100" cy="24" r="9"/></svg><h3>Claim</h3><p>An agent claims a task. No two agents can hold the same one.</p></li>
    <li style="--l: var(--l2)"><svg aria-hidden="true"><path d="M0 9H90"/><path class="t w" d="M90 9H150"/><path class="t" d="M150 9V36"/><path class="r" d="M150 36H900"/><path d="M150 36H900"/><circle class="s" cx="90" cy="9" r="7"/><circle class="s" cx="150" cy="36" r="8"/></svg><h3>Review</h3><p>The work goes to a reviewer as a pull request, never to its author. The dots show how long it waited.</p></li>
    <li style="--l: var(--l5)"><svg aria-hidden="true"><path class="r" d="M0 36H120"/><path d="M0 36H120"/><path class="t" d="M120 36H150V12"/><path class="a" d="M150 0l8 14h-16z"/></svg><h3>Return</h3><p>The reviewer found a mistake. The task goes back to be fixed, on the same branch.</p></li>
    <li style="--l: var(--l6)"><svg aria-hidden="true"><path class="r" d="M0 9H144l28 28"/><path d="M0 9H144l28 28"/><path class="m" d="M0 38H900"/><circle class="s" cx="180" cy="38" r="8"/></svg><h3>Land</h3><p>The reviewer merges it into main, but only if your project’s check passes first.</p></li>
    <li style="--l: var(--l3)"><svg aria-hidden="true"><path d="M0 24H174"/><path class="thin" d="M170 24L188 8H900M170 24L188 40H900"/></svg><h3>Split</h3><p>A task that is too big becomes smaller ones. It is ready again when they are done.</p></li>
    <li style="--l: var(--l4)"><svg aria-hidden="true"><path style="--l: var(--l2)" d="M0 10H180"/><path class="later" d="M180 38H900"/><path class="m" d="M180 10V38"/><circle class="s" cx="180" cy="10" r="8"/><circle class="s" cx="180" cy="38" r="8"/><path class="g" d="M180 10V38"/></svg><h3>Wait</h3><p>A task can come after others. No one can claim it until they are done.</p></li>
    <li style="--l: var(--l8)"><svg aria-hidden="true"><path stroke-dasharray="14 6" d="M0 24H174"/><path class="x" d="M180 15l18 18m0-18l-18 18"/></svg><h3>Expire</h3><p>The lead decides how long an agent gets. After that its claim expires, and anyone can claim the task.</p></li>
    <li style="--l: var(--l7)"><svg aria-hidden="true"><path d="M0 24H168"/><circle class="h" cx="196" cy="24" r="17"/><path class="hb" d="M186 24H206"/></svg><h3>Stop</h3><p>You can stop one agent or everyone. They cannot claim or land until a human resumes them.</p></li>
  </ul>
</section>

<section class="line first" id="install">
  <div class="stop"><h2>Install</h2>
  <p class="needs">You need Python 3.9 or later and <a href="https://cli.github.com">GitHub CLI</a>.</p>
  <ol>
    <li><p><b>Copy {{crew}} into your project.</b> The check is the command that must pass before anything lands on main.</p><pre>git clone --depth 1 {{repo}}
cd crew
./crew install ~/workspace/my-project --check "npm test"</pre></li>
    <li><p><b>Commit and push the new files, then start an agent in the project and tell it:</b></p><pre class="say">Read .crew/AGENTS.md. You are the lead. The goal is version 2.0: invoices, search that forgives typos, and an import for catalogs of 200,000 products, all with tests.</pre></li>
    <li><p><b>Watch the board.</b> It runs on your own machine and can only be reached from there.</p><pre>.crew/crew board</pre></li>
  </ol></div>
</section>

<section class="line last" id="designs">
  <div class="top"><h2>One team, six boards</h2><p>All six show the same data and do the same things. The demo plays an example project with {{helpers}} helpers, {{reviewers}} reviewers, {{tasks}} tasks and about four hours of work. Each has its own sounds, which stay off until you turn them on.</p><p class="note">The boards need a screen at least 700 pixels wide. On this one you can look at pictures of them.</p></div>
  {{stops}}
</section>
</main>
<footer>
  <p>Inspired by Anthropic’s post <a href="{{post}}">Safely scaling multi-agent teams with Claude Fable 5.2</a>.</p>
  <nav><a href="{{repo}}">GitHub</a><a href="{{repo}}/blob/main/README.md">Read me</a><a href="{{repo}}/blob/main/LICENSE">MIT license</a></nav>
</footer>
<script src="replay.js"></script>
<script>
"use strict";
// Draws the whole run once, then slides it past the present. The trains at the edge show who has which task.
(async () => {
  const run = await Replay.load("replay.json"), end = run.state(run.length), box = document.getElementById("map");
  const NS = "http://www.w3.org/2000/svg", LANE = 29, TOP = 26, TRUNK = 42, DESKS = 25, W = 9, SPEED = 60, still = matchMedia("(prefers-reduced-motion: reduce)");
  const per = 9.4 / 60, X = at => 20 + (at - run.start) * per, titles = new Map(end.tasks.map(t => [t.id, t.title]));
  const s = (tag, props, ...inside) => { const node = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(props)) node.setAttribute(k, v); node.append(...inside); return node; };
  const d = (tag, name, ...inside) => { const node = document.createElement(tag); node.className = name; node.append(...inside); return node; };
  // Work runs down: from who wrote it to who reviews it, and into main. What a reviewer holds keeps its author's colour, with an edge in ink.
  const isHelper = agent => agent.role === "helper", agents = [...end.agents.filter(isHelper), ...end.agents.filter(agent => !isHelper(agent))];
  const order = end.agents.filter(isHelper).sort((a, b) => a.joined_at - b.joined_at || (a.name < b.name ? -1 : 1)).map(a => a.name);
  const lineOf = name => { const i = order.indexOf(name); return { style: `--l: var(--l${i % 8 + 1}); --t: var(--t${i % 8 + 1})`, cored: i >= 8 }; };
  const laneY = i => TOP + i * LANE + 18 + (isHelper(agents[i]) ? 0 : DESKS), laneOf = new Map(agents.map((agent, i) => [agent.name, laneY(i)])), trunkY = TOP + agents.length * LANE + DESKS + TRUNK / 2 + 3, high = trunkY + TRUNK / 2 + 9;
  const width = X(run.start + run.length) + 40, ground = [], joins = [], tracks = [], stations = [], SIDE = W / 2 + 4;
  const work = c => end.claims.findLast(x => x.task === c.task && x.outcome === "submit" && x.end <= c.start);  // What a review is about.

  for (let i = 0; i * 1800 < run.length; i++) {
    const x = X(run.start + i * 1800);
    if (i % 2) ground.push(s("rect", { class: "z", x, y: 0, width: 1800 * per, height: high }));
    ground.push(s("text", { class: "ax", x: x + 5, y: 16 }, new Date((run.start + i * 1800) * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })));
  }
  const rail = (path, cored, more = {}) => [s("path", { class: "case", d: path, "stroke-width": W + 4 }), s("path", { class: "rail", d: path, "stroke-width": W, ...more }), ...cored ? [s("path", { class: "core", d: path, "stroke-width": 3.4 })] : []];
  const rimmed = (path, cored) => [s("path", { class: "case", d: path, "stroke-width": W + 6 }), s("path", { class: "rim", d: path, "stroke-width": W + 3 }), s("path", { class: "rail", d: path, "stroke-width": 5.5 }), ...cored ? [s("path", { class: "core", d: path, "stroke-width": 2 })] : []];
  const over = path => [s("path", { class: "case", d: path, "stroke-width": 7 }), s("path", { class: "over", d: path })];
  const titled = (c, x, y, room) => { const text = `#${c.task} ${titles.get(c.task)}`; return room > 2 ? [s("text", { class: "label", x, y }, room < text.length ? `${text.slice(0, room - 1).trimEnd()}…` : text)] : []; };
  const letters = (a, b) => Math.floor((b - a - 24) / 6.1);
  for (const agent of agents) {
    const y = laneOf.get(agent.name), body = [s("path", { class: isHelper(agent) ? "idle" : "idle rim", d: `M${X(agent.joined_at)} ${y}H${width}` })];
    for (const c of end.claims.filter(c => c.agent === agent.name && c.kind === "work")) {
      const a = X(c.start), b = X(c.end);
      body.push(...rail(`M${a} ${y}H${Math.max(a + 2, b - (c.outcome === "split" ? 10 : 4))}`, lineOf(agent.name).cored, c.outcome === "expire" ? { "stroke-dasharray": "9 4" } : {}));
      if (c.outcome === "split") body.push(s("path", { class: "rail", "stroke-width": 4, d: `M${b - 11} ${y}l6 -6h5M${b - 11} ${y}l6 6h5` }));
      if (c.outcome === "release") body.push(s("path", { class: "rail", "stroke-width": 5, d: `M${b - 5} ${y - 9}v18` }));
      if (c.outcome === "done") body.push(s("circle", { class: "end", cx: b - 4, cy: y, r: 7 }));
      if (c.outcome === "expire") body.push(s("circle", { class: "crossbg", cx: b, cy: y, r: 8 }), s("path", { class: "cross", d: `M${b - 5} ${y - 5}l10 10m0 -10l-10 10` }));
      body.push(s("circle", { class: "stop", cx: a, cy: y, r: 4.8 }), ...titled(c, a - 2, y - 9, letters(a, b)));
    }
    tracks.push(s("g", { style: isHelper(agent) ? lineOf(agent.name).style : "" }, ...body));
  }
  // The work waits beside its author's line, then goes over to the reviewer's, and from there into main or back. A human has no line, so theirs stays beside the author's.
  for (const c of end.claims.filter(c => c.kind === "review")) {
    const from = work(c), { style, cored } = lineOf(from.agent), a = X(c.start), b = X(c.end), sent = X(from.end) - 4, home = laneOf.get(from.agent), side = home + SIDE, y = laneOf.get(c.agent) ?? side, bend = 10;
    joins.push(s("g", { style }, s("path", { class: "over wait", d: `M${sent} ${home}V${side}H${a}` }), ...y === side ? [] : over(`M${a} ${side}V${y}`)));
    const turn = Math.max(a, b - 2 * bend);
    if (c.outcome === "land") {
      joins.push(s("g", { style }, ...rimmed(`M${turn} ${y}l${bend} ${bend}V${trunkY - bend}l${bend} ${bend}`, cored)));
      stations.push(b);
    } else joins.push(s("g", { style }, ...over(`M${b - 4} ${y}h4V${home + 14}`), s("path", { class: "arrow", d: `M${b} ${home + 7}l5.5 9h-11z` })));
    tracks.push(s("g", { style }, ...rimmed(c.outcome === "land" ? `M${a} ${y}H${turn}l${bend} ${bend}` : `M${a} ${y}H${b - 4}`, cored), s("circle", { class: "station", cx: a, cy: y, r: 4.8 }), ...y === side ? [] : titled(c, a - 2, y - 10, letters(a, b))));
  }
  const groups = [];
  for (const x of stations.sort((a, b) => a - b)) { const last = groups.at(-1); if (last && x - last[1] < 10) last[1] = x; else groups.push([x, x]); }
  const svg = s("svg", { width, height: high, "aria-hidden": "true" }, ...ground, ...joins, s("path", { class: "main", d: `M0 ${trunkY}H${width}`, style: "stroke: var(--ink); stroke-width: 14" }), ...groups.map(([a, b]) => s("rect", { class: "station", x: a - 7, y: trunkY - 7, width: b - a + 14, height: 14, rx: 7 })), ...tracks);

  const seats = agents.map((agent, i) => {
    const line = isHelper(agent) && lineOf(agent.name), what = d("span", "what"), seat = d("div", "seat", d("span", "train", agent.name), what);
    seat.style = `${line ? line.style : ""}; top: ${laneY(i) - 13}px`;
    return { name: agent.name, desk: !line, kind: !line ? agent.role === "lead" ? " desk boss" : " desk" : line.cored ? " cored" : "", rest: agent.role === "lead" ? "Runs the team" : "Idle", seat, what };
  });
  const heading = d("div", "seat group", "Reviewers"); heading.style.top = `${laneY(order.length) - DESKS - 13}px`;
  const landed = d("span", "what"), main = d("div", "seat main", d("span", "", "main"), landed), trunk = d("div", "trunk"), past = d("div", "", svg), pause = d("button", "", "Pause");
  main.style.top = `${trunkY - 13}px`; trunk.style.top = `${trunkY - 7}px`; past.id = "past"; pause.id = "pause"; pause.type = "button";
  box.style.setProperty("--high", `${high}px`);
  box.replaceChildren(trunk, past, d("div", "edge"), ...seats.map(x => x.seat), heading, main, pause);

  const doing = { landing: "Landing: ", review: "Reviewing: " };
  let at = Replay.seconds("1:54:00"), then = 0, playing = !still.matches, seen = true, shown = -1, edge = 0;
  const measure = () => { const room = box.clientWidth; edge = Math.round(room > 1100 ? room * .7 : room > 700 ? room * .6 : room - 104); box.style.setProperty("--now", `${edge}px`); };
  function draw() {
    const moment = Math.min(at, run.length);
    svg.style.transform = `translateX(${edge - X(run.start + moment)}px)`;
    if (Math.floor(moment / 15) === shown) return;  // The words change less often than the picture.
    shown = Math.floor(moment / 15);
    const state = run.state(moment), held = new Map();
    for (const t of state.tasks) if (["claimed", "review", "landing", "expired"].includes(t.state)) held.set(t.owner, t);
    for (const { name, desk, kind, rest, seat, what } of seats) {
      const task = held.get(name), stopped = state.stops.some(x => x.target === name), lost = task?.state === "expired";
      if (desk) seat.style.setProperty("--l", task ? `var(--l${order.indexOf(task.author) % 8 + 1})` : "");
      seat.className = `seat${kind}${stopped || lost ? " halt" : task ? " busy" : " quiet"}${lost ? " lost" : ""}`;
      what.textContent = stopped ? "Stopped by a human" : lost ? `Claim on #${task.id} expired` : task ? `${doing[task.state] ?? ""}${titles.get(task.id)}` : rest;
    }
    landed.textContent = `${state.landed.length} landed`;
  }
  function tick(time) {
    if (!playing || !seen) { then = 0; return; }
    at += then ? Math.min(100, time - then) / 1000 * SPEED : 0;
    then = time;
    if (at > run.length + 240) at = Replay.seconds("0:50:00");
    draw();
    requestAnimationFrame(tick);
  }
  const label = () => { pause.textContent = playing ? "Pause" : "Play"; pause.setAttribute("aria-label", `${pause.textContent} the map`); };
  pause.addEventListener("click", () => { playing = !playing; label(); requestAnimationFrame(tick); });
  addEventListener("resize", () => { measure(); draw(); });
  new IntersectionObserver(([entry]) => { const before = seen; seen = entry.isIntersecting; if (seen && !before) requestAnimationFrame(tick); }).observe(box);
  measure(); label(); draw(); requestAnimationFrame(tick);
})();
</script>
</body>
</html>
"""

STOP_HTML = """<article class="stop{{core}}" style="--l: var(--l{{line}}); --t: var(--t{{line}})"><i></i>
    <div class="name"><h3><a class="train" href="{{name}}/">{{label}}</a></h3><p>{{about}}</p></div>
    <a class="shot" href="{{name}}/" aria-label="Open the {{label}} board"><picture><source media="(prefers-color-scheme: dark)" srcset="images/{{name}}-{{dark}}.webp"><img src="images/{{name}}-light.webp" width="1600" height="1000" loading="lazy" alt="The {{label}} board. {{about}}"></picture><span><b class="large">Open {{label}}</b><b class="small">See {{label}}</b></span></a>
  </article>"""

# Only used to take the picture that other sites show. The map in it is the real board.
SOCIAL_HTML = """<!DOCTYPE html><meta charset="utf-8"><style>
{{crew_css}}
body { margin: 0; width: 1200px; height: 630px; overflow: hidden; background: #14172b; color: #fff; font: 700 70px/1.02 "Helvetica Neue", Helvetica, "Nimbus Sans", Arial, sans-serif; letter-spacing: -.045em; }
div { padding: 18px 40px 0; display: flex; gap: 26px; height: 176px; } .logo { width: 104px; height: 104px; flex: none; margin-top: 18px; } p { margin: 0; max-width: 740px; }
section { position: relative; height: 454px; overflow: hidden; } iframe { border: 0; width: 1290px; height: 900px; position: absolute; left: 0; top: 0; transform: scale(.9303); transform-origin: 0 0; }
</style><div>{{logo}}<p>{{sentence}}</p></div><section><iframe src="transit/board.html?at={{at}}&range=7200"></iframe></section>
<script>
// The picture starts at the map, so that main at its foot is in it.
const board = document.querySelector("iframe");
setInterval(() => { const map = board.contentDocument.querySelector(".mapbox"); if (map) board.style.top = `${-map.getBoundingClientRect().top * 0.9303}px`; }, 100);
</script>"""


def fill(template, **values):
    for name, value in values.items():
        template = template.replace("{{%s}}" % name, str(value))
    if "{{" in template:
        raise SystemExit(f"nothing was given for {template[template.index('{{'):][:40]!r}")
    return template


def for_static_site(name, swaps):
    """One of the board's files, changed so that it works without the board's server."""
    text = (ROOT / "boards" / name).read_text()
    for old, new in swaps:
        if old not in text:
            raise SystemExit(f"boards/{name} no longer contains {old!r}. Update the swaps in {Path(__file__).name}.")
        text = text.replace(old, new)
    # Anything else that asks the server for something would fail quietly.
    for left in ('src="/', 'href="/', "location.href = `/", "location.assign(`/", 'location.href = "/', "setTimeout(poll"):
        if left in text:
            raise SystemExit(f"boards/{name} has {left!r}, which does not work on a static site. Add it to the swaps.")
    return text


def write_pages(run):
    labels = {design["name"]: design["label"] for design in run["base"]["designs"]}
    if list(labels) != list(DESIGNS):
        raise SystemExit(f"crew has the designs {', '.join(labels)}. Update DESIGNS in {Path(__file__).name}.")
    (SITE / "replay.json").write_text(json.dumps(run, separators=(",", ":")))
    (SITE / "replay.js").write_text(REPLAY_JS.lstrip())
    sound = (ROOT / "boards/sound.js").read_text()
    if f'"{HEARD}"' not in sound:
        raise SystemExit(f"boards/sound.js no longer keeps {HEARD!r}. Update HEARD in {Path(__file__).name}.")
    (SITE / "sound.js").write_text(sound)
    shutil.copytree(ROOT / "boards/sounds", SITE / "sounds")
    (SITE / "common.js").write_text(for_static_site("common.js", COMMON_SWAPS))
    for name in ("theme.js", "time.js", "words.js"):
        shutil.copy(ROOT / "boards" / name, SITE / name)
    (SITE / "board.js").write_text(fill(BOARD_JS.lstrip(), heard=HEARD))
    common = {"repo": REPO, "url": URL}
    stops = []
    for name, (about, line) in DESIGNS.items():
        folder = SITE / name
        folder.mkdir()
        (folder / "board.html").write_text(for_static_site(f"{name}.html", SWAPS))
        (folder / "index.html").write_text(fill(
            PLAYER_HTML, **common, range=RANGE, name=name, label=labels[name], about=about, address=f"{URL}{name}/",
            title=f"{labels[name]}, crew live demo", description=f"{about} One of the six live boards of crew, which coordinates a team of coding agents in one GitHub repo.",
            others="".join(f'<li><a href="../{other}/">{labels[other]}</a></li>' for other in DESIGNS if other != name)))
        dark = "light" if name == "classic" else "dark"  # Classic is always shown in light, for a change among the others.
        stops.append(fill(STOP_HTML, name=name, dark=dark, label=labels[name], about=about, line=line, core=""))
    tables = [change for _, change in run["steps"]]
    roles = [agent["role"] for change in tables for agent in change.get("agents", {}).values() if "role" in agent]
    (SITE / "index.html").write_text(fill(
        HOME_HTML, **common, post=POST, logo=LOGO, crew=CREW, crew_css=CREW_CSS, sentence=SENTENCE, address=URL, stops="\n  ".join(stops),
        helpers=roles.count("helper"), reviewers=roles.count("reviewer"),
        tasks=len({key for change in tables for key in change.get("tasks", {})}),
        title="crew: a team of coding agents in one GitHub repo",
        description="Give one coding agent a goal, and crew turns it into the lead of a whole team. Watch one at work on six live boards, in your browser."))


def take_pictures(chrome):
    """Photographs the boards in the finished site, in both colour schemes."""
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(SITE)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    images, social = SITE / "images", SITE / "social.html"
    images.mkdir()

    def picture(path, file, width, height, dark=False, scale=1):
        with tempfile.TemporaryDirectory() as profile:
            subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--hide-scrollbars", f"--user-data-dir={profile}",
                            f"--blink-settings=preferredColorScheme={0 if dark else 1}", f"--window-size={width},{height}", f"--force-device-scale-factor={scale}", "--virtual-time-budget=4000",
                            f"--screenshot={images / file}", f"http://127.0.0.1:{server.server_port}/{path}"],
                           check=True, capture_output=True, timeout=60)
        if not (images / file).exists():
            raise SystemExit(f"Chrome did not make {file}")

    social.write_text(fill(SOCIAL_HTML, logo=LOGO, sentence=SENTENCE, crew_css=CREW_CSS, at=PICTURED_SMALL))
    picture("social.html", "social.png", 1200, 630)
    social.unlink()
    for name in DESIGNS:
        for theme in ("light", "dark"):
            # The front page shows them this wide, also on screens with twice the pixels.
            look = f"&look={DARK_LOOKS[name]}" if theme == "dark" and name in DARK_LOOKS else ""
            picture(f"{name}/board.html?at={PICTURED}&range={RANGE}{look}", f"{name}-{theme}.webp", 1600, 1000, theme == "dark", scale=2)
    server.shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep-images", action="store_true", help="keep the pictures of the last build")
    parser.add_argument("--chrome", default="google-chrome", help="the Chrome that takes the pictures")
    args = parser.parse_args()
    run = demo.compact(demo.play())
    with tempfile.TemporaryDirectory(dir=ROOT) as temporary:
        if args.keep_images:
            (SITE / "images").rename(Path(temporary) / "images")
        shutil.rmtree(SITE, ignore_errors=True)
        SITE.mkdir()
        if args.keep_images:
            (Path(temporary) / "images").rename(SITE / "images")
    write_pages(run)
    if not args.keep_images:
        take_pictures(args.chrome)
    size = sum(file.stat().st_size for file in SITE.rglob("*") if file.is_file())
    print(f"Wrote {SITE} ({size / 1e6:.1f} MB). To look at it, run: python3 -m http.server -d {SITE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
