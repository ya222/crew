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
//   point      Optional: called with the node that is pointed at or has the focus, and with null when the focus is gone.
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
let data = null; // The state of the project, as /api/state gave it: everything once, and then what changed.
let now = 0; // The time of that, in seconds.
let range = 0; // How many seconds the timelines show.
let failure = null; // Why the board cannot be reached or drawn, or null.
let tasks = new Map(); // Every task by its id.
let children = new Map(); // The subtasks of each task that has some, by its id.
let passed = []; // Every time a task passed from one to the next, from handovers.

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
// A task is also found by who wrote it, and by the titles of what it is part of.
const taskText = t =>
  `#${t.id} ${t.owner || ""} ${t.author || ""} ${t.title} ${parentsOf(t)
    .map(p => p.title)
    .join(" ")}`;

// What the filter finds, for every design. A design only decides whether to hide or to dim the rest, so that the same words
// find the same everywhere. If something else can be filtered, its rule belongs here too. Without a filter, all is found.
//
//   foundTask     By its number, title, author, owner, state, branch and pull request, and by what it is part of.
//   foundAgent    By its name, its role, how it is doing, and what finds a task that it has.
//   foundWork     Something about a task, such as a part of a timeline: by what finds the task, and by more words.
//   foundClaim, foundLanding                A claim or a review, and a landing: also by how it ended, its summary and commit.
//   foundEvent, foundNote, foundOrder       By what the board says, and by the title and people of the task that it is about.
const about = id => (tasks.has(id) ? taskText(tasks.get(id)) : "");
const taskWords = t =>
  [taskText(t), STATE[t.state], stateText(t), returnedOf(t) && LABEL.returned, t.branch, t.pr && `PR ${t.pr}`]
    .filter(Boolean)
    .join(" ");
const foundWork = (id, ...more) => !filterText() || matches(tasks.has(id) ? taskWords(tasks.get(id)) : "", ...more);
const foundTask = t => foundWork(t.id);
const foundAgent = a =>
  !filterText() ||
  matches(a.name, CrewWords.roles[a.role] || "", CrewWords.agent[condition(a)], ...tasksOf(a.name).map(taskWords));
const foundLanding = l => foundWork(l.task, l.agent, l.reviewer, l.summary, l.commit_sha);
function foundClaim(c) {
  if (!filterText()) return true;
  const landing = landingOf(c);
  return foundWork(c.task, c.agent, writerOf(c), OUTCOME[endOf(c)], landing?.summary, landing?.commit_sha);
}
const foundEvent = e => !filterText() || matches(CrewWords.eventText(e, tasks), e.detail, about(e.task));
const foundNote = n => !filterText() || matches(n.agent, n.body, about(n.task));
const foundOrder = text => matches(LABEL.everyone, text); // An announcement.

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
const inReview = t => ["review", "landing"].includes(t.state); // Also while it waits for a reviewer.
const underWay = t => t.state === "claimed" || inReview(t);
const stopFor = name => data.stops.find(x => x.target === name) || data.stops.find(x => x.target === "*");
const lastClaim = name => data.claims.findLast(c => c.agent === name);
// Whether an agent reviews what others wrote: a reviewer, or the lead once it has taken a review. All others are helpers,
// and only those can be without a task to work on.
const isReviewer = agent => agent.role !== "helper";
// The tasks that an agent works on or reviews. Only the lead can have several, and one that it is landing comes first. An
// expired task keeps its owner until someone takes it, so it only counts while it is the agent's latest claim.
const tasksOf = name =>
  data.tasks
    .filter(t => t.owner === name && (isActive(t) || (t.state === "expired" && lastClaim(name)?.task === t.id)))
    .sort((a, b) => (b.state === "landing") - (a.state === "landing"));
const taskOf = name => tasksOf(name)[0];
// What the lead or a person reviews and lands, as a sentence. `link` makes a link to a task. Null if that is nothing.
function reviewsText(name, link) {
  const held = tasksOf(name).map((t, i) => {
    const word = CrewWords.agent[t.state === "landing" ? "landing" : "reviewing"];
    return [`${i ? lower(word) : word} `, link(t)];
  });
  return held.length ? listed(held, " and ") : null;
}
// The tasks in review that nobody has taken, the longest wait first.
const unreviewed = () => data.tasks.filter(t => t.state === "review" && !t.owner).sort((a, b) => a.since - b.since);
// How an agent is doing: a name in CrewWords.agent.
function condition(agent) {
  if (!agent.active) return "left";
  if (stopFor(agent.name)) return "stopped";
  const task = taskOf(agent.name);
  return !task ? "idle" : ({ claimed: "working", review: "reviewing" }[task.state] ?? task.state);
}
// How the claim of an agent stands, or its last sign of life.
function lifeText(agent) {
  const task = taskOf(agent.name),
    claim = task && CrewWords.claim(task, data);
  if (claim) return claim.look === "expired" ? CrewWords.expiredAgo(now - task.lease_until) : claim.text;
  return agent.active ? CrewWords.active(agent.seen_at, now) : `${span(now - agent.seen_at)} ago`;
}
// The order of tasks with the same heading: what needs someone first, and of what is done the latest.
const byUrgency = (a, b) =>
  (b.state === "expired") - (a.state === "expired") ||
  (b.state === "landing") - (a.state === "landing") ||
  (a.state === "claimed" && a.lease_until - b.lease_until) ||
  (inReview(a) && (Boolean(a.owner) - Boolean(b.owner) || a.since - b.since)) ||
  (a.state === "done" && b.since - a.since) ||
  a.id - b.id;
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
// Who wrote a task that was ever sent to review, and who reviews it. When it is not in review, that is who did last.
const peopleOf = t => ({
  author: t.author,
  reviewer: inReview(t) ? t.owner : data.claims.findLast(c => c.task === t.id && c.kind === "review")?.agent,
});
// The same as lines for a tooltip.
const peopleText = ({ author, reviewer }) =>
  [author && `${LABEL.author}: ${author}`, reviewer && `${LABEL.reviewer}: ${reviewer}`].filter(Boolean);
// Whether a helper gave the task back and the lead has not decided about it yet. Only then has a waiting task an owner.
const withLead = t => t.state === "waiting" && t.owner !== null;
// The state of a task in words. The second also says of one in review that nobody has taken it.
const stateWord = t => (withLead(t) ? CrewWords.withLead : STATE[t.state]);
const stateText = t => (t.state === "review" && !t.owner ? CrewWords.noReviewer : stateWord(t));
const isLastSent = c => c === data.claims.findLast(x => x.task === c.task && x.outcome === "submit");
// The landing that a claim led to, if it did: the review that ended with it, and the work that this review was about.
const landingOf = c => (c.outcome === "land" || isLastSent(c) ? data.landed.find(l => l.task === c.task) : undefined);
// What came of a claim or a review, for its look in a timeline: as endOf, but work that was sent to review is "review" or
// "landing" while it is there, then "land" if it landed, and "return" if not, even if the task landed later with other work.
function resultOf(c) {
  const end = endOf(c),
    task = tasks.get(c.task);
  if (end !== "submit") return end;
  if (isLastSent(c) && inReview(task)) return task.state;
  return landingOf(c) ? "land" : "return";
}
// Who wrote what a claim or a review is about.
const writerOf = c => (c.kind === "review" ? authorOf({ task: c.task, at: c.start }) : c.agent);
// Every time a task passed from one to the next, oldest first:
//
//   kind           "review": sent to review, and then taken by a reviewer. "return": sent back to its author. "land": into main.
//   task, author   The task, and who wrote it.
//   from, to       Names. `to` is null while nobody has taken the review, and for a landing.
//   start, end     When it left the one and reached the other. Only a review can wait in between: `end` is null if it does.
//   before, after  The claim or review that ended with it, and the review that began with it, or null.
//   reason         Why it was returned.
//
// Someone in it may have no place on the board: a person never has one, and neither has an agent that left before the time
// shown.
function handovers() {
  const found = [],
    left = new Map(); // The claim or review after which each task waited for a reviewer.
  const pass = (kind, before, to, end, after = null) =>
    found.push({
      kind,
      task: before.task,
      author: writerOf(before),
      from: before.agent,
      to,
      start: before.end,
      end,
      before,
      after,
      // This is in a note, as the state has only the latest events.
      reason:
        kind === "return" &&
        data.notes
          .find(n => n.task === before.task && Math.abs(n.at - end) < 3 && /^Returned: /.test(n.body))
          ?.body.replace(/^Returned: /, ""),
    });
  for (const c of data.claims) {
    if (c.kind === "review" && left.has(c.task)) pass("review", left.get(c.task), c.agent, c.start, c);
    left.delete(c.task);
    if (c.outcome === "submit" || (c.kind === "review" && c.outcome === "release")) left.set(c.task, c);
    if (c.outcome === "land") pass("land", c, null, c.end);
    if (c.outcome === "return") pass("return", c, writerOf(c), c.end);
  }
  for (const c of left.values()) if (tasks.get(c.task).state === "review") pass("review", c, null, null);
  return found.sort((a, b) => a.start - b.start);
}
// The last time that a task was sent to review. Undefined if the database was restored while its author had it.
const sentOver = t => passed.findLast(x => x.task === t.id && x.kind === "review");
// How a task came back from its last review, as in handovers, while it still has to be fixed. Null if it did not.
function returnedOf(t) {
  const x = passed.findLast(x => x.task === t.id);
  return x?.kind === "return" && t.state !== "done" ? x : null;
}
// The agent, or "team", that a stop, resume, renewal, assignment, departure, return or landing was aimed at. The lead or a
// person also releases a task for an agent that is stopped or has left.
function targetOf(e) {
  if (["return", "land"].includes(e.action)) return authorOf(e);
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
// The figures on the page of an agent, the lead or a person. `events` is all that it did.
function figures(name, events) {
  const agent = data.agents.find(a => a.name === name),
    { done, median, reviewed, busy } = agent ? figuresOf(agent) : {},
    did = action => events.filter(e => e.action === action).length,
    ended = (...outcomes) => data.claims.filter(c => c.agent === name && outcomes.includes(c.outcome)).length,
    tally = (n, what) => [n, n === 1 ? ONE[what] : FIGURE[what]];
  const list = [];
  if (isBoss(name)) list.push(...["add", "announce", "stop"].map(action => tally(did(action), action)));
  if (agent && isReviewer(agent)) list.push(tally(reviewed, "reviewed"));
  if (agent && !isReviewer(agent))
    list.push(
      tally(done, "done"),
      [median === null ? NONE.median : span(median), FIGURE.median, CrewWords.figureTip.median],
      [...tally(ended("expire"), "expired"), CrewWords.figureTip.expired],
      [ended("release", "split"), FIGURE.released, CrewWords.figureTip.released],
    );
  if (did("land-failed")) list.push(tally(did("land-failed"), "failed"));
  if (!isBoss(name)) list.push([`${Math.min(100, Math.round(busy * 100))}%`, FIGURE.busy]);
  return h(
    "dl",
    { class: "figures" },
    list.map(([value, what, tip]) => h("div", { "data-tip": tip }, h("dt", {}, what), h("dd", {}, value))),
  );
}
// The number at the end of an agent's row: the reviews it did, or the tasks it wrote that landed.
const scoreOf = agent =>
  isReviewer(agent) ? figuresOf(agent).reviewed : data.landed.filter(l => l.agent === agent.name).length;
// What waits for a reviewer, for the heading above the reviewers. `link` makes a link to a task. Null if nothing does.
function queueText(link) {
  const queue = unreviewed();
  return queue.length ? [`${CrewWords.noReviewer}: `, listed(queue.map(link))] : null;
}

// Links to GitHub, which open beside the board. Without a repo there, they are only text.

const toGitHub = path => ({ href: `${data.repo}/${path}`, target: "_blank", rel: "noopener noreferrer" });
const outLink = (kind, id, text, tip) =>
  data.repo
    ? h("a", { class: `out ${kind}`, "data-key": `${kind}-${id}`, "data-tip": tip, ...toGitHub(`${kind}/${id}`) }, text)
    : h("span", { class: kind, "data-tip": tip }, text);
const prLink = number => outLink("pull", number, `PR ${number}`);
const commitLink = ({ commit_sha: sha, branch }) => outLink("commit", sha, sha.slice(0, 10), `${sha}\nfrom ${branch}`);
// The branch of a task. It is only sure to be on GitHub once the task has a pull request.
const branchLink = t =>
  t.pr
    ? outLink("tree", t.branch.split("/").map(encodeURIComponent).join("/"), t.branch)
    : h("span", { class: "tree" }, t.branch);

// The attributes of an <a> that stands for a hand-over: it leads to the pull request, and its tooltip says what happened.
// None without `x`, when it is not known how the task passed on.
function linkTo(x) {
  if (!x) return {};
  const t = tasks.get(x.task),
    tip = CrewWords.handover(x, t, now);
  return {
    "data-task": t.id,
    "aria-label": tip,
    "data-tip": tip,
    ...(data.repo && t.pr ? toGitHub(`pull/${t.pr}`) : {}),
  };
}
// Says on a task that it was returned and when. Null if there is nothing to say.
function returnedLink(t, props) {
  const x = returnedOf(t);
  return x && h("a", { ...linkTo(x), ...props }, CrewWords.returnedAgo(now - x.end));
}

// What the page of a task says about who had it and where it went, as pairs of a label and a value. `who` makes a link to
// someone from a name and a key, and `bad` is the class of a warning.
function taskFacts(t, who, bad) {
  const { author, reviewer } = peopleOf(t),
    landed = data.landed.find(l => l.task === t.id),
    review = inReview(t),
    claim = (t.lease_until || review) && CrewWords.claim(t, data),
    returns = passed.filter(x => x.task === t.id && x.kind === "return");
  return [
    [
      { done: LABEL.doneBy, expired: LABEL.wasWith }[t.state] ?? LABEL.agent,
      t.owner && !review && !(landed && reviewer) && who(t.owner, "owner"),
    ],
    [LABEL.author, author && (review || reviewer) && who(author, "author")],
    [LABEL.reviewer, reviewer ? who(reviewer, "reviewer") : review && claim.full],
    [
      review ? LABEL.review : LABEL.claim,
      claim && t.owner && h("span", { class: claim.alarm && bad, "data-tip": claim.tip }, claim.full),
    ],
    [
      LABEL.returned,
      returns.length > 0 && [
        CrewWords.times(returns.length),
        returns.map((x, i) =>
          h("div", {}, time(x.end), " by ", who(x.from, `returned-${i}`), x.reason && `: ${x.reason}`),
        ),
      ],
    ],
    [LABEL.pullRequest, t.pr && prLink(t.pr)],
    [LABEL.branch, t.branch ? branchLink(t) : landed?.branch],
    [LABEL.addedBy, [who(t.created_by, "creator"), ` at ${when(t.created_at)}`]],
    [LABEL.landed, landed && when(landed.at)],
    [LABEL.commit, landed && commitLink(landed)],
    [LABEL.summary, landed?.summary !== t.title && landed?.summary],
  ].filter(([, value]) => value);
}

// Timelines

// What a claim or a review was: in lines for a tooltip, or with another separator.
const claimText = (c, separator = "\n") =>
  [
    `#${c.task} ${tasks.get(c.task).title}`,
    ...(c.kind === "review" ? peopleText({ author: writerOf(c), reviewer: c.agent }) : []),
    CrewWords.took(OUTCOME[endOf(c)], (c.end || now) - c.start, when(c.start)),
  ]
    .filter(Boolean)
    .join(separator);
// Gives each of an agent's claims a `track`, so that those at the same time lie beside each other, and returns how many
// tracks that takes. Only the lead needs more than one, as it can hold several reviews.
function layTracks(claims) {
  const ends = [];
  for (const c of claims) {
    const free = ends.findIndex(end => end <= c.start);
    c.track = free < 0 ? ends.length : free;
    ends[c.track] = c.end || Infinity;
  }
  return Math.max(1, ends.length);
}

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

// The server sends the whole state once, and after that only what changed since the version that the page has. This
// puts the two together, as a new state: of the parts whose rows have an id, the rows that are new, different or gone,
// and every other part whole. Nothing in the old state changes, so whatever still looks at it stays right.
function merged(old, { rows, gone, newest_first, ...rest }) {
  const next = { ...old, ...rest };
  for (const [name, fresh] of Object.entries(rows)) {
    const byId = new Map(old[name].map(row => [row.id, row]));
    for (const id of gone[name]) byId.delete(id);
    for (const row of fresh) byId.set(row.id, row);
    const way = newest_first.includes(name) ? -1 : 1;
    next[name] = [...byId.values()].sort((a, b) => (a.id - b.id) * way);
  }
  return next;
}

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
  const own = record("agent", agent.name),
    reviewers = data.agents.filter(isReviewer).map(a => a.name),
    bosses = [...new Set([...Object.keys(CrewWords.boss), ...reviewers])].map(name => record("agent", name));
  const aimed = e => targetOf(e) === agent.name || (targetOf(e) === "team" && e.at >= agent.joined_at);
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
  shown = location.hash || "#board", // What is open, from the address, as far as the page has followed it.
  have = null, // The version of the state, for the server to say what changed since. Null to ask for everything.
  lastBody = "", // The last whole state, to tell whether the next one differs.
  drawnAt = 0;
const scrolls = new Map(),
  placed = new WeakMap();
const withKey = key => document.querySelector(`[data-key="${CSS.escape(key)}"]`);

function redraw() {
  // When something was just opened, its own event draws it, and first has to see what had the focus.
  if (!data || shown !== (location.hash || "#board")) return;
  drawnAt = Date.now();
  now = data.now;
  range = CrewTime.shown(data);
  tasks = new Map(data.tasks.map(t => [t.id, t]));
  children = new Map();
  for (const t of data.tasks) if (t.parent) children.set(t.parent, [...(children.get(t.parent) || []), t]);
  passed = handovers();
  data.agents.sort((a, b) => isReviewer(a) - isReviewer(b)); // Work goes down: from who writes it to who reviews it.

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
    const answer = await getJson(`/api/state${have ? `?since=${encodeURIComponent(have)}` : ""}`),
      next = answer.rows ? merged(data, answer) : answer,
      body = answer.rows ? "" : JSON.stringify({ ...next, now: 0, version: 0 });
    const changed = answer.rows ? next.version !== have : body !== lastBody;
    const retry = [...histories.values()].filter(entry => entry.error);
    for (const entry of retry) entry.stamp = null;
    // Ages and the time left must stay right, even when nothing happens.
    const stale = failure || retry.length || Date.now() - drawnAt > page.every * 1000;
    data = next;
    have = next.version;
    lastBody = body;
    failure = null;
    dispatchEvent(new CustomEvent("crewstate", { detail: next }));
    if (changed || stale) redraw();
    page.fresh(`${LABEL.live}, ${clock(Date.now() / 1000)}`);
  } catch (error) {
    console.error(error);
    have = null; // Whatever went wrong, the next answer has everything in it again.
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
  const x = event.type === "focusin" ? box.left : event.clientX;
  // Beside the pointer on something tall, such as a connection, or its tooltip could be far away.
  const tall = event.type !== "focusin" && box.height > 80,
    top = tall ? event.clientY - 8 : box.top,
    bottom = tall ? event.clientY + 14 : box.bottom,
    above = bottom + own.height + 6 > innerHeight;
  tip.style.left = `${Math.max(4, Math.min(x, innerWidth - own.width - 8))}px`;
  tip.style.top = `${above ? Math.max(4, top - own.height - 4) : bottom + 4}px`;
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
  const lastFocus = new Map();
  addEventListener("hashchange", () => {
    const from = shown;
    shown = location.hash || "#board";
    if (!data) return;
    lastFocus.set(from, document.activeElement?.dataset?.key);
    if (from === "#board") lastFocus.delete(shown); // Opening from the board is going in, not coming back.
    for (const [key, entry] of histories) if (entry.error) histories.delete(key); // Asked for again if still needed.
    $("tip").textContent = "";
    page.leave?.();
    // A list that was hidden can have lost its position, so all of them get it back.
    for (const node of document.querySelectorAll("[data-scroll]")) placed.delete(node);
    redraw();
    const key = lastFocus.get(shown),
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
    if (!event.target.matches(":focus-visible")) return;
    showTip(event);
    page.point?.(event.target);
  });
  document.addEventListener("focusout", () => {
    $("tip").textContent = "";
    page.point?.(null);
  });
  document.addEventListener("pointerover", event => page.point?.(event.target));
  poll();
}
