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


SCRIPT_TOKEN = re.compile(r"""//[^\n]*|/\*.*?\*/  # Comments, then regular expressions, which can only follow these characters.
    |(?<=[(,=:\[!&|?{};\n])\s*/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/[a-z]*
    |(?P<text>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|(?P<mark>[`{}])""", re.S | re.X)
TEMPLATE_PART = re.compile(r"(?:\\.|\$(?!\{)|[^\\`$])*(`|\$\{)", re.S)
# Words that the boards no longer use, each for something that words.js has another word for.
RETIRED = re.compile(r"\b(finished|lost|(?:ran|runs|run) out|timed out|(?:gave|gives|given) back|gave up|(?:free|ready) to claim"
                     r"|last action|latest events|join NAME)\b", re.I)


def script_strings(script):
    """The text of every string in a script. The parts of a template become one text, with {} for each value in it."""
    texts, open_marks, at = [], [], 0
    while token := SCRIPT_TOKEN.search(script, at):
        at, mark, before = token.end(), token["mark"], None
        if token["text"]:
            texts.append(token["text"][1:-1])
        elif mark == "{":
            open_marks.append(None)
        elif mark == "`":
            before = ""
        elif mark == "}":
            before = open_marks.pop()
        if before is not None:
            part = TEMPLATE_PART.match(script, at)
            at, before = part.end(), before + part[0][:-len(part[1])]
            if part[1] == "`":
                texts.append(before)
            else:
                open_marks.append(before + "{}")
    assert not open_marks, "a string or a bracket has no end"
    return texts


def page_texts(page):
    """What a page can say: the strings in its scripts, its own text, and the labels in its HTML."""
    html = re.sub(r"<(script|style)\b.*?</\1>|<!--.*?-->", "", page, flags=re.S)
    return [text for script in re.findall(r"<script>(.*?)</script>", page, re.S) for text in script_strings(script)] \
        + re.findall(r'\s(?:title|placeholder|alt|aria-label)="([^"]*)"', html) + re.findall(r">([^<]+)<", html)


def wrong_words(page, shared):
    """The texts in a page that use a retired word, or that repeat one of the shared words instead of taking it."""
    classes = set(re.findall(r"\.([a-z][\w-]*)", " ".join(re.findall(r"<style>(.*?)</style>", page, re.S))))
    # Alone, or with only a value or a mark on each side. Inside a longer sentence, the same words are part of the sentence.
    phrases = re.compile(r"(^|[\n{}().,:;#])\s*(%s)\s*($|[\n{}().,:;#])" % "|".join(
        re.escape(word.rstrip(".")) for word in shared if " " in word), re.I)
    single = {word for word in shared if " " not in word and word[0].isupper()}
    wrong = []
    for text in page_texts(page):
        word = text.strip(" .,:")
        # One small word is the name of a state, or a class if the page has it. Anything else is for people to read.
        if re.fullmatch(r"[a-z-]*", word) and (word == text or word in classes):
            continue
        if RETIRED.search(text) or phrases.search(text) or word in single:
            wrong.append(text)
    return wrong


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
        if args[0] == "add" and not {"--minutes", "--parent"} & set(args):
            args += "--minutes", "30"
        return run(cwd, str(cwd / ".crew/crew"), *args, **kwargs)

    def join(self, name):
        self.crew("join", name)
        return self.root / ".crew/worktrees" / name

    def sql(self, query):
        return self.crew("sql", query).splitlines()[1:]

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

    def test_status_shows_a_landing_in_progress(self):
        config = self.root / ".crew/config.json"
        config.write_text(config.read_text().replace(self.check, "sleep 3"))
        self.git("commit", "-qam", "slow check")
        self.crew("add", "one")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.commit(ada, "feature.txt")
        with ThreadPoolExecutor() as pool:
            landing = pool.submit(self.crew, "land", "x", cwd=ada)
            time.sleep(1.5)
            self.assertIn(", landing", self.crew("status"))
            landing.result()
        self.assertNotIn(", landing", self.crew("status"))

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

    def test_agents_that_join_together_get_different_names(self):
        with ThreadPoolExecutor(8) as pool:
            joined = list(pool.map(lambda _: self.crew("join"), range(8)))
        names = [re.search(r"Joined as (\S+)", output)[1] for output in joined]
        self.assertEqual(sorted(names), sorted("ada grace alan hedy katherine edsger radia dennis".split()))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM agents"), ["8"])
        for name in names:
            self.assertTrue((self.root / ".crew/worktrees" / name / "app.txt").exists())

    def test_names_come_from_the_chosen_set_and_are_never_reused(self):
        config = self.root / ".crew/config.json"
        config.write_text(config.read_text().replace('"pioneers"', '"cheerful"'))
        self.assertIn("Joined as happy ", self.crew("join"))
        happy = self.root / ".crew/worktrees/happy"
        self.crew("leave", cwd=happy)
        self.git("branch", "crew/snappy")
        self.assertIn("Joined as zappy ", self.crew("join"))
        self.assertIn("happy is taken", self.crew("join", "happy", ok=False))
        self.assertIn("belongs to happy", self.crew("join", "other", cwd=happy, ok=False))
        self.assertIn("Joined as happy ", self.crew("join", cwd=happy))
        config.write_text(config.read_text().replace('"cheerful"', '"rude"'))
        self.assertIn("unknown names 'rude'", self.crew("join", ok=False))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM agents"), ["2"])

    def test_split_parent_waits_for_children_and_assignment_scopes_claims(self):
        self.crew("add", "elsewhere")
        self.crew("add", "big")
        ada = self.join("ada")
        self.crew("assign", "2", "ada")
        self.assertIn("#2", self.crew("claim", cwd=ada))
        self.crew("split", "left", "right", cwd=ada)
        self.assertIn("waiting for #3, #4", self.crew("claim", "2", cwd=ada, ok=False))
        for child in ("#3", "#4", "#2"):
            self.assertIn(child, self.crew("claim", cwd=ada))
            self.crew("done", "ok", cwd=ada)
        self.assertIn("in your assignment", self.crew("claim", cwd=ada, ok=False))
        self.assertIn("subtask #3 left [done]", self.crew("show", "2"))
        self.assertIn("#1", self.crew("claim", "--any", cwd=ada))

    def test_split_describes_its_children(self):
        self.crew("add", "big")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.assertIn("titles: 2, descriptions: 1",
                      self.crew("split", "one", "two", "--body", "first", cwd=ada, ok=False))
        self.crew("split", "one", "two", "--body", "first", "--body", "second", cwd=ada)
        self.assertEqual(self.sql("SELECT title, body FROM subtasks WHERE parent = 1"),
                         ["one\tfirst", "two\tsecond"])
        self.assertIn("first", self.crew("claim", cwd=ada))

    def test_only_the_lead_edits_and_the_old_text_is_kept(self):
        self.crew("add", "Exprot", "--body", "As CSV")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.assertIn("only the lead", self.crew("edit", "1", "--title", "x", cwd=ada, ok=False))
        self.assertIn("ada is working on this", self.crew("edit", "1", "--title", "Export", "--body", ""))
        self.assertIn("#1 Export", self.crew("show", "1"))
        self.assertIn("changed while ada", self.crew("read", cwd=ada))
        self.assertEqual(self.sql("SELECT detail FROM events WHERE action = 'edit'"),
                         ['the title was "Exprot"; the description was "As CSV"'])
        self.assertIn("already says", self.crew("edit", "1", "--title", "Export", ok=False))
        self.assertIn("say what to change", self.crew("edit", "1", ok=False))
        self.crew("done", "ok", cwd=ada)
        self.assertIn("already done", self.crew("edit", "1", "--title", "x", ok=False))

    def test_dependencies_hold_back_a_task_and_its_children(self):
        self.crew("add", "store")
        self.crew("add", "values")
        self.crew("add", "import", "--after", "1", "2")
        self.crew("add", "read rows", "--parent", "3")
        ada, grace = self.join("ada"), self.join("grace")
        self.assertIn("waiting for #1, #2", self.crew("claim", "4", cwd=ada, ok=False))
        self.assertIn("#1", self.crew("claim", cwd=ada))
        self.assertIn("#2", self.crew("claim", cwd=grace))
        self.crew("done", "ok", cwd=ada)
        self.assertIn("no task is ready yet", self.crew("claim", cwd=ada, ok=False))
        self.assertIn("#4 read rows [waiting for #2]", self.crew("tree"))
        self.crew("done", "ok", cwd=grace)
        self.assertIn("#4", self.crew("claim", cwd=ada))
        self.crew("done", "ok", cwd=ada)
        self.assertIn("#3", self.crew("claim", cwd=ada))

    def test_dependencies_that_deadlock_are_refused(self):
        self.crew("add", "parent")
        self.crew("add", "later", "--after", "1")
        for needs in ("1", "2"):  # Its own parent, and a task that waits for its parent.
            self.assertIn("forever", self.crew("add", "child", "--parent", "1", "--after", needs,
                                               ok=False))
        self.assertIn("no task #9", self.crew("add", "x", "--after", "9", ok=False))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM subtasks"), ["2"])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM events WHERE action = 'add'"), ["2"])

    def test_dependencies_can_change_later(self):
        self.crew("add", "parent")
        self.crew("add", "child", "--parent", "1")
        self.crew("add", "other", "--after", "2")
        # The loop is between the child and #3, and does not pass through #1 itself.
        self.assertIn("forever", self.crew("after", "1", "3", ok=False))
        self.assertIn("forever", self.crew("after", "2", "2", ok=False))
        self.assertEqual(self.sql("SELECT task, needs FROM depends"), ["3\t2"])
        ada, grace = self.join("ada"), self.join("grace")
        self.crew("after", "3")
        self.crew("claim", "3", cwd=ada)
        self.assertIn("ada is working on #3", self.crew("after", "3", "2", ok=False))
        self.assertIn("Released #3", self.crew("after", "3", "2", cwd=ada))
        self.crew("claim", "2", cwd=grace)
        self.crew("done", "ok", cwd=grace)
        self.crew("claim", "3", cwd=ada)

    def test_upgrade_keeps_the_data_of_an_older_project(self):
        import sqlite3
        self.crew("add", "kept")
        db = sqlite3.connect(self.root / ".crew/live.db")
        db.executescript("DROP TABLE depends; ALTER TABLE subtasks DROP COLUMN minutes; PRAGMA user_version = 1;")
        db.close()
        (self.root / ".crew/crew").write_text("old")
        (self.root / ".crew/board.html").write_text("old")
        config = (self.root / ".crew/config.json").read_text()
        run(SOURCE, "./crew", "upgrade", str(self.root))
        self.assertFalse((self.root / ".crew/board.html").exists())
        self.crew("add", "next", "--after", "1")
        self.assertIn("#2 next [waiting for #1]", self.crew("tree"))
        self.assertEqual((self.root / ".crew/config.json").read_text(), config)
        self.git("add", ".")
        self.git("commit", "--allow-empty", "-qm", "upgrade")
        self.join("ada")
        self.assertIn("agents are active", run(SOURCE, "./crew", "upgrade", str(self.root), ok=False))

    def pulse(self, event, run="r1", ok=True, **call):
        """Sends what Claude Code sends its hooks. An agent sees the output when the hook does not exit with 0."""
        call = {"hook_event_name": event, "session_id": "s", "agent_id": run, "cwd": str(self.root), **call}
        return self.crew("pulse", input=json.dumps(call), ok=ok, env={"CLAUDE_PROJECT_DIR": str(self.root)})

    def bash(self, command, output=""):
        return {"tool_name": "Bash", "tool_input": {"command": command}, "tool_response": {"stdout": output}}

    def left(self, task):
        return int(self.sql(f"SELECT lease_until - strftime('%s', 'now') FROM subtasks WHERE id = {task}")[0])

    def change(self, statement, *values):
        """Turns the clock: what the database would say if time had passed."""
        import sqlite3
        db = sqlite3.connect(self.root / ".crew/live.db")
        db.execute(statement.replace("NOW", "CAST(strftime('%s', 'now') AS INTEGER)"), values)
        db.commit()
        db.close()

    def set_left(self, task, seconds):
        self.change("UPDATE subtasks SET lease_until = NOW + ? WHERE id = ?", seconds, task)

    def lead_hears(self, event="PostToolUse", ok=False, **call):
        return self.pulse(event, "r-lead", ok=ok, **(call or self.bash(".crew/crew renew --help")))

    def test_the_lead_sets_the_time_and_nothing_else_extends_it(self):
        self.assertIn("say how long", run(self.root, ".crew/crew", "add", "one", ok=False))
        self.crew("add", "one", "--minutes", "45")
        ada = self.join("ada")
        self.assertIn("You have 45 minutes", self.crew("claim", cwd=ada))
        self.set_left(1, 1200)
        self.pulse("PostToolUse", cwd=str(ada))
        self.crew("note", "busy", cwd=ada)
        self.assertLessEqual(self.left(1), 1200)
        self.assertIn("only the lead", self.crew("renew", "1", "60", cwd=ada, ok=False))
        self.assertIn("ada has #1 for 20 more minutes", self.crew("renew", "1", "20"))
        self.assertIn("gave you more time for #1", self.pulse("PostToolUse", ok=False))
        self.assertEqual(self.sql("SELECT detail FROM events WHERE action = 'renew'"), ["ada: 20"])
        self.crew("split", "part", "--body", "x", cwd=ada)
        self.crew("add", "other part", "--parent", "1")
        self.assertEqual(self.sql("SELECT minutes FROM subtasks WHERE parent = 1"), ["45", "45"])
        self.crew("edit", "2", "--minutes", "15")
        self.assertIn("You have 15 minutes", self.crew("claim", "2", cwd=ada))

    def test_the_lead_hears_once_before_time_runs_out_and_when_an_agent_goes_quiet(self):
        self.crew("add", "one", "--minutes", "45")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.assertEqual(self.lead_hears(ok=True), "")
        self.set_left(1, 590)
        heard = self.lead_hears()
        self.assertIn("ada has 10 minutes left on #1 one", heard)
        self.assertIn("renew 1 MINUTES", heard)
        self.assertEqual(self.lead_hears(ok=True), "")
        self.crew("renew", "1", "40")
        self.change("UPDATE agents SET seen_at = NOW - 960")
        self.assertIn("ada has shown no sign of life for 16 minutes", self.lead_hears())
        self.assertEqual(self.lead_hears(ok=True), "")
        self.set_left(1, -5)
        self.assertIn("ada's claim on #1 one expired", self.lead_hears())

    def test_an_idle_lead_is_woken_and_a_newer_wait_takes_over(self):
        self.crew("add", "one", "--minutes", "45")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.lead_hears(ok=True)
        with ThreadPoolExecutor() as pool:
            old = pool.submit(self.pulse, "Stop", "r-lead", tool_name=None)
            time.sleep(2)
            new = pool.submit(self.pulse, "Stop", "r-lead", ok=False, tool_name=None)
            time.sleep(2)
            self.set_left(1, 300)
            self.assertIn("ada has 5 minutes left", new.result())
            self.assertEqual(old.result(), "")
        # The wait ends with the session that started it.
        hook = json.loads((self.root / ".claude/settings.json").read_text())["hooks"]["Stop"][0]["hooks"][0]["command"]
        call = json.dumps({"hook_event_name": "Stop", "session_id": "s", "agent_id": "r-lead", "cwd": str(self.root)})
        session = subprocess.Popen([sys.executable, "-c", "import subprocess, sys, time\n"
                                    "p = subprocess.Popen(sys.argv[1], shell=True, stdin=subprocess.PIPE, text=True)\n"
                                    "p.stdin.write(sys.argv[2]); p.stdin.close(); print(p.pid, flush=True); time.sleep(60)",
                                    hook, call], env={**ENV, "CLAUDE_PROJECT_DIR": str(self.root)}, stdout=subprocess.PIPE,
                                   text=True)
        waiting = int(session.stdout.readline())
        time.sleep(2)
        os.kill(waiting, 0)
        session.kill()
        session.wait()
        session.stdout.close()
        for _ in range(40):
            try:
                os.kill(waiting, 0)
            except ProcessLookupError:
                break
            time.sleep(.25)
        else:
            self.fail("the wait outlived its session")
        self.crew("done", "ok", cwd=ada)
        self.assertEqual(self.pulse("Stop", "r-lead", tool_name=None), "")
        self.assertIn("Every task is done", self.crew("watch"))

    def test_an_agent_cannot_take_back_a_task_it_ran_out_of_time_for(self):
        self.crew("add", "one")
        ada, grace = self.join("ada"), self.join("grace")
        self.crew("claim", cwd=ada)
        self.pulse("PostToolUse", cwd=str(ada))
        self.set_left(1, -5)
        self.assertIn("your time for #1 one is over", self.pulse("PostToolUse", ok=False))
        self.assertEqual(self.pulse("PostToolUse"), "")
        self.assertIn("no live claim", self.crew("done", "late", cwd=ada, ok=False))
        self.assertIn("only the lead can give you more", self.crew("claim", "1", cwd=ada, ok=False))
        self.crew("add", "two")
        self.crew("claim", cwd=ada)
        self.assertIn("ada: #2", self.crew("status"))
        self.crew("claim", "1", cwd=grace)
        self.assertEqual(self.sql("SELECT agent FROM events WHERE action = 'expire'"), ["ada"])

    def test_a_stopped_agent_is_told_first_and_ended_if_it_goes_on(self):
        self.crew("add", "one")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.pulse("PostToolUse", cwd=str(ada))
        self.crew("stop", "off task", "--agent", "ada")
        self.assertTrue((self.root / ".crew/runs/stops").exists())
        self.assertIn("STOPPED: you are stopped: off task", self.pulse("PreToolUse", tool_name="Edit", ok=False))
        self.assertEqual(self.pulse("PreToolUse", tool_name="SubagentHandback"), "")
        ended = json.loads(self.pulse("PreToolUse", tool_name="Edit"))
        self.assertFalse(ended["continue"])
        self.assertEqual(ended["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM events WHERE action = 'end'"), ["1"])
        self.crew("stop", "all of you")
        self.assertIn("the whole team was stopped", self.lead_hears())

    def test_an_agent_that_finishes_while_holding_a_task_is_asked_to_settle_it(self):
        self.crew("add", "one")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.pulse("PostToolUse", cwd=str(ada))
        self.assertIn("you still hold #1 one", self.pulse("SubagentStop", ok=False))
        self.assertEqual(self.pulse("SubagentStop"), "")
        self.crew("done", "ok", cwd=ada)
        self.crew("add", "two")
        self.crew("claim", cwd=ada)
        self.assertIn("you still hold #2 two", self.pulse("SubagentStop", ok=False))
        self.assertTrue((self.root / ".crew/runs").is_dir())
        self.crew("done", "ok", cwd=ada)
        self.crew("leave", cwd=ada)
        self.assertFalse((self.root / ".crew/runs").exists())

    def test_agent_hooks_join_existing_settings(self):
        settings = self.root / ".claude/settings.json"
        ours = json.loads(settings.read_text())
        self.assertEqual(set(ours["hooks"]), {"PreToolUse", "PostToolUse", "Stop", "SubagentStop"})
        theirs = {"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "say hi"}]}]}}
        settings.write_text(json.dumps(theirs))
        for _ in range(2):
            run(SOURCE, "./crew", "upgrade", str(self.root))
        merged = json.loads(settings.read_text())
        self.assertEqual(merged["model"], "opus")
        self.assertEqual([h["command"] for g in merged["hooks"]["Stop"] for h in g["hooks"]][0], "say hi")
        self.assertEqual({event: len(groups) for event, groups in merged["hooks"].items()},
                         {"Stop": 2, "PreToolUse": 1, "PostToolUse": 1, "SubagentStop": 1})
        settings.write_text("{ // a comment")
        self.assertIn("not valid JSON", run(SOURCE, "./crew", "upgrade", str(self.root), ok=False))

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

    def test_stopping_an_agent_frees_its_task_and_wakes_a_waiting_one(self):
        self.crew("add", "one")
        ada, grace = self.join("ada"), self.join("grace")
        self.crew("claim", cwd=ada)
        with ThreadPoolExecutor() as pool:
            waiting = pool.submit(self.crew, "claim", "--wait", "1", cwd=grace)
            time.sleep(1)
            self.crew("stop", "off task", "--agent", "ada", env={"CLAUDECODE": "1"})
            self.assertIn("branch crew/ada or uncommitted in .crew/worktrees/ada", waiting.result())
        self.assertIn("ada: stopped", self.crew("status", cwd=grace))
        self.assertIn("ada stopped by lead at ", self.crew("status", cwd=grace))
        self.crew("done", "ok", cwd=grace)
        self.assertIn("every task is done", self.crew("claim", "--wait", "1", cwd=grace, ok=False))
        self.crew("stop", "enough")
        self.assertEqual(self.sql("SELECT agent FROM events WHERE action = 'stop' ORDER BY id"),
                         ["lead", "person"])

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
        self.assertIn("tables: ", self.crew("sql", "SELECT * FROM tasks", ok=False))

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

    def test_board_design_comes_from_the_config_or_the_command_line(self):
        config = self.root / ".crew/config.json"
        self.assertEqual(json.loads(config.read_text())["board"], "transit")

        def shown(port, *args):
            server = subprocess.Popen([str(self.root / ".crew/crew"), "board", "--port", port, *args],
                                      cwd=self.root, env=ENV, stdout=subprocess.PIPE, text=True)
            try:
                url = re.search(r"http://\S+", server.stdout.readline())[0]
                return urllib.request.urlopen(url).read()
            finally:
                server.terminate()
                server.wait()
                server.stdout.close()

        def file(name):
            return (self.root / f".crew/boards/{name}.html").read_bytes()

        config.write_text(config.read_text().replace('"transit"', '"tower"'))
        self.assertEqual(shown("7497"), file("tower"))
        self.assertEqual(shown("7498", "--design", "classic"), file("classic"))
        config.write_text(config.read_text().replace('"tower"', '"fancy"'))
        self.assertIn("unknown board 'fancy'", self.crew("board", ok=False))

    def test_boards_take_their_words_from_words_js(self):
        words = (SOURCE / "boards/words.js").read_text()
        shared = {text for text in script_strings(words.split("\n  return {")[1].split("\n  };\n})();")[0]) if re.fullmatch(r"[\w ,.]+", text)}
        self.assertLessEqual({"Claim expired", "tasks done", "Last seen", "No claims yet.", "State"}, shared)
        self.assertEqual([text for text in script_strings(words) if RETIRED.search(text)], [])
        common = (SOURCE / "boards/common.js").read_text()
        self.assertEqual(wrong_words(f"<script>{common}</script>", shared), [])
        boards = [path for path in (SOURCE / "boards").glob("*.html")]
        self.assertEqual(len(boards), 6)
        for board in boards:
            page = board.read_text()
            self.assertEqual(wrong_words(page, shared), [], board.name)
            for mistake in ('h("b", {}, "Last seen")', 'h("p", {}, `${name} lost #${id}`)', '[n, " finished"]', '"State"',
                            '`${a ? `claim expired ${b}` : ""}`'):
                self.assertEqual(len(wrong_words(page.replace("<script>\n", f"<script>\n{mistake};\n", 1), shared)), 1, mistake)
            for fine in ('// It ran out, "State"', 'x.className = "lost"', "const finished = tasks.lost;", '/"State"/.test(x)'):
                self.assertEqual(wrong_words(page.replace("<script>\n", f"<script>\n{fine}\n", 1), shared), [], fine)
            self.assertEqual(wrong_words(page.replace("<body>", '<body><p title="Last seen">Full history</p><i>Notes</i>'), shared),
                             ["Last seen", "Notes"])

    def test_board_serves_live_state(self):
        for title in ("big", "stuck"):
            self.crew("add", title)
        self.crew("add", "idle", "--after", "2")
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

        def page(path):
            return urllib.request.urlopen(url + path).read()

        designs = [design["name"] for design in state()["designs"]]
        self.assertEqual(designs[0], "transit")
        self.assertEqual(len({page(f"/{name}") for name in designs}), 6)
        self.assertEqual(page("/"), page("/transit"))
        events = re.findall(r'^ +(\w+): \["(?:problems|progress|activity)"', page("/sound.js").decode(), re.M)
        self.assertEqual(len(events), 14)
        for name in designs:
            for event in events:
                self.assertGreater(len(page(f"/sounds/{name}/{event}.mp3")), 1000)
        for script in ("/common.js", "/sound.js", "/theme.js", "/time.js", "/words.js"):
            self.assertTrue(page(script).startswith(b'"use strict";'))
            self.assertTrue(all(f'src="{script}"'.encode() in page(f"/{name}") for name in designs))
        self.assertEqual([t["state"] for t in state()["tasks"]],
                         ["waiting", "claimed", "waiting", "ready"])
        self.assertEqual(state()["tasks"][2]["needs"], [2])
        self.assertEqual([t["waiting_for"] for t in state()["tasks"]], [[4], [], [2], []])
        self.assertEqual([c["outcome"] for c in state()["claims"]], ["split", "live"])
        self.crew("done", "ok", cwd=grace)
        self.assertEqual([t["state"] for t in state()["tasks"]],
                         ["waiting", "done", "ready", "ready"])
        ada_history = json.load(urllib.request.urlopen(f"{url}/api/history?agent=ada"))
        self.assertEqual([e["action"] for e in ada_history["events"]],
                         ["split", "add", "claim", "join"])
        task_history = json.load(urllib.request.urlopen(f"{url}/api/history?task=2"))
        self.assertEqual([e["action"] for e in task_history["events"]], ["done", "claim", "add"])
        self.assertEqual(task_history["notes"][0]["body"], "ok")
        request = urllib.request.Request(f"{url}/api/state", headers={"Host": "evil.example"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request)
        self.assertEqual(caught.exception.code, 403)
        caught.exception.close()


if __name__ == "__main__":
    sys.exit(unittest.main())
