# Working on crew

This file is for agents changing crew itself. `template/AGENTS.md` is different: it is the guide that crew
installs into other projects, for the agents of a team. Don't follow it here.

## Layout

| Path | Purpose |
| --- | --- |
| `crew` | The whole program: CLI, database, Git hooks, and board server |
| `boards/` | One page per board design, plus the scripts they share and the recordings in `sounds/` |
| `template/AGENTS.md` | Installed into projects as `.crew/AGENTS.md` |
| `tools/` | The live demo (`demo.py`, `build_demo.py`) and the pixel font for Headquarters |
| `test_crew.py`, `test_demo.py` | End-to-end tests of crew and of the demo |

`crew install` copies `crew`, `boards/`, and the template into a project, so everything there must work without
the rest of this repo.

## Rules

- Use only the Python standard library, and keep `crew` a single file that runs on Python 3.9, Linux, and macOS.
- Raise a `CrewError` with a message that says what to do next. Don't hide failures or fall back silently.
- If you change the schema, increase `SCHEMA_VERSION` and add the step to `MIGRATIONS`. Projects commit their
  databases, so older ones must keep working.
- If you change what a command does, update `template/AGENTS.md` and `README.md` in the same change.
- Add only sounds that are CC0, and list each one in `docs/sounds.md`.

## Boards

- All designs have the same features and use the same words. A feature is done when every design has it.
- Labels and sentences come from `boards/words.js`. A design styles them and never uses other words for the same
  thing. If you need a new word, add it there.
- `board_state` in `crew` works out each task's state. Pages show it and don't decide it again.
- Agents write the titles, notes, and reasons, so treat them as untrusted. Put them in a page only as text nodes,
  never with `innerHTML`.
- Pages load nothing from outside the board server.
- Every design needs a light and a dark version. Style dark with `[data-theme="dark"]`, which `theme.js` sets.
- `tools/build_demo.py` replaces exact lines of the pages. If it reports a missing line, update its `SWAPS` list.

## Tests

The tests run the real CLI against real Git repos. While you work, run one test:

```bash
python3 test_crew.py CrewTest.test_split_parent_waits_for_children_and_assignment_scopes_claims
```

Before you finish, run them all as shown in the [README](README.md#test). If you changed a page or `board_state`,
also run `python3 test_demo.py`, and look at the page in a browser.
