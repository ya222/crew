"""Tests for the live demo: the replay must show exactly what crew says, at any moment, every time."""

import collections
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(SOURCE / "tools"))

import build_demo  # noqa: E402
import demo  # noqa: E402

# Asks the script of the site for each moment, the way a board does.
ASK = """
const Replay = new Function(require("fs").readFileSync(process.argv[2], "utf8") + "; return Replay")();
const run = new Replay(JSON.parse(require("fs").readFileSync(process.argv[3], "utf8")));
const asked = JSON.parse(require("fs").readFileSync(process.argv[4], "utf8"));
console.log(JSON.stringify(asked.map(([at, views]) => ({
  state: run.state(at),
  history: Object.fromEntries(views.map(view => [view, run.history(...view.split("="), at)])),
}))));
"""


class DemoTest(unittest.TestCase):
    maxDiff = 2000

    @classmethod
    def setUpClass(cls):
        """Plays the run once and asks crew itself at many moments, most of them between two steps."""
        cls.times = sorted(random.Random(1).sample(range(13800), 60) + [0, 1, 20])
        cls.run_ = demo.play(cls.times)
        cls.data = demo.compact(cls.run_)
        cls.last = cls.run_.steps[-1][1]

    def moment(self, name):
        return next(moment["at"] for moment in self.data["moments"] if moment["name"] == name)

    def test_the_same_script_gives_the_same_run(self):
        self.assertEqual(json.dumps(demo.compact(demo.play())), json.dumps(self.data))

    @unittest.skipUnless(shutil.which("node"), "needs Node.js to run the script of the site")
    def test_the_site_answers_like_crew_at_any_moment(self):
        self.assertEqual(sorted(self.run_.answers), self.times)
        # In random order, because visitors also go back.
        times = random.Random(2).sample(self.times, len(self.times))
        asked = [[at, list(self.run_.answers[at]["history"])] for at in times]
        with tempfile.TemporaryDirectory() as folder:
            files = {"ask.js": ASK, "replay.js": build_demo.REPLAY_JS, "replay.json": json.dumps(self.data),
                     "asked.json": json.dumps(asked)}
            for name, text in files.items():
                (Path(folder) / name).write_text(text)
            answers = json.loads(subprocess.run(["node", *files], cwd=folder, env={**os.environ, "TZ": "UTC"},
                                                check=True, capture_output=True, text=True).stdout)
        for at, answer in zip(times, answers):
            self.assertEqual(answer, self.run_.answers[at], f"{at} seconds in")

    def test_everything_lands(self):
        self.assertEqual({task["state"] for task in self.last["tasks"]}, {"done"})
        self.assertEqual(len(self.last["agents"]), 12)
        self.assertTrue(60 <= len(self.last["tasks"]) <= 70)
        self.assertTrue(3.5 * 3600 < self.data["length"] < 4.5 * 3600)
        self.assertEqual(self.data["moments"][-1]["name"], "Everything landed")

    def test_the_run_has_everything_a_board_can_show(self):
        seen, actions = collections.Counter(), collections.Counter()
        for _, state in self.run_.steps:
            seen.update({task["state"] for task in state["tasks"]})
            actions.update({event["action"] for event in state["events"]})
        self.assertEqual(set(seen), {"waiting", "ready", "claimed", "landing", "expired", "done"})
        self.assertLessEqual({"split", "release", "after", "expire", "land-failed", "done", "note", "stop", "resume",
                              "announce", "assign", "renew"}, set(actions))
        parents = {task["id"]: task["parent"] for task in self.last["tasks"]}

        def depth(task):
            return 1 + depth(parents[task]) if parents[task] else 1

        self.assertGreaterEqual(max(map(depth, parents)), 5)

    def test_the_demo_opens_while_the_team_is_busy(self):
        state = next(state for at, state in reversed(self.run_.steps) if at <= self.data["open"])
        self.assertGreater(sum(task["state"] in ("claimed", "landing") for task in state["tasks"]), 8)

    def test_the_release_waits_for_every_area_and_then_opens(self):
        opens = self.moment("The release opens")
        before = [state for at, state in self.run_.steps if at < opens - 60][-1]
        after = next(state for at, state in reversed(self.run_.steps) if at <= opens)
        ready = [sum(task["state"] == "ready" for task in state["tasks"]) for state in (before, after)]
        self.assertEqual(ready[0], 0)
        self.assertGreaterEqual(ready[1], 5)

    def test_a_claim_shows_as_expired_from_the_second_it_expires(self):
        at = self.moment("A claim expires")
        states = {second: state for second, state in self.run_.steps}
        self.assertEqual([task["title"] for task in states[at]["tasks"] if task["state"] == "expired"],
                         ["Skip duplicates by external id"])

    def test_the_replay_stays_small(self):
        self.assertLess(len(json.dumps(self.data, separators=(",", ":"))), 300_000)


class PagesTest(unittest.TestCase):
    def test_every_board_fits_a_static_site(self):
        for name in build_demo.DESIGNS:  # Raises if a board has changed in a way that the build does not know.
            page = build_demo.for_static_site(f"{name}.html", build_demo.SWAPS)
            self.assertIn('src="../board.js"', page)
        common = build_demo.for_static_site("common.js", build_demo.COMMON_SWAPS)
        self.assertIn("top.location", common)
        self.assertIn("crewDemo.next", common)


if __name__ == "__main__":
    sys.exit(unittest.main())
