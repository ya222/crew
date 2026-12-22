# crew

Coordination for a small team of coding agents working in one Git repo. It is one Python file, one
HTML page, a SQLite database and a page of agent instructions, all copied into your project.

It follows the setup in
[Safely scaling multi-agent teams with Claude Fable 5.2](https://claude.dev/blog/safely-scaling-multi-agent-teams-with-fable-5-2/):
a lead, helpers, Git, and a shared database with tables for announcements, assignments, notes,
subtasks and landed work.

## Install

You need Python 3.9 or later and Git, on Linux or macOS. There are no packages to install.

```bash
./crew install ~/workspace/my-project --check "npm test"
```

`--check` is the command that must pass before anything lands on main. The installer uses the
project's current branch as main. Review the new files and commit them, because agents' worktrees
need them.

It adds:

| Path | Purpose |
| --- | --- |
| `.crew/crew`, `.crew/board.html` | The command and the live board |
| `.crew/AGENTS.md` | Instructions for the lead and helpers |
| `.crew/config.json` | Main branch, check command and claim length |
| `.crew/crew.db` | Committed copy of the database |
| `.crew/live.db` | The database in use, ignored by Git |
| `.githooks/` | The guard on main (or your existing `core.hooksPath` folder) |
| `AGENTS.md`, `CLAUDE.md` | A pointer to the instructions |

In a fresh clone, run `.crew/crew init` once to turn on the hooks and restore the database.

## Use

Start an agent in the project and tell it: "Read `.crew/AGENTS.md`. You are the lead. The goal is
...". It adds tasks and starts helpers, or you start helpers yourself in other sessions.

To watch, run:

```bash
.crew/crew board
```

Open the address it prints. The board shows who is working on what, a timeline of every claim, each
task by state, and a feed of notes and events. Select a task to see its history. The board is
read-only and only reachable from your own machine.

To step in:

```bash
.crew/crew stop "Wrong approach"                 # whole team
.crew/crew stop "Off task" --agent ada           # one agent
.crew/crew resume                                # needs a terminal, so agents cannot run it
.crew/crew leave ada                             # free a dead agent's task
```

## How it works

- **Claims** are atomic and expire unless renewed. Every crew command an agent runs renews its claim.
- **Splitting** a task creates children and releases it. The parent is ready again when they are done.
- **Landing** takes a lock, merges main into the agent's branch, runs the check there, then makes a
  merge commit on main. A conflict or failed check leaves main untouched.
- **The database is committed by landing**, in the same merge commit as the code. Agents use the
  ignored `live.db`, so a `git reset` or `git stash` cannot undo the team's state. To save tasks and
  notes added since the last landing, run `.crew/crew snapshot` and commit the file.
- **Every action** is recorded in the `events` table, which refuses updates and deletes.

## Limits

- **Stopping is cooperative.** It blocks claims and landings, and tells agents to stop the next time
  they run crew. It does not kill processes.
- **The guard and audit log are not a security boundary.** An agent with a shell can bypass Git hooks
  or give a false name. There is no sandbox.
- **One machine at a time.** If two clones both land work, their copies of `crew.db` conflict.
- **Tasks and notes become public** if the repo does.

## Adding actions to the board

The page reads `/api/state` and works nothing out about claims itself. A button should send a POST
that calls the same `cmd_` function as the CLI, so both follow the same rules. That endpoint must
check the `Origin` header and a per-run token, because any website can send a POST to localhost.

## Test

```bash
grep -oP 'def \Ktest_\w+' test_crew.py | xargs -P 6 -I{} python3 test_crew.py CrewTest.{}
```
