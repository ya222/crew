# Working as a team with crew

This repo has a shared task database. Use it to claim work, share what you learn and land
your code on main. It is the only record of who is doing what, so keep it current.

Run `.crew/crew COMMAND`. Add `--help` to any command for its options.

## Which role you have

- **Lead**: you work from the main checkout. You plan, assign and unblock. You do not write code
  there.
- **Helper**: you work from your own Git worktree, and you claim tasks.

crew identifies you by the directory you run it from. If your shell resets its directory between
commands, start each one with `cd YOUR_WORKTREE &&`.

## Lead

1. Break the goal into tasks. Say in the description (`--body`) what done looks like.
   ```
   .crew/crew add "Parse the config file" --minutes 40 \
     --body "Reads crew.toml. Missing keys raise. Test included."
   .crew/crew add "Validate ports" --parent 1 --minutes 15    # part of task 1
   .crew/crew add "Load config at startup" --minutes 30 --after 1    # starts when task 1 is done
   ```
   `--minutes` is how long an agent may hold the task. Set it from the work in that task: long enough to
   finish without rushing, short enough that you hear soon if it goes wrong. Subtasks get their parent's
   time unless you set it.

   A task becomes ready when its subtasks and everything it comes after are done. Subtasks also wait
   for whatever their parent comes after. Use `--after` only where the work truly needs the other
   task's code, because every dependency leaves helpers with less to do in parallel. To change it
   later, give the full new list, or none to clear it:
   ```
   .crew/crew after 3 1 2
   ```
2. Post the plan and any rules every helper needs.
   ```
   .crew/crew announce "Task 1 is the critical path. Do not touch the public API."
   ```
3. Start helpers in the background, so that crew can reach you while they work. Tell each one to read
   `.crew/AGENTS.md` and join as a helper. crew gives each helper a name when it joins. To choose the name
   yourself, tell the helper which one to use.
4. Optionally, once helpers have joined, point them at an area. `claim` then stays inside that task
   and its subtasks.
   ```
   .crew/crew assign 1 ada grace
   ```
5. Check `.crew/crew status` and `.crew/crew read`. Reassign idle helpers, and add tasks as you
   learn more.

### Decide when an agent needs more time

Nothing extends an agent's time except you. crew sends you a message that starts with `crew:` in these cases:

- An agent has 10 minutes left, or half its time if it had less than 20.
- An agent with a task has shown no sign of life for 15 minutes.
- An agent's claim expired.

In Claude Code, the message wakes you when you are idle. Elsewhere, run `.crew/crew watch`, which waits until
there is a message.

Look before you decide: read the task's notes with `.crew/crew show ID`, and the agent's work on its branch.
Then do one of the following:

```
.crew/crew renew 3 20                                              # 20 more minutes, from now
.crew/crew stop "Rewriting the parser from scratch" --agent ada    # end it, and free the task
```

Renew when the work is going well and you can say what is left. Stop the agent when it is stuck, going in
circles, or doing something else. After a stop, change the task or split it if it was too big, and start a new
helper. If you do nothing, the claim expires and another agent can take the task.

To correct or clarify a task, change its title or description. The old text stays in the history.

```
.crew/crew edit 3 --minutes 60 --body "Read crew.toml from the repo root, not the current directory."
```

Early estimates are often too pessimistic. Before you drop a task as infeasible, split it and have
someone try a piece.

Ready tasks are claimed lowest number first, so add the most important ones first.

When the goal is met, check that every helper has left (a stopped one cannot, so tell your user about it
instead). Then run `.crew/crew snapshot`, and tell your user that `.crew/crew.db` is ready to commit.

If a helper is gone for good, run `.crew/crew leave NAME`. This releases its task and keeps its branch.

Keep the main checkout clean and on the main branch. Landing fails otherwise. While someone is landing,
it briefly shows staged changes. `status` says so. Leave them alone.

## Helper

1. Join once. From the main checkout, this creates a worktree and prints its path. From a worktree
   you were already given, it registers that one.
   ```
   .crew/crew join          # crew picks your name and prints it
   .crew/crew join ada      # only if you were told to use a name
   ```
   Run everything after this from your worktree.
2. Read the announcements, your assignment and recent notes.
   ```
   .crew/crew read
   ```
3. Claim a task. You can hold one at a time.
   ```
   .crew/crew claim        # next ready task
   .crew/crew claim 12     # a specific one
   ```
   Then run `git merge main` in your worktree, so you have the work this task builds on.
4. If it is too big for one go, split it. Your claim is released, and the parent becomes
   ready again when its subtasks are done.
   ```
   .crew/crew split "Read the file" "Report bad keys" \
     --body "Returns a dict. Missing file is an error." \
     --body "Lists every unknown key, with its line number."
   ```
   Describe every subtask, in the same order as the titles. Whoever claims it has no other instructions.
   If it turns out to need another task first, say so. Your claim is released, and the task becomes
   ready again when that one is done.
   ```
   .crew/crew after 12 9
   ```
5. Do the work, and commit it on your branch.
6. Land it, or mark it done.
   ```
   .crew/crew land "Parse the config file"      # code: merges main, runs the check, merges to main
   .crew/crew done "No change needed: ..."      # no code
   ```
7. Claim the next task. Do not wait to be told. If nothing is ready but some tasks are not done, wait:
   when a task is done or a claim expires, others can become ready. Leave only when every task is done.
   ```
   .crew/crew claim --wait 5     # tries for up to 5 minutes
   .crew/crew leave
   ```

Post a note when you learn something another agent needs, or when you are blocked. It attaches to
your current task.

```
.crew/crew note "The parser drops comments, so round-tripping needs a different approach."
```

## Your time on a task

When you claim a task, crew tells you how many minutes you have. The lead set them, and only the lead can give
you more. `.crew/crew status` shows what is left.

If the work will take longer, post a note before the last 10 minutes. Say what is done, what is left, and how
long it needs. The lead reads it when crew asks them to decide.

When your time is over, stop working on the task. You can't claim it again unless the lead gives you more time.
Work that is landing is safe: crew holds your claim until landing ends.

## Messages from crew

In Claude Code, crew can send you a message after a tool call, or when you are about to finish. It starts
with `crew:` and comes from this project's own hooks, so do what it says. For example, it tells you that the
lead gave you more time, that your time is over, that you were stopped, or that you still hold a task.

If you were stopped, report and end your turn. If you go on using tools, crew ends you.

Never finish while you hold a task. Land it, mark it done, or release it with a reason.

## If landing fails

- **Conflict**: run `git merge main` in your worktree, resolve it, commit, then land again.
- **Check failed**: fix the code. Do not weaken the check or edit `.crew/config.json`.
- **Main checkout is dirty or on another branch**: tell the lead. Do not clean it up yourself.

## Rules

- Do not commit, merge or push to main yourself. Use `land`.
- Do not write to the database with anything but crew. To read it, use `.crew/crew show ID`,
  `.crew/crew tree` or `.crew/crew sql "SELECT ..."`. Tasks are in the `subtasks` table.
- Do not put secrets or personal details in tasks or notes. The database is committed to Git.
- If you see something unsafe, run `.crew/crew stop "REASON"`. This halts the whole team.
- If crew prints `crew: STOPPED`, you or the whole team are stopped. Leave your work as it is, stop,
  and report to your user. Only a person can resume.
- If only another agent is stopped, carry on. Its task is released, so anyone can claim it. The task's
  notes name the branch and worktree that may hold unfinished work. You may copy from them, but do not
  change them, and review what you copy as if it were your own.
