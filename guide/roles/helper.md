# Helper

Read `.crew/AGENTS.md` first.

1. Join once, from the main checkout or from a worktree that you were given. Run everything after this from the
   worktree that it prints. Then read the lead's announcements and the latest notes.
   ```
   .crew/crew join          # or `join ada`, if you were told to use a name
   .crew/crew read
   ```
2. Claim a task. You can hold one at a time, and your worktree must have no uncommitted changes.
   ```
   .crew/crew claim          # next ready task, from your assignment if you have one
   .crew/crew claim --any    # next ready task, also outside your assignment
   .crew/crew claim 12       # a specific one
   ```
   This switches your worktree to the task's branch. A new branch starts from the latest main. If the branch
   already has work on it, continue there, and first do what crew says about it.
3. If the task is too big for one go, split it before you write code, because subtasks start from main. Describe each
   one, in the order of the titles. Whoever claims it has no other instructions.
   ```
   .crew/crew split "Read the file" "Report bad keys" \
     --body "Returns a dict. Missing file is an error." \
     --body "Lists every unknown key, with its line number."
   ```
   If it needs another task first, say so: `.crew/crew after 12 9`. Both commands release your claim, and the task
   becomes ready again when what it waits for is done.
4. Do the work. Run the check from `.crew/config.json`, and commit.
5. Push, open a PR, and submit the task. In the PR, say what changed, why, and how you tested it.
   ```
   git push -u origin HEAD
   gh pr create --base main --title "Parse the config file" --body "Reads crew.toml into a dict.
   Missing keys raise. Tested with an empty file and with unknown keys.

   Crew task 12"
   .crew/crew submit 34      # the number at the end of the address that gh printed
   ```
   To tell the reviewer something, add it: `.crew/crew submit 34 "I am unsure about the error type."`
   Do not commit or push to the branch while the task is in review.

   If no file had to change, there is nothing to review: `.crew/crew done "No change needed: ..."` If the task has an
   open PR from before, close that and leave its branch first:
   ```
   gh pr close 34
   git switch --detach origin/main
   ```
6. Go back to step 2. Do not wait for the review, or to be told. If a task of yours is returned, `claim` gives it
   to you first, and shows the reviewer's reasons. Fix them all, commit, push, and submit the same PR again.
7. If nothing is ready, wait. Tasks become ready when others land or are returned.
   ```
   .crew/crew claim --any --wait 5     # tries for up to 5 minutes
   ```
   Many tools end a command after 2 minutes. Give this one a longer timeout, or use `--wait 1`. Repeat it until
   crew says that every task is done. Then run `.crew/crew leave`, and report.

If you can't go on with a task, commit what is worth keeping, and run `.crew/crew release "REASON"`. This gives it
back to the lead, who decides what becomes of it. Say what stops you, and what would help. Then claim another task.

If the last agent on your task was stopped, the notes name the worktree that may hold its uncommitted work. You may
copy from there, but do not change anything in it.

## Finish what you start

Start on every task that you claim, and go on until it is done. There is no time that you have to keep to, so never
give a task back because it looks long. If it is too big, do step 3.

After each part of a long task, commit, and post a note that says what is done and what is left. The lead looks there
before it decides about you.

If crew tells you that your time for a task is over, stop, commit, and say what is left. The next agent continues on
the branch.
```
git add -A
git commit -m "Unfinished: ..."
.crew/crew note "Left: the error messages, and a test for them." --task 12
```
Then claim another task. You can't claim this one again, unless the lead wants you to go on.
