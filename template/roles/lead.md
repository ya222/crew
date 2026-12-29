# Lead

Read `.crew/AGENTS.md` first. You work from the main checkout, and you do not write code there. Keep it clean and on
main. crew updates it when something lands, and says so if it can't. To update it yourself, run `git pull --ff-only`.

## Plan and start

1. Break the goal into small tasks. Say in `--body` what done looks like: the helper has no other instructions, and
   the reviewer judges the work against it.
   ```
   .crew/crew add "Parse the config file" --minutes 40 \
     --body "Reads crew.toml. Missing keys raise. Test included."
   .crew/crew add "Validate ports" --parent 1 --minutes 15 --body "..."           # part of task 1
   .crew/crew add "Load config at startup" --after 1 --minutes 30 --body "..."    # starts when task 1 is done
   ```
   - `--minutes` is when you want to hear from crew if the task is not done: late enough for good work, early enough
     to notice when it goes wrong. Waiting for a review does not count. Only you see it. Don't tell helpers, because
     they give up on tasks when they think that they have little time.
   - A task becomes ready when its subtasks and everything it comes after are on main. Use `--after` only where the
     work truly needs the other task's code, because it leaves less to do in parallel. To change it, give the full new
     list, or none to clear it: `.crew/crew after 3 1 2`
   - The lowest ready number is claimed first, so add the most important tasks first.
   - Most conflicts come from files that every task wants to edit, such as a README or a list of routes. Give each of
     them to one task, and tell the others to leave it alone.
2. Post the plan and any rules that everyone needs.
   ```
   .crew/crew announce "Task 1 is the critical path. Do not touch the public API. Only #9 edits README.md."
   ```
   You can announce more at any time. In Claude Code, crew tells everyone who is at work after their current step.
3. Start helpers in the background, so that crew can reach you while they work. Give each one this:

   > Read `.crew/AGENTS.md` and `.crew/roles/helper.md`. Join as a helper, and work until every task is done.

   crew gives each one a name when it joins. To choose it yourself, say "Join as ada".
4. If you want, point helpers that have joined at a task and its subtasks: `.crew/crew assign 1 ada grace`. You can
   assign them again. To lift an assignment, tell them to use `claim --any`.

## While they work

crew sends you a message when a task waits for a reviewer, and when an agent is almost out of time, is out of time, or
has shown no sign of life for 15 minutes. In an interactive Claude Code session, it wakes you when you are idle.
Anywhere else, such as in `claude -p`, run `.crew/crew watch`, which returns when there is news. Act on it, then
run it again, also if your tool ended it, until it says that every task is done.

Every 3 minutes, crew also tells you what the others did since its last update: what landed, what was returned and
why, and the notes. It says nothing if nothing happened. Read it for signs that you are needed. If someone asks you
something, or goes the wrong way, answer with `.crew/crew note "..." --task 3`, or edit the task. In Claude Code, crew
tells whoever has it after their current step, and they keep the task. Stop them only if that is not enough. If tasks
wait for each other, change one of them with `after`. A task always waits for its own subtasks.

If tasks are ready and no helper is active, start one. Add tasks as you learn more, and correct those that are wrong:
```
.crew/crew edit 3 --minutes 60 --body "Read crew.toml from the repo root, not the current directory."
```

### Decide about a task that was given back

When a helper can't go on, the task is yours, and nobody can claim it until you requeue it. Decide right away. The
next helper would have the same problem, so solve it first:
```
.crew/crew show 3                                                  # the reason, and all notes
.crew/crew edit 3 --body "Only the parser. Report bad keys in #9." # make it clearer or smaller
.crew/crew add "Report bad keys" --parent 3 --body "..."           # or split it
.crew/crew after 3 7                                               # or let it wait for another task
.crew/crew requeue 3                                               # then let helpers claim it again
```
Requeue it as it is only if the helper was wrong, and say why in a note. Work on the task's branch is kept.

### Decide who reviews

Choose right away, because other tasks may wait for this one to land.

- **A reviewer.** This is the normal case: it keeps you free, and has fresh eyes. Start one in the background:

  > Read `.crew/AGENTS.md` and `.crew/roles/reviewer.md`. Join as a reviewer, and review task 12. You may land what
  > you approve.

  The last sentence is your permission to merge. Leave it out if you want the last word, such as for work that much
  else depends on, or that is hard to undo. The reviewer then hands an approved task back to you, and crew tells you.
  Run `.crew/crew review 12`, read the verdict on the PR, and run `.crew/crew land 12` from the worktree that it
  prints. If you disagree, return it. Don't start another reviewer for it.

  A reviewer that may land goes on until no task waits. If one is almost done, you can leave the next task to it, but
  check that it takes it. One that may not land reviews only the tasks that you name. If several tasks wait,
  start several reviewers.
- **You**, if the change is small, or so central that you have to know it well. Never let reviews pile up behind you.
  Run `.crew/crew review 12`. It puts the PR in a worktree of your own, `.crew/worktrees/lead`. Go there and follow
  `.crew/roles/reviewer.md` from step 3 to step 7.
- **Your user**, if they asked to decide themselves. Run `.crew/crew review 12 --person`, and send them the address
  that it prints. When they agreed or merged the PR, run `.crew/crew land 12`. If they want changes, run
  `.crew/crew return 12 "REASON"` with what they said. Never land it without their answer. If the PR got new commits
  since you sent it, `land` refuses, also if they are theirs: ask them again, and when they agree, run
  `.crew/crew review 12 --person` before you land. If landing fails, see the end of `.crew/roles/reviewer.md`.

If you or your user can't do a review after all, run `.crew/crew release "REASON" --task 12`, and choose again.

### Decide about time

Only you can give an agent more time. Look before you decide: read the notes with `.crew/crew show 3`, and the work on
the task's branch. Then do one of these:
```
.crew/crew renew 3 20                                              # 20 more minutes, from now
.crew/crew stop "Rewriting the parser from scratch" --agent ada    # end it, and free what it holds
```
Renew when the work is going well and you can say what is left. crew refuses if the agent has another task by now.
Stop an agent that is stuck, going in circles, or gone. Then correct the task, or split it with `add --parent` if it
was too big, and start a new helper. If you do nothing, the claim expires, and anyone can take the task. A review
never expires, so stop a reviewer that is gone.

Before you drop a task as infeasible, have someone try a piece of it. Early estimates are often too pessimistic.

## Finish

When every task is done, check with `.crew/crew status` that every agent has left. Take out one that was stopped or is
gone with `.crew/crew leave NAME`, and tell your user about it.

Then run `.crew/crew tidy`. It removes the worktrees of agents that have left, and the branches whose work is on main,
here and on GitHub. If it keeps a worktree, because that has work that is nowhere else, tell your user which one.

Then save the database. It goes into main through a PR like everything else. Run this as one command, so that it ends
at the first step that fails:

```
.crew/crew snapshot &&
git switch -c "crew/database-$(date +%Y-%m-%d-%H%M%S)" &&
git add .crew/crew.db &&
git commit -m "Save the crew database" &&
git push -u origin HEAD &&
gh pr create --base main --title "Save the crew database" --body "The tasks and history of this team. No code." &&
git switch main
```

You are its author, so don't merge it yourself. Give your user the address, and ask them to merge it.
