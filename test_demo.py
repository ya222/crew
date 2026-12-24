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
        roles = collections.Counter(agent["role"] for agent in self.last["agents"])
        self.assertEqual(roles, {"helper": 12, "reviewer": 3, "lead": 1})
        self.assertTrue(60 <= len(self.last["tasks"]) <= 70)
        self.assertTrue(3.5 * 3600 < self.data["length"] < 4.5 * 3600)
        self.assertEqual(self.data["moments"][-1]["name"], "Everything landed")

    def test_the_run_has_everything_a_board_can_show(self):
        seen, actions = collections.Counter(), collections.Counter()
        for _, state in self.run_.steps:
            seen.update({task["state"] for task in state["tasks"]})
            actions.update({event["action"] for event in state["events"]})
        self.assertEqual(set(seen), {"waiting", "ready", "claimed", "review", "landing", "expired", "done"})
        self.assertLessEqual({"split", "release", "after", "expire", "land-failed", "done", "note", "stop", "resume",
                              "announce", "assign", "renew", "submit", "review", "return"}, set(actions))
        parents = {task["id"]: task["parent"] for task in self.last["tasks"]}

        def depth(task):
            return 1 + depth(parents[task]) if parents[task] else 1

        self.assertGreaterEqual(max(map(depth, parents)), 5)

    def test_everything_that_landed_was_reviewed_by_someone_else(self):
        tasks = {task["id"]: task for task in self.last["tasks"]}
        self.assertIsNone(self.last["repo"])  # So the boards make no links to a project that does not exist.
        self.assertEqual(len({landed["commit_sha"] for landed in self.last["landed"]}), len(self.last["landed"]))
        numbers = [tasks[landed["task"]]["pr"] for landed in self.last["landed"]]
        self.assertEqual(sorted(numbers), list(range(demo.FIRST_PR, demo.FIRST_PR + len(numbers))))
        for landed in self.last["landed"]:
            task = tasks[landed["task"]]
            self.assertTrue(landed["reviewer"] and landed["reviewer"] != landed["agent"] == task["author"])
            self.assertTrue(landed["branch"] == task["branch"] and task["branch"].startswith(f"crew/{task['id']}-"))
            work, review = [claim for claim in self.last["claims"] if claim["task"] == task["id"]][-2:]
            self.assertEqual((work["agent"], work["kind"], work["outcome"]), (landed["agent"], "work", "submit"))
            self.assertEqual((review["agent"], review["kind"], review["outcome"]), (landed["reviewer"], "review", "land"))

    def test_reviews_keep_up_and_find_something(self):
        reviews = [claim for claim in self.last["claims"] if claim["kind"] == "review"]
        for claim in reviews:
            self.assertTrue(3 * 60 < claim["end"] - claim["start"] <= 12 * 60, claim)
        by = collections.Counter(claim["agent"] for claim in reviews)
        self.assertEqual(by["person"], 1)
        self.assertTrue(3 <= by["lead"] <= 6)
        returned = {claim["task"] for claim in reviews if claim["outcome"] == "return"}
        self.assertTrue(3 <= len(returned) <= 4)
        self.assertLessEqual(returned, {landed["task"] for landed in self.last["landed"]})
        self.assertGreater(min(collections.Counter(claim["task"] for claim in reviews)[task] for task in returned), 1)
        for before, after in zip(self.run_.steps, self.run_.steps[1:]):
            for task in after[1]["tasks"]:
                if task["state"] == "review" and not task["owner"]:
                    self.assertLess(after[0] + demo.START - task["since"], 10 * 60, f"{task['title']} waits too long")

    def test_the_conflict_is_solved_by_the_reviewer(self):
        at = self.moment("A conflict")
        failed = next(event for event in self.last["events"] if event["at"] == at + demo.START and event["action"] == "land-failed")
        self.assertIn("does not merge cleanly", failed["detail"])
        landed = next(landed for landed in self.last["landed"] if landed["task"] == failed["task"])
        self.assertEqual(landed["reviewer"], failed["agent"])

    def test_the_demo_opens_and_is_pictured_with_reviews_in_every_stage(self):
        for name, at in (("opens", demo.LIVELY), ("pictured", build_demo.PICTURED), ("small", build_demo.PICTURED_SMALL)):
            with self.subTest(name):
                state = next(state for second, state in reversed(self.run_.steps) if second <= demo.seconds(at))
                stages = collections.Counter(
                    "nobody" if task["state"] == "review" and not task["owner"] else task["state"] for task in state["tasks"])
                self.assertGreaterEqual(min(stages["nobody"], stages["review"], stages["landing"]), 1, stages)
                if name != "small":
                    self.assertGreaterEqual(stages["claimed"], 9)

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
