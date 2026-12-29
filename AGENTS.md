# Working on crew

This file is for agents changing crew itself. `template/` is different: it is the guide that crew
installs into other projects, for the agents of a team. Don't follow it here.

## Layout

| Path | Purpose |
| --- | --- |
| `crew` | The whole program: CLI, database, Git hooks, and board server |
| `boards/` | One page per board design, plus the scripts they share and the recordings in `sounds/` |
| `template/` | The guide, installed into projects as `.crew/AGENTS.md` and `.crew/roles/` |
| `tools/` | The live demo (`demo.py`, `build_demo.py`), the browser check of the boards, and the pixel font for Headquarters |
| `tools/fake_github/` | Stands in for `gh` and GitHub in the tests, with real merges in a local bare repo |
| `video/` | The launch video, which its own [README](video/README.md) explains. Nothing else depends on it |
| `test_crew.py`, `test_demo.py` | End-to-end tests of crew and of the demo |

`crew install` copies `crew`, `boards/`, and the template into a project, so everything there must work without
the rest of this repo.

## Rules

- Use only the Python standard library, and keep `crew` a single file that runs on Python 3.9, Linux, and macOS.
- Raise a `CrewError` with a message that says what to do next. Don't hide failures or fall back silently.
- If you change the schema, increase `SCHEMA_VERSION` and add the step to `MIGRATIONS`. Projects commit their
  databases, so older ones must keep working. Migration 3 uses `SUBTASKS`, so add a column to that table like `SHOWN`.
- Don't do anything slow inside a `transaction`, such as a checkout, a hook, or a request to GitHub. Everyone else's
  commands wait for it, and fail after 30 seconds. `tidy` is the exception, at the end, so that nobody joins meanwhile.
- Only joining, or its agent leaving, changes which agent a session is. See `caller`.
- `VERSION` is the number of the release. Increase it with every release. `upgrade` replaces what earlier versions
  installed, so if you change a Git hook, keep its earlier text where `hook_texts` finds it.
- `uninstall` removes exactly what `install` adds. If you change one, change the other.
- If you change what a command does, update `template/` and `README.md` in the same change. A file in
  `template/roles/` is complete for its role, and nothing is said twice.
- Add only sounds that are CC0, and list each one in `docs/sounds.md`.

## Boards

- All designs have the same features and use the same words. A feature is done when every design has it.
- `boards/common.js` does everything that isn't drawing: it asks the server for news, works out facts about the team,
  updates the page, and handles links, focus, tooltips, and the filter. A design only draws. If two designs need the
  same code, move it there.
- Labels and sentences come from `boards/words.js`. A design styles them and never uses other words for the same
  thing. If you need a new word, add it there.
- `board_state` in `crew` works out each task's state. Pages show it and don't decide it again.
- A page gets the whole state once, and then only what changed: `Sent` in `crew` works that out, and `merged` in
  `common.js` puts it together. A row of a table in `Sent.TABLES` needs an `id` that never changes. Rows stay in
  `data` from one answer to the next, so if a page adds something to a row, it must work that out again on every draw.
  And a row is replaced when it changes, so if a page keeps something between draws, such as a layout, it must take the
  rows in it from the latest state.
- `common.js` alone decides what the filter finds: `foundTask`, `foundAgent`, and the others there. A page only hides or
  dims the rest, and asks before it cuts a list short.
- `words.js` also decides which problems are open and how a claim stands, by the same rules as `lead_news` in
  `crew`. If you change one, change the other.
- Agents write the titles, notes, and reasons, so treat them as untrusted. Put them in a page only as text nodes,
  never with `innerHTML`.
- Pages load nothing from outside the board server.
- Every design needs a light and at least one dark look. It lists its dark looks in the `data-looks` of its
  `theme.js` tag. Style all of them with `[data-theme="dark"]` and one of them with `[data-look="NAME"]`. Dark
  grounds have no visible tint, except in Headquarters.
- `boards/time.js` decides how much time a board shows, for timelines and for the count of landed tasks. Don't
  hard-code a length of time in a page.
- `tools/build_demo.py` replaces exact text in the pages and in `common.js`. If it reports missing text, update its
  `SWAPS` or `COMMON_SWAPS` list.
- After you change a page or a script, format it: `npx prettier@3 --write boards tools/check_boards.mjs`.

## Tests

The tests run the real CLI against real Git repos. Only GitHub is not real. If crew or the guide starts to use
something new of `gh`, add it to `tools/fake_github/gh`, and have it refuse what the real one refuses. While you
work, run one test:

```bash
python3 test_crew.py CrewTest.test_split_parent_waits_for_children_and_assignment_scopes_claims
```

Before you finish, run them all as shown in the [README](README.md#test). If you changed a page or `board_state`,
also run `python3 test_demo.py`, check the boards in a real browser, and look at the pages yourself. The check
needs Node.js 22 or later and Chrome. To check only some designs, add their names. To save pictures of every
page, look, and width, add `--screenshots FOLDER`. To check a state that the check's own project never gets into,
draw it with `madeUp`.

```bash
node tools/check_boards.mjs
```

GitHub runs all of these for every pull request of the owner and every push to main, and also checks the
formatting. It skips changes that are only to the README, `docs/`, or `video/`.
