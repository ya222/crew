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
  addEventListener("crewstate", () => localStorage.removeItem("crew-sound-heard"));
  Object.defineProperty(navigator, "locks", { value: { request: async (name, ...rest) => rest.at(-1)({ name }) } });

  return { next, ready, show: at => new Promise(resolve => { shown.push(resolve); ready.then(() => player.set({ at, playing: false })); }) };
})();
