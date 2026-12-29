# crew

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/transit-dark.webp">
  <img src="docs/images/transit-light.webp" alt="The crew board as a transit map. Each of 12 agents is a colored line. Its work goes from there to the line of a reviewer, and joins the main line when it lands. Tasks that are waiting, ready, in progress, in review, and done are listed underneath.">
</picture>

**Give one coding agent a goal, and crew turns it into the lead of a whole team.** The lead plans the work, and the
team does it at the same time instead of one thing after another. Agents claim tasks from a shared list, work in
their own worktrees, and open a pull request for each task. Another agent or you review it, and it merges into main
only when your check passes. You watch it all happen on a live board, and you can correct or stop any agent at any
moment.

**[Try the live demo](https://ya222.github.io/crew/)**, in which 12 helpers and 3 reviewers take an example project
through a whole release. Jump to any moment, and see it on all six boards.

- **One goal, a whole team.** You give one agent a goal. It plans the work, splits it into tasks, starts helpers and
  reviewers, and goes on until everything is done.
- **It runs itself.** crew wakes the lead when there is something to decide, such as who reviews a task, or what to do
  about an agent that is short of time. You don't have to watch.
- **You can steer it while it runs.** Correct one agent, or tell the whole team something, and they go on with what
  they have. Nobody has to be stopped for it.
- **Work outlives its agent.** If an agent dies, stalls, or is stopped, the next one carries on from its commits, on the
  same branch.
- **Plans with real dependencies.** Tasks can wait for others and split into smaller ones, as deep as you need. crew
  refuses a plan in which tasks would wait for each other forever.
- **What you tested is what lands.** crew merges the latest main into the work first, and runs your check on the result.
- **A board that shows who needs you.** It puts stopped agents, expired claims, and failed landings at the top, warns
  before time runs out, and keeps the full history of every task and agent. It comes in six designs.
- **No duplicate work.** Only one agent can hold a task, for as long as the lead gave it, even if the whole team
  reaches for it at once.
- **No agent lost in the weeds.** Before an agent's time runs out, or when it goes quiet, crew asks the lead
  to give it more time or end it.
- **No unreviewed code.** Every pull request gets a second pair of eyes, and never those of its author. The lead
  decides whose: another agent, the lead itself, or you. It also decides whether that agent may merge what it approves.
- **No broken main.** Work lands one pull request at a time, after it's merged with main and passes your tests. If
  they fail, main stays exactly as it was.
- **Nothing to host.** The whole system is one Python program, a SQLite database, and a few pages of instructions for
  agents, all copied into your project. There is no server to run, no extra service to sign up for, and no package to
  install.
- **At home in Claude Code, open to any agent.** In Claude Code, news reaches every agent in the middle of its work, an
  idle lead wakes up by itself, and an agent that you stop is halted. Any other agent can join the same team. It only
  needs a shell and the ability to read a Markdown file. crew has been tested with Claude Code.

## Quickstart

You need the following, on Linux or macOS:

- Python 3.9 or later, and Git.
- A project whose `origin` is a repo on GitHub.
- The [GitHub CLI](https://cli.github.com), signed in with `gh auth login`. Agents use your account.

1. Get crew, and install it in your project:

   ```bash
   git clone --depth 1 https://github.com/ya222/crew
   ./crew/crew install PROJECT_PATH --check "CHECK_COMMAND"
   ```

   Replace the following:

   - `PROJECT_PATH`: the path to your project's Git repo.
   - `CHECK_COMMAND`: the command that must pass before work lands on main, such as `npm test`.

2. In your project, review the added files, commit them, and push them to main.
3. Open the board, and leave it running:

   ```bash
   .crew/crew board
   ```

4. Start a coding agent in your project and give it a goal:

   > Read `.crew/AGENTS.md`. You are the lead. The goal is version 2.0: invoices, search that forgives typos, and an
   > import for catalogs of 200,000 products, all with tests.

   Think big. The lead splits the goal into tasks, starts helpers and reviewers, and works through it all with them.
   If your agent can't start others, start each one yourself in its own session.

   To review the pull requests yourself, say so in the goal. The lead then sends you the address of each one.

## Six board designs

These are six different ways to see a team, and not one board in six colors. Every design shows the same information,
live, in light and in one to three dark looks. Switch between them at any time, and stay on the same task.

| Lineage | Layers |
| --- | --- |
| ![Lineage: a line runs from each goal, through its subtasks, to the agent working on it and the time left on its claim](docs/images/lineage-light.webp) | ![Layers in Yellow dial, one of its three dark looks: tasks as boxes, bigger when more work depends on them, with blocked tasks beneath what they wait for](docs/images/layers-dark.webp) |
| **Headquarters** | **Control tower** |
| ![Headquarters: each agent is a pixel-art character, beside a tree of the project's tasks](docs/images/headquarters-light.webp) | ![Control tower, dark: tasks as flight strips in bays, with a chart of who is short of time or has gone quiet](docs/images/tower-dark.webp) |
| **Transit** | **Classic** |
| ![Transit in Subway black, one of its two dark looks: each agent is a colored line, and work goes from there to a reviewer's line and to main](docs/images/transit-dark.webp) | ![Classic: a board with a timeline of every claim and a column for each state](docs/images/classic-light.webp) |

Transit is the default. Classic has the most on one page: every agent with its timeline, and a column for each state.

## What the installer adds

The installer uses your project's current branch as main. Commit and push what it adds before any agent joins,
because agents' worktrees need these files:

| Path | Purpose |
| --- | --- |
| `.crew/crew`, `.crew/boards/` | The command and the designs of the live board |
| `.crew/AGENTS.md`, `.crew/roles/` | Instructions for everyone, and for the lead, helpers, and reviewers |
| `.crew/config.json` | Main branch, check command, board design, names, and what the installer did to `CLAUDE.md` |
| `.crew/crew.db` | Committed copy of the database |
| `.crew/live.db` | The database in use, ignored by Git |
| `.githooks/` | The guard on main (or the folder in your project that `core.hooksPath` names) |
| `.claude/settings.json` | Hooks that carry messages between crew and Claude Code agents, added to your own settings |
| `AGENTS.md`, `CLAUDE.md` | A pointer to the instructions |

crew writes Git hooks only inside your project. If Git takes your hooks from a folder outside it, the installer
stops and says how to give the project a folder of its own.

To update crew in a project, wait until no agents are active, run `./crew upgrade PROJECT_PATH` from your
copy of this repo, and commit and push the changes. Your tasks and history are kept. To see which version a
project has, run `.crew/crew --version`.

In a fresh clone, run `.crew/crew init` once to turn on the hooks and restore the database.

To remove crew from a project, wait until no agents are active, run `.crew/crew uninstall` in it, and commit
the change. This removes everything in the table and the worktrees that crew made, and leaves your own hooks,
settings, and instructions as they were. If a worktree has work that is nowhere else, crew stops and names it.
Save the database first if you want to keep the latest tasks and history in Git.

## Watch and step in

The board shows the whole project at a glance: who is working on what, a timeline of every claim, each task by state,
and the notes and the latest activity. It follows the team as it works, without a reload. Select a task or an agent to
see its full history, from the first claim to the commit on main. The board is read-only and only reachable from your
own machine.

A task in review shows who reviews it, or that it waits for a reviewer.

Stops, expired claims, and failed landings stay at the top until they are resolved. A task in progress says
when its agent was last active, and warns when the claim is about to expire or the agent has gone quiet.

The filter finds the same in every design:

- Tasks, by number, title, author, owner, state, branch, or pull request, and by the title of what they're part of
- Agents, by name, role, or how they're doing, and by the tasks that they have
- Claims and landings, by their task, their people, and how they ended
- Notes, activity, and announcements, by what they say, and by the title and people of their task

To open one design directly, add its name to the address, such as `/tower`. The names are as follows:

| Name | Look |
| --- | --- |
| `transit` | The project as a transit map, with main as the trunk and each agent as a line. The default. |
| `lineage` | One line from each goal, through its subtasks, to the agent on it, its reviewer, and main |
| `layers` | A stack: work that can start now on top, blocked work beneath what it waits for |
| `headquarters` | Every agent as a pixel-art character of its own, beside a tree of the whole project |
| `tower` | Flight strips moving between bays, and a scope that shows who needs you before anything goes wrong |
| `classic` | The most on one page: a timeline of every claim, and a column for each state |

To change the project's default, set `board` in `.crew/config.json` or pass `--board` to `install`. To
change it for one run, use `.crew/crew board --design tower`.

The timeline and the count of landed tasks cover the last hour, 4 hours, 12 hours, 2 days, all time, or any
length you enter. All designs share that choice.

The board follows your system's light or dark setting until you choose a look in its header. Transit and
Lineage have two dark looks, Layers has three, and the others have one. Each design remembers your choice.

You can also listen to your team: a landing, an expired claim, or the last task done each have a sound, so you can look
away. Sounds are off until you turn them on in the header. Each design has its own set, made from real recordings.

Agents that join without a name get one from a built-in set. By default these are computing pioneers, such
as `ada` and `grace`. For cheerful names, such as `happy` and `snappy`, set `names` to `cheerful` in
`.crew/config.json` or pass `--names cheerful` to `install`.

To correct agents, stop them, or start them again, use the following commands:

```bash
.crew/crew note "Leave the API alone" --task 3   # tell whoever has task 3, without stopping them
.crew/crew announce "We release today"           # tell everyone
.crew/crew stop "Wrong approach"                 # whole team
.crew/crew stop "Off task" --agent ada           # one agent
.crew/crew resume                                # only for you, in a terminal that no agent runs in
.crew/crew leave ada                             # release a dead agent's task or review
```

You have the last word: only you can resume. No agent can, not even the lead, so it has to ask you.

## How it works

- **Claims** are atomic, and last as long as the lead decided when it added the task. Nothing else extends them.
  Ten minutes before a claim expires, or halfway if the task has less than 20, crew asks the lead to renew the
  claim or stop the agent. It also does after 15 minutes without a sign of life. An agent holds one task at a
  time, so a claim that expired can't be renewed once its agent works on another task. Helpers aren't told how
  much time they have, because agents that see a deadline tend to give up early.
- **Each session is one agent.** In Claude Code, crew notes which agent a session is when it joins, first works in
  that agent's worktree, or leads. It keeps getting that agent's messages, also while it looks into the worktree of
  another. It can only go on as another agent if it joins again, or after its own agent has left.
- **The lead stays informed.** crew tells it at once when it has to decide something, and every three minutes
  what the others did since the last update, with their notes and reasons. In Claude Code, this arrives after the
  lead's current step. In an interactive session, it also wakes the lead when it is idle. Anywhere else, such as
  in `claude -p`, the lead runs `crew watch`, which returns when there is news.
- **Agents can be corrected while they work.** If you or the lead post a note on a task with `crew note`, or the lead
  changes it with `crew edit`, crew tells whoever has it, a helper or a reviewer. What you or the lead post with
  `crew announce` goes to everyone. In Claude Code, this arrives after the agent's current step, and it keeps its task.
  Other agents see it when they run `crew show` or `crew read`.
- **Getting stuck doesn't hold up the team.** Giving up a task with `crew release` hands it to the lead, with the
  reason, and the agent goes on with another. No helper can claim it until the
  lead has made it clearer, split it, or left it as it is, and runs `crew requeue`.
- **Splitting** a task creates subtasks and releases it. The parent is ready again when they are done.
- **Dependencies** are set with `crew add TITLE --after TASK` and changed with `crew after`. A task's
  subtasks wait for them too, and crew refuses any that would deadlock.
- **Branches and pull requests belong to tasks**, not to agents. An agent keeps one worktree, and `crew claim`
  switches it to the task's branch, such as `crew/12-parse-config`. A task keeps its branch: whoever claims it
  next, after it was given up or returned, continues there. crew then takes the previous agent's worktree off
  the branch, and leaves its files alone.
- **Review** starts when the author runs `crew submit` with the number of its pull request. crew then asks the
  lead who reviews it. The reviewer takes the task with `crew review`, and approves it or sends it back with
  `crew return`. It lands what it approves only if the lead said that it may. If not, it hands the task back with
  `crew release`, and the lead lands it. A returned task keeps its branch and pull request. For two minutes, only
  its author can claim it, and then any helper. Because all agents use your account, and GitHub doesn't let an
  account approve its own pull request, a verdict is a comment on the pull request. A task that needs no change
  skips all this with `crew done`, but not while it has an open pull request.
- **Your own reviews** are for the commit that the pull request had when the lead asked you. If it gets new commits
  after that, even your own, crew doesn't land it until the lead has asked you again.
- **Landing** refuses if the reviewer doesn't have the latest commit of the pull request. It merges main into the
  pull request in the reviewer's worktree, runs the check there, then has GitHub merge the pull request with a merge
  commit. A conflict or failed check leaves main untouched. If you merged the pull request on GitHub yourself,
  landing only records that.
- **One task lands at a time.** Any other `crew land` waits, and says which task it waits for. The check may take as
  long as it needs, and a reviewer doesn't count as quiet while its landing runs. To have crew end a check that
  hangs, add a limit to `.crew/config.json`, such as `"check_minutes": 30`.
- **Tidying up** comes when every task is done. The lead runs `crew tidy`, which removes the worktrees of agents
  that have left, and deletes the branches whose commits are all on main, in your clone and on GitHub. A worktree
  with work that is nowhere else stays, and crew names it.
- **The history comes with the repo.** The database is saved at the end, by the lead, with `crew snapshot` and a pull
  request of its own. In a fresh clone, a new team can go on from there. Until
  then, all agents use the ignored `live.db`, so a `git reset` or `git stash` cannot undo the team's state.
- **Everything the team does** is recorded in the `events` table, which refuses updates and deletes. You can ask it
  anything: `.crew/crew sql "SELECT agent, COUNT(*) FROM landed GROUP BY agent"` tells you who landed how much.

## Limits

- **Stopping works best in Claude Code.** There, a stopped agent is told at its next tool use, and ended if
  it goes on. Other agents only find out when they run crew. In both cases crew refuses the agent's claims and
  landings, releases its task or review, and notes which branch and worktree may hold unfinished work. If you stop
  the whole team, everyone keeps what they have until you resume.
- **Reviews are a rule, not a lock.** The instructions tell agents that everything is reviewed, and never by its
  author. crew has no other way onto main, but an agent with your GitHub account can merge a pull request
  itself. To have GitHub enforce more, protect the main branch there.
- **Only GitHub.** crew doesn't work with other hosts, and it doesn't copy comments or test results from GitHub.
- **The guard and audit log are not a security boundary.** An agent with a shell can bypass Git hooks,
  give a false name, or hide that it is an agent, such as to resume. There is no sandbox.
- **One machine at a time.** Clones don't share tasks. If two of them save their `crew.db`, the copies conflict.
- **Tasks and notes become public** if the repo does.

## Adding actions to the board

The pages read `/api/state` and `/api/history`, and take every task's state from there. A page gets the whole
state once. After that it sends the version that it has, and gets only what changed since. A button should
send a `POST` request that calls the same `cmd_` function as the CLI, so both follow the same rules. That
endpoint must check the `Origin` header and a per-run token, because any website can send a request to
localhost.

## Test

```bash
grep -o 'def test_[a-z_0-9]*' test_crew.py | cut -c5- | xargs -P 4 -I{} python3 test_crew.py CrewTest.{}
```

The tests run the real commands against real Git repos, with agents that claim, review, and land at the same time. They
need no network and no GitHub account. The programs in `tools/fake_github` stand in for GitHub. Every change to the code
is tested on Linux and macOS, and all six boards in a real browser.

## Background

crew is inspired by an experiment that Anthropic described in
[Safely scaling multi-agent teams with Claude Fable 5.2](https://claude.dev/blog/safely-scaling-multi-agent-teams-with-fable-5-2/).
In it, a lead and 999 helpers coordinated through Git and a shared database, and the lead created tables
for announcements, assignments, notes, subtasks, and landed work. crew brings that way of working to your own computer
and your own repo. It uses the same five tables, together with reviewed pull requests, a check before every landing,
and a live board.

crew is an independent project. It isn't affiliated with or endorsed by Anthropic.

## License

The code is available under the [MIT License](LICENSE). The sounds are public domain (CC0). For where each
one comes from, see [Sound sources](docs/sounds.md).
