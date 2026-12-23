"use strict";
// The words of the boards. Every design takes its labels and sentences from here, so they all say the same thing. A design
// decides how words look, and may start one with a capital or not, but never uses others for the same thing.
//
// Sentences are lists of [kind, value], so that a design can turn names and tasks into links. The kinds are: "agent" (a
// name), "task" (an ID, shown with its title), "id" (an ID, shown short), "verb", "alarm" (what went wrong), "quiet" (what
// an agent or person wrote about it), and "text".
//
//   CrewWords.event(event, tasks, about)      What happened. `tasks` is a Map of tasks by ID, and `about` is what the page
//                                             is already about: { agent, task }.
//   CrewWords.eventText(event, tasks)         The same as plain text, for the filter.
//   CrewWords.problems(state, by)             What is wrong and not yet resolved: stops, expired claims and failed landings,
//                                             as { key, kind, words }. `by` is a function that gives who made a stop.
//   CrewWords.stopped(stop, by, now)          Who stopped whom, and why.
//   CrewWords.expired(task, now)              Whose claim expired, and what that means.
//   CrewWords.failed(event, now)              Whose landing failed, and why.
//   CrewWords.last(claim, tasks, now)         What an agent without a task did last.
//   CrewWords.inherited(parent, owner)        Why a subtask waits for what its parent comes after. `owner` only if it is held.
//   CrewWords.handover(x, task, reason, now)  A tooltip for a connection between an author, a reviewer and main: which task,
//                                             what happened, and its PR and branch. `x` is from handovers in common.js.
//   CrewWords.plain(words)                    A sentence as plain text, with the IDs of its tasks.
//   CrewWords.claim(task, state)              How a claim or a review stands: what to say about it, whether that is a warning, and what
//                                             is left of its time. See the function.
//   CrewWords.took(outcome, seconds, from)    How a claim ended, how long it took and when it started.
//   CrewWords.span(seconds)                   How long: 25s, 4m, 3h 53m, 2d 4h.
//   CrewWords.when(at, now)                   When: 03:47, or Dec 23 03:47 if that is long ago. Also clock(at) and day(at).
const CrewWords = (() => {
  const ON_TASK = {
    add: "added",
    edit: "edited",
    claim: "claimed",
    release: "released",
    "land-start": "started landing",
    "land-failed": "failed to land",
    land: "landed",
    note: "posted a note on",
    return: "returned",
  };
  const ALARMS = ["land-failed", "stop"];

  function sentence(e, tasks, about) {
    const words = e.body ?? e.detail,
      quiet = words ? [["quiet", `: ${words}`]] : [];
    const task = !e.task
      ? null
      : e.task === about.task
        ? ["text", "this task"]
        : tasks.has(e.task)
          ? ["task", e.task]
          : ["text", `#${e.task}`];
    const whom = name => (name === "team" ? ["text", "the whole team"] : ["agent", name]);
    switch (e.action) {
      case "join":
        // Agents once joined on a branch of their own, and older histories still say which.
        return !e.detail
          ? ["joined"]
          : e.detail === "reviewer"
            ? ["joined", ["text", " as a reviewer"]]
            : ["joined on", ["text", ` ${e.detail}`]];
      case "submit":
        return ["sent", ["text", " "], task, ["text", ` to review${e.detail ? `: ${e.detail}` : ""}`]];
      case "review":
        return e.detail?.endsWith("for a person")
          ? ["gave", ["text", " "], task, ["text", " to a person for review"]]
          : ["took", ["text", " "], task, ["text", " for review"]];
      case "leave":
        return e.detail === e.agent
          ? ["left the team"]
          : ["marked", ["text", " "], whom(e.detail), ["text", " as left"]];
      case "announce":
        return ["announced", ...quiet];
      case "assign":
        return ["assigned", ["text", " "], whom(e.detail), ["text", " to "], task];
      case "after":
        return [
          "changed what",
          ["text", " "],
          task,
          ["text", " comes after: "],
          ...e.detail
            .split(/(#\d+)/)
            .filter(Boolean)
            .map(part => (/^#\d+$/.test(part) ? ["id", Number(part.slice(1))] : ["text", part])),
        ];
      case "split":
        return [
          "split",
          ["text", " "],
          task,
          ["text", ` ${e.detail || "into"} ${e.detail === "into 1" ? "subtask" : "subtasks"}`],
        ];
      case "done":
        return ["marked", ["text", " "], task || ["text", "a task"], ["text", " done"], ...quiet];
      case "stop": {
        const [, name, why] = e.detail.match(/^([^:]*): ([^]*)$/);
        return ["stopped", ["text", " "], whom(name), ["quiet", `: ${why}`]];
      }
      case "renew": {
        const [name, minutes] = e.detail.split(": ");
        return [
          "gave",
          ["text", " "],
          whom(name),
          ["text", ` ${minutes} more ${minutes === "1" ? "minute" : "minutes"} for `],
          task,
        ];
      }
      case "resume":
        return ["resumed", ["text", " "], whom(e.detail)];
      case "restore":
        return ["restored the database", ["text", ` ${e.detail}`]];
      case "release": {
        // Only the lead or a person releases a task for someone else. An agent's own words are its reason.
        const [, name, why, rest] =
          (["lead", "person"].includes(e.agent) && e.detail.match(/^([a-z0-9-]+) (was stopped|left)(?:; ([^]*))?$/)) ||
          [];
        if (name)
          return [
            "released",
            ["text", " "],
            task,
            ["text", " because "],
            whom(name),
            ["text", ` ${why}.`],
            ...(rest ? [["quiet", ` ${rest[0].toUpperCase()}${rest.slice(1)}.`]] : []),
          ];
      }
    }
    const known = (e.task && tasks.get(e.task)?.title === words) || e.action === "add"; // The title is already in the sentence.
    if (!task) return [e.action === "note" ? "posted a note" : ON_TASK[e.action] || e.action, ...quiet];
    return [ON_TASK[e.action] || e.action, ["text", " "], task, ...(known ? [] : quiet)];
  }

  function event(e, tasks, about = {}) {
    if (e.action === "end")
      return [
        e.agent === about.agent ? ["text", "Was "] : ["agent", e.agent],
        ["text", e.agent === about.agent ? "" : " was "],
        ["alarm", "ended"],
        ["text", " by crew for going on after a stop"],
        ["quiet", `: ${e.detail}`],
      ];
    if (e.action === "expire") {
      const own = e.agent === about.agent,
        task = e.task === about.task ? ["text", "this task"] : ["task", e.task];
      return [
        ...(own
          ? [["text", "Claim on "]]
          : [
              ["agent", e.agent],
              ["text", "'s claim on "],
            ]),
        task,
        ["text", " "],
        ["alarm", "expired"],
      ];
    }
    const [verb, ...rest] = sentence(e, tasks, about),
      kind = ALARMS.includes(e.action) ? "alarm" : "verb";
    if (e.agent === about.agent) return [[kind, verb[0].toUpperCase() + verb.slice(1)], ...rest];
    return [["agent", e.agent], ["text", " "], [kind, verb], ...rest];
  }
  const eventText = (e, tasks) =>
    event(e, tasks)
      .map(([kind, value]) =>
        kind === "task" ? `#${value} ${tasks.get(value).title}` : kind === "id" ? `#${value}` : value,
      )
      .join("");
  const plain = words =>
    words.map(([kind, value]) => (kind === "task" || kind === "id" ? `#${value}` : value)).join("");

  function span(seconds) {
    const s = Math.max(0, Math.round(seconds)),
      m = Math.floor(s / 60),
      hours = Math.floor(s / 3600);
    return s < 60
      ? `${s}s`
      : s < 3600
        ? `${m}m`
        : s < 86400
          ? `${hours}h ${m % 60}m`
          : `${Math.floor(hours / 24)}d ${hours % 24}h`;
  }
  const CLOCK = new Intl.DateTimeFormat([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  const DAY = new Intl.DateTimeFormat([], { month: "short", day: "numeric" });
  const clock = at => CLOCK.format(at * 1000),
    day = at => DAY.format(at * 1000);
  const recent = (at, now) => now - at < 64800 || day(at) === day(now); // Within 18 hours the clock alone is clear, even past midnight.
  const when = (at, now) => (recent(at, now) ? clock(at) : `${day(at)} ${clock(at)}`);

  const stopped = (stop, by, now) => [
    stop.target === "*" ? ["text", "The whole team"] : ["agent", stop.target],
    ["text", " "],
    ["alarm", "stopped"],
    ...(by
      ? [
          ["text", " by "],
          ["agent", by],
        ]
      : []),
    ["text", ` at ${when(stop.at, now)}, ${span(now - stop.at)} ago`],
    ["quiet", `: ${stop.reason}`],
  ];
  const expired = (task, now) => [
    ["agent", task.owner],
    ["text", "'s claim on "],
    ["id", task.id],
    ["text", " "],
    ["alarm", "expired"],
    [
      "text",
      ` ${span(now - task.lease_until)} ago. ${task.waiting_for.length ? "It is waiting for other tasks." : "Anyone can claim it."}`,
    ],
  ];
  const failed = (e, now) => [
    ["agent", e.agent],
    ["text", " "],
    ["alarm", ON_TASK[e.action]],
    ["text", " "],
    ["id", e.task],
    ["text", ` ${span(now - e.at)} ago`],
    ["quiet", `: ${e.detail}`],
  ];

  // A landing that failed is a problem until its reviewer tries again or no longer has the review. A stop has a notice of its own,
  // so a landing that it refused is left out. With more than three problems, those of one kind share a line.
  const LISTED = 6;
  function problems(state, by) {
    const now = state.now,
      team = state.stops.filter(s => s.target === "*"),
      agents = state.stops.filter(s => s.target !== "*");
    const late = state.tasks.filter(t => t.state === "expired"),
      tries = new Map();
    for (const e of state.events) {
      if (["submit", "review", "release", "land-start", "land-failed"].includes(e.action)) tries.set(e.task, e);
      if (e.action === "restore") tries.clear();
    }
    const refused = state.tasks
      .filter(t => t.state === "review")
      .map(t => tries.get(t.id))
      .filter(e => e?.action === "land-failed" && !/^(you are|the team is) stopped: /.test(e.detail));
    const share = team.length + agents.length + late.length + refused.length > 3;
    const lines = (kind, list, key, words, title, name) =>
      !share || list.length < 2
        ? list.map(x => ({ key: `${kind}-${key(x)}`, kind, words: words(x) }))
        : [
            {
              key: kind,
              kind,
              words: [
                ["alarm", title(list.length)],
                ["text", ": "],
                ...list.slice(0, LISTED).flatMap((x, i) => [...(i ? [["text", ", "]] : []), name(x)]),
                ...(list.length > LISTED ? [["text", ` and ${list.length - LISTED} more`]] : []),
              ],
            },
          ];
    const stop = s => stopped(s, by(s), now);
    return [
      ...lines("stopped", team, s => s.target, stop),
      ...lines(
        "stopped",
        agents,
        s => s.target,
        stop,
        n => `${n} agents stopped`,
        s => ["agent", s.target],
      ),
      ...lines(
        "expired",
        late,
        t => t.id,
        t => expired(t, now),
        n => `${n} claims expired`,
        t => ["id", t.id],
      ),
      ...lines(
        "failed",
        refused,
        e => e.task,
        e => failed(e, now),
        n => `${n} landings failed`,
        e => ["id", e.task],
      ),
    ];
  }

  // The lead decides how many minutes a claim lasts, and only the lead adds more. crew asks it to at the same moments as the
  // board warns here: with 10 minutes left, or half of a task under 20 minutes, and after 15 minutes without a sign of life.
  // This gives:
  //
  //   text, alarm   what to say about the claim, and whether it is a warning
  //   look          "active", "expires", "quiet" or "expired", and for a review "review", "quiet" or "landing"
  //   left, part    the seconds left, and which part they are of the task's own minutes, from 0 to 1
  //   time          the same in words: 24m of 45m left
  //   full          all of it in one sentence: Active 2m ago, 24m of 45m left
  //   tip           that with who can change it, for a tooltip
  //
  // A review has no time limit. For a task in review, `left` is Infinity, `part` is 1, and `time` says for how long its
  // reviewer has had it, or for how long it has waited for one. A person who reviews shows no sign of life here.
  const WARNING = 600,
    QUIET = 900;
  const active = (at, now) => (now - at < 60 ? "active now" : `active ${span(now - at)} ago`);
  const whole = seconds => (seconds % 3600 ? span(seconds) : `${seconds / 3600}h`); // How long a task may take: 45m, 1h, 1h 30m.
  const capital = text => text[0].toUpperCase() + text.slice(1);
  function review(task, state) {
    const { now } = state,
      seen = state.agents.find(a => a.name === task.owner)?.seen_at,
      quiet = seen !== undefined && now - seen >= QUIET;
    const look = task.state === "landing" ? "landing" : quiet ? "quiet" : "review";
    const text = !task.owner
      ? "waiting for a reviewer"
      : seen === undefined
        ? "in review"
        : look === "quiet"
          ? `quiet ${span(now - seen)}`
          : active(seen, now);
    const time = `${task.owner ? "in review " : ""}for ${span(now - task.since)}`;
    const full = capital(!task.owner ? `${text} ${time}` : seen === undefined ? time : `${text}, ${time}`);
    return {
      look,
      text,
      alarm: look === "quiet",
      left: Infinity,
      part: 1,
      time,
      full,
      tip: `${full}\nA review has no time limit.`,
    };
  }
  function claim(task, state) {
    if (task.state === "review" || task.state === "landing") return review(task, state);
    const { now } = state,
      left = task.lease_until - now,
      all = task.minutes * 60,
      seen = state.agents.find(a => a.name === task.owner).seen_at;
    const look =
      left <= 0 ? "expired" : left <= Math.min(WARNING, all / 2) ? "expires" : now - seen >= QUIET ? "quiet" : "active";
    const text =
      look === "expired"
        ? `claim expired ${span(-left)} ago`
        : look === "expires"
          ? `claim expires in ${span(left)}`
          : look === "quiet"
            ? `quiet ${span(now - seen)}`
            : active(seen, now);
    const time = left > all ? `${span(left)} left` : `${span(left)} of ${whole(all)} left`;
    const full = capital(look === "expired" ? text : `${look === "expires" ? active(seen, now) : text}, ${time}`);
    return {
      look,
      text,
      alarm: ["expires", "quiet", "expired"].includes(look),
      left: Math.max(0, left),
      part: Math.max(0, Math.min(1, left / all)),
      time,
      full,
      tip: left > 0 ? `${full}\nOnly the lead can give more time.` : full,
    };
  }

  // How far a timeline of this many seconds looks ahead: to the end of the longest claim, but never for most of its width.
  const ahead = (state, range) =>
    Math.max(
      range * 0.06,
      Math.min(
        range * 0.35,
        Math.max(0, ...state.tasks.filter(t => t.state === "claimed").map(t => t.lease_until - state.now)),
      ),
    );

  // A length of time that someone chose: 1 hour, 90 minutes, 5 days. After "last", one of them needs no number: the last hour.
  const amount = seconds => {
    const [size, unit] = [
      [86400, "day"],
      [3600, "hour"],
      [60, "minute"],
    ].find(([size]) => seconds % size === 0);
    return `${seconds / size} ${unit}${seconds === size ? "" : "s"}`;
  };
  const lately = seconds => amount(seconds).replace(/^1 /, "");

  // What a connection between an author, a reviewer and main says. It comes from handovers in common.js.
  const handover = (x, task, reason, now) => {
    const wait = span((x.end ?? now) - x.start);
    const said =
      x.kind === "land"
        ? `Landed by ${x.from} at ${when(x.end, now)}`
        : x.kind === "return"
          ? `Returned to ${x.to} by ${x.from} at ${when(x.end, now)}${reason ? `: ${reason}` : ""}`
          : `${x.before.kind === "review" ? "Released" : "Sent to review"} by ${x.from}, ${x.to ? `taken by ${x.to} after` : "waiting for a reviewer for"} ${wait}`;
    const where = [task.pr && `PR ${task.pr}`, task.branch].filter(Boolean).join(", ");
    return [`#${task.id} ${task.title}`, said, where].filter(Boolean).join("\n");
  };

  const last = (claim, tasks, now) => [
    ...event({ action: claim.outcome, agent: claim.agent, task: claim.task, detail: "" }, tasks, {
      agent: claim.agent,
    }),
    ["text", `${claim.outcome === "expire" ? "" : ","} ${span(now - claim.end)} ago`],
  ];
  const inherited = (parent, owner) => [
    ["text", "This is part of "],
    ["task", parent.id],
    [
      "text",
      owner
        ? `, which now comes after these. ${owner} had already claimed this task and can carry on.`
        : ", which comes after these.",
    ],
  ];

  return {
    event,
    eventText,
    plain,
    span,
    clock,
    day,
    recent,
    when,
    problems,
    stopped,
    expired,
    failed,
    last,
    inherited,
    handover,
    claim,
    active,
    ahead,
    WARNING,
    // The state of a task, of an agent, and how a claim ended.
    state: {
      waiting: "Waiting",
      ready: "Ready",
      claimed: "In progress",
      review: "In review",
      landing: "Landing",
      done: "Done",
      expired: "Claim expired",
    },
    agent: {
      working: "Working",
      reviewing: "Reviewing",
      landing: "Landing",
      idle: "Idle",
      stopped: "Stopped",
      expired: "Claim expired",
      left: "Left",
    },
    outcome: {
      live: "In progress",
      submit: "Sent to review",
      review: "In review",
      return: "Returned",
      landing: "Landing",
      land: "Landed",
      done: "Done, no code",
      split: "Split into subtasks",
      release: "Released",
      stop: "Released by a stop",
      expire: "Claim expired",
    },
    free: "Free for anyone",
    allowed: "Allowed to work", // An agent that nobody has stopped.
    noReviewer: "Waiting for a reviewer", // A task in review that nobody has taken.
    reviewing: "Reads what others wrote, and lands or returns it.", // What a reviewer does.
    // What an agent is on the team, by its role in the state, and a person who reviews.
    roles: { helper: "Helper", reviewer: "Reviewer", lead: "Lead", person: "Person" },
    times: n => (n === 1 ? "once" : n === 2 ? "twice" : `${n} times`), // How often a task was returned.
    pr: number => `PR ${number}`, // Never with a #, which means a task.
    // An agent's figures.
    figure: {
      done: "tasks done",
      median: "median time per task",
      expired: "claims expired",
      released: "released or split",
      busy: "of its time on tasks",
      reviewed: "reviews done",
      failed: "failed landings",
      landed: "landed on main",
      add: "tasks added",
      announce: "announcements made",
      stop: "stops given", // Of the lead or a person.
    },
    one: {
      // For a count of one.
      done: "task done",
      expired: "claim expired",
      failed: "failed landing",
      reviewed: "review done",
      add: "task added",
      announce: "announcement made",
      stop: "stop given",
    },
    // Headings and labels.
    label: {
      back: "Back to the board",
      activity: "Activity",
      notes: "Notes",
      history: "History",
      timeline: "Timeline",
      claims: "Claims",
      landed: "Landed",
      everyone: "To everyone",
      agents: "Agents",
      description: "Description",
      subtasks: "Subtasks",
      partOf: "Part of",
      after: "Comes after",
      neededBy: "Needed by",
      waiting: "Waiting for",
      assigned: "Assigned to",
      seen: "Last seen",
      joined: "Joined",
      branch: "Branch",
      pullRequest: "Pull request",
      review: "Review",
      reviewers: "Reviewers",
      reviewed: "Reviewed",
      returned: "Returned",
      addedBy: "Added by",
      left: "left",
      task: "Task",
      state: "State",
      claim: "Claim",
      workingOn: "Working on",
      started: "Started",
      outcome: "Outcome",
      took: "Took",
      commit: "Commit",
      summary: "Summary",
      about: "About this task",
      newest: "newest first",
      live: "Live",
      notLive: "Not updating",
      life: "Sign of life",
      timeLeft: "time left on a claim",
      onTasks: "Time on tasks",
      filter: "Filter tasks and agents",
      design: "Board design",
      theme: "Theme",
      range: "Time shown",
      last: "Last",
      allTime: "All time",
      otherTime: "Other",
      howMany: "How many",
      unit: "Unit of time",
      show: "Show",
      agent: "Agent",
      author: "Author",
      reviewer: "Reviewer",
      doneBy: "Done by",
      wasWith: "Was with", // Who has a task, by its state.
    },
    // What to say when there is nothing to show.
    none: {
      match: "No match.",
      tasks: 'No tasks yet. Add one with .crew/crew add "Title".',
      agents: "No agents yet. Start one and have it run .crew/crew join.",
      waiting: "No task is waiting.",
      ready: "No task is ready.",
      claimed: "No task is in progress.",
      review: "No task is in review.",
      done: "No task is done yet.",
      notes: "No notes yet.",
      activity: "Nothing has happened yet.",
      claims: "No claims yet.",
      inRange: "No claims in the time shown.",
      landed: "No landings yet.",
      subtasks: "No subtasks.",
      held: "No task",
      free: "Every agent has a task.",
      assigned: "No assignment",
      median: "None yet",
      task: id => `There is no task #${id}.`,
      agent: name => `No agent is called ${name}.`,
    },
    // The lead and a person act too, but they claim no tasks. The lead is among the agents once it has taken a review.
    boss: {
      lead: "Runs the team from the main checkout. It claims no tasks, but it can review them.",
      person: "A human at the terminal, not one of the agents.",
    },
    role: { lead: "Runs the team", person: "At the terminal" },
    // The looks of the designs, by the names that theme.js knows.
    look: {
      light: "Light",
      dark: "Dark",
      bone: "Bone",
      black: "Subway black",
      watch: "Watch",
      negative: "Negative",
      dial: "Yellow dial",
      blue: "Blue signs",
      sheets: "White sheets",
    },
    switchTo: look => `Switch to ${look}`,
    // How much time a board shows: a number of seconds, or "all". A board offers these, all of it, and any other.
    ranges: [3600, 14400, 43200, 172800],
    unit: { minutes: "minutes", hours: "hours", days: "days" },
    amount,
    lastTime: range => (range === "all" ? "All time" : `Last ${lately(range)}`),
    within: range => (range === "all" ? "in total" : `in the last ${lately(range)}`),
    title: (project, page) => `${page ? `${page}, ` : ""}${project} crew`,
    member: (agent, now) =>
      [
        { reviewer: "Reviewer", lead: "Lead" }[agent.role],
        agent.branch ? `Branch ${agent.branch}` : "",
        `${agent.role === "lead" ? "Last" : `Joined ${span(now - agent.joined_at)} ago, last`} seen ${span(now - agent.seen_at)} ago`,
      ]
        .filter(Boolean)
        .join("\n"),
    took: (outcome, seconds, from) => `${outcome}, ${span(seconds)} from ${from}`,
    share: (done, all) => `${done} of ${all}`,
    expiredAgo: seconds => `expired ${span(seconds)} ago`,
    returnedAgo: seconds => `returned ${span(seconds)} ago`, // A task that still has to be fixed.
    carryOn: (owner, held, needs) =>
      `${owner} claimed this before ${held} was set to come after ${needs}, and can carry on.`,
    noHistory: reason => `Could not load the full history (${reason}).`,
    hidden: count => `${count} older ${count === 1 ? "task" : "tasks"} hidden. Filter to find them.`,
    offline: (reason, at) =>
      `Not updating (${reason}). Is crew board still running?${at ? ` This is the board as of ${clock(at)}.` : ""}`,
    loading: "Loading",
  };
})();
