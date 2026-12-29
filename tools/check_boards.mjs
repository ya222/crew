#!/usr/bin/env node
// Checks the board designs in a real browser, against a real crew project with a bit of everything in it.
//
//   node tools/check_boards.mjs                          all designs
//   node tools/check_boards.mjs tower classic            only these
//   node tools/check_boards.mjs --screenshots FOLDER     also saves a picture of every design, look, page and width
//
// It needs Node 22 or later, Python, Git and google-chrome, and uses no network. The project and the browser profile are
// in /var/tmp while it runs. CHROME=PATH picks another Chrome.

import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SOURCE = dirname(dirname(fileURLToPath(import.meta.url)));
const LOOKS = {
  // The dark looks that each control must offer, in this order. Light comes last.
  transit: ["bone", "black"],
  lineage: ["watch", "negative"],
  layers: ["dial", "blue", "sheets"],
  headquarters: ["dark"],
  tower: ["dark"],
  classic: ["dark"],
};
const sleep = ms => new Promise(done => setTimeout(done, ms));

// The project

// Runs crew commands in the installed copy with its clock set back, so that each one happened when the story says.
// "person" acts at a terminal without the marks of an agent, and "lead" with them.
const DRIVER = String.raw`
import contextlib, io, json, os, subprocess, sys, time
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
root, story, real = sys.argv[1], json.load(sys.stdin), time.time
loader = SourceFileLoader("crew", root + "/.crew/crew")
crew = module_from_spec(spec_from_loader("crew", loader))
sys.dont_write_bytecode = True
loader.exec_module(crew)
class Terminal(io.StringIO):
    isatty = lambda self: True
sys.stdin, start = Terminal(), real()
for ago, who, *words in story:
    at = start - ago * 60
    time.time = lambda: at + real() - start
    here = root if who in ("lead", "person") else root + "/.crew/worktrees/" + who
    os.chdir(here)
    os.environ.pop("AI_AGENT", None)
    if who != "person":
        os.environ["AI_AGENT"] = "1"
    if words[0] == "write":
        with open(words[1], "w") as file:
            file.write(words[2])
        subprocess.run("git add -A && git commit -qm work", shell=True, check=True)
        continue
    if words[0] == "send":  # What the guide tells a helper to do when its work is ready.
        subprocess.run("git push -q origin HEAD", shell=True, check=True)
        address = subprocess.run(["gh", "pr", "create", "--title", words[1], "--body", "What changed."], check=True,
                                 capture_output=True, text=True).stdout
        words = ["submit", address.strip()]
    if words[0] == "again":  # And after a review that returned it, with the same pull request.
        subprocess.run("git push -q origin HEAD", shell=True, check=True)
        words = ["submit", words[1]]
    refused, sys.argv = words[0] == "refused", ["crew", *(words[1:] if words[0] == "refused" else words)]
    said, failed = io.StringIO(), False
    with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
        try:
            crew.main()
        except SystemExit:
            failed = True
    if failed != refused:
        sys.exit(f"{who} {words}: {said.getvalue()}")
`;
const HOSTILE = '<img src=x onerror="window.hacked=1"> & <b>bold</b>';
const TITLES = {
  csv: "Import customer orders from CSV",
  parse: "Parse the CSV files",
  rows: "Validate every row before it is saved",
  twice: "Skip duplicates by external id",
  pdf: "Invoices as PDF, with the logo and the tax rules of the customer's own country",
  html: `Show ${HOSTILE} in titles as text`,
  search: "Search across all orders",
  load: "Load test at twice the peak",
  keys: "Rename the old config keys",
  rates: "Cache the exchange rates for an hour",
  books: "Check the totals with accounting",
  size: "Warn when an upload is too large",
  stock: "Sync stock levels with the warehouse",
  docs: "Write the release notes",
};
const T = Object.fromEntries(Object.keys(TITLES).map((name, i) => [name, i + 1])); // The IDs, in the order they are added.
const add = (ago, name, minutes, ...rest) => [
  ago,
  "lead",
  "add",
  TITLES[name],
  "--minutes",
  String(minutes),
  ...rest.map(String),
];
const join_ = (ago, name, ...flags) => [ago, "lead", "join", name, ...flags];
// The way of a finished task to main: its author sends it to review, and a reviewer lands it.
const land = (ago, author, reviewer, task, summary) => [
  [ago + 6, author, "send", summary],
  [ago + 4, reviewer, "review", String(task)],
  [ago, reviewer, "land", String(task), summary],
];
const file = (ago, who, name, text = "ok\n") => [ago, who, "write", `${name}.txt`, text];
// [minutes ago, who, command and arguments]. Oldest first.
const STORY = [
  [200, "lead", "announce", "Keep the public API as it is. <b>Read</b> the notes of #999 first."],
  add(
    199,
    "csv",
    45,
    "--body",
    "Orders arrive as CSV files.\n\n- One file for each shop\n- <script>window.hacked = 1</script> stays text\n- #999 does not exist, and #2 does",
  ),
  add(199, "parse", 30, "--parent", 1),
  add(198, "rows", 45, "--parent", 1, "--after", 2),
  add(198, "twice", 45, "--parent", 1),
  add(198, "pdf", 60),
  add(197, "html", 60, "--body", HOSTILE),
  add(197, "search", 50, "--after", 1),
  add(197, "load", 90, "--after", 5, 7),
  add(196, "keys", 15),
  add(196, "rates", 40),
  [195, "person", "add", TITLES.books, "--minutes", "30"],
  add(195, "size", 45),
  add(195, "stock", 60),
  add(195, "docs", 30, "--after", 8),
  ...["ada", "grace", "alan", "hedy", "katherine", "edsger", "radia", "dennis"].map((name, i) =>
    join_(194 - i / 10, name),
  ),
  join_(193, "lin", "--reviewer"),
  join_(193, "kay", "--reviewer"),
  [193, "lead", "assign", "1", "ada", "grace"],
  [190, "ada", "claim", "2"],
  [185, "grace", "claim", "4"],
  [180, "ada", "note", `Quotes inside quotes work. ${HOSTILE}`],
  file(177, "ada", "parse"),
  ...land(170, "ada", "lin", 2, "Parses all 214 sample files"),
  [165, "grace", "release", "Needs the external id, which #999 was to add"],
  [163, "lead", "requeue", "4"],
  [160, "dennis", "claim", "9"],
  [150, "dennis", "done", "The old keys were already gone"],
  [149, "dennis", "leave"],
  [140, "hedy", "claim", String(T.stock)],
  [130, "hedy", "split", "Read the stock feed", "Write the stock table", "Alert when a count is negative"],
  [125, "lead", "stop", "Wrong branch", "--agent", "grace"],
  [122, "person", "resume", "grace"],
  [121, "lead", "add", "Round the totals to whole cents", "--minutes", "30"],
  [121, "lead", "add", "Show the delivery date", "--minutes", "30"],
  [121, "lead", "add", "Sort the shops by name", "--minutes", "30"],
  [118, "katherine", "claim", "15"],
  file(107, "katherine", "stock"),
  ...land(100, "katherine", "kay", 15, "Reads the feed every 5 minutes"),
  // The lead reviews too: it returns this one once, and then lands it.
  [98, "alan", "claim", "18"],
  file(92, "alan", "cents"),
  [90, "alan", "send", "Rounds half to even"],
  [89, "hedy", "claim", "20"],
  [88, "lead", "review", "18"],
  [84, "lead", "return", "18", "The cents of a refund are still wrong"],
  [83, "alan", "claim", "18"],
  file(78, "alan", "cents", "refunds\n"),
  [77, "alan", "again", "36"],
  [76, "lead", "review", "18"],
  [73, "lead", "land", "18", "Rounds half to even, refunds too"],
  [70, "alan", "claim", String(T.pdf)],
  file(66, "hedy", "shops"),
  [65, "hedy", "send", "Sorts without regard to case"],
  [60, "hedy", "claim", String(T.rates)],
  [55, "hedy", "note", "Two sources disagree. I am comparing them."],
  [48, "edsger", "claim", String(T.html)],
  [45, "katherine", "claim", "19"],
  [40, "grace", "claim", "3"],
  [30, "lead", "stop", "Rewriting the page from scratch", "--agent", "edsger"],
  [29, "lead", "note", "Start again from main, and keep the change small.", "--task", String(T.html)],
  file(26, "katherine", "delivery"),
  [25, "katherine", "send", "In the time zone of the customer"],
  [22, "radia", "claim", "--any", "16"],
  [20, "ada", "claim", "--any", String(T.size)],
  [18, "lead", "renew", String(T.pdf), "45"],
  [15, "katherine", "claim", "--any", "4"],
  [12, "lead", "review", "20"],
  [10, "person", "note", "Accounting is back on Monday.", "--task", String(T.books)],
  file(9, "ada", "FAILS"),
  [8, "ada", "send", "Limit is 20 MB"],
  [6, "lin", "review", String(T.size)],
  [4, "lin", "refused", "land", String(T.size), "Limit is 20 MB"],
  [3, "ada", "claim", "--any", "17"],
  [2, "alan", "status"],
  [1, "grace", "status"],
  file(1, "katherine", "twice"),
  [1, "katherine", "send", "Skips 1,204 duplicates"],
  [0.5, "kay", "review", "4"],
];

export async function startProject() {
  const root = mkdtempSync("/var/tmp/crew-check-boards-"),
    project = join(root, "shop"),
    hold = join(root, "hold"),
    github = join(root, "github"), // tools/fake_github keeps the other side of the project here.
    running = [];
  const env = {
    ...process.env,
    HOLD: hold,
    FAKE_GITHUB: github,
    PATH: `${join(SOURCE, "tools/fake_github")}:${process.env.PATH}`,
    GIT_CONFIG_GLOBAL: "/dev/null",
    ...Object.fromEntries(
      ["AUTHOR", "COMMITTER"].flatMap(role => [
        [`GIT_${role}_NAME`, "t"],
        [`GIT_${role}_EMAIL`, "t@example.invalid"],
      ]),
    ),
  };
  for (const name of ["CLAUDECODE", "AI_AGENT", "GIT_SSH", "GIT_SSH_COMMAND"]) delete env[name];
  const run = (cwd, command, args, more = {}) => {
    const { status, stdout, stderr, error } = spawnSync(command, args, {
      cwd,
      env: { ...env, ...more.env },
      input: more.input,
      encoding: "utf8",
    });
    if (error || status)
      throw new Error(`${command} ${args.slice(0, 6).join(" ")} failed: ${error?.message || stdout + stderr}`);
    return stdout;
  };
  const stop = async () => {
    rmSync(hold, { force: true }); // Lets the landing end.
    for (const child of running) {
      child.kill();
      if (child.exitCode === null && !child.signalCode) await new Promise(done => child.once("exit", done));
    }
    rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  };
  try {
    mkdirSync(project);
    run(project, "git", ["init", "-qb", "main"]);
    run(project, "git", ["init", "-qb", "main", "--bare", join(github, "owner/shop.git")]);
    run(project, "git", ["remote", "add", "origin", "git@github.com:owner/shop.git"]);
    // A landing fails if there is a file that says so, and takes as long as the file "hold" is there.
    run(SOURCE, "python3", [
      "crew",
      "install",
      project,
      "--check",
      'test ! -e FAILS.txt && while test -e "$HOLD"; do sleep .1; done',
    ]);
    run(project, "git", ["add", "-A"]);
    run(project, "git", ["commit", "-qm", "Start"]);
    run(project, "git", ["push", "-q", "origin", "main"]);
    run(project, "python3", ["-c", DRIVER, project], { input: JSON.stringify(STORY) });
    writeFileSync(hold, "");
    const crew = join(project, ".crew/crew"),
      port = await freePort();
    running.push(
      spawn(crew, ["land", "4", "Skips 1,204 duplicates"], {
        cwd: join(project, ".crew/worktrees/kay"),
        env: { ...env, AI_AGENT: "1" },
        stdio: "ignore",
      }),
    );
    const board = spawn(crew, ["board", "--port", String(port)], {
      cwd: project,
      env,
      stdio: ["ignore", "pipe", "inherit"],
    });
    running.push(board);
    await new Promise((done, fail) => {
      board.stdout.once("data", done);
      board.once("exit", () => fail(new Error("crew board did not start")));
    });
    const url = `http://127.0.0.1:${port}`,
      state = async () => (await fetch(`${url}/api/state`)).json();
    for (const end = Date.now() + 10000; !(await state()).tasks.some(t => t.state === "landing"); await sleep(50))
      if (Date.now() > end) throw new Error("the landing did not start");
    return {
      url,
      state,
      stop,
      project,
      act: (who, ...args) =>
        run(
          ["lead", "person"].includes(who) ? project : join(project, ".crew/worktrees", who),
          crew,
          args,
          who === "person" ? {} : { env: { AI_AGENT: "1" } },
        ),
    };
  } catch (error) {
    await stop();
    throw error;
  }
}
const freePort = () =>
  new Promise((done, fail) => {
    const server = createServer()
      .once("error", fail)
      .listen(0, "127.0.0.1", () => {
        const { port } = server.address();
        server.close(() => done(port));
      });
  });

// The browser

export async function startBrowser() {
  const profile = mkdtempSync("/var/tmp/crew-check-chrome-");
  const chrome = spawn(
    process.env.CHROME || "google-chrome",
    [
      "--headless=new",
      "--remote-debugging-port=0",
      `--user-data-dir=${profile}`,
      "--no-first-run",
      "--disable-gpu",
      "--mute-audio",
      "--disable-background-networking",
      "--disable-component-update",
      "--disable-background-timer-throttling",
      "--disable-renderer-backgrounding",
      "--disable-backgrounding-occluded-windows",
      "about:blank",
    ],
    // In a group of its own, so that it can be ended together with its helpers.
    { stdio: ["ignore", "ignore", "pipe"], detached: true },
  );
  const stop = async () => {
    // Chrome's helpers outlive it, and go on writing to the profile, on a slow machine for seconds. So all of them end
    // at once, and without a chance to write anything more.
    try {
      process.kill(-chrome.pid, "SIGKILL");
    } catch (error) {
      if (error.code !== "ESRCH") throw error; // They were gone already.
    }
    if (chrome.exitCode === null && !chrome.signalCode) await new Promise(done => chrome.once("exit", done));
    rmSync(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 });
  };
  try {
    const address = await new Promise((done, fail) => {
      let said = "";
      chrome.stderr.on("data", text => {
        const found = (said += text).match(/listening on (ws:\S+)/);
        if (found) done(found[1]);
      });
      chrome.once("error", fail).once("exit", () => fail(new Error(`Chrome did not start: ${said}`)));
    });
    const socket = new WebSocket(address),
      waiting = new Map(),
      pages = new Map();
    await new Promise((done, fail) => {
      socket.onopen = done;
      socket.onerror = () => fail(new Error("cannot talk to Chrome"));
    });
    let last = 0;
    socket.onmessage = ({ data }) => {
      const { id, result, error, method, params, sessionId } = JSON.parse(data);
      if (!id) {
        pages.get(sessionId)?.(method, params);
        return;
      }
      const { done, fail, what } = waiting.get(id);
      waiting.delete(id);
      if (error) fail(new Error(`${what}: ${error.message}`));
      else done(result);
    };
    const send = (method, params = {}, sessionId) =>
      new Promise((done, fail) => {
        waiting.set(++last, { done, fail, what: method });
        socket.send(JSON.stringify({ id: last, method, params, sessionId }));
      });
    return { stop, openPage: () => openPage(send, pages) };
  } catch (error) {
    await stop();
    throw error;
  }
}

async function openPage(send, pages) {
  const { browserContextId } = await send("Target.createBrowserContext"); // With its own localStorage, so designs can be checked at the same time.
  const { targetId } = await send("Target.createTarget", { url: "about:blank", newWindow: true, browserContextId }),
    { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  const errors = [],
    call = (method, params) => send(method, params, sessionId);
  let loaded = null;
  pages.set(sessionId, (method, params) => {
    if (method === "Page.loadEventFired") loaded?.();
    if (method === "Runtime.exceptionThrown")
      errors.push(params.exceptionDetails.exception?.description || params.exceptionDetails.text);
    if (method === "Runtime.consoleAPICalled" && ["error", "warning", "assert"].includes(params.type))
      errors.push(params.args.map(arg => arg.description || arg.value).join(" "));
    if (method === "Log.entryAdded" && params.entry.level === "error")
      errors.push(`${params.entry.text} ${params.entry.url || ""}`);
  });
  for (const domain of ["Page", "Runtime", "Log", "Network"]) await call(`${domain}.enable`);
  const page = {
    errors,
    call,
    async js(expression) {
      const { result, exceptionDetails } = await call("Runtime.evaluate", {
        expression,
        awaitPromise: true,
        returnByValue: true,
      });
      if (exceptionDetails)
        throw new Error(
          `${exceptionDetails.exception?.description || exceptionDetails.text}\nin ${expression.slice(0, 200)}`,
        );
      return result.value;
    },
    async open(url) {
      const done = new Promise(done => {
        loaded = done;
      });
      await call("Page.navigate", { url });
      await done;
    },
    async until(expression, what, limit = 6000) {
      for (const end = Date.now() + limit; ; await sleep(40)) {
        if (await page.js(`Boolean(${expression})`)) return true;
        if (Date.now() > end) throw new Error(`waited in vain for ${what}`);
      }
    },
    size: (width, height) =>
      call("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false }),
    async system(dark) {
      await call("Emulation.setEmulatedMedia", {
        features: [
          { name: "prefers-color-scheme", value: dark ? "dark" : "light" },
          { name: "prefers-reduced-motion", value: "reduce" },
        ],
      });
      // The page hears of it a moment later, and draws what it heard in the frame after that. On a slow machine that moment
      // can be long, so this waits until a board has the look that it should have by now.
      await page.until(
        `(() => {
          if (matchMedia("(prefers-color-scheme: dark)").matches !== ${dark}) return false;
          const board = document.querySelector("script[data-looks]")?.dataset;
          if (!board) return true;
          const chosen = localStorage.getItem("crew-theme-" + board.design);
          return document.documentElement.dataset.look === (chosen || (${dark} ? board.looks.split(" ")[0] : "light"));
        })()`,
        "the colours of the system",
      );
      await page.js("new Promise(done => requestAnimationFrame(() => setTimeout(done, 60)))");
    },
    picture: async (format = "png") =>
      (await call("Page.captureScreenshot", { format, ...(format === "webp" ? { quality: 90 } : {}) })).data,
    async key(key, code = key, windowsVirtualKeyCode = 0) {
      for (const type of ["keyDown", "keyUp"])
        await call("Input.dispatchKeyEvent", { type, key, code, windowsVirtualKeyCode });
    },
  };
  return page;
}

// The checks

const PAGES = { overview: "", task: "#task-3", agent: "#agent-ada" };
const SAID = {
  // What each page must say, without spaces and in any case. Minutes may pass while this runs.
  "": [
    /edsgerstoppedbyleadat\d\d:\d\d,3\dmago:rewritingthepagefromscratch/,
    /hedy'sclaimon#10expired2\dmago\.anyonecanclaimit\./,
    /linfailedtoland#12\dmago:checkfailedwithexitcode1;nothingwasmerged/,
    /active[234]mago/,
    /claimexpiresin[2345]m/,
    /quiet2\dm/,
    /keepthepublicapiasitis\.<b>read<\/b>thenotesof#999first\./,
    /accountingisbackonmonday/,
    /inreview/,
    /waitingforareviewer/,
  ],
  "#task-1": [/-<script>window\.hacked=1<\/script>staystext/, /#999doesnotexist,and#2does/, /1of3/],
  "#task-2": [
    /quotesinsidequoteswork\.<imgsrc=xonerror="window\.hacked=1">&<b>bold<\/b>/,
    /parsesall214samplefiles/,
    /landed/,
  ],
  "#task-3": [/active[123]mago,[2345]mof45mleft/, /inprogress/, /parsethecsvfiles/],
  "#task-4": [/inreviewfor/, /released/],
  "#task-5": [/active[234]mago,2\dmof1hleft/, /leadgavealan45moreminutesforthistask/, /loadtestattwicethepeak/],
  "#task-6": [/startagainfrommain,andkeepthechangesmall/],
  "#task-10": [/expired2\dmago/, /hedy/, /twosourcesdisagree/],
  "#task-12": [/inreviewfor/, /author:?ada/, /reviewer:?lin/],
  "#task-18": [/author:?alan/, /reviewer:?lead/, /returned:?once/, /thecentsofarefundarestillwrong/],
  "#task-19": [/inreview/, /author:?katherine/, /reviewer:?waitingforareviewerfor2\dm/],
  "#task-20": [/inreviewfor/, /author:?hedy/, /reviewer:?lead/],
  "#task-9999": [/thereisnotask#9999\./],
  "#agent-ada": [
    /crew\/17-alert-when-a-count-is-negative/,
    /1taskdone|taskdone1|tasksdone1/,
    /sent#12.*toreview:pr39/,
    /active\dmago/,
    /5\dmof1hleft/,
  ],
  "#agent-alan": [/leadgavealan45moreminutesfor#5/, /2\dmof1hleft/],
  "#agent-edsger": [/stoppedbylead/, /rewritingthepagefromscratch/],
  "#agent-dennis": [/left/, /theoldkeyswerealreadygone/],
  "#agent-lead": [/runstheteamfromthemaincheckout/, /tasksadded/, /stoppededsger/],
  "#agent-nobody": [/noagentiscallednobody\./],
};
// Every event of these must read as words.js says it.
const HISTORIES = [
  "task=1",
  "task=3",
  "task=4",
  "task=5",
  "task=6",
  "task=12",
  "task=13",
  "task=18",
  "agent=ada",
  "agent=grace",
  "agent=lead",
];

// Runs in the page. What can be read, and what only shows in a tooltip or to a screen reader.
const TEXT = `(document.body.innerText + document.querySelector("main").textContent).replace(/\\s+/g, "").toLowerCase()`;
const NAMES = `[...document.querySelectorAll("[aria-label], [data-tip]")].map(node => (node.getAttribute("aria-label") || "") + "\\n" + (node.dataset.tip || "")).join("\\n")`;
// How much of a picture is a dark ground with a visible tint, in percent. A square counts when most of it is dark and tinted.
const TINTED = `async picture => {
  const image = new Image(), canvas = document.createElement("canvas"), side = 8;
  image.src = "data:image/png;base64," + picture;
  await image.decode();
  Object.assign(canvas, { width: image.width, height: image.height });
  const pen = canvas.getContext("2d", { willReadFrequently: true });
  pen.drawImage(image, 0, 0);
  const { data } = pen.getImageData(0, 0, image.width, image.height);
  let tinted = 0, all = 0;
  for (let y = 0; y + side <= image.height; y += side) for (let x = 0; x + side <= image.width; x += side, all++) {
    let count = 0;
    for (let i = 0; i < side * side; i++) {
      const at = 4 * ((y + (i / side | 0)) * image.width + x + i % side), high = Math.max(data[at], data[at + 1], data[at + 2]), low = Math.min(data[at], data[at + 1], data[at + 2]);
      if (high < 110 && high - low > 14) count++;
    }
    if (count > side * side * .6) tinted++;
  }
  return tinted / all * 100;
}`;

// Runs `work` in the page, which can show a state that is made up, and look for words in what the board then says. All of it
// happens at once, so the board never mixes it with an answer of the server.
const madeUp = work => `(() => {
  const real = data, field = document.getElementById("filter"), now = real.now;
  const task = (id, title, state, more) => ({
    id, parent: null, title, body: "", state, owner: null, lease_until: null, minutes: 30, created_by: "lead", created_at: now - 600,
    branch: null, pr: null, author: null, notes: 0, since: now - 60, needs: [], waiting_for: [], ...more });
  const plain = text => text.replace(/\\s+/g, "").toLowerCase();
  const show = (tasks, more) => {
    data = { ...real, claims: [], events: [], stops: [], announcements: [], notes: [], landed: [],
      agents: real.agents.filter(a => ["ada", "lin"].includes(a.name)).map(a => ({ ...a, assigned: null })), tasks, ...more };
    redraw();
    return document.querySelector("main").innerText;
  };
  const says = words => {
    if (!plain(document.body.innerText).includes(plain(words))) throw new Error("does not say: " + words);
  };
  try {
    ${work}
  } finally {
    data = real;
    field.value = "";
    redraw();
  }
})()`;

async function checkDesign(name, { board, browser, folder }) {
  const page = await browser.openPage(),
    wrong = [],
    looks = LOOKS[name],
    url = `${board.url}/${name}`;
  let made = 0;
  const check = (what, right, detail = "") => {
    made++;
    if (!right) wrong.push(detail ? `${what}: ${detail}` : what);
  };
  const attempt = async (what, work) => {
    try {
      await work();
      check(what, true);
    } catch (error) {
      check(what, false, error.message.split("\n")[0]);
    }
  };
  const ready = () =>
    page.until(
      `typeof data === "object" && data && document.querySelector("select#design").options.length === 6`,
      "the board",
    );
  const open = async (hash = "", design = name) => {
    await page.open("about:blank");
    await page.open(`${board.url}/${design}${hash}`);
    await ready();
  };
  const look = () => page.js(`document.documentElement.dataset.theme + " " + document.documentElement.dataset.look`);
  const expected = wanted => `${wanted === "light" ? "light" : "dark"} ${wanted}`;
  const choose = wanted =>
    page.js(`(() => {
    const control = document.querySelector("#theme .crew-theme"), option = control.querySelector('input[value="${wanted}"]');
    if (option) option.click(); else if (document.documentElement.dataset.look !== "${wanted}") control.click();
  })()`);
  const quiet = where => {
    check(`no errors in the console, ${where}`, !page.errors.length, page.errors.splice(0).join(" | "));
  };

  await page.system(false);
  await page.size(1600, 950);
  await open();
  const state = await board.state();

  // What each page says
  for (const [hash, texts] of Object.entries(SAID)) {
    if (hash) await page.js(`void (location.hash = "${hash}")`);
    await attempt(`${hash || "the overview"} says what it should`, async () => {
      for (const text of texts) await page.until(`${text}.test(${TEXT})`, `${text}`, 4000);
    });
  }
  await page.js(`void (location.hash = "board")`);
  await sleep(60);
  const all = await page.js(`document.body.textContent + "\\n" + ${NAMES}`);
  for (const task of state.tasks)
    check(
      `the overview has task #${task.id}`,
      all.includes(task.title) ||
        (all.includes(`#${task.id}`) && all.replace(/\s/g, "").includes(task.title.replace(/\s/g, "").slice(0, 12))),
    );
  for (const agent of state.agents) check(`the overview has ${agent.name}`, all.includes(agent.name));
  check(
    "text with HTML in it stays text",
    await page.js(`window.hacked === undefined && !document.querySelector("main :is(img, script)")`),
  );

  // Reviews
  for (const [who, role] of [
    ["lin", "Reviewer"],
    ["lead", "Lead"],
  ])
    check(
      `the overview has ${who} among the agents, as ${role}`,
      await page.js(`(() => {
        const named = [...document.querySelectorAll("[data-tip], [aria-label]")].map(node => (node.dataset.tip || "") + "\\n" + (node.getAttribute("aria-label") || ""));
        return Boolean(document.querySelector('main a[href="#agent-${who}"]')) && named.some(text => /\\b${who}\\b/.test(text) && /\\b${role}\\b/.test(text));
      })()`),
    );
  check(
    "the overview shows no branch",
    await page.js(
      `!data.tasks.some(t => t.branch && [...document.querySelectorAll("main *")].some(node => node.childNodes.length === 1 && node.textContent.trim() === t.branch))`,
    ),
  );
  const byId = id => state.tasks.find(t => t.id === id),
    opened = `target="_blank"][rel~="noopener"]`;
  await attempt("a connection between author and reviewer links to the pull request", async () => {
    const { pr, branch } = byId(12);
    await page.until(
      `[...document.querySelectorAll('main a[href="${state.repo}/pull/${pr}"][${opened}')].some(node => {
        node.dispatchEvent(new PointerEvent("pointermove", { bubbles: true }));
        const tip = document.getElementById("tip").textContent;
        return ["#12 ", "ada", "lin", "PR ${pr}", "${branch}"].every(part => tip.includes(part));
      })`,
      "a link with a tooltip",
      2000,
    );
  });
  await attempt("a finished task links to its branch, its pull request and its commit on GitHub", async () => {
    const { pr, branch } = byId(18),
      { commit_sha } = state.landed.find(l => l.task === 18);
    await page.js(`void (location.hash = "task-18")`);
    for (const path of [`tree/${branch}`, `pull/${pr}`, `commit/${commit_sha}`])
      await page.until(`document.querySelector('main a[href="${state.repo}/${path}"][${opened}')`, path, 2000);
  });
  await attempt("a branch is no link before there is a pull request", async () => {
    await page.js(`void (location.hash = "task-3")`);
    await page.until(`${TEXT}.includes("${byId(3).branch}")`, "the branch", 2000);
    check("nothing on GitHub yet", await page.js(`!document.querySelector('main a[href*="/tree/${byId(3).branch}"]')`));
  });

  // Every design takes its sentences from words.js, so all six say the same if each says exactly that.
  for (const which of HISTORIES) {
    const [kind, value] = which.split("=");
    await page.js(`void (location.hash = "${kind}-${value}")`);
    await attempt(`the events of ${kind} ${value} read as in words.js`, () =>
      page.until(
        `(async () => {
      const { events } = await (await fetch("/api/history?${which}")).json(), tasks = new Map(data.tasks.map(t => [t.id, t])), text = ${TEXT};
      return events.length && events.filter(e => e.action !== "note").every(e => text.includes(CrewWords.event(e, tasks, { ${kind}: ${kind === "task" ? value : `"${value}"`} })
        .map(([kind, value]) => kind === "task" ? "#" + value + tasks.get(value).title : kind === "id" ? "#" + value : value).join("").replace(/\\s+/g, "").toLowerCase()));
    })()`,
        "every sentence",
        4000,
      ),
    );
  }

  // Getting around
  await attempt("links and the back button work", async () => {
    await page.js(`void (location.hash = "board")`);
    await page.until(`document.querySelector('a[href="#agent-ada"]')`, "a link to ada");
    await page.js(`document.querySelector('a[href="#agent-ada"]').click()`);
    await page.until(`/crew\\/17-alert/.test(${TEXT})`, "the page of ada");
    await page.js(`document.querySelector('a[href="#task-12"]').click()`);
    await page.until(`location.hash === "#task-12" && /addedby/.test(${TEXT})`, "the page of task 12");
    await page.js("history.back()");
    await page.until(`location.hash === "#agent-ada" && /crew\\/17-alert/.test(${TEXT})`, "the page of ada again");
    await page.js("history.back()");
    await page.until(
      `!/^#(task|agent)-/.test(location.hash) && !/back to the board/i.test(document.body.innerText)`,
      "the overview again",
    );
  });
  await attempt("opening something focuses its heading each time, and Escape goes back to the link", async () => {
    await open();
    for (const link of ["#agent-ada", "#agent-ada", "#task-12"]) {
      const key = await page.js(`(() => {
        const node = [...document.querySelectorAll('a[href="${link}"][data-key]')].find(x => x.checkVisibility());
        node.focus();
        location.hash = node.hash;
        redraw(); // As when news arrives before the page hears of it.
        return node.dataset.key;
      })()`);
      await page.until(
        `location.hash === "${link}" && "head" in document.activeElement.dataset`,
        `the heading of ${link}`,
      );
      // Not even the control of the looks, which keeps the focus after a click, gets in the way.
      await page.js(`document.querySelector("#theme input:checked, #theme button").focus()`);
      await page.key("Escape", "Escape", 27);
      await page.until(
        `location.hash === "#board" && document.activeElement.dataset.key === "${key}"`,
        `the link to ${link}, ${key}`,
      );
    }
  });
  await attempt("shows news without a reload", async () => {
    await page.js(`void (location.hash = "board")`);
    board.act("person", "note", `Fresh news for ${name}`, "--task", String(T.books));
    await page.until(`${TEXT}.includes("freshnewsfor${name}")`, "the new note", 5000);
  });
  // After its first answer, the page only gets what changed. Put together, that must be what the server has as a whole.
  // A page may add to the rows that it was given, and it puts the reviewers last.
  await attempt("has the whole state from the changes alone", async () => {
    const same = `(async () => {
      const has = (mine, sent) =>
        Array.isArray(sent) ? Array.isArray(mine) && mine.length === sent.length && sent.every((x, i) => has(mine[i], x))
        : sent && typeof sent === "object" ? Boolean(mine) && Object.keys(sent).every(key => has(mine[key], sent[key]))
        : mine === sent;
      const plain = state => ({ ...state, now: 0, agents: [...state.agents].sort((a, b) => (a.name < b.name ? -1 : 1)) });
      const whole = await (await fetch("/api/state")).json();
      return lastBody === "" && whole.version === have && has(plain(data), plain(whole));
    })()`;
    for (const end = Date.now() + 6000; !(await page.js(same)); await sleep(100))
      if (Date.now() > end) throw new Error("waited in vain for the same state");
  });
  const other = Object.keys(LOOKS)[(Object.keys(LOOKS).indexOf(name) + 1) % 6];
  await attempt("the design picker opens another design at the same place", async () => {
    await open("#task-3");
    check("the design picker shows this design", (await page.js(`document.querySelector("#design").value`)) === name);
    await page.js(
      `(() => { const list = document.querySelector("#design"); list.value = "${other}"; list.dispatchEvent(new Event("change", { bubbles: true })); })()`,
    );
    await page.until(`location.pathname === "/${other}" && location.hash === "#task-3"`, other);
  });
  quiet("while reading");

  // How much time it shows
  const opener = `document.querySelector('[data-range="other"], [data-range="pick"]')`;
  const counted = (seconds, text) =>
    page.until(
      `${TEXT}.includes(data.landed.filter(l => l.at > data.now - ${seconds}).length + "${text}") || ${TEXT}.includes(data.landed.filter(l => l.at > data.now - ${seconds}).length + "landed${text}")`,
      `the landings ${text}`,
    );
  const typed = async (number, unit) => {
    await page.js(`${opener}.click()`);
    await page.js(
      `(() => { const panel = document.querySelector(".crew-time"); panel.querySelector("input").value = "${number}"; panel.querySelector("select").value = "${unit}"; panel.querySelector("form button").click(); })()`,
    );
  };
  await attempt("shows any length of time, and counts the landings in it", async () => {
    await open();
    await counted(14400, "inthelast4hours");
    await typed(90, "minutes");
    await counted(5400, "inthelast90minutes");
    await typed(2.5, "hours");
    await counted(9000, "inthelast150minutes");
    await typed(1, "days");
    await counted(86400, "inthelastday");
    await open();
    await counted(86400, "inthelastday");
    await open("", other);
    await counted(86400, "inthelastday");
    await open();
    await page.js(`(document.querySelector('[data-range="all"]') || ${opener}).click()`);
    await page.js(
      `localStorage.getItem("crew-time") === "all" || document.querySelector('.crew-time [data-range="all"]').click()`,
    );
    await counted("Infinity", "intotal");
  });
  await attempt("the panel for the time closes with Escape and gives the focus back", async () => {
    await page.js(`${opener}.click()`);
    await page.until(
      `document.querySelector(".crew-time").matches(":popover-open") && document.activeElement.type === "number"`,
      "the panel",
    );
    await page.key("Escape", "Escape", 27);
    await page.until(
      `!document.querySelector(".crew-time").matches(":popover-open") && document.activeElement === ${opener}`,
      "the button",
    );
  });
  await attempt("refuses a length of time that is not one", async () => {
    await typed("", "hours");
    check("an empty field changes nothing", (await page.js(`localStorage.getItem("crew-time")`)) === "all");
    await page.key("Escape", "Escape", 27);
  });
  await page.js(`localStorage.removeItem("crew-time")`);
  quiet("while changing the time shown");

  // Looks
  await page.system(true);
  await open();
  check("follows a dark system", (await look()) === expected(looks[0]), await look());
  await page.system(false);
  await page.until(`document.documentElement.dataset.look === "light"`, "the light look");
  check(
    "the design picker is next to the looks",
    await page.js(`document.getElementById("design").nextElementSibling.id === "theme"`),
  );
  const control = await page.js(`(() => {
    const node = document.querySelector("#theme .crew-theme"), options = [...node.querySelectorAll("input")];
    return { role: node.getAttribute("role"), label: node.getAttribute("aria-label"), values: options.map(x => x.value), names: options.map(x => x.getAttribute("aria-label")), tips: [...node.querySelectorAll("label")].map(x => x.title), tip: node.title };
  })()`);
  if (looks.length === 1)
    check(
      "the control is a switch with a name and a tooltip",
      control.role === "switch" && control.label && control.tip,
      JSON.stringify(control),
    );
  else {
    check(
      "the control offers the looks in order",
      control.values.join() === [...looks, "light"].join(),
      control.values.join(),
    );
    check(
      "the control is a group of named radio buttons",
      control.role === "radiogroup" && control.label && control.names.every(Boolean) && control.tips.every(Boolean),
      JSON.stringify(control),
    );
  }
  for (const wanted of [...looks, "light"]) {
    for (const dark of [false, true]) {
      // Once against the system, and once with it.
      await page.system(dark);
      await choose(wanted);
      check(`${wanted} can be chosen`, (await look()) === expected(wanted), await look());
      if (dark !== (wanted !== "light")) {
        await open();
        check(`${wanted} is remembered and beats the system`, (await look()) === expected(wanted), await look());
      }
    }
  }
  await page.system(true);
  await choose(looks[0]);
  check(
    "choosing what the system uses follows it again",
    await page.js(`localStorage.getItem("crew-theme-${name}") === null`),
  );
  await choose("light");
  await page.js(`document.querySelector("#theme input:checked, #theme button").focus()`);
  if (looks.length > 1) await page.key("ArrowRight", "ArrowRight", 39);
  else {
    await page.call("Input.dispatchKeyEvent", {
      type: "keyDown",
      key: " ",
      code: "Space",
      windowsVirtualKeyCode: 32,
      text: " ",
    });
    await page.call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  }
  check("the control works by keyboard", (await look()) === expected(looks[0]), await look());
  await choose("light");
  await open("", other);
  check(
    "the choice is only for this design",
    (await look()) === expected(LOOKS[other][0]),
    `${other} has ${await look()}`,
  );
  await page.system(false);

  // Sizes, with a length of time of one's own, which has the longest words.
  await page.js(`localStorage.setItem("crew-time", "5400")`);
  for (const [width, height] of [
    [1600, 950],
    [1300, 950],
    [700, 950],
  ]) {
    await page.size(width, height);
    for (const [what, hash] of Object.entries(PAGES)) {
      await open(hash);
      await sleep(120);
      const [across, down] = await page.js(
        `[document.documentElement.scrollWidth - document.documentElement.clientWidth, document.documentElement.scrollHeight - innerHeight]`,
      );
      check(`no sideways scroll at ${width}, ${what}`, across <= 0, `${across}px`);
      if (width === 1600) check(`fits the window at ${width}x${height}, ${what}`, down <= 0, `${down}px`);
      if (!folder) continue;
      for (const wanted of ["light", ...looks]) {
        await choose(wanted);
        await sleep(60);
        writeFileSync(
          join(folder, `${name}-${wanted}-${what}-${width}.webp`),
          Buffer.from(await page.picture("webp"), "base64"),
        );
      }
      await choose("light");
    }
  }
  await page.size(1600, 950);
  await page.js(`localStorage.removeItem("crew-time")`);
  quiet("in every look and size");

  // Dark grounds
  const neutral = async where => {
    if (name === "headquarters") return;
    for (const wanted of looks) {
      await choose(wanted);
      await sleep(180); // Longer than any transition.
      const share = await page.js(`(${TINTED})("${await page.picture()}")`);
      check(`the ground of ${wanted} has no tint, ${where}`, share < 0.5, `${share.toFixed(2)}% of it has`);
    }
  };
  for (const [what, hash] of Object.entries(PAGES)) {
    await open(hash);
    await sleep(120);
    await neutral(what);
  }
  await open();
  await page.js(`document.querySelector(".crew-sound-more").click()`);
  await neutral("with the sound panel");
  await page.js(
    `(() => { document.querySelector(".crew-sound-more").click(); const field = document.querySelector("#filter"); field.value = "ada"; field.dispatchEvent(new Event("input", { bubbles: true })); })()`,
  );
  await neutral("with a filter");
  await page.call("Network.emulateNetworkConditions", {
    offline: true,
    latency: 0,
    downloadThroughput: -1,
    uploadThroughput: -1,
  });
  await attempt("says when it is out of date", () =>
    page.until(`/notupdating/.test(${TEXT}) && /iscrewboardstillrunning/.test(${TEXT})`, "a warning", 6000),
  );
  await neutral("while out of date");
  await page.call("Network.emulateNetworkConditions", {
    offline: false,
    latency: 0,
    downloadThroughput: -1,
    uploadThroughput: -1,
  });
  await attempt("carries on when the server is back", () =>
    page.until(`!/iscrewboardstillrunning/.test(${TEXT})`, "the board", 6000),
  );
  return { page, check, attempt, open, wrong, count: () => made };
}

async function main() {
  const words = process.argv.slice(2),
    at = words.indexOf("--screenshots"),
    folder = at < 0 ? null : resolve(words.splice(at, 2)[1] || "");
  const unknown = words.filter(name => !LOOKS[name]),
    names = words.length ? words : Object.keys(LOOKS);
  if (unknown.length || (at >= 0 && folder === resolve("")))
    throw new Error(`usage: check_boards.mjs [--screenshots FOLDER] [${Object.keys(LOOKS).join("|")}]...`);
  if (folder) mkdirSync(folder, { recursive: true });
  const start = Date.now(),
    closing = [];
  // Everything is closed, also if something before it could not be. If the board went on running, this would never end.
  const close = async () => {
    const failed = [];
    while (closing.length)
      await closing
        .pop()()
        .catch(error => failed.push(error));
    if (failed.length) throw failed[0];
  };
  for (const signal of ["SIGINT", "SIGTERM"]) process.once(signal, () => close().finally(() => process.exit(1)));
  try {
    const board = await startProject();
    closing.push(board.stop);
    const browser = await startBrowser();
    closing.push(browser.stop);
    const queue = [...names],
      done = new Map();
    await Promise.all(
      [1, 2, 3].map(async () => {
        for (let name; (name = queue.shift());) done.set(name, await checkDesign(name, { board, browser, folder }));
      }),
    );

    // Many problems share lines, and the page still fits.
    for (const name of ["radia", "alan"]) board.act("lead", "stop", "Going in circles", "--agent", name);
    board.act("lead", "return", "20", "Écija comes after Zamora"); // And a returned task says so until it is sent again.
    board.act("ada", "release", "It does not say how many is too many"); // And one that was given back waits for the lead.
    for (const name of names) {
      const { page, check, attempt, open } = done.get(name);
      await open();
      await attempt("many problems share a line", () =>
        page.until(
          `/3agentsstopped:(edsger|radia|alan),(edsger|radia|alan),(edsger|radia|alan)/.test(${TEXT})`,
          "3 agents stopped",
        ),
      );
      await attempt("a returned task that is free again says that it was returned", () =>
        page.until(`/returned(\\d+sago|,)/.test(${TEXT})`, "the words", 2000),
      );
      await attempt("a task that was given back waits for the lead", () =>
        page.until(`/waitingforthelead/.test(${TEXT})`, "the words", 2000),
      );
      check(
        "fits the window with many problems",
        await page.js("document.documentElement.scrollHeight <= innerHeight"),
      );
      await attempt("a small team whose only task in progress was given back", () =>
        page.js(
          madeUp(`show([task(1, "one", "waiting", { waiting_for: [2, 5] }), task(2, "two", "ready", { parent: 1 }),
            task(3, "three", "waiting", { owner: "lead" }), task(4, "four", "ready"), task(5, "five", "ready", { parent: 1 }),
            task(6, "six", "waiting", { waiting_for: [1, 4] })]);
          says("waiting for the lead");`),
        ),
      );
      await attempt("news about a task shows as it would after a reload", () =>
        page.js(
          madeUp(`const others = [task(2, "Write the table", "ready"), task(3, "Check the totals", "ready")];
          const sent = { author: "ada", pr: 34, branch: "crew/1-parse" }, held = { owner: "ada", branch: "crew/1-parse" };
          for (const [before, after] of [
            [["review", sent], ["review", { ...sent, owner: "lin" }]],
            [["claimed", { ...held, lease_until: now + 240 }], ["claimed", { ...held, lease_until: now + 1500 }]],
            [["claimed", { ...held, lease_until: now + 900 }], ["claimed", { ...held, lease_until: now + 900, notes: 3 }]],
            [["waiting", { owner: "lead" }], ["ready", {}]],
          ]) {
            const state = ([word, more]) => [task(1, "Parse the files", word, more), ...others];
            show(state(before));
            const news = show(state(after));
            show([...state(after), task(4, "Something else", "ready")]); // So that nothing is kept from before.
            const fresh = show(state(after));
            if (news !== fresh) throw new Error(after[0] + ": " + news.split("\\n").filter(x => !fresh.split("\\n").includes(x)).join(" / "));
          }`),
        ),
      );
      await attempt("the filter finds what the board says, and every note", () =>
        page.js(
          madeUp(`const event = (id, action, detail) => ({ id, at: now - 50 + id, agent: "lin", action, task: 1, detail });
          const more = {
            events: [event(1, "review", "PR 34"), event(2, "land", "In one go")],
            notes: Array.from({ length: 400 }, (_, i) => ({ id: 400 - i, at: now - 60 - i, agent: "ada", task: i % 2 ? 1 : null, body: i === 399 ? "A needle, long ago" : "Hay" })),
            announcements: [5, 4, 3, 2, 1].map(id => ({ id, at: now - 900 + id, body: id === 1 ? "The oldest order" : "Another" })) };
          const tasks = [task(1, "Parse the files", "done", { owner: "ada", author: "ada" }), task(2, "Write the table", "ready")];
          for (const [words, found] of [["landed", "lin landed #1"], ["in one go", "In one go"],
            ["needle", "A needle, long ago"], ["parse the files", "Hay"], ["oldest order", "The oldest order"]]) {
            document.getElementById("filter").value = words;
            show(tasks, more);
            says(found);
          }`),
        ),
      );
      // The same words must find the same tasks and agents in all designs. Some hide what they do not find, and others dim it.
      await attempt("the filter finds the same tasks and agents as in every design", () =>
        page.js(
          madeUp(`const field = document.getElementById("filter");
          const tasks = [
            task(1, "Import orders", "waiting", { waiting_for: [2] }),
            task(2, "Parse the file", "claimed", { parent: 1, owner: "ada", branch: "crew/2-parse", lease_until: now + 1500 }),
            task(3, "Round the tax", "review", { owner: "lin", author: "ada", branch: "crew/3-tax", pr: 41 }),
            task(4, "Sort the shops", "review", { author: "ada", branch: "crew/4-sort", pr: 42 }),
            task(5, "Show a banner", "ready"),
            task(6, "Send the mail", "waiting", { owner: "lead" }),
            task(7, "Print the bill", "done", { owner: "ada", author: "ada", branch: "crew/7-print", pr: 40 }) ];
          const dimmed = ".off, .quiet, .faded, .out, .unlit";
          const found = kind => [...new Set([...document.querySelectorAll('a[href^="#' + kind + '-"]')]
            .filter(node => node.checkVisibility() && !node.closest(dimmed)).map(node => node.hash.split("-")[1]))].sort().join();
          for (const [words, ids] of [["in progress", "2"], ["ready", "5"], ["waiting for the lead", "6"], ["waiting for a reviewer", "4"],
            ["in review", "3,4"], ["crew/3-tax", "3"], ["pr 42", "4"], ["#5", "5"], ["import orders", "1,2"], ["lin", "3"], ["zzzz", ""]]) {
            field.value = words;
            show(tasks, { agents: [] });
            // What is found names its parent, #1. And #4 is also in the line of what waits for a reviewer, which is no list.
            const got = found("task").split(",").filter(id => ids.includes(id) || !(id === "4" || (id === "1" && ids))).join();
            if (got !== ids) throw new Error(words + ": tasks " + got + ", not " + ids);
          }
          const team = real.agents.filter(a => ["ada", "lin"].includes(a.name)).map(a => ({ ...a, assigned: null }));
          for (const [words, names] of [["working", "ada"], ["reviewing", "lin"], ["round the tax", "lin"], ["zzzz", ""]]) {
            field.value = words;
            show(tasks.slice(1, 3).map(t => ({ ...t, parent: null, author: "kay" })), { agents: team });
            const got = found("agent").split(",").filter(who => who !== "kay").join(); // Who wrote it is in the row of its reviewer.
            if (got !== names) throw new Error(words + ": agents " + got + ", not " + names);
          }
          field.value = "zzzz";
          show(tasks, { announcements: [{ id: 2, at: now - 40, body: "The latest order" }, { id: 1, at: now - 50, body: "Another order" }] });
          if (document.body.innerText.includes("Another order")) throw new Error("shows an announcement that has nothing to do with it");`),
        ),
      );
      if (name === "tower")
        await attempt(
          "the planes are further left with less time, higher when quiet, and where crew asks, in the red",
          () =>
            page.js(
              madeUp(`const busy = real.agents.filter(a => a.active && a.role === "helper").slice(0, 4), names = busy.map(a => a.name);
            const claims = [[50, 0], [20, 5], [5, 1], [40, 25]]; // Minutes left, and quiet for.
            show(claims.map(([left], i) => task(i + 1, "Task " + i, "claimed", { owner: names[i], minutes: 60, lease_until: now + left * 60 })),
              { agents: busy.map((a, i) => ({ ...a, assigned: null, seen_at: now - claims[i][1] * 60 })), claims: claims.map(([left], i) =>
                ({ id: i + 1, task: i + 1, agent: names[i], kind: "work", start: now - 1800, end: null, outcome: "live" })) });
            const plot = document.getElementById("plot"), hot = [...plot.querySelectorAll(".hot")].map(node => node.getBBox());
            const at = names.map(who => plot.querySelector('[data-key="p-' + who + '"] .fly').style.transform.match(/[\\d.]+/g).map(Number));
            const red = at.map(([x, y]) => hot.some(b => x >= b.x && x <= b.x + b.width && y >= b.y && y <= b.y + b.height));
            if (/NaN|undefined/.test(plot.innerHTML)) throw new Error("a number is missing");
            if (!(at[2][0] < at[1][0] && at[1][0] < at[3][0] && at[3][0] < at[0][0])) throw new Error("not in order of time left: " + at);
            if (!(at[3][1] < at[1][1] && at[1][1] < at[2][1] && at[2][1] < at[0][1])) throw new Error("not in order of quiet: " + at);
            if (red.join() !== "false,false,true,true") throw new Error("in the red: " + red);`),
            ),
        );
      await open("#agent-ada");
      await attempt("a filter that finds nothing says so on the page of an agent", async () => {
        await page.js(
          `(() => { const field = document.querySelector("#filter"); field.value = "zzzz"; field.dispatchEvent(new Event("input", { bubbles: true })); })()`,
        );
        await page.until(
          `["Notes", "History"].every(name => [...document.querySelectorAll("main :is(h2, h3)")].some(node =>
            node.textContent.startsWith(name) && node.checkVisibility() && (node.closest("section") || node.parentElement).textContent.includes("No match.")))`,
          "No match, for the notes and for the history",
          3000,
        );
      });
      await open();
      if (folder)
        writeFileSync(join(folder, `${name}-problems.webp`), Buffer.from(await page.picture("webp"), "base64"));
      await open("#task-17");
      await attempt("the page of a task that was given back says so, and why", () =>
        page.until(
          `/waitingforthelead/.test(${TEXT}) && /itdoesnotsayhowmanyistoomany/.test(${TEXT}) && !/waitingfor(null|undefined|\\.)/.test(${TEXT})`,
          "the words",
          2000,
        ),
      );
      if (folder)
        writeFileSync(join(folder, `${name}-given-back.webp`), Buffer.from(await page.picture("webp"), "base64"));
    }
    let failed = 0;
    for (const name of names) {
      const { wrong, count } = done.get(name);
      failed += wrong.length;
      console.log(
        `${wrong.length ? "FAIL" : "ok  "} ${name.padEnd(12)} ${count()} checks${wrong.length ? `, ${wrong.length} failed` : ""}`,
      );
      for (const line of wrong) console.log(`       ${line}`);
    }
    console.log(
      `${failed ? `${failed} checks failed` : "All checks passed"} in ${Math.round((Date.now() - start) / 1000)} s.${folder ? ` The pictures are in ${folder}.` : ""}`,
    );
    if (failed) process.exitCode = 1;
  } finally {
    await close();
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url))
  main().catch(error => {
    console.error(error.stack);
    process.exitCode = 1;
  });
