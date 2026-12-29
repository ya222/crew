"use strict";
// Loaded in every board in place of the demo's board.js. The film owns time here: nothing moves until it calls
// crewFilm.tick(). The same moment of the film therefore always gives the same picture.
//
//   await crewFilm.tick(2.5, 2782, "bone")   2.5 s into the scene, 2,782 s into the project, in the look Bone
const crewFilm = (() => {
  const query = new URLSearchParams(location.search);
  let now = 0, // Milliseconds since the scene began.
    at = 0, // Seconds since the project began.
    run = null,
    ask = null,
    last = 0;

  // Each board keeps its own look, although all of them come from one address.
  const kept = new Map();
  if (query.has("range")) kept.set("crew-time", query.get("range"));
  const look = `crew-theme-${location.pathname.split("/").at(-2)}`;
  if (query.has("look")) kept.set(look, query.get("look"));
  Object.defineProperty(self, "localStorage", {
    value: { getItem: key => kept.get(key) ?? null, setItem: (key, value) => kept.set(key, String(value)), removeItem: key => kept.delete(key) },
  });

  const timers = new Map(),
    realTimeout = self.setTimeout.bind(self);
  performance.now = () => now;
  self.setTimeout = (call, wait = 0, ...rest) => (timers.set(++last, { call: () => call(...rest), due: now + wait }), last);
  self.setInterval = (call, wait) => (timers.set(++last, { call, due: now + wait, every: wait }), last);
  self.requestAnimationFrame = call => (timers.set(++last, { call: () => call(now), due: now }), last);
  self.clearTimeout = self.clearInterval = self.cancelAnimationFrame = id => timers.delete(id);
  const RealDate = Date,
    clock = () => (run ? (run.start + at) * 1000 : 0);
  self.Date = class Date extends RealDate {
    constructor(...parts) {
      if (parts.length) super(...parts);
      else super(clock());
    }
    static now() {
      return clock();
    }
  };

  const load = self.fetch.bind(self);
  const ready = load("../replay.json").then(async answer => (run = new Replay(await answer.json())));
  self.fetch = async path => {
    const url = new URL(path, "http://crew");
    await ready;
    const [asked] = url.searchParams,
      answer = url.pathname === "/api/state" ? run.state(at) : url.pathname === "/api/history" ? run.history(...asked, at) : null;
    if (!answer) throw new Error(`the film has no answer for ${path}`);
    return new Response(JSON.stringify(answer), { headers: { "Content-Type": "application/json" } });
  };

  // Remotion draws frames out of order, in several tabs, so a picture may depend only on its moment, never on the picture
  // before it. Endless loops, such as the sprites of Headquarters, follow the clock. Movement from an earlier picture to
  // the next is off: the boards are drawn anew for every frame, so they move smoothly without it.
  const still = document.createElement("style");
  still.textContent = "*, ::before, ::after { transition: none !important; }";
  document.documentElement.append(still);
  if (location.pathname.includes("/tower/")) {
    const ask = self.matchMedia.bind(self);
    self.matchMedia = query => (query.includes("reduced-motion: reduce") ? { matches: true, addEventListener() {} } : ask(query));
  }
  function hold() {
    for (const motion of document.getAnimations()) {
      if (motion.effect.getComputedTiming().iterations !== Infinity) throw new Error(`${location.pathname} moves by itself`);
      motion.pause();
      motion.currentTime = now;
    }
  }
  const settle = () => new Promise(done => realTimeout(done));

  async function tick(seconds, moment, wanted) {
    now = seconds * 1000;
    at = moment;
    if (wanted && document.documentElement.dataset.look !== wanted) {
      kept.set(look, wanted);
      dispatchEvent(new StorageEvent("storage", { key: look }));
      if (document.documentElement.dataset.look !== wanted) throw new Error(`${location.pathname} has no look ${wanted}`);
    }
    await ready;
    while (!ask) await settle();
    const poll = ask;
    ask = null;
    await poll();
    if (!query.has("calm")) redraw();
    for (const [id, timer] of [...timers])
      if (timer.due <= now) {
        if (timer.every) timer.due = now + timer.every;
        else timers.delete(id);
        timer.call();
      }
    await settle();
    hold();
  }
  self.crewDemo = { next: poll => (ask = poll), ready };
  return { tick };
})();
