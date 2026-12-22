"""End-to-end tests: every test drives the real CLI against a real Git repository."""

import json
import os
import pty
import re
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
ENV = {
    **{k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "AI_AGENT")},
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": "/dev/null",
}


def run(cwd, *command, ok=True, env=None, **kwargs):
    result = subprocess.run(command, cwd=cwd, env={**ENV, **(env or {})}, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kwargs)
    if ok != (result.returncode == 0):
        raise AssertionError(f"{command} exited {result.returncode}:\n{result.stdout}")
    return result.stdout


class CrewTest(unittest.TestCase):
    check = "test ! -e broken"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "project"
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        (self.root / "app.txt").write_text("one\n")
        self.git("add", ".")
        self.git("commit", "-qm", "first")
        run(SOURCE, "./crew", "install", str(self.root), "--check", self.check)
        self.git("add", ".")
        self.git("commit", "-qm", "install crew")

    def git(self, *args, cwd=None, **kwargs):
        return run(cwd or self.root, "git", *args, **kwargs)

    def crew(self, *args, cwd=None, **kwargs):
        cwd = cwd or self.root
        return run(cwd, str(cwd / ".crew/crew"), *args, **kwargs)

    def join(self, name):
        self.crew("join", name)
        return self.root / ".crew/worktrees" / name

    def sql(self, query):
        return self.crew("sql", query).splitlines()[1:]

    def expire(self):
        config = self.root / ".crew/config.json"
        config.write_text(config.read_text().replace('"lease_minutes": 30', '"lease_minutes": 0.02'))

    def commit(self, worktree, name, text="x\n"):
        (worktree / name).write_text(text)
        self.git("add", ".", cwd=worktree)
        self.git("commit", "-qm", f"add {name}", cwd=worktree)

    def test_install_writes_pointers_and_ignores_the_live_database(self):
        self.assertIn(".crew/AGENTS.md", (self.root / "AGENTS.md").read_text())
        self.assertEqual((self.root / "CLAUDE.md").read_text(), "@AGENTS.md\n")
        tracked = self.git("ls-files", ".crew").split()
        self.assertIn(".crew/crew.db", tracked)
        self.assertNotIn(".crew/live.db", tracked)

    def test_land_merges_code_and_database_in_one_commit(self):
        self.crew("add", "build it")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.commit(ada, "feature.txt")
        self.crew("land", "built it", cwd=ada)
        self.assertTrue((self.root / "feature.txt").exists())
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(len(self.git("log", "-1", "--format=%P").split()), 2)
        self.assertIn(".crew/crew.db", self.git("diff", "--name-only", "HEAD^1", "HEAD"))
        clone = self.root.parent / "clone"
        self.git("clone", "-q", str(self.root), str(clone))
        self.crew("init", cwd=clone)
        self.assertIn("built it", self.crew("status", cwd=clone))
        self.assertIn("[done]", self.crew("tree", cwd=clone))

    def test_two_agents_land_one_after_another(self):
        for name in ("ada", "grace"):
            self.crew("add", f"task for {name}")
            self.commit(self.join(name), f"{name}.txt")
        for name in ("ada", "grace"):
            self.crew("claim", cwd=self.root / ".crew/worktrees" / name)
        with ThreadPoolExecutor() as pool:
            list(pool.map(lambda n: self.crew("land", n, cwd=self.root / ".crew/worktrees" / n),
                          ("ada", "grace")))
        self.assertTrue((self.root / "ada.txt").exists() and (self.root / "grace.txt").exists())
        self.assertEqual(self.sql("SELECT COUNT(*) FROM landed"), ["2"])

    def test_failed_check_and_conflict_leave_main_alone(self):
        before = self.git("rev-parse", "main")
        self.crew("add", "one")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.commit(ada, "broken")
        self.assertIn("check failed", self.crew("land", "x", cwd=ada, ok=False))
        self.assertEqual(self.git("rev-parse", "main"), before)
        self.git("rm", "-q", "broken", cwd=ada)
        self.commit(ada, "app.txt", "agent\n")
        (self.root / "app.txt").write_text("person\n")
        self.git("commit", "-qam", "person")
        self.assertIn("does not merge cleanly", self.crew("land", "x", cwd=ada, ok=False))
        self.assertEqual(self.git("status", "--porcelain", cwd=ada), "")
        self.assertEqual(self.sql("SELECT state FROM subtasks"), ["claimed"])

    def test_failed_merge_commit_is_rolled_back(self):
        self.crew("add", "one")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.commit(ada, "feature.txt")
        hook = self.root / ".githooks/commit-msg"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        before = self.git("rev-parse", "main")
        self.crew("land", "x", cwd=ada, ok=False)
        self.assertEqual(self.git("rev-parse", "main"), before)
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no"), "")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM landed"), ["0"])
        hook.unlink()
        self.crew("land", "x", cwd=ada)

    def test_parallel_claims_never_share_a_task(self):
        names = [f"a{i}" for i in range(8)]
        for name in names:
            self.join(name)
        for i in range(5):
            self.crew("add", f"task {i}")

        def claim(name):
            cwd = self.root / ".crew/worktrees" / name
            return subprocess.run([cwd / ".crew/crew", "claim"], cwd=cwd, env=ENV,
                                  capture_output=True).returncode

        with ThreadPoolExecutor(8) as pool:
            codes = list(pool.map(claim, names))
        self.assertEqual(codes.count(0), 5)
        self.assertEqual(self.sql("SELECT COUNT(DISTINCT owner) FROM subtasks"), ["5"])

    def test_split_parent_waits_for_children_and_assignment_scopes_claims(self):
        self.crew("add", "elsewhere")
        self.crew("add", "big")
        ada = self.join("ada")
        self.crew("assign", "2", "ada")
        self.assertIn("#2", self.crew("claim", cwd=ada))
        self.crew("split", "left", "right", cwd=ada)
        self.assertIn("waiting on its children", self.crew("claim", "2", cwd=ada, ok=False))
        for child in ("#3", "#4", "#2"):
            self.assertIn(child, self.crew("claim", cwd=ada))
            self.crew("done", "ok", cwd=ada)
        self.assertIn("in your assignment", self.crew("claim", cwd=ada, ok=False))
        self.assertIn("#1", self.crew("claim", "--any", cwd=ada))

    def test_expired_claim_moves_and_the_old_owner_is_refused(self):
        self.crew("add", "one")
        ada, grace = self.join("ada"), self.join("grace")
        self.expire()
        self.crew("claim", cwd=ada)
        time.sleep(2.5)
        self.assertIn("no live claim", self.crew("done", "late", cwd=ada, ok=False))
        self.crew("claim", cwd=grace)
        self.assertEqual(self.sql("SELECT agent FROM events WHERE action = 'expire'"), ["ada"])

    def test_done_refuses_to_strand_code(self):
        self.crew("add", "one")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.commit(ada, "feature.txt")
        self.assertIn("use `land`", self.crew("done", "x", cwd=ada, ok=False))

    def test_stop_team_and_one_agent_and_resume_needs_a_terminal(self):
        self.crew("add", "one")
        self.crew("add", "two")
        ada, grace = self.join("ada"), self.join("grace")
        self.crew("stop", "looping", "--agent", "ada")
        self.assertIn("you are stopped: looping", self.crew("claim", cwd=ada, ok=False))
        self.crew("claim", cwd=grace)
        self.assertIn("only the lead", self.crew("stop", "x", "--agent", "ada", cwd=grace, ok=False))
        self.crew("stop", "unsafe", cwd=grace)
        self.commit(grace, "feature.txt")
        self.assertIn("the team is stopped", self.crew("land", "x", cwd=grace, ok=False))
        self.assertIn("in a terminal", self.crew("resume", ok=False, stdin=subprocess.DEVNULL))
        master, terminal = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, terminal)
        self.crew("resume", stdin=terminal)
        self.crew("land", "x", cwd=grace)
        self.crew("claim", cwd=ada, ok=False)
        self.crew("resume", "ada", stdin=terminal)
        self.crew("claim", cwd=ada)

    def test_guard_blocks_agents_only_while_a_team_is_active(self):
        agent = {"CLAUDECODE": "1"}
        self.git("commit", "-q", "--allow-empty", "-m", "solo", env=agent)
        ada = self.join("ada")
        self.commit(ada, "feature.txt")
        origin = self.root.parent / "origin.git"
        self.git("init", "-q", "--bare", str(origin))
        self.git("remote", "add", "origin", str(origin))
        for command in (["commit", "--allow-empty", "-m", "x"], ["merge", "crew/ada"],
                        ["push", "origin", "crew/ada:main"]):
            self.assertIn("cannot update main", self.git(*command, env=agent, ok=False))
        self.git("commit", "-q", "--allow-empty", "-m", "branch", cwd=ada, env=agent)
        self.git("push", "-q", "origin", "crew/ada", env=agent)
        self.git("commit", "-q", "--allow-empty", "-m", "person")
        self.crew("add", "one")
        self.crew("claim", cwd=ada, env=agent)
        self.crew("land", "x", cwd=ada, env=agent)

    def test_audit_log_is_append_only_and_sql_is_read_only(self):
        import sqlite3
        db = sqlite3.connect(self.root / ".crew/live.db")
        db.execute("INSERT INTO events (at, agent, action) VALUES (1, 'a', 'b')")
        for query in ("DELETE FROM events", "UPDATE events SET agent = 'x'"):
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                db.execute(query)
        db.close()
        self.assertIn("readonly", self.crew("sql", "DELETE FROM notes", ok=False))

    def test_join_adopts_an_existing_worktree(self):
        other = self.root.parent / "given"
        self.git("worktree", "add", "-q", "-b", "given", str(other))
        self.crew("join", "ada", cwd=other)
        self.crew("add", "one", cwd=other)
        self.crew("claim", cwd=other)
        self.assertEqual(self.sql("SELECT worktree FROM agents"), ["../given"])

    def test_install_refuses_to_replace_an_existing_hook(self):
        other = self.root.parent / "other"
        self.git("init", "-q", "-b", "main", str(other))
        (other / ".githooks").mkdir()
        (other / ".githooks/pre-push").write_text("#!/bin/sh\n")
        self.git("config", "core.hooksPath", ".githooks", cwd=other)
        output = run(SOURCE, "./crew", "install", str(other), "--check", "true", ok=False)
        self.assertIn("already exists", output)
        self.assertFalse((other / ".crew").exists())

    def test_board_serves_live_state(self):
        for title in ("big", "stuck", "idle"):
            self.crew("add", title)
        ada, grace = self.join("ada"), self.join("grace")
        self.crew("claim", "1", cwd=ada)
        self.crew("split", "child", cwd=ada)
        self.crew("claim", "2", cwd=grace)
        server = subprocess.Popen([str(self.root / ".crew/crew"), "board", "--port", "7499"],
                                  cwd=self.root, env=ENV, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait)
        self.addCleanup(server.terminate)
        url = re.search(r"http://\S+", server.stdout.readline())[0]

        def state():
            return json.load(urllib.request.urlopen(f"{url}/api/state"))

        self.assertIn("<title>crew</title>", urllib.request.urlopen(url).read().decode())
        self.assertEqual([t["state"] for t in state()["tasks"]],
                         ["waiting", "claimed", "ready", "ready"])
        self.assertEqual([c["outcome"] for c in state()["claims"]], ["split", "live"])
        self.crew("done", "ok", cwd=grace)
        self.assertEqual(state()["tasks"][1]["state"], "done")
        request = urllib.request.Request(f"{url}/api/state", headers={"Host": "evil.example"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request)
        self.assertEqual(caught.exception.code, 403)
        caught.exception.close()


if __name__ == "__main__":
    sys.exit(unittest.main())
