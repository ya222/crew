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
