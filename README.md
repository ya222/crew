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

**[Try the live demo](https://ya222.github.io/crew/)**: 12 helpers and 3 reviewers take an example project through a whole
release.

- **One goal, a whole team.** The lead plans the work, starts helpers and reviewers, and goes on until everything is done.
- **It runs itself.** crew wakes the lead when there's something to decide. You don't have to watch.
- **You can steer it while it runs.** Correct one agent or the whole team, without stopping anyone.
- **Work outlives its agent.** If an agent dies or stalls, the next one carries on from its commits.
- **Plans with real dependencies.** Tasks can wait for others and split into smaller ones, as deep as you need.
- **What you tested is what lands.** Every change is reviewed, merged with the latest main, and has to pass your check. If
  it fails, main stays as it was.
- **A board that shows who needs you,** in six designs, with the full history of every task and agent.
- **No duplicate work.** Only one agent can hold a task.
- **Nothing to host.** One Python program and a SQLite database, copied into your project, with no packages to install.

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

   To review the pull requests yourself, say so in the goal. The lead then sends you the address of each one.

## Background

crew is inspired by an experiment that Anthropic described in
[Safely scaling multi-agent teams with Claude Fable 5.2](https://claude.dev/blog/safely-scaling-multi-agent-teams-with-fable-5-2/).
In it, a lead and 999 helpers coordinated through Git and a shared database, and the lead created tables
for announcements, assignments, notes, subtasks, and landed work. crew brings that way of working to your own computer
and your own repo. It uses the same five tables, together with reviewed pull requests, a check before every landing,
and a live board.

## Six board designs

| Lineage | Layers |
| --- | --- |
| ![Lineage: a line runs from each goal, through its subtasks, to the agent working on it and the time left on its claim](docs/images/lineage-light.webp) | ![Layers in Yellow dial, one of its three dark looks: tasks as boxes, bigger when more work depends on them, with blocked tasks beneath what they wait for](docs/images/layers-dark.webp) |
| **Headquarters** | **Control tower** |
| ![Headquarters: each agent is a pixel-art character, beside a tree of the project's tasks](docs/images/headquarters-light.webp) | ![Control tower, dark: tasks as flight strips in bays, with a chart of who is short of time or has gone quiet](docs/images/tower-dark.webp) |
| **Transit** | **Classic** |
| ![Transit in Subway black, one of its two dark looks: each agent is a colored line, and work goes from there to a reviewer's line and to main](docs/images/transit-dark.webp) | ![Classic: a board with a timeline of every claim and a column for each state](docs/images/classic-light.webp) |

## What the installer adds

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

When no agents are active, you can:

- **Update:** run `./crew upgrade PROJECT_PATH` from your copy of this repo, then commit and push. Your tasks and history
  are kept. To see which version a project has, run `.crew/crew --version`.
- **Remove:** run `.crew/crew uninstall` in the project, then commit. Your own hooks, settings and instructions stay as
  they were.

In a fresh clone, run `.crew/crew init` once.

## Watch and step in

The board shows the whole project at a glance: who is working on what, a timeline of every claim, each task by state,
and the notes and the latest activity. It follows the team as it works, without a reload. Select a task or an agent to
see its full history, from the first claim to the commit on main.

Stops, expired claims, and failed landings stay at the top until they are resolved. A task in progress says
when its agent was last active, and warns when the claim is about to expire or the agent has gone quiet.

To open one design directly, add its name to the address, such as `/tower`. The names are as follows:

| Name | Look |
| --- | --- |
| `transit` | The project as a transit map, with main as the trunk and each agent as a line. The default. |
| `lineage` | One line from each goal, through its subtasks, to the agent on it, its reviewer, and main |
| `layers` | A stack: work that can start now on top, blocked work beneath what it waits for |
| `headquarters` | Every agent as a pixel-art character of its own, beside a tree of the whole project |
| `tower` | Flight strips moving between bays, and a scope that shows who needs you before anything goes wrong |
| `classic` | The most on one page: a timeline of every claim, and a column for each state |

In the board's header, choose the design, the look, how much time it shows, and sounds, which are off at first. Each
design has its own set of sounds, made from real recordings.

In `.crew/config.json`, `board` sets the default design. `names` sets what agents are called: `pioneers`, such as `ada`
and `grace`, or `cheerful`, such as `happy` and `snappy`. You can also pass `--board` and `--names` to `install`. To use
another design for one run, run `.crew/crew board --design tower`.

You can do anything the lead can, from your project's main folder:

```bash
.crew/crew note "Use the Money type we already have" --task 3       # to whoever has task 3, without stopping them
.crew/crew announce "main needs Node 22 now, run npm install"       # to the whole team
.crew/crew edit 3 --body "CSV only. Excel files are task 9."        # change task 3, and tell whoever has it
.crew/crew renew 3 20                                               # 20 more minutes for task 3
.crew/crew add "Login fails if the email has a plus" --minutes 30   # a new task for the team
.crew/crew stop "The migration deletes old orders"                  # stop the whole team
.crew/crew stop "Rewriting the mailer, not its task" --agent ada    # stop one agent
.crew/crew resume                                                   # only you can, in a terminal of your own
.crew/crew resume ada                                               # one agent
.crew/crew leave ada                                                # release what a dead agent holds
```

## How it works

- **Claims have a time limit,** set by the lead. Ten minutes before it's up (halfway, for tasks under 20 minutes), or
  after 15 minutes of silence, crew asks the lead to add time with `crew renew` or end the agent with `crew stop`.
  Helpers never see the clock, because agents that see a deadline tend to give up early.
- **The lead stays informed.** crew tells it at once when it has to decide something, wakes it if it's idle, and sums up
  what the team did every three minutes. Outside an interactive Claude Code session, the lead runs `crew watch` instead.
- **Agents can be corrected while they work,** with `crew note` for one task, `crew edit` to change it, and
  `crew announce` for everyone. In Claude Code, they hear it after their current step.
- **Getting stuck doesn't hold up the team.** An agent hands its task back with `crew release` and takes another. The
  lead fixes the task, then frees it with `crew requeue`.
- **Tasks can split and wait for each other,** with `crew split`, `crew add --after` and `crew after`. crew refuses plans
  that would deadlock.
- **Each task has its own branch and pull request.** Whoever claims it next carries on from there. An agent keeps one
  worktree, and `crew claim` switches its branch.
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
- **When every task is done,** the lead removes finished worktrees and branches with `crew tidy`, and saves the team's
  history to the repo with `crew snapshot`. Work that exists nowhere else is never removed.
- **Everything the team does is recorded,** and you can query it with `crew sql`.

## Test

```bash
grep -o 'def test_[a-z_0-9]*' test_crew.py | cut -c5- | xargs -P 4 -I{} python3 test_crew.py CrewTest.{}
```

The tests need no network and no GitHub account.

## License

The code is available under the [MIT License](LICENSE). The sounds are public domain (CC0). For where each
one comes from, see [Sound sources](docs/sounds.md).
