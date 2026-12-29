"""End-to-end tests: every test drives the real CLI against real Git repositories. Only GitHub is not real: the programs in
tools/fake_github stand in for it, and keep its side in a bare repository."""

import json
import os
import pty
import re
import shutil
import signal
import sqlite3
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
AGENT = {"CLAUDECODE": "1"}  # What tells crew that the lead runs a command, and not a human in the main checkout.
ENV = {
    **{k: v for k, v in os.environ.items() if k not in
       ("CLAUDECODE", "AI_AGENT", "CLAUDE_CODE_ENTRYPOINT", "GIT_SSH", "GIT_SSH_COMMAND")},
    "PATH": f"{SOURCE / 'tools/fake_github'}{os.pathsep}{os.environ['PATH']}",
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


# The database of version 3, before tasks were reviewed.
SCHEMA_THREE = """
CREATE TABLE stops (  -- target is an agent's name, or '*' for the whole team
    target TEXT PRIMARY KEY, reason TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE agents (
    name TEXT PRIMARY KEY, worktree TEXT NOT NULL UNIQUE, branch TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1, joined_at INTEGER NOT NULL, seen_at INTEGER NOT NULL);
CREATE TABLE announce (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, body TEXT NOT NULL);
CREATE TABLE subtasks (
    id INTEGER PRIMARY KEY, parent INTEGER REFERENCES subtasks(id),
    title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'claimed', 'done')),
    owner TEXT REFERENCES agents(name), lease_until INTEGER,
    minutes INTEGER NOT NULL DEFAULT 30,
    created_by TEXT NOT NULL, created_at INTEGER NOT NULL,
    CHECK ((state = 'claimed') = (lease_until IS NOT NULL)));
CREATE TABLE assign (
    agent TEXT PRIMARY KEY REFERENCES agents(name),
    task INTEGER NOT NULL REFERENCES subtasks(id), at INTEGER NOT NULL);
CREATE TABLE notes (
    id INTEGER PRIMARY KEY, at INTEGER NOT NULL, agent TEXT NOT NULL,
    task INTEGER REFERENCES subtasks(id), body TEXT NOT NULL);
CREATE TABLE landed (
    id INTEGER PRIMARY KEY, at INTEGER NOT NULL, agent TEXT NOT NULL,
    task INTEGER NOT NULL REFERENCES subtasks(id), branch TEXT NOT NULL,
    commit_sha TEXT NOT NULL, summary TEXT NOT NULL);
CREATE TABLE events (
    id INTEGER PRIMARY KEY, at INTEGER NOT NULL, agent TEXT NOT NULL,
    action TEXT NOT NULL, task INTEGER, detail TEXT NOT NULL DEFAULT '');
CREATE TRIGGER events_no_update BEFORE UPDATE ON events
    BEGIN SELECT RAISE(ABORT, 'events is append-only'); END;
CREATE TRIGGER events_no_delete BEFORE DELETE ON events
    BEGIN SELECT RAISE(ABORT, 'events is append-only'); END;
PRAGMA user_version = 3;
CREATE TABLE depends (  -- task cannot start until needs is done
    task INTEGER NOT NULL REFERENCES subtasks(id), needs INTEGER NOT NULL REFERENCES subtasks(id),
    PRIMARY KEY (task, needs));
"""


class CrewTest(unittest.TestCase):
    check = "test ! -e broken"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "project"
        self.github = self.root.parent / "github"
        ENV["FAKE_GITHUB"] = str(self.github)
        self.origin = self.github / "owner/project.git"
        self.origin.mkdir(parents=True)
        self.git("init", "-q", "--bare", "-b", "main", cwd=self.origin)
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "git@github.com:owner/project.git")
        (self.root / "app.txt").write_text("one\n")
        self.git("add", ".")
        self.git("commit", "-qm", "first")
        run(SOURCE, "./crew", "install", str(self.root), "--check", self.check)
        self.push_main("install crew")

    def git(self, *args, cwd=None, **kwargs):
        return run(cwd or self.root, "git", *args, **kwargs)

    def crew(self, *args, cwd=None, **kwargs):
        cwd = cwd or self.root
        if args[0] == "add" and not {"--minutes", "--parent"} & set(args):
            args += "--minutes", "30"
        return run(cwd, str(cwd / ".crew/crew"), *args, **kwargs)

    def push_main(self, message):
        """What a human does: commits everything in the main checkout and pushes it."""
        self.git("add", ".")
        self.git("commit", "-qm", message)
        self.git("push", "-q", "origin", "main")

    def set_check(self, command, **more):
        config = json.loads((self.root / ".crew/config.json").read_text())
        (self.root / ".crew/config.json").write_text(json.dumps({**config, "check": command, **more}))

    def gh(self, *args, cwd=None, **kwargs):
        return run(cwd or self.root, "gh", *args, **kwargs)

    def lead(self, *args, **kwargs):
        return self.crew(*args, env=AGENT, **kwargs)

    def join(self, name, *flags):
        self.crew("join", name, *flags)
        return self.root / ".crew/worktrees" / name

    def sql(self, query):
        return self.crew("sql", query).splitlines()[1:]

    def commit(self, worktree, name, text="x\n"):
        (worktree / name).write_text(text)
        self.git("add", ".", cwd=worktree)
        self.git("commit", "-qm", f"add {name}", cwd=worktree)

    def push(self, worktree):
        self.git("push", "-q", "-u", "origin", "HEAD", cwd=worktree)

    def open_pr(self, worktree, title="a change"):
        """Pushes the worktree's branch and opens a pull request, as the guide says. Returns its number."""
        self.push(worktree)
        address = self.gh("pr", "create", "--base", "main", "--title", title, "--body", "What changed.", cwd=worktree)
        return re.search(r"/pull/(\d+)$", address.strip())[1]

    def submit(self, worktree, name="feature.txt", text="x\n"):
        """The whole way of a helper that holds a task. Returns the number of the pull request."""
        self.commit(worktree, name, text)
        number = self.open_pr(worktree)
        self.crew("submit", number, cwd=worktree)
        return number

    def task(self, task_id, columns="state, owner, author"):
        return self.sql(f"SELECT {columns} FROM subtasks WHERE id = {task_id}")[0].split("\t")

    def on_github(self, branch="main"):
        return self.git("rev-parse", branch, cwd=self.origin).strip()

    def branch_of(self, worktree):
        return self.git("branch", "--show-current", cwd=worktree).strip()

    def test_install_writes_pointers_and_ignores_the_live_database(self):
        self.assertIn(".crew/AGENTS.md", (self.root / "AGENTS.md").read_text())
        self.assertEqual((self.root / "CLAUDE.md").read_text(), "@AGENTS.md\n")
        tracked = self.git("ls-files", ".crew").split()
        for path in ("crew.db", "AGENTS.md", "roles/lead.md", "roles/helper.md", "roles/reviewer.md"):
            self.assertIn(f".crew/{path}", tracked)
        self.assertNotIn(".crew/live.db", tracked)

    def test_the_database_stays_in_git_when_the_project_ignores_databases(self):
        (self.root / ".gitignore").write_text("*.db\n")
        self.crew("add", "one")
        self.lead("snapshot")
        self.assertEqual(self.sql("SELECT agent, action FROM events ORDER BY id DESC LIMIT 1"), ["lead\tsnapshot"])
        self.assertIn("M .crew/crew.db", self.git("status", "--porcelain"))
        self.git("rm", "-q", "--cached", ".crew/crew.db")
        self.git("add", ".crew")
        self.assertIn(".crew/crew.db", self.git("ls-files", ".crew").split())
        self.assertNotIn(".crew/live.db", self.git("ls-files", ".crew").split())

    def test_a_task_goes_from_its_author_to_a_reviewer_to_main(self):
        self.crew("add", "Parse: the Config-file!")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.assertEqual(self.branch_of(ada), "")
        self.assertEqual(self.sql("SELECT name, role, branch FROM agents ORDER BY name"), ["ada\thelper\t", "lin\treviewer\t"])
        self.assertIn("Branch: crew/1-parse-the-config-file.", self.crew("claim", cwd=ada))
        self.assertEqual(self.branch_of(ada), "crew/1-parse-the-config-file")
        self.assertEqual(self.sql("SELECT branch FROM agents WHERE name = 'ada'"), ["crew/1-parse-the-config-file"])
        self.assertEqual(self.task(1), ["claimed", "ada", ""])

        self.commit(ada, "feature.txt")
        number = self.open_pr(ada)
        self.assertIn(f"PR {number}", self.crew("submit", f"https://github.com/owner/project/pull/{number}",
                                                "Look at the quotes", cwd=ada))
        self.assertEqual(self.task(1, "state, owner, author, pr, lease_until"), ["review", "", "ada", number, ""])
        self.assertIn("waiting for a reviewer, PR 34", self.crew("status"))

        told = self.crew("review", "1", cwd=lin)
        for text in ("https://github.com/owner/project/pull/34", "note from ada: Look at the quotes", "land 1", "return 1"):
            self.assertIn(text, told)
        self.assertEqual((self.branch_of(ada), self.branch_of(lin)), ("", "crew/1-parse-the-config-file"))
        self.assertEqual(self.task(1), ["review", "lin", "ada"])
        self.assertTrue((lin / "feature.txt").exists())
        self.assertIn("lin [reviewer]: #1", self.crew("status"))
        self.gh("pr", "review", number, "--comment", "--body", "Reads well, and the tests cover it.", cwd=lin)

        before = self.on_github()
        self.assertIn("Landed #1 on main", self.crew("land", "1", "Read the config", cwd=lin))
        merge = self.on_github()
        self.assertEqual(self.git("log", "-1", "--format=%s|%b|%P", "main").strip(),
                         "Merge crew/1-parse-the-config-file: Read the config|Crew-Task: 1\n|"
                         f"{before} {self.on_github('crew/1-parse-the-config-file')}")
        self.assertEqual(self.git("rev-parse", "main").strip(), merge)  # The main checkout follows.
        self.assertTrue((self.root / "feature.txt").exists())
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertNotIn(".crew/crew.db", self.git("diff", "--name-only", "HEAD^1", "HEAD"))
        self.assertEqual(self.task(1), ["done", "ada", "ada"])
        self.assertEqual(self.sql("SELECT agent, reviewer, commit_sha, summary, branch FROM landed"),
                         [f"ada\tlin\t{merge}\tRead the config\tcrew/1-parse-the-config-file"])
        self.assertEqual(self.sql("SELECT agent, action, detail FROM events WHERE task = 1 AND action <> 'add'"),
                         ["ada\tclaim\t", "ada\tsubmit\tPR 34", "lin\treview\tPR 34", "lin\tland-start\t",
                          "lin\tland\tRead the config"])
        self.assertIn("(ada, reviewed by lin,", self.crew("status"))

    def test_two_landings_one_after_another_bring_main_into_the_second(self):
        helpers = {name: self.join(name) for name in ("ada", "grace")}
        for name, worktree in helpers.items():
            self.crew("add", f"task for {name}")
            self.crew("claim", cwd=worktree)
            self.submit(worktree, f"{name}.txt")
        reviewers = {"1": self.join("lin", "--reviewer"), "2": self.join("kay", "--reviewer")}
        for task, worktree in reviewers.items():
            self.crew("review", task, cwd=worktree)
        self.git("config", "merge.ff", "only")  # Some people have this. It must not stop a landing.
        with ThreadPoolExecutor() as pool:
            list(pool.map(lambda item: self.crew("land", item[0], cwd=item[1]), reviewers.items()))
        self.assertTrue((self.root / "ada.txt").exists() and (self.root / "grace.txt").exists())
        self.assertEqual(self.sql("SELECT COUNT(*) FROM landed"), ["2"])
        # The check ran on what main became: the second branch got main first, and GitHub got that merge too.
        log = self.git("log", "--format=%s", "main")
        self.assertRegex(log, r"(?m)^Merge main into crew/[12]-task-for-(ada|grace)$")
        self.assertEqual(self.git("diff", "main^2", "main"), "")

    def test_a_returned_task_goes_back_to_its_author_first(self):
        self.crew("add", "one")
        self.crew("add", "two")
        self.crew("add", "three")
        ada, grace, lin = self.join("ada"), self.join("grace"), self.join("lin", "--reviewer")
        self.crew("claim", "2", cwd=ada)
        number = self.submit(ada)
        self.crew("review", "2", cwd=lin)
        self.assertIn("For 2m, only ada can claim it", self.crew("return", "2", "An empty file crashes it", cwd=lin))
        self.assertIn("ready, but ada can claim it first", self.crew("show", "2"))
        self.assertIn("ready, but ada can claim it first", self.crew("claim", "2", cwd=grace, ok=False))
        self.assertIn("two (ready, but ada", self.crew("status"))
        self.crew("assign", "3", "ada")  # Even an assignment to something else does not keep it from its author.
        told = self.crew("claim", cwd=ada)
        for text in ("Claimed #2 two", "note from lin: Returned: An empty file crashes it", f"submit {number}",
                     "Branch: crew/2-two."):
            self.assertIn(text, told)
        self.assertIn("#1", self.crew("claim", cwd=grace))
        self.commit(ada, "feature.txt", "better\n")
        self.assertIn("not at the latest commit", self.crew("submit", number, cwd=ada, ok=False))
        self.push(ada)
        self.crew("submit", number, cwd=ada)
        self.crew("review", "2", cwd=lin)
        self.assertEqual((lin / "feature.txt").read_text(), "better\n")
        self.crew("land", "2", cwd=lin)
        self.assertEqual((self.root / "feature.txt").read_text(), "better\n")
        self.assertEqual(self.sql("SELECT summary FROM landed"), ["two"])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM events WHERE action = 'submit'"), ["2"])

    def test_others_can_claim_a_returned_task_if_its_author_does_not(self):
        self.crew("add", "one")
        ada, grace, lin = self.join("ada"), self.join("grace"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        number = self.submit(ada)
        self.crew("review", "1", cwd=lin)
        self.crew("return", "1", "Add a test", cwd=lin)
        self.assertIn("no task is ready yet", self.crew("claim", cwd=grace, ok=False))
        # The log refuses changes, so instead of the return, the clock of crew moves.
        later = self.root.parent / "later"
        later.mkdir()
        (later / "sitecustomize.py").write_text("import time\nreal = time.time\ntime.time = lambda: real() + 121\n")
        self.assertIn("Claimed #1", self.crew("claim", cwd=grace, env={"PYTHONPATH": str(later)}))
        self.push(grace)
        self.crew("submit", number, cwd=grace)
        self.crew("review", "1", cwd=lin)
        # An author that is gone has nothing kept for it.
        self.crew("leave", cwd=grace)
        self.assertIn("Anyone can claim it", self.crew("return", "1", "Add a better test", cwd=lin))
        self.assertIn("Claimed #1", self.crew("claim", cwd=ada))

    def test_the_lead_decides_about_a_task_that_was_given_back(self):
        self.crew("add", "one", "--minutes", "45")
        self.crew("add", "two")
        ada, grace = self.join("ada"), self.join("grace")
        self.assertEqual(self.lead_hears(ok=True), "")
        self.crew("claim", cwd=ada)
        self.commit(ada, "half.txt")
        self.assertIn("The lead decides", self.crew("release", "Too big, please split it", cwd=ada))
        # The lead hears it at once, and nobody else gets the task.
        heard = self.lead_hears()
        for text in ('ada gave back #1 one: "Too big, please split it"', "add --parent 1", "requeue 1"):
            self.assertIn(text, heard)
        self.assertEqual(self.lead_hears(ok=True), "")
        self.assertIn("Claimed #2", self.crew("claim", cwd=ada))
        self.assertIn("no task is ready yet", self.crew("claim", cwd=grace, ok=False))
        self.assertIn("given back, waiting for the lead", self.crew("claim", "1", cwd=grace, ok=False))
        self.assertIn("Given back, waiting for the lead\n  #1 one", self.crew("status"))
        self.assertIn("only the lead", self.crew("requeue", "1", cwd=grace, ok=False))
        self.assertIn("#2 was not given back to you: ada", self.crew("requeue", "2", ok=False))
        self.assertEqual([(t["state"], t["owner"]) for t in self.board_state()["tasks"]], [("waiting", "lead"), ("claimed", "ada")])
        # It can change the task and split it before anyone starts.
        self.assertIn("still with the lead", self.crew("edit", "1", "--body", "Only the parser"))
        self.assertIn("still with the lead", self.crew("add", "part", "--parent", "1"))
        self.assertIn("becomes ready after #3", self.crew("requeue", "1"))
        self.assertIn("Claimed #3", self.crew("claim", cwd=grace))
        self.crew("done", "Not needed", cwd=grace)
        told = self.crew("claim", cwd=grace)
        self.assertIn("Claimed #1", told)
        self.assertIn("Only the parser", told)
        self.assertTrue((grace / "half.txt").exists())
        # If a helper says what its task waits for, there is nothing to decide.
        self.crew("after", "1", "2", cwd=grace)
        self.assertEqual(self.lead_hears(ok=True), "")
        self.crew("done", "Not needed", cwd=ada)
        self.assertIn("Claimed #1", self.crew("claim", cwd=ada))

    def test_submit_takes_only_a_pull_request_that_is_ready(self):
        self.crew("add", "one")
        self.crew("add", "two")
        ada, grace = self.join("ada"), self.join("grace")
        self.crew("claim", cwd=ada)
        (ada / "feature.txt").write_text("x\n")
        self.assertIn("uncommitted changes", self.crew("submit", "34", cwd=ada, ok=False))
        self.commit(ada, "feature.txt")
        self.assertIn("not at the latest commit of crew/1-one on GitHub", self.crew("submit", "34", cwd=ada, ok=False))
        self.push(ada)
        self.assertIn("Could not resolve to a PullRequest", self.crew("submit", "34", cwd=ada, ok=False))
        self.crew("claim", cwd=grace)
        self.commit(grace, "other.txt")
        other = self.open_pr(grace)
        self.assertIn(f"PR {other} is from crew/2-two", self.crew("submit", other, cwd=ada, ok=False))
        number = self.gh("pr", "create", "--draft", "--title", "x", "--body", "x", cwd=ada).strip().rpartition("/")[2]
        self.assertIn("is a draft and goes into main. It must be open", self.crew("submit", number, cwd=ada, ok=False))
        self.gh("pr", "ready", number)
        self.gh("pr", "close", number)
        self.assertIn("is closed", self.crew("submit", number, cwd=ada, ok=False))
        self.gh("pr", "reopen", number)
        self.gh("pr", "edit", number, "--base", "crew/2-two")
        self.assertIn("goes into crew/2-two", self.crew("submit", number, cwd=ada, ok=False))
        self.gh("pr", "edit", number, "--base", "main")
        self.crew("add", "part", "--parent", "1")
        self.assertIn("subtasks that are not done: #3", self.crew("submit", number, cwd=ada, ok=False))
        self.crew("claim", "3", cwd=self.join("alan"))
        self.crew("done", "ok", cwd=self.root / ".crew/worktrees/alan")
        self.git("switch", "-q", "-c", "elsewhere", cwd=ada)
        self.commit(ada, "more.txt")
        self.assertIn("Get it with `.crew/crew claim 1`", self.crew("submit", number, cwd=ada, ok=False))
        self.crew("claim", "1", cwd=ada)
        self.assertEqual(self.branch_of(ada), "crew/1-one")
        self.crew("submit", number, cwd=ada)

    def test_github_may_need_a_moment_after_a_push(self):
        ENV["FAKE_GITHUB_LAG"] = "2"
        self.addCleanup(ENV.pop, "FAKE_GITHUB_LAG")
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        self.commit(ada, "feature.txt")
        number = self.open_pr(ada)
        self.commit(ada, "more.txt")
        self.push(ada)
        self.crew("submit", number, cwd=ada)
        self.crew("review", "1", cwd=lin)
        (self.root / "new.txt").write_text("x\n")
        self.push_main("someone else")
        self.crew("land", "1", cwd=lin)
        self.assertTrue((self.root / "more.txt").exists())

    def test_the_lead_reviews_in_a_worktree_of_its_own(self):
        for name in ("ada", "grace"):
            self.crew("add", f"by {name}")
            self.crew("claim", cwd=self.join(name))
            self.submit(self.root / ".crew/worktrees" / name, f"{name}.txt")
        self.assertIn("You review this as lead, on crew/1-by-ada in", self.lead("review", "1"))
        desk = self.root / ".crew/worktrees/lead"
        self.assertTrue((desk / "ada.txt").exists())
        self.assertEqual(self.task(1), ["review", "lead", "ada"])
        self.lead("review", "2", cwd=desk)  # crew knows the lead there too, and the lead can hold several.
        self.assertIn("say which review. You hold: #1, #2", self.lead("release", "no time", ok=False))
        # The worktree now has the other pull request, so nothing lands by mistake.
        self.assertIn("Get it with `.crew/crew review 1`", self.lead("land", "1", ok=False))
        self.lead("review", "1")
        self.commit(desk, "fix.txt")
        self.lead("review", "2")
        self.assertIn("commits that are not on GitHub", self.lead("review", "1"))
        self.push(desk)
        self.lead("land", "1")
        self.assertTrue((self.root / "ada.txt").exists() and (self.root / "fix.txt").exists())
        self.assertFalse((self.root / "grace.txt").exists())
        self.lead("release", "someone else should look")
        self.assertEqual(self.task(2), ["review", "", "grace"])
        self.assertEqual(self.sql("SELECT agent, reviewer FROM landed"), ["ada\tlead"])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM events WHERE action = 'review'"), ["2"])

    def test_who_reviews_does_not_depend_on_what_the_tool_says_about_itself(self):
        self.crew("add", "one")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.submit(ada)
        told = self.crew("review", "1")  # Neither CLAUDECODE nor AI_AGENT is set.
        self.assertIn("You review this as lead", told)
        self.assertEqual(self.task(1), ["review", "lead", "ada"])
        self.assertEqual(self.board_state()["claims"][-1]["agent"], "lead")
        self.assertTrue((self.root / ".crew/worktrees/lead/feature.txt").exists())
        self.assertIn("the lead does not leave", self.crew("leave", ok=False))
        self.crew("release", "later")
        # Git still knows a worktree that someone deleted by hand.
        shutil.rmtree(self.root / ".crew/worktrees/lead")
        self.lead("review", "1")
        self.assertTrue((self.root / ".crew/worktrees/lead/feature.txt").exists())

    def test_an_agent_that_joins_where_the_lead_reviews_gets_its_own_worktree(self):
        self.crew("add", "one")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.submit(ada)
        self.lead("review", "1")
        told = self.lead("join", "lin", "--reviewer", cwd=self.root / ".crew/worktrees/lead")
        self.assertIn(str(self.root / ".crew/worktrees/lin"), told)
        self.assertEqual(self.sql("SELECT worktree FROM agents WHERE name = 'lin'"), [".crew/worktrees/lin"])
        self.assertIn("in review with lead", self.crew("review", "1", cwd=self.root / ".crew/worktrees/lin", ok=False))

    def test_a_human_reviews_on_github(self):
        for name in ("one", "two", "three"):
            self.crew("add", name)
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        numbers = []
        for name in ("one", "two", "three"):
            self.crew("claim", cwd=ada)
            numbers.append(self.submit(ada, f"{name}.txt"))
        self.assertIn("only the lead", self.crew("review", "1", "--human", cwd=lin, ok=False))
        self.assertIn("wait for their answer", self.lead("review", "1", "--human"))
        self.assertEqual(self.task(1), ["review", "human", "ada"])
        self.assertIn("you do not hold the review of #1: in review with human", self.crew("land", "1", cwd=lin, ok=False))
        self.assertEqual(self.sql("SELECT agent, detail FROM events WHERE action = 'review'"), ["lead\tPR 34, for a human"])
        # The human merged it there. crew only records that.
        self.gh("pr", "merge", numbers[0], "--merge")
        self.assertIn("Landed #1", self.lead("land", "1", "First"))
        self.assertEqual(self.sql("SELECT agent, reviewer, commit_sha FROM landed"), [f"ada\thuman\t{self.on_github()}"])
        self.assertTrue((self.root / "one.txt").exists())
        # The human said yes, and the lead lands it, also what they added on GitHub.
        self.lead("review", "2", "--human")
        other = self.root.parent / "other"
        self.git("clone", "-q", "-b", "crew/2-two", "git@github.com:owner/project.git", str(other))
        self.commit(other, "by-hand.txt")
        self.push(other)
        self.assertIn("review 2 --human", self.lead("land", "2", ok=False))  # The lead asks whether that is all of it.
        self.lead("review", "2", "--human")
        self.lead("land", "2")
        self.assertTrue((self.root / "two.txt").exists() and (self.root / "by-hand.txt").exists())
        # Merged before anyone took the review.
        self.gh("pr", "merge", numbers[2], "--merge")
        self.assertIn("you do not hold the review of #3: waiting for a reviewer", self.lead("land", "3", ok=False))
        self.assertIn("It is merged on GitHub", self.crew("review", "3", cwd=lin))
        self.crew("land", "3", cwd=lin)
        self.assertEqual(self.sql("SELECT reviewer FROM landed ORDER BY id"), ["human", "human", "lin"])

    def test_a_human_has_seen_everything_that_lands_for_them(self):
        self.crew("add", "one")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        number = self.submit(ada)
        self.lead("review", "1", "--human")
        shown = self.on_github("crew/1-one")
        self.commit(ada, "surprise.txt")
        self.git("push", "-q", "origin", "HEAD:crew/1-one", cwd=ada)
        main, latest = self.on_github(), self.on_github("crew/1-one")
        refused = self.lead("land", "1", ok=False)
        for text in (f"PR {number} is at {latest[:7]}", f"shown {shown[:7]}", "`.crew/crew review 1 --human`"):
            self.assertIn(text, refused)
        self.assertEqual((self.on_github(), self.task(1)), (main, ["review", "human", "ada"]))
        # They look again, and say yes. That is on record, and still one review.
        self.lead("review", "1", "--human")
        self.assertEqual(self.sql("SELECT agent, detail FROM events WHERE action = 'review'"), [f"lead\tPR {number}, for a human"] * 2)
        self.assertEqual([(claim["agent"], claim["outcome"]) for claim in self.board_state()["claims"]],
                         [("ada", "submit"), ("human", "live")])
        # What crew itself adds to the branch, by bringing in main, needs no second look. Main moves twice here.
        self.commit(self.root, "earlier.txt")
        self.git("push", "-q", "origin", "main")
        self.commit(self.root, "late.txt")
        slow = self.slow_step("git", "push -q origin", f"git -C {self.root} push -q origin main")
        self.assertIn("main moved", self.crew("land", "1", ok=False, env=slow))
        self.assertNotEqual(self.on_github("crew/1-one"), latest)
        self.lead("land", "1")
        self.assertTrue(all((self.root / name).exists() for name in ("feature.txt", "surprise.txt", "late.txt")))
        self.assertEqual(self.sql("SELECT agent, reviewer FROM landed"), ["ada\thuman"])

    def test_nobody_reviews_their_own_work(self):
        self.crew("add", "one")
        self.crew("add", "two")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.assertIn("only helpers do this", self.crew("claim", cwd=lin, ok=False))
        self.crew("claim", cwd=ada)
        self.assertIn("#1 does not wait for a reviewer: in progress with ada", self.crew("review", "1", cwd=lin, ok=False))
        self.submit(ada)
        self.assertIn("helpers do not review", self.crew("review", "1", cwd=ada, ok=False))
        for command in ("land", "return"):
            self.assertIn("you do not hold the review", self.crew(command, "1", "x", cwd=ada, ok=False))
        self.crew("leave", cwd=ada)
        self.crew("join", "--reviewer", cwd=ada)
        self.assertIn("your own work", self.crew("review", "1", cwd=ada, ok=False))
        self.crew("review", "1", cwd=lin)
        self.assertIn("in review with lin", self.crew("review", "1", cwd=ada, ok=False))
        self.assertIn("in review with lin", self.crew("land", "1", cwd=ada, ok=False))
        self.assertIn("finish what you hold", self.crew("leave", cwd=lin, ok=False))

    def test_a_reviewer_holds_one_review_and_can_give_it_up(self):
        self.crew("add", "one")
        self.crew("add", "two")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        for name in ("one", "two"):
            self.crew("claim", cwd=ada)
            self.submit(ada, f"{name}.txt")
        self.crew("review", "1", cwd=lin)
        self.assertIn("already hold the review of #1", self.crew("review", "2", cwd=lin, ok=False))
        self.crew("note", "The parser is hard to follow", cwd=lin)
        self.crew("release", "I do not know this code", cwd=lin)
        self.assertEqual(self.task(1), ["review", "", "ada"])
        self.assertIn("note from lin: The parser is hard to follow", self.crew("show", "1"))
        self.assertIn("The parser is hard", self.crew("review", "1", cwd=self.join("kay", "--reviewer")))

    def test_a_failed_check_changes_nothing_on_main(self):
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        self.submit(ada, "broken")
        self.crew("review", "1", cwd=lin)
        head = self.git("rev-parse", "HEAD", cwd=lin)
        (self.root / "new.txt").write_text("x\n")
        self.push_main("someone else")
        before = self.on_github()
        self.assertIn("check failed with exit code 1; nothing was merged", self.crew("land", "1", cwd=lin, ok=False))
        self.assertEqual((self.on_github(), self.git("rev-parse", "HEAD", cwd=lin)), (before, head))
        self.assertEqual(self.task(1), ["review", "lin", "ada"])
        self.assertEqual(self.sql("SELECT action, detail FROM events ORDER BY id DESC LIMIT 1"),
                         ["land-failed\tcheck failed with exit code 1; nothing was merged"])
        # The reviewer fixes a trifle.
        self.git("rm", "-q", "broken", cwd=lin)
        (lin / "fixed").write_text("x\n")
        self.assertIn("has uncommitted changes", self.crew("land", "1", cwd=lin, ok=False))
        self.commit(lin, "fixed")
        self.assertIn("push what is yours", self.crew("land", "1", cwd=lin, ok=False))
        self.push(lin)
        self.crew("land", "1", cwd=lin)
        self.assertTrue((self.root / "fixed").exists())
        self.assertFalse((self.root / "broken").exists())
        self.assertEqual(self.sql("SELECT agent, reviewer FROM landed"), ["ada\tlin"])

    def test_a_conflict_changes_nothing_and_the_reviewer_can_solve_it(self):
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        self.submit(ada, "app.txt", "agent\n")
        (self.root / "app.txt").write_text("human\n")
        self.push_main("human")
        before = self.on_github()
        self.crew("review", "1", cwd=lin)
        self.assertIn("does not merge cleanly with main", self.crew("land", "1", cwd=lin, ok=False))
        self.assertEqual(self.git("status", "--porcelain", cwd=lin), "")
        self.assertEqual(self.on_github(), before)
        self.git("merge", "origin/main", cwd=lin, ok=False)
        (lin / "app.txt").write_text("both\n")
        self.assertIn("`git merge --abort` undoes a merge", self.crew("land", "1", cwd=lin, ok=False))
        self.git("commit", "-qam", "merge main", cwd=lin)
        self.push(lin)
        self.crew("land", "1", cwd=lin)
        self.assertEqual((self.root / "app.txt").read_text(), "both\n")

    def test_what_lands_is_what_was_reviewed(self):
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        number = self.submit(ada)
        self.crew("review", "1", cwd=lin)
        # Someone pushes to the pull request while it is in review, and then takes that out again.
        self.commit(ada, "surprise.txt")
        self.git("push", "-q", "origin", "HEAD:crew/1-one", cwd=ada)
        self.assertIn("not at the latest commit", self.crew("land", "1", cwd=lin, ok=False))
        self.assertFalse((self.root / "surprise.txt").exists())
        self.crew("review", "1", cwd=lin)
        self.assertTrue((lin / "surprise.txt").exists())
        self.git("push", "-q", "-f", "origin", "HEAD~1:crew/1-one", cwd=ada)
        self.assertIn("not at the latest commit", self.crew("land", "1", cwd=lin, ok=False))
        told = self.crew("review", "1", cwd=lin)
        run(lin, "sh", "-c", re.search(r"`(git reset .*?)`", told)[1])
        self.assertFalse((lin / "surprise.txt").exists())
        self.gh("pr", "close", number)
        self.assertIn(f"PR {number} is closed", self.crew("land", "1", cwd=lin, ok=False))
        self.assertIn("It is closed on GitHub", self.crew("review", "1", cwd=lin))
        self.gh("pr", "reopen", number)
        self.gh("pr", "ready", number)
        pulls = self.origin.with_suffix(".json")
        pulls.write_text(pulls.read_text().replace('"draft": false', '"draft": true'))
        self.assertIn("is a draft", self.crew("land", "1", cwd=lin, ok=False))
        self.assertIn("is a draft", self.sql("SELECT detail FROM events WHERE action = 'land-failed' ORDER BY id DESC")[0])
        self.gh("pr", "ready", number)
        self.crew("land", "1", cwd=lin)

    def test_a_pull_request_that_was_merged_elsewhere_did_not_land(self):
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.git("push", "-q", "origin", "main:release")
        self.crew("claim", cwd=ada)
        number = self.submit(ada)
        self.crew("review", "1", cwd=lin)
        self.gh("pr", "edit", number, "--base", "release")
        self.gh("pr", "merge", number, "--merge")
        self.assertIn(f"PR {number} is merged and goes into release", self.crew("land", "1", cwd=lin, ok=False))
        self.crew("return", "1", "Open one into main", cwd=lin)
        self.crew("claim", cwd=ada)
        self.assertIn(f"PR {number} is merged and goes into", self.crew("submit", number, cwd=ada, ok=False))
        self.crew("submit", self.open_pr(ada), cwd=ada)
        self.crew("review", "1", cwd=lin)
        self.crew("land", "1", cwd=lin)
        self.assertTrue((self.root / "feature.txt").exists())

    def test_a_pull_request_that_was_merged_before_it_was_submitted_is_recorded(self):
        self.crew("add", "one")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.commit(ada, "feature.txt")
        number = self.open_pr(ada)
        self.gh("pr", "merge", number, "--merge")
        self.commit(ada, "late.txt")
        self.push(ada)
        self.assertIn(f"PR {number} is merged and goes into", self.crew("submit", number, cwd=ada, ok=False))
        self.git("reset", "-q", "--hard", "HEAD^", cwd=ada)
        self.git("push", "-q", "-f", "origin", "HEAD", cwd=ada)
        self.git("fetch", "-q")  # It must not matter whether this repo knows of the merge.
        self.crew("submit", number, cwd=ada)
        self.assertIn("It is merged on GitHub", self.lead("review", "1", "--human"))
        self.lead("land", "1")
        self.assertEqual(self.sql("SELECT agent, reviewer, commit_sha FROM landed"), [f"ada\thuman\t{self.on_github()}"])

    def test_main_that_moves_before_the_merge_is_checked_again(self):
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        self.submit(ada)
        self.crew("review", "1", cwd=lin)
        self.commit(self.root, "earlier.txt")
        self.git("push", "-q", "origin", "main")
        self.commit(self.root, "late.txt")
        # The check has passed, and crew is about to push what it checked.
        slow = self.slow_step("git", "push -q origin", f"git -C {self.root} push -q origin main;"
                              f" {self.root}/.crew/crew status > {self.root.parent}/status")
        self.assertIn("main moved", self.crew("land", "1", cwd=lin, ok=False, env=slow))
        self.assertIn("in review with lin, landing", (self.root.parent / "status").read_text())
        self.assertNotIn(", landing", self.crew("status"))
        self.assertEqual(self.on_github(), self.git("rev-parse", "main").strip())
        self.crew("land", "1", cwd=lin)

    def wait_for(self, path):
        for _ in range(200):
            if path.exists():
                return
            time.sleep(.05)
        self.fail(f"{path} did not appear")

    def test_a_landing_that_is_cut_short_leaves_everything_as_it_was(self):
        self.set_check(f"touch {self.root.parent}/waiting; test -e {self.root.parent}/go || sleep 5")
        self.push_main("slow check")
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        self.submit(ada)
        self.crew("review", "1", cwd=lin)
        (self.root / "new.txt").write_text("x\n")
        self.push_main("someone else")
        before, head = self.on_github(), self.git("rev-parse", "HEAD", cwd=lin)
        landing = subprocess.Popen([lin / ".crew/crew", "land", "1"], cwd=lin, env=ENV, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True)
        self.wait_for(self.root.parent / "waiting")
        landing.send_signal(signal.SIGTERM)  # What happens when a command takes longer than an agent's tool allows.
        self.assertIn("ended from outside", landing.communicate()[0])
        self.assertIn("ended from outside", self.sql("SELECT detail FROM events WHERE action = 'land-failed'")[0])
        self.assertEqual((self.on_github(), self.git("rev-parse", "HEAD", cwd=lin)), (before, head))
        self.assertNotIn(", landing", self.crew("status"))
        # The lead stops the reviewer in the middle of the next try.
        (self.root.parent / "waiting").unlink()
        with ThreadPoolExecutor() as pool:
            landing = pool.submit(self.crew, "land", "1", cwd=lin, ok=False)
            self.wait_for(self.root.parent / "waiting")
            self.lead("stop", "reviewed the wrong thing", "--agent", "lin")
            self.assertIn("you are stopped: reviewed the wrong thing", landing.result())
        self.assertEqual(self.on_github(), before)
        self.assertEqual(self.task(1), ["review", "", "ada"])
        self.assertIn("lin was stopped; its review of PR 34 is not finished", self.crew("show", "1"))
        (self.root.parent / "go").touch()
        self.lead("review", "1")
        self.lead("land", "1")
        self.assertEqual(self.sql("SELECT reviewer FROM landed"), ["lead"])

    def slow_step(self, program, words, then):
        """A folder for PATH in which `program` first runs `then`, once, when it is called with `words`."""
        folder = self.root.parent / f"slow-{program}"
        folder.mkdir()
        (folder / program).write_text(f"""#!/bin/sh
case "$*" in *"{words}"*) mkdir {folder}/once 2> /dev/null && {{ {then}; }} ;; esac
exec {shutil.which(program, path=ENV["PATH"])} "$@"
""")
        (folder / program).chmod(0o755)
        return {"PATH": f"{folder}{os.pathsep}{ENV['PATH']}"}

    def test_a_review_cannot_be_given_up_while_github_merges(self):
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        self.submit(ada)
        self.crew("review", "1", cwd=lin)
        merging = self.root.parent / "merging"
        slow = self.slow_step("gh", "pr merge", f"touch {merging}; sleep 4")
        with ThreadPoolExecutor() as pool:
            landing = pool.submit(self.crew, "land", "1", cwd=lin, env=slow)
            self.wait_for(merging)
            for command in (["return", "1", "Wait"], ["release", "Wait"], ["review", "1"]):
                self.assertIn("#1 is being landed", self.crew(*command, cwd=lin, ok=False))
            landing.result()
        self.assertEqual(self.task(1), ["done", "ada", "ada"])

    def test_the_worktree_for_reviews_stays_put_while_something_lands_from_it(self):
        for name in ("ada", "grace", "alan"):
            self.crew("add", f"by {name}")
            self.crew("claim", cwd=self.join(name))
            self.submit(self.root / ".crew/worktrees" / name, f"{name}.txt")
        merging, desk = self.root.parent / "merging", self.root / ".crew/worktrees/lead"
        slow = self.slow_step("gh", "pr merge", f"touch {merging}; sleep 4")
        for task, file, flags in (("1", "ada.txt", []), ("2", "grace.txt", ["--human"])):  # Both land from the same worktree.
            self.lead("review", task, *flags)
            with ThreadPoolExecutor() as pool:
                landing = pool.submit(self.crew, "land", task, env={**AGENT, **slow})
                self.wait_for(merging)
                self.assertIn(f"#{task} is being landed", self.lead("review", "3", ok=False))
                self.assertTrue((desk / file).exists() and not (desk / "alan.txt").exists())
                self.assertEqual(self.task(3), ["review", "", "alan"])
                landing.result()
            merging.unlink()
            (self.root.parent / "slow-gh/once").rmdir()
        self.lead("review", "3")

    def test_a_landing_that_is_told_to_end_does_not_go_on(self):
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        self.submit(ada)
        self.crew("review", "1", cwd=lin)
        before = self.on_github()
        # In a step whose failure would only be a warning.
        slow = self.slow_step("git", "merge -q --ff-only", "kill -TERM $PPID; sleep 1")
        self.assertIn("ended from outside", self.crew("land", "1", cwd=lin, ok=False, env=slow))
        self.assertEqual((self.on_github(), self.task(1)), (before, ["review", "lin", "ada"]))
        self.crew("land", "1", cwd=lin)

    def test_a_worktree_is_taken_off_a_branch_that_someone_else_continues(self):
        self.crew("add", "one")
        self.crew("add", "two")
        ada, grace, lin = self.join("ada"), self.join("grace"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        number = self.submit(ada)
        self.crew("review", "1", cwd=lin)
        self.commit(lin, "trifle.txt")
        self.crew("return", "1", "Not yet", cwd=lin)
        self.crew("claim", cwd=ada)  # Gets what the reviewer left, even if that was never pushed.
        self.assertTrue((ada / "trifle.txt").exists())
        (ada / "draft.txt").write_text("x\n")
        self.set_left(1, -5)
        told = self.crew("claim", "1", cwd=grace)
        for text in ("Branch: crew/1-one.", f"PR {number} belongs to it", "commits that are not on GitHub"):
            self.assertIn(text, told)
        self.commit(grace, "more.txt")
        # Nothing changed in the first worktree, and a commit there can no longer undo the work of the second.
        self.assertEqual((self.branch_of(ada), self.git("status", "--porcelain", cwd=ada)), ("", "?? draft.txt\n"))
        self.assertIn("has uncommitted changes", self.crew("claim", cwd=ada, ok=False))
        self.commit(ada, "draft.txt")
        self.assertIn("commits that are on no branch", self.crew("claim", cwd=ada, ok=False))
        self.git("branch", "draft", cwd=ada)
        self.assertIn("#2", self.crew("claim", cwd=ada))
        self.push(grace)
        self.crew("submit", number, cwd=grace)
        self.crew("review", "1", cwd=lin)
        self.crew("land", "1", cwd=lin)
        self.assertEqual(self.sql("SELECT agent, branch FROM landed"), ["grace\tcrew/1-one"])
        self.assertTrue(all((self.root / name).exists() for name in ("feature.txt", "trifle.txt", "more.txt")))

    def test_a_claim_that_git_refuses_gives_the_task_back(self):
        self.crew("add", "one")
        self.crew("add", "two")
        ada, grace = self.join("ada"), self.join("grace")
        self.crew("claim", cwd=ada)
        self.commit(ada, "app.txt", "mine\n")
        (self.root / "app.txt").write_text("theirs\n")
        self.push_main("theirs")
        self.git("fetch", "-q", cwd=ada)
        # `git rebase --abort` would later put the branch back to where it is now, and drop what others added to it.
        self.git("rebase", "origin/main", cwd=ada, ok=False)
        self.crew("stop", "gone", "--agent", "ada")
        told = self.crew("claim", cwd=grace, ok=False)
        self.assertIn("Released #1 again", told)
        self.assertIn(f"already used by worktree at '{ada}'", told)
        self.assertEqual(self.task(1), ["open", "", ""])
        slow = self.slow_step("git", "fetch -q", "kill -TERM $PPID; sleep 1")  # A tool that runs out of time.
        self.assertIn("ended from outside", self.crew("claim", "2", cwd=grace, ok=False, env=slow))
        self.assertEqual(self.task(2), ["open", "", ""])
        self.crew("claim", "2", cwd=grace)

    def test_fetching_leaves_the_branches_of_others_alone(self):
        self.crew("add", "one")
        self.crew("add", "two")
        ada, grace = self.join("ada"), self.join("grace")
        self.crew("claim", cwd=ada)
        self.commit(ada, "feature.txt")
        self.push(ada)
        # A push from this repo that is under way holds this lock, and Git then refuses to fetch the branch.
        self.commit(ada, "more.txt")
        self.git("push", "-q", str(self.origin), "HEAD:refs/heads/crew/1-one", cwd=ada)
        lock = self.root / ".git/refs/remotes/origin/crew/1-one.lock"
        lock.touch()
        self.git("fetch", "-q", "origin", "+refs/heads/crew/*:refs/remotes/origin/crew/*", ok=False)
        self.assertIn("#2", self.crew("claim", cwd=grace))
        lock.unlink()

    def test_a_released_task_continues_on_its_branch(self):
        self.crew("add", "one")
        self.crew("add", "two")
        ada, grace = self.join("ada"), self.join("grace")
        self.crew("claim", cwd=ada)
        self.crew("release", "wrong one", cwd=ada)
        self.crew("requeue", "1")
        (self.root / "new.txt").write_text("x\n")
        self.push_main("someone else")
        self.assertNotIn("has moved on", self.crew("claim", cwd=ada))  # Nobody worked on it, so it starts from main again.
        self.assertTrue((ada / "new.txt").exists())
        self.commit(ada, "half.txt")
        self.crew("release", "half done", cwd=ada)
        self.crew("requeue", "1")
        (self.root / "newer.txt").write_text("x\n")
        self.push_main("someone else")
        self.assertIn("main has moved on. Run `git merge --no-ff origin/main`", self.crew("claim", cwd=grace))
        self.assertTrue((grace / "half.txt").exists())
        # Uncommitted work is never carried over to another task.
        (grace / "draft.txt").write_text("x\n")
        self.crew("release", "no", cwd=grace)
        self.crew("requeue", "1")
        self.assertIn("has uncommitted changes", self.crew("claim", "2", cwd=grace, ok=False))
        self.crew("claim", "1", cwd=ada)
        self.assertTrue((grace / "draft.txt").exists())

    def test_helpers_start_from_github_even_if_the_main_checkout_cannot_follow(self):
        for title in ("one", "two"):
            self.crew("add", title)
        ada = self.join("ada")
        other = self.root.parent / "other"
        self.git("clone", "-q", "git@github.com:owner/project.git", str(other))
        self.commit(other, "app.txt", "new\n")
        self.git("push", "-q", "origin", "main", cwd=other)
        (self.root / "app.txt").write_text("someone is editing this\n")
        self.assertIn("main checkout does not match main on GitHub", self.crew("claim", cwd=ada))
        self.assertEqual((ada / "app.txt").read_text(), "new\n")
        self.git("checkout", "-q", "app.txt")
        self.crew("done", "ok", cwd=ada)
        self.assertNotIn("does not match", self.crew("claim", cwd=ada))
        self.assertEqual((self.root / "app.txt").read_text(), "new\n")

    def test_joining_needs_github_and_its_cli(self):
        self.git("remote", "remove", "origin")
        self.assertIn("must be a repo on github.com", self.crew("join", "ada", ok=False))
        for address in ("https://gitlab.com/owner/project.git", "https://github.com.example/owner/project"):
            self.git("remote", "add", "origin", address)
            self.assertIn("must be a repo on github.com", self.crew("join", "ada", ok=False))
            self.git("remote", "remove", "origin")
        self.git("remote", "add", "origin", "git@github.com:owner/project.git")
        with tempfile.TemporaryDirectory() as folder:  # Everything that crew needs, except for gh.
            (Path(folder) / "python3").symlink_to(Path(sys.executable).resolve())
            for name in ("git", "env", "bash"):
                (Path(folder) / name).symlink_to(shutil.which(name))
            self.assertIn("Install `gh`", self.crew("join", "ada", ok=False, env={"PATH": folder}))
        (self.github / "signed-out").touch()
        self.assertIn("gh auth login", self.crew("join", "ada", ok=False))
        (self.github / "signed-out").unlink()
        (self.root / "local.txt").write_text("x\n")
        self.git("push", "-q", "origin", "main^:refs/heads/main", "--force")
        self.assertIn("push it before agents join", self.crew("join", "ada", ok=False))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM agents"), ["0"])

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
        names = [re.search(r"Joined as (\S+)\.", output)[1] for output in joined]
        self.assertEqual(sorted(names), sorted("ada grace alan hedy katherine edsger radia dennis".split()))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM agents"), ["8"])
        for name in names:
            self.assertTrue((self.root / ".crew/worktrees" / name / "app.txt").exists())

    def test_a_slow_checkout_holds_up_nobody_else(self):
        self.crew("add", "one")
        ada, adding = self.join("ada"), self.root.parent / "adding"
        slow = self.slow_step("git", "worktree add", f"touch {adding}; sleep 4")
        with ThreadPoolExecutor() as pool:
            joining = pool.submit(self.crew, "join", env=slow)
            self.wait_for(adding)
            self.crew("claim", cwd=ada)
            self.crew("note", "Busy", cwd=ada)
            self.assertIn("grace is taken", self.crew("join", "grace", ok=False))
            self.assertFalse(joining.done())
            self.assertIn("Joined as grace.", joining.result())
        self.assertTrue((self.root / ".crew/worktrees/grace/app.txt").exists())

    def test_a_join_that_fails_leaves_no_agent_behind(self):
        for number, (then, said) in enumerate((("exit 1", "worktree add"), ("kill -TERM $PPID; sleep 1", "ended from outside"))):
            slow = self.slow_step("git", "worktree add", then)
            self.assertIn(said, self.crew("join", ok=False, env=slow))
            self.assertEqual(self.sql("SELECT name FROM agents"), [])
            (self.root.parent / "slow-git").rename(self.root.parent / f"slow-git-{number}")
        self.assertEqual(self.sql("SELECT action FROM events"), [])
        self.assertIn("Joined as ada.", self.crew("join"))

    def test_names_come_from_the_chosen_set_and_are_never_reused(self):
        config = self.root / ".crew/config.json"
        config.write_text(config.read_text().replace('"pioneers"', '"cheerful"'))
        self.assertIn("Joined as happy.", self.crew("join"))
        happy = self.root / ".crew/worktrees/happy"
        self.crew("leave", cwd=happy)
        self.assertIn("Joined as snappy.", self.crew("join"))
        self.assertIn("happy is taken", self.crew("join", "happy", ok=False))
        self.assertIn("belongs to happy", self.crew("join", "other", cwd=happy, ok=False))
        self.assertIn("Joined as happy.", self.crew("join", cwd=happy))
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
        self.old_database("""
            INSERT INTO subtasks (id, title, created_by, created_at) VALUES (1, 'kept', 'lead', 1);
            INSERT INTO events (at, agent, action, task, detail) VALUES (1, 'lead', 'add', 1, 'kept');
            DROP TABLE depends; ALTER TABLE subtasks DROP COLUMN minutes; PRAGMA user_version = 1;""")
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
        self.git("push", "-q", "origin", "main")
        self.join("ada")
        self.assertIn("agents are active", run(SOURCE, "./crew", "upgrade", str(self.root), ok=False))

    def old_database(self, content):
        (self.root / ".crew/live.db").unlink()
        db = sqlite3.connect(self.root / ".crew/live.db")
        db.executescript(SCHEMA_THREE + content)
        db.close()

    def test_a_database_from_before_reviews_keeps_everything(self):
        self.git("branch", "crew/ada")
        self.git("worktree", "add", "-q", str(self.root / ".crew/worktrees/ada"), "crew/ada")
        self.old_database("""
            INSERT INTO stops VALUES ('grace', 'off task', 50);
            INSERT INTO agents VALUES ('ada', '.crew/worktrees/ada', 'crew/ada', 1, 10, 20);
            INSERT INTO agents VALUES ('grace', '.crew/worktrees/grace', 'crew/grace', 0, 10, 20);
            INSERT INTO announce VALUES (1, 11, 'Hello');
            INSERT INTO subtasks VALUES (1, NULL, 'parent', 'All of it', 'open', NULL, NULL, 30, 'lead', 12);
            INSERT INTO subtasks VALUES (2, 1, 'landed', '', 'done', 'grace', NULL, 45, 'lead', 12);
            INSERT INTO subtasks VALUES (3, 1, 'held', '', 'claimed', 'ada', 4000000000, 30, 'person', 13);
            INSERT INTO assign VALUES ('ada', 1, 14);
            INSERT INTO notes VALUES (1, 15, 'ada', 3, 'A note');
            INSERT INTO landed VALUES (1, 30, 'grace', 2, 'crew/grace', 'abc', 'It landed');
            INSERT INTO events VALUES (1, 12, 'lead', 'add', 1, ''), (2, 12, 'lead', 'add', 2, ''), (3, 13, 'person', 'add', 3, ''),
                (4, 13, 'grace', 'claim', 2, ''), (5, 14, 'ada', 'claim', 3, ''), (6, 30, 'grace', 'land', 2, 'It landed');
            INSERT INTO depends VALUES (3, 2);""")
        tables = ("stops", "agents", "announce", "subtasks", "assign", "notes", "landed", "events", "depends")

        def rows():
            db = sqlite3.connect(self.root / ".crew/live.db")
            db.row_factory = sqlite3.Row
            found = {table: [dict(row) for row in db.execute(f"SELECT * FROM {table}")] for table in tables}
            found["version"], found["broken"] = db.execute("PRAGMA user_version").fetchone()[0], db.execute(
                "PRAGMA foreign_key_check").fetchall()
            db.close()
            return found

        before = rows()
        with ThreadPoolExecutor(4) as pool:  # Several agents may start at once.
            list(pool.map(lambda _: self.crew("tree"), range(4)))
        after = rows()
        self.assertEqual((before["version"], after["version"], after["broken"]), (3, 6, []))
        new = {"subtasks": {"branch": None, "pr": None, "author": None, "shown": None}, "agents": {"role": "helper"}, "landed": {"reviewer": None}}
        for table in tables:
            wanted = [{**row, **new.get(table, {})} for row in before[table]]
            if table == "subtasks":
                wanted[2]["branch"] = "crew/ada"  # So that work in progress can still be submitted.
                wanted[2]["created_by"] = "human"  # What a person is called now.
            if table == "events":
                wanted[2]["agent"] = "human"
            self.assertEqual(after[table], wanted, table)
        db = sqlite3.connect(self.root / ".crew/live.db")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "CHECK"):
            db.execute("UPDATE subtasks SET state = 'lost'")
        db.close()
        # The work goes on, and the board shows the old landing.
        ada, lin = self.root / ".crew/worktrees/ada", self.join("lin", "--reviewer")
        self.submit(ada)
        self.crew("review", "3", cwd=lin)
        self.crew("land", "3", cwd=lin)
        self.assertEqual(self.sql("SELECT agent, branch, reviewer FROM landed"), ["grace\tcrew/grace\t", "ada\tcrew/ada\tlin"])
        self.assertEqual([(claim["agent"], claim["kind"], claim["outcome"]) for claim in self.board_state()["claims"]],
                         [("grace", "work", "land"), ("ada", "work", "submit"), ("lin", "review", "land")])

    def test_a_human_used_to_be_called_a_person(self):
        for name in ("one", "two"):
            self.crew("add", name)
        ada = self.join("ada")
        for name in ("one", "two"):
            self.crew("claim", cwd=ada)
            self.submit(ada, f"{name}.txt")
        self.lead("review", "1", "--person")  # The option still has its old name too.
        self.lead("land", "1")
        self.lead("review", "2", "--human")
        self.crew("note", "Looks fine, for a person", "--task", "2")
        tables = ("subtasks", "notes", "landed", "events")
        db = sqlite3.connect(self.root / ".crew/live.db")
        read = lambda: {table: db.execute(f"SELECT * FROM {table}").fetchall() for table in tables}
        now = read()
        # The same project as the version before left it.
        db.executescript("""DROP TRIGGER events_no_update; PRAGMA user_version = 5;
            UPDATE subtasks SET owner = 'person' WHERE owner = 'human'; UPDATE subtasks SET created_by = 'person' WHERE created_by = 'human';
            UPDATE notes SET agent = 'person' WHERE agent = 'human'; UPDATE landed SET reviewer = 'person' WHERE reviewer = 'human';
            UPDATE events SET agent = 'person' WHERE agent = 'human';
            UPDATE events SET detail = replace(detail, 'for a human', 'for a person') WHERE action = 'review';
            CREATE TRIGGER events_no_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT, 'events is append-only'); END;""")
        self.assertIn("for a person", str(read()["events"]))
        self.assertIn("in review with human", self.crew("status"))
        self.assertEqual(read(), now)
        self.assertEqual([claim["agent"] for claim in self.board_state()["claims"]], ["ada", "ada", "human", "human"])
        with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
            db.execute("UPDATE events SET agent = 'x'")
        db.close()
        self.lead("land", "2")
        self.assertIn("cannot be `lead` or `human`", self.crew("join", "human", ok=False))

    def board_state(self):
        """What the board gets, without a server."""
        script = ("import json, types; from importlib.machinery import SourceFileLoader; crew = types.ModuleType('crew');"
                  " SourceFileLoader('crew', '.crew/crew').exec_module(crew); print(json.dumps(crew.board_state(crew.Crew())))")
        return json.loads(run(self.root, sys.executable, "-B", "-c", script))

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
        # Only the lead sees the time. Helpers that know it give up early.
        self.assertNotIn("minutes", self.crew("claim", cwd=ada))
        for command in (("status",), ("tree",), ("show", "1")):
            self.assertIn("in progress with ada", self.crew(*command, cwd=ada))
            self.assertRegex(self.crew(*command), r"ada, 4[45]m left")
        self.set_left(1, 1200)
        self.pulse("PostToolUse", cwd=str(ada))
        self.crew("note", "busy", cwd=ada)
        self.assertLessEqual(self.left(1), 1200)
        self.assertIn("only the lead", self.crew("renew", "1", "60", cwd=ada, ok=False))
        self.git("switch", "-q", "--detach", cwd=ada)
        self.assertIn("`.crew/crew claim 1` switches to its branch", self.crew("claim", cwd=ada, ok=False))
        self.assertIn("ada has #1 for 20 more minutes", self.crew("renew", "1", "20"))
        self.assertEqual(self.pulse("PostToolUse"), "")
        self.set_left(1, -5)
        self.assertIn("your time for #1 one is over", self.pulse("PostToolUse", ok=False))
        self.crew("renew", "1", "20")
        told = self.pulse("PostToolUse", ok=False)
        self.assertIn("the lead wants you to go on with #1", told)
        self.assertIn("claim 1", told)
        self.assertIn("You are on crew/1-one again", self.crew("claim", "1", cwd=ada))
        self.assertEqual(self.branch_of(ada), "crew/1-one")
        self.assertLessEqual(self.left(1), 1200)
        self.assertEqual(self.sql("SELECT detail FROM events WHERE action = 'renew'"), ["ada: 20", "ada: 20"])
        self.crew("split", "part", "--body", "x", cwd=ada)
        self.crew("add", "other part", "--parent", "1")
        self.assertEqual(self.sql("SELECT minutes FROM subtasks WHERE parent = 1"), ["45", "45"])
        self.crew("edit", "2", "--minutes", "15")
        self.crew("claim", "2", cwd=ada)
        self.assertGreater(self.left(2), 890)
        self.assertLessEqual(self.left(2), 900)

    def test_more_time_never_gives_an_agent_a_second_task(self):
        self.crew("add", "one")
        self.crew("add", "two")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.set_left(1, -5)
        self.crew("claim", cwd=ada)
        heard = self.lead_hears()
        self.assertIn("ada's claim on #1 one expired", heard)
        self.assertIn("ada is working on #2 now", heard)
        self.assertIn("ada is working on #2 now, so it cannot go on with #1", self.crew("renew", "1", "20", ok=False))
        self.crew("renew", "2", "20")
        self.submit(ada)  # Which is what the second claim got in the way of.
        self.crew("renew", "1", "20")
        self.assertIn("You are on crew/1-one again", self.crew("claim", "1", cwd=ada))

    def test_a_task_takes_at_least_a_minute(self):
        for minutes in ("-5", "0", "soon"):
            self.assertIn("not a number of minutes", self.crew("add", "one", "--minutes", minutes, ok=False))
        self.crew("add", "one")
        self.crew("claim", cwd=self.join("ada"))
        for command in (["edit", "1", "--minutes", "0"], ["renew", "1", "-5"]):
            self.assertIn("not a number of minutes", self.crew(*command, ok=False))
        self.assertGreater(self.left(1), 1700)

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

    def test_the_lead_hears_every_few_minutes_what_the_others_did(self):
        def time_passes():
            update = self.root / ".crew/runs/update"
            at, *seen = update.read_text().split()
            update.write_text(" ".join([str(int(at) - 180), *seen]))

        for title in ("one", "two", "three"):
            self.crew("add", title)
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.assertEqual(self.lead_hears(ok=True), "")
        self.crew("claim", "1", cwd=ada)
        self.crew("note", 'The "parser" drops comments', cwd=ada)
        self.crew("release", "Too big.\nPlease split it", cwd=ada)
        self.assertIn("ada gave back #1", self.lead_hears())
        self.crew("requeue", "1")
        time_passes()
        heard = self.lead_hears()
        self.assertIn("what the others did in the last 3m:\n  Claimed #1.\n", heard)
        self.assertIn(r'Note: #1 by ada: "The \"parser\" drops comments"', heard)
        self.assertNotIn("Too big", heard)  # The lead heard it when it happened.
        self.assertEqual(self.lead_hears(ok=True), "")
        # Nothing happened, or only what the lead did itself.
        self.lead("edit", "3", "--title", "tree")
        time_passes()
        self.assertEqual(self.lead_hears(ok=True), "")
        # What has to be decided is told at once. An update does not repeat it.
        self.crew("claim", "2", cwd=ada)
        self.submit(ada)
        self.crew("review", "2", cwd=lin)
        self.crew("release", "Approved", cwd=lin)
        self.assertIn('lin released it: "Approved"', self.lead_hears())
        self.crew("review", "2", cwd=lin)
        self.crew("return", "2", "Add a test", cwd=lin)
        self.crew("claim", "3", cwd=ada)
        self.crew("done", "It was there already", cwd=ada)
        self.crew("leave", cwd=ada)
        time_passes()
        heard = self.lead_hears()
        self.assertIn("Claimed #2, #3. Sent to review #2. Taken for review #2. Left: ada.", heard)
        self.assertIn('Returned by the reviewer: #2 by lin: "Add a test"', heard)
        self.assertIn('Done without a PR: #3 by ada: "It was there already"', heard)
        for text in ("Approved", "Given back", "Note:", "tree"):
            self.assertNotIn(text, heard)
        # An idle lead is woken for it too.
        self.crew("claim", "1", cwd=self.join("kay"))
        self.pulse("PostToolUse", agent_id=None, **self.bash(".crew/crew renew --help"))
        time_passes()
        self.assertIn("Claimed #1. Joined: kay.", self.stop_hook("cli", False))

    def test_the_lead_hears_of_every_task_that_waits_for_a_reviewer(self):
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        self.assertEqual(self.lead_hears(ok=True), "")
        number = self.submit(ada)
        heard = self.lead_hears()
        for text in ("#1 one waits for a reviewer: PR 34, by ada", "join --reviewer", "`.crew/crew review 1`", "review 1 --human"):
            self.assertIn(text, heard)
        self.assertEqual(self.lead_hears(ok=True), "")
        self.crew("review", "1", cwd=lin)
        self.assertEqual(self.lead_hears(ok=True), "")
        # Reviews have no time limit, but the lead hears when a reviewer goes quiet.
        self.change("UPDATE agents SET seen_at = NOW - 960 WHERE name = 'lin'")
        heard = self.lead_hears()
        self.assertIn("lin has shown no sign of life for 16 minutes. It has the review of #1 one", heard)
        self.assertIn("--agent lin", heard)
        self.assertIn("no time limit", self.crew("renew", "1", "20", ok=False))
        self.crew("release", "not my area", cwd=lin)
        self.assertIn("waits for a reviewer", self.lead_hears())
        self.crew("review", "1", cwd=lin)
        self.crew("return", "1", "Add a test", cwd=lin)
        self.assertEqual(self.lead_hears(ok=True), "")
        self.crew("claim", cwd=ada)
        self.crew("submit", number, cwd=ada)
        self.assertIn("waits for a reviewer", self.lead_hears())

    def in_review(self, *names):
        """A task by ada for each of these reviewers, which hold them. Returns the worktrees of the reviewers."""
        ada, reviewers = self.join("ada"), []
        for number, name in enumerate(names, 1):
            self.crew("add", f"for {name}")
            self.crew("claim", cwd=ada)
            self.submit(ada, f"{name}.txt")
            reviewers.append(self.join(name, "--reviewer"))
            self.crew("review", str(number), cwd=reviewers[-1])
        return reviewers

    def test_a_reviewer_that_is_landing_is_not_taken_for_gone(self):
        lin, = self.in_review("lin")
        waiting, go = self.root.parent / "waiting", self.root.parent / "go"
        self.set_check(f"touch {waiting}; until test -e {go}; do sleep .1; done")
        self.assertEqual(self.lead_hears(ok=True), "")
        with ThreadPoolExecutor() as pool:
            landing = pool.submit(self.crew, "land", "1", cwd=lin)
            self.wait_for(waiting)
            self.change("UPDATE agents SET seen_at = NOW - 960 WHERE name = 'lin'")
            try:
                self.assertEqual(self.lead_hears(ok=True), "")
            finally:
                go.touch()
            landing.result()

    def test_a_landing_that_was_killed_does_not_hide_that_its_reviewer_is_gone(self):
        self.in_review("lin")
        self.assertEqual(self.lead_hears(ok=True), "")
        self.change("INSERT INTO events (at, agent, action, task) VALUES (NOW, 'lin', 'land-start', 1)")
        self.change("UPDATE agents SET seen_at = NOW - 960 WHERE name = 'lin'")
        self.assertIn("in review with lin, landing", self.crew("status"))
        self.assertIn("lin has shown no sign of life for 16 minutes", self.lead_hears())

    def test_a_landing_says_what_it_waits_for(self):
        lin, kay = self.in_review("lin", "kay")
        waiting, go = self.root.parent / "waiting", self.root.parent / "go"
        self.set_check(f"touch {waiting}; until test -e {go}; do sleep .1; done")
        with ThreadPoolExecutor() as pool:
            first = pool.submit(self.crew, "land", "1", cwd=lin)
            self.wait_for(waiting)
            second = subprocess.Popen([kay / ".crew/crew", "land", "2"], cwd=kay, env=ENV, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, text=True)
            self.assertRegex(second.stdout.readline(), r"^Waiting, because only one task lands at a time: lin is landing #1 since \d\d:\d\d$")
            go.touch()
            self.assertNotIn("Waiting", first.result())
            self.assertIn("Landed #2", second.communicate()[0])

    def test_a_check_that_hangs_is_ended_if_the_project_sets_a_limit(self):
        lin, = self.in_review("lin")
        head, child = self.git("rev-parse", "HEAD", cwd=lin), self.root.parent / "child"
        self.set_check(f"sleep 60 & echo $! > {child}; wait", check_minutes=0.03)
        self.assertIn("the check took longer than 0.03 minutes", self.crew("land", "1", cwd=lin, ok=False))
        self.assertRaises(ProcessLookupError, os.kill, int(child.read_text()), 0)  # What the check had started is gone too.
        self.assertEqual((self.task(1), self.git("rev-parse", "HEAD", cwd=lin)), (["review", "lin", "ada"], head))
        self.assertIn("took longer", self.sql("SELECT detail FROM events WHERE action = 'land-failed'")[0])
        for wrong in ("ten", 0, -1):
            self.set_check("true", check_minutes=wrong)
            self.assertIn("check_minutes", self.crew("land", "1", cwd=lin, ok=False))
        self.set_check("exit 3", check_minutes=5)
        self.assertIn("check failed with exit code 3", self.crew("land", "1", cwd=lin, ok=False))
        self.set_check("true", check_minutes=5)
        self.crew("land", "1", cwd=lin)

    def test_the_lead_lands_what_a_reviewer_may_only_approve(self):
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        self.submit(ada)
        self.assertNotIn("released it", self.lead_hears())
        self.assertIn("only if the lead said that you may land", self.crew("review", "1", cwd=lin))
        self.crew("release", "Approved. I ran it on an empty file", cwd=lin)
        self.assertIn('lin released it: "Approved. I ran it on an empty file".', self.lead_hears())
        self.assertNotIn("only if the lead said", self.crew("review", "1"))
        self.crew("land", "1", cwd=self.root / ".crew/worktrees/lead")
        self.assertTrue((self.root / "feature.txt").exists())
        self.assertEqual(self.sql("SELECT agent, reviewer FROM landed"), ["ada\tlead"])

    def test_a_reviewer_that_finishes_while_holding_a_review_is_asked_to_settle_it(self):
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        self.submit(ada)
        self.pulse("PostToolUse", "r2", **self.bash(".crew/crew join --reviewer", "Joined as lin, a reviewer. Run every command from:"))
        self.crew("review", "1", cwd=lin)
        self.assertEqual(self.pulse("PostToolUse", "r2"), "")
        self.assertIn("you still hold the review of #1 one", self.pulse("SubagentStop", "r2", ok=False))
        self.assertEqual(self.pulse("SubagentStop", "r2"), "")
        self.pulse("PostToolUse", "r1", cwd=str(ada))
        self.assertEqual(self.pulse("SubagentStop", "r1"), "")

    def test_an_idle_lead_is_woken_and_a_newer_wait_takes_over(self):
        self.crew("add", "one", "--minutes", "45")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.pulse("PostToolUse", agent_id=None, **self.bash(".crew/crew renew --help"))
        with ThreadPoolExecutor() as pool:
            old = pool.submit(self.stop_hook, "cli", True)
            time.sleep(2)
            new = pool.submit(self.stop_hook, "cli", False)
            time.sleep(2)
            self.set_left(1, 300)
            self.assertIn("ada has 5 minutes left", new.result())
            self.assertEqual(old.result(), "")
        # The wait ends with the session that started it.
        hook = json.loads((self.root / ".claude/settings.json").read_text())["hooks"]["Stop"][0]["hooks"][0]["command"]
        call = json.dumps({"hook_event_name": "Stop", "session_id": "s", "cwd": str(self.root)})
        session = subprocess.Popen([sys.executable, "-c", "import subprocess, sys, time\n"
                                    "p = subprocess.Popen(sys.argv[1], shell=True, stdin=subprocess.PIPE, text=True)\n"
                                    "p.stdin.write(sys.argv[2]); p.stdin.close(); print(p.pid, flush=True); time.sleep(60)",
                                    hook, call], env={**ENV, "CLAUDE_CODE_ENTRYPOINT": "cli",
                                                          "CLAUDE_PROJECT_DIR": str(self.root)}, stdout=subprocess.PIPE,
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
        self.assertEqual(self.stop_hook("cli", True), "")
        self.assertIn("Every task is done", self.crew("watch"))

    def test_the_lead_still_hears_when_the_last_agent_has_left(self):
        self.crew("add", "one")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.submit(ada)
        self.crew("leave", cwd=ada)
        self.assertIn("#1 one waits for a reviewer", self.lead_hears())
        # A newer wait says that it took over, and not that the work is done.
        with ThreadPoolExecutor() as pool:
            old = pool.submit(self.crew, "watch", ok=False)
            time.sleep(1)
            new = pool.submit(self.crew, "watch")
            self.assertIn("a newer wait took over", old.result())
            self.lead("review", "1")
            self.lead("release", "someone else should look")
            self.assertIn("#1 one waits for a reviewer", new.result())
        self.lead("review", "1")
        self.lead("land", "1")
        self.assertFalse((self.root / ".crew/runs").exists())

    def stop_hook(self, entry, ok):
        """What the lead's session sends when it is about to finish."""
        call = json.dumps({"hook_event_name": "Stop", "session_id": "s", "cwd": str(self.root)})
        return self.crew("pulse", input=call, ok=ok, env={"CLAUDE_PROJECT_DIR": str(self.root), "CLAUDE_CODE_ENTRYPOINT": entry})

    def test_a_lead_that_cannot_be_woken_is_sent_to_watch(self):
        self.crew("add", "one", "--minutes", "45")
        self.pulse("PostToolUse", agent_id=None, **self.bash(".crew/crew renew --help"))
        self.assertEqual(self.stop_hook("sdk-cli", True), "")  # There is nobody to wait for.
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        for _ in range(2):
            self.assertIn("Run `.crew/crew watch`", self.stop_hook("sdk-cli", False))
        self.submit(ada)
        self.crew("leave", cwd=ada)
        self.assertIn("waits for a reviewer", self.stop_hook("sdk-cli", False))
        self.assertIn("Run `.crew/crew watch`", self.stop_hook("sdk-cli", False))
        self.lead("review", "1", "--human")
        self.assertEqual(self.stop_hook("sdk-cli", True), "")  # It has to end, so that its user can answer.
        self.crew("add", "two")
        self.crew("join", cwd=ada)
        self.crew("stop", "off task", "--agent", "ada")
        self.assertEqual(self.stop_hook("sdk-cli", True), "")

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

    def test_an_agent_that_looks_into_the_worktree_of_another_stays_who_it_is(self):
        self.crew("add", "one")
        ada, grace = self.join("ada"), self.join("grace")
        self.crew("claim", cwd=ada)
        self.assertEqual(self.lead_hears(ok=True), "")
        self.pulse("PostToolUse", "r-ada", cwd=str(ada))
        self.pulse("PostToolUse", "r-grace", cwd=str(grace))

        # The lead looks at the work, and even runs crew there. It still leads.
        self.pulse("PostToolUse", "r-lead", cwd=str(ada), **self.bash("git log -p origin/main.."))
        self.pulse("PostToolUse", "r-lead", **self.bash(f"cd {ada} && git diff && .crew/crew show 1"))
        self.submit(ada)
        self.assertIn("#1 one waits for a reviewer", self.lead_hears())

        # Neither the lead nor a helper that copies the work is taken for the agent that was stopped.
        self.lead("stop", "stuck", "--agent", "ada")
        self.assertIn("you are stopped: stuck", self.pulse("PreToolUse", "r-ada", tool_name="Edit", ok=False))
        copy = self.bash(f"cp {ada}/feature.txt . && .crew/crew note 'From ada'")
        for run, cwd in (("r-lead", ada), ("r-grace", grace), ("r-grace", ada), ("r-new", grace)):
            self.assertEqual(self.pulse("PreToolUse", run, **{**copy, "cwd": str(cwd)}), "")
        first = self.bash(f"cd {grace} && cp {ada}/feature.txt . && .crew/crew note 'From ada'")
        self.assertEqual(self.pulse("PreToolUse", "r-newer", **first), "")
        self.assertFalse(json.loads(self.pulse("PreToolUse", "r-ada", tool_name="Edit"))["continue"])

    def test_an_agent_is_recognized_by_joining_or_by_its_own_worktree(self):
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        who = lambda run: (self.root / ".crew/runs" / run).read_text()
        # One that was given a worktree, and goes there by a short path. Reviewing is also what a lead does.
        self.pulse("PostToolUse", "r1", **self.bash("cd .crew/worktrees/lin && .crew/crew review 1"))
        self.assertEqual(who("r1"), "lin")
        # A session that planned the work can join, and one whose agent has left can go on as another.
        self.pulse("PostToolUse", "r2", **self.bash(".crew/crew add 'two' --minutes 5"))
        self.assertEqual(who("r2"), "lead")
        self.pulse("PostToolUse", "r2", **self.bash(".crew/crew join", "Joined as ada. Run every command from:"))
        self.assertEqual(who("r2"), "ada")
        self.crew("leave", cwd=ada)
        self.pulse("PostToolUse", "r2", **self.bash(".crew/crew add 'three' --minutes 5"))
        self.assertEqual(who("r2"), "ada")
        self.pulse("PostToolUse", "r2", cwd=str(lin))
        self.assertEqual(who("r2"), "lin")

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

    def test_whoever_has_a_task_hears_what_others_say_about_it(self):
        self.crew("add", "one", "--body", "All of it")
        self.crew("add", "two")
        self.lead("note", "From before", "--task", "1")
        time.sleep(1)  # The claim shows that one.
        ada, grace = self.join("ada"), self.join("grace")
        self.assertIn("From before", self.crew("claim", cwd=ada))
        self.crew("claim", cwd=grace)
        hears = lambda name, ok=False, event="PostToolUse": self.pulse(event, f"r-{name}", cwd=str(self.root / ".crew/worktrees" / name), ok=ok)
        self.assertEqual(hears("ada", ok=True), "")

        self.crew("note", "Half done", cwd=ada)
        self.lead("note", "Only for the team")
        self.assertEqual(hears("ada", ok=True), "")  # Its own, and one that is about no task.
        self.lead("note", 'Leave the "errors" to #2', "--task", "1")
        self.crew("note", "I changed read()", "--task", "1", cwd=grace)
        heard = hears("ada")
        self.assertIn(r'the lead posted a note on your task #1 one: "Leave the \"errors\" to #2"', heard)
        self.assertIn('grace posted a note on your task #1 one: "I changed read()"', heard)
        self.assertEqual((hears("ada", ok=True), hears("grace", ok=True)), ("", ""))

        # What has changed about the task comes with the news. How much time it has does not, because helpers are not told.
        self.lead("edit", "1", "--minutes", "50")
        self.assertEqual(hears("ada", ok=True), "")
        self.lead("edit", "1", "--body", "Too much")
        self.lead("edit", "1", "--title", "first", "--body", "Only the parser", "--minutes", "60")
        heard = hears("ada", event="SubagentStop")
        self.assertIn('the lead changed your task #1. It is now "first": "Only the parser". Go by that from here on', heard)
        self.assertNotIn("Too much", heard)
        self.assertNotIn("60", heard)
        self.assertEqual(hears("ada", ok=True), "")

        # A reviewer hears it too, and the author no longer does.
        self.submit(ada)
        lin = self.join("lin", "--reviewer")
        self.crew("review", "1", cwd=lin)
        self.crew("note", "Please hurry", "--task", "1", env={})
        self.assertIn('a human posted a note on your review #1 first: "Please hurry"', hears("lin"))
        self.assertEqual(hears("ada", ok=True), "")

    def test_everyone_at_work_hears_an_announcement(self):
        self.lead("announce", "Written before they joined")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        hears = lambda name, ok=False: self.pulse("PostToolUse", f"r-{name}", cwd=str(self.root / ".crew/worktrees" / name), ok=ok)
        self.assertEqual((hears("ada", ok=True), hears("lin", ok=True)), ("", ""))  # `read` shows that one.
        self.lead("announce", 'Do not touch the "public" API')
        for name in ("ada", "lin"):  # One without a task, and a reviewer.
            self.assertIn(r'the lead announced to everyone: "Do not touch the \"public\" API"', hears(name))
            self.assertEqual(hears(name, ok=True), "")
        # One that comes back later has read what was said meanwhile.
        self.crew("leave", cwd=ada)
        self.crew("announce", "Release today")
        self.assertIn('a human announced to everyone: "Release today"', hears("lin"))
        self.crew("join", cwd=ada)
        self.assertEqual(hears("ada", ok=True), "")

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
        self.assertIn("use `submit`", self.crew("done", "x", cwd=ada, ok=False))

    def test_done_is_no_way_around_a_review(self):
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        number = self.submit(ada)
        self.crew("review", "1", cwd=lin)
        self.crew("return", "1", "This is wrong", cwd=lin)
        self.crew("claim", cwd=ada)
        self.git("switch", "-q", "--detach", "origin/main", cwd=ada)
        refused = self.crew("done", "Nothing left to do", cwd=ada, ok=False)
        self.assertIn(f"PR {number} of this task is still open", refused)
        self.assertIn(f"gh pr close {number}", refused)
        self.assertEqual(self.task(1), ["claimed", "ada", "ada"])
        # If the review showed that nothing has to change, closing the pull request says so. The steps are those of the message.
        self.crew("claim", "1", cwd=ada)
        self.assertEqual(self.branch_of(ada), "crew/1-one")
        for step in re.findall(r"`((?:gh|git) .*?)`", refused):
            run(ada, "sh", "-c", step)
        self.crew("done", "It worked without a change", cwd=ada)
        self.assertIn("git switch --detach origin/main", (ada / ".crew/roles/helper.md").read_text())
        self.assertEqual(self.task(1), ["done", "ada", "ada"])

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
        number = self.open_pr(grace)
        self.assertIn("the team is stopped", self.crew("submit", number, cwd=grace, ok=False))
        self.assertIn("in a terminal", self.crew("resume", ok=False, stdin=subprocess.DEVNULL))
        master, terminal = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, terminal)
        for name in ("CLAUDECODE", "AI_AGENT"):  # An agent can get itself a terminal, but not lift the stop from there.
            self.assertIn("in a terminal of your own", self.crew("resume", stdin=terminal, env={name: "1"}, ok=False))
        self.assertIn("the team is stopped", self.crew("submit", number, cwd=grace, ok=False))
        self.crew("resume", stdin=terminal)
        self.crew("submit", number, cwd=grace)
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
            self.assertIn("branch crew/1-one or uncommitted in .crew/worktrees/ada", waiting.result())
        self.assertIn("ada: stopped", self.crew("status", cwd=grace))
        self.assertIn("ada stopped by lead at ", self.crew("status", cwd=grace))
        self.crew("done", "ok", cwd=grace)
        self.assertIn("every task is done", self.crew("claim", "--wait", "1", cwd=grace, ok=False))
        self.crew("stop", "enough")
        self.assertEqual(self.sql("SELECT agent FROM events WHERE action = 'stop' ORDER BY id"),
                         ["lead", "human"])

    def test_guard_blocks_agents_only_while_a_team_is_active(self):
        self.git("commit", "-q", "--allow-empty", "-m", "solo", env=AGENT)
        self.git("push", "-q", "origin", "main", env=AGENT)
        self.crew("add", "one")
        ada = self.join("ada")
        self.crew("claim", cwd=ada, env=AGENT)
        self.commit(ada, "feature.txt")
        for command in (["commit", "--allow-empty", "-m", "x"], ["merge", "crew/1-one"],
                        ["push", "origin", "crew/1-one:main"]):
            self.assertIn("cannot update main", self.git(*command, env=AGENT, ok=False))
        self.git("commit", "-q", "--allow-empty", "-m", "branch", cwd=ada, env=AGENT)
        self.git("push", "-q", "origin", "crew/1-one", env=AGENT)
        # Following GitHub is fine, whoever does it.
        number = self.open_pr(ada)
        self.gh("pr", "merge", number, "--merge")
        self.git("pull", "-q", "--ff-only", "origin", "main", env=AGENT)
        self.assertTrue((self.root / "feature.txt").exists())
        self.git("commit", "-q", "--allow-empty", "-m", "human")

    def test_the_steps_to_finish_never_touch_main_themselves(self):
        guide = (self.root / ".crew/roles/lead.md").read_text()
        steps = re.search(r"## Finish\n.*?```\n(.*?)```", guide, re.S)[1]
        for number in ("34", "35"):  # A team can finish more than once in the same project.
            self.crew("add", "one")
            ada = self.root / ".crew/worktrees/ada"
            self.crew("join", *([] if ada.exists() else ["ada"]), cwd=ada if ada.exists() else self.root)
            self.crew("claim", cwd=ada)
            self.crew("done", "ok", cwd=ada)
            self.crew("leave", cwd=ada)
            before = self.on_github()
            run(self.root, "bash", "-c", steps, env=AGENT)
            self.assertEqual((self.on_github(), self.git("rev-parse", "main").strip()), (before, before))
            self.assertEqual(self.branch_of(self.root), "main")
            self.gh("pr", "merge", number, "--merge")
            self.git("pull", "-q", "--ff-only", "origin", "main")
            time.sleep(1)  # The branch has the time in its name.

    def test_tidy_removes_what_the_team_no_longer_needs(self):
        for title in ("one", "two", "three"):
            self.crew("add", title)
        ada, bob, lin = self.join("ada"), self.join("bob"), self.join("lin", "--reviewer")
        lead = self.root / ".crew/worktrees/lead"
        self.crew("claim", cwd=ada)
        self.submit(ada)
        self.crew("review", "1", cwd=lin)
        self.crew("land", "1", cwd=lin)
        self.crew("claim", cwd=bob)
        self.commit(bob, "half.txt")
        self.push(bob)
        self.crew("release", "too big", cwd=bob)
        self.crew("claim", cwd=ada)
        self.submit(ada, "more.txt")
        self.lead("review", "3")
        for worktree in (ada, lin):
            self.crew("leave", cwd=worktree)
        branches = lambda where: self.git("branch", "--list", "crew/*", "--format=%(refname:short)", cwd=where).split()
        everything = ["crew/1-one", "crew/2-two", "crew/3-three"]
        self.assertEqual((branches(self.root), branches(self.origin)), (everything, everything))

        # Agents that are still here keep their worktrees, and so does the lead while it reviews. Unfinished work keeps
        # its branch.
        self.assertIn("only the lead", self.crew("tidy", cwd=bob, ok=False))
        main = self.on_github()
        self.assertEqual(self.lead("tidy").splitlines(), [
            "Removed worktrees: ada, lin", "Deleted branches whose work is on main: 1 here, 1 on GitHub"])
        self.assertEqual([path.exists() for path in (ada, lin, bob, lead)], [False, False, True, True])
        self.assertEqual((branches(self.root), branches(self.origin)), (everything[1:], everything[1:]))

        # Work that is nowhere else is never removed.
        self.lead("land", "3")
        self.crew("leave", cwd=bob)
        (bob / "draft.txt").write_text("half\n")
        output = self.lead("tidy")
        self.assertIn(f"Kept {bob}, which has changes that are not committed.", output)
        self.assertIn("Removed worktrees: lead", output)
        self.assertEqual([path.exists() for path in (bob, lead)], [True, False])
        self.assertEqual((branches(self.root), branches(self.origin)), (["crew/2-two"], ["crew/2-two"]))
        (bob / "draft.txt").unlink()
        self.assertEqual(self.lead("tidy").splitlines(), ["Removed worktrees: bob"])
        self.assertEqual(self.lead("tidy").splitlines(), ["Nothing to tidy up."])
        self.assertEqual(self.git("worktree", "list", "--porcelain").count("worktree "), 1)
        self.assertEqual(self.sql("SELECT agent, detail FROM events WHERE action = 'tidy' ORDER BY id"), [
            "lead\t2 worktrees, 1 branches here, 1 on GitHub", "lead\t1 worktrees, 1 branches here, 1 on GitHub",
            "lead\t1 worktrees, 0 branches here, 0 on GitHub"])
        self.assertEqual(self.on_github(), self.git("rev-parse", "origin/main").strip())
        self.assertNotEqual(self.on_github(), main)  # Only the landing moved it.

        # The team can go on with what is left.
        self.lead("requeue", "2")
        cy = self.join("cy")
        self.assertIn("Branch: crew/2-two.", self.crew("claim", cwd=cy))
        self.assertTrue((cy / "half.txt").exists())

    def test_tidy_says_what_it_did_when_github_refuses(self):
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        self.submit(ada)
        self.crew("review", "1", cwd=lin)
        self.crew("land", "1", cwd=lin)
        for worktree in (ada, lin):
            self.crew("leave", cwd=worktree)
        rule = self.origin / "hooks/update"
        rule.write_text("#!/bin/sh\ncase $3 in *[!0]*) exit 0;; esac\necho 'this branch is protected' >&2\nexit 1\n")
        rule.chmod(0o755)
        output = self.lead("tidy", ok=False)
        self.assertIn("this branch is protected", output)
        self.assertIn("Removed worktrees: ada, lin", output)
        self.assertNotIn("Deleted branches", output)
        self.assertIn("crew/1-one", self.git("branch", "--list", "crew/*"))
        rule.unlink()
        self.assertEqual(self.lead("tidy").splitlines(), ["Deleted branches whose work is on main: 1 here, 1 on GitHub"])
        self.assertEqual(self.sql("SELECT detail FROM events WHERE action = 'tidy' ORDER BY id"), [
            "2 worktrees, 0 branches here, 0 on GitHub", "0 worktrees, 1 branches here, 1 on GitHub"])

    def test_audit_log_is_append_only_and_sql_is_read_only(self):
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

    def test_install_only_writes_hooks_inside_the_project(self):
        other, shared = self.root.parent / "other", self.root.parent / "shared-hooks"
        self.git("init", "-q", "-b", "main", str(other))
        shared.mkdir()
        everyone = self.root.parent / "gitconfig"
        everyone.write_text(f"[core]\n\thooksPath = {shared}\n")
        output = run(SOURCE, "./crew", "install", str(other), "--check", "true", ok=False,
                     env={"GIT_CONFIG_GLOBAL": str(everyone)})
        self.assertIn("is not in the project", output)
        self.assertEqual((list(shared.iterdir()), (other / ".crew").exists()), ([], False))
        # The same folder, chosen for this repo alone, is still not the project's.
        self.git("config", "core.hooksPath", str(shared), cwd=other)
        self.assertIn("is not in the project", run(SOURCE, "./crew", "install", str(other), "--check", "true", ok=False))
        self.git("config", "core.hooksPath", ".githooks", cwd=other)
        run(SOURCE, "./crew", "install", str(other), "--check", "true", env={"GIT_CONFIG_GLOBAL": str(everyone)})
        self.assertEqual(sorted(path.name for path in (other / ".githooks").iterdir()), ["pre-push", "reference-transaction"])
        self.assertEqual(list(shared.iterdir()), [])

    def test_a_project_that_lost_crew_can_still_commit(self):
        shutil.rmtree(self.root / ".crew")
        self.git("commit", "-qam", "crew is gone", env=AGENT)
        self.git("push", "-q", "origin", "main", env=AGENT)

    def test_uninstall_leaves_the_project_as_it_was(self):
        other = self.root.parent / "other"
        self.git("init", "-q", "-b", "main", str(other))
        settings = {"model": "opus", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "say hi"}]}]}}
        (other / ".claude").mkdir()
        (other / ".claude/settings.json").write_text(json.dumps(settings, indent=2) + "\n")
        (other / "AGENTS.md").write_text("Be kind.\n")
        (other / "CLAUDE.md").write_text("Use tabs.\n")
        self.git("add", ".", cwd=other)
        self.git("commit", "-qm", "first", cwd=other)
        run(SOURCE, "./crew", "install", str(other), "--check", "true")
        self.assertIn("@AGENTS.md", (other / "CLAUDE.md").read_text())
        self.git("add", ".", cwd=other)
        self.git("commit", "-qm", "crew", cwd=other)
        self.assertIn("Removed crew", run(other, str(other / ".crew/crew"), "uninstall"))
        self.git("add", ".", cwd=other)
        self.assertEqual(self.git("diff", "--cached", "--stat", "HEAD~1", cwd=other), "")
        self.assertEqual(self.git("config", "--local", "--get", "core.hooksPath", cwd=other, ok=False), "")
        self.git("commit", "-qm", "without crew", cwd=other, env=AGENT)
        self.assertIn("not installed", run(SOURCE, "./crew", "uninstall", str(other), ok=False))

    def test_uninstall_waits_for_agents_and_keeps_work_that_is_nowhere_else(self):
        self.crew("add", "one")
        ada = self.join("ada")
        self.assertIn("agents are active: ada", self.crew("uninstall", ok=False))
        self.crew("claim", cwd=ada)
        self.crew("release", "not today", cwd=ada)
        self.crew("leave", cwd=ada)
        (ada / "draft.txt").write_text("half\n")
        self.assertIn(f"{ada}: changes that are not committed", self.crew("uninstall", ok=False))
        self.assertTrue((self.root / ".crew/crew").exists() and (self.root / ".githooks/pre-push").exists())
        # A hook of the project's own, with crew's lines in it, is the project's to change.
        (ada / "draft.txt").unlink()
        hook = self.root / ".githooks/pre-push"
        hook.write_text(hook.read_text() + "echo ours\n")
        self.assertIn("Take these lines out of it", self.crew("uninstall", ok=False))
        hook.write_text("#!/bin/sh\necho ours\n")
        run(SOURCE, "./crew", "uninstall", str(self.root))
        self.assertEqual(self.git("worktree", "list", "--porcelain").count("worktree "), 1)
        self.assertFalse((self.root / ".crew").exists() or (self.root / ".githooks/reference-transaction").exists())
        self.assertEqual((hook.read_text(), self.git("config", "core.hooksPath").strip()),
                         ("#!/bin/sh\necho ours\n", ".githooks"))
        self.assertIn("crew/1-one", self.git("branch", "--list", "crew/*"))
        # Install made both of these, so they go too.
        self.assertFalse((self.root / "AGENTS.md").exists() or (self.root / "CLAUDE.md").exists())
        self.git("commit", "-qam", "without crew", env=AGENT)

    def test_upgrade_replaces_what_an_earlier_version_left(self):
        version = run(SOURCE, "./crew", "--version").strip()
        self.assertRegex(version, r"^crew \d+\.\d+\.\d+$")
        self.assertEqual(self.crew("--version").strip(), version)
        hooks = [self.root / ".githooks" / name for name in ("pre-push", "reference-transaction")]
        now = [hook.read_text() for hook in hooks]
        gone = '[ -f "$root/.crew/crew" ] || exit 0\n'
        for hook, text in zip(hooks, now):
            self.assertIn(gone, text)
            hook.write_text(text.replace(gone, ""))
        program = self.root / ".crew/crew"
        program.write_text(program.read_text().replace('VERSION = "', 'VERSION = "0.0.'))
        for stale in ("boards/gone.html", "boards/sounds/gone/ready.mp3", "roles/gone.md"):
            (self.root / ".crew" / stale).parent.mkdir(exist_ok=True)
            (self.root / ".crew" / stale).write_text("old")
        self.assertIn(f"from crew 0.0.{version[5:]} to {version}", run(SOURCE, "./crew", "upgrade", str(self.root)))
        self.assertEqual([hook.read_text() for hook in hooks], now)
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), "")
        # A hook of the project's own has to get crew's new lines by hand, before anything changes.
        hooks[0].write_text(now[0].replace(gone, "") + "echo ours\n")
        program.write_text("old")
        self.assertIn("is not crew's", run(SOURCE, "./crew", "upgrade", str(self.root), ok=False))
        self.assertEqual(program.read_text(), "old")
        hooks[0].write_text(now[0] + "echo ours\n")
        self.assertIn("from a version without a number", run(SOURCE, "./crew", "upgrade", str(self.root)))
        self.assertIn("echo ours", hooks[0].read_text())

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

    def test_boards_leave_the_filter_to_common_js(self):
        """What the filter finds is the same in every design only if no design has a rule of its own."""
        for board in (SOURCE / "boards").glob("*.html"):
            page = board.read_text()
            self.assertEqual(re.findall(r"(?<![.\w])(?:matches|taskText)\b", page), [], board.name)
            self.assertLessEqual({"foundTask", "foundAgent", "foundEvent", "foundNote", "foundOrder", "foundClaim"},
                                 set(re.findall(r"\bfound[A-Z]\w+", page)), board.name)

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
        self.assertEqual([c["kind"] for c in state()["claims"]], ["work", "work"])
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

    def test_the_board_sends_a_page_only_what_changed(self):
        self.crew("add", "one")
        self.crew("add", "two")
        ada = self.join("ada")
        self.crew("claim", cwd=ada)
        self.lead("announce", "Be careful")
        server = subprocess.Popen([str(self.root / ".crew/crew"), "board", "--port", "7496"],
                                  cwd=self.root, env=ENV, stdout=subprocess.PIPE, text=True)
        self.addCleanup(server.stdout.close)
        self.addCleanup(server.wait)
        self.addCleanup(server.terminate)
        url = re.search(r"http://\S+", server.stdout.readline())[0]

        def state(since=None):
            return json.load(urllib.request.urlopen(f"{url}/api/state" + (f"?since={since}" if since else "")))

        def merged(old, answer):
            """What common.js makes of an answer that only has the changes."""
            new = {**old, **{name: value for name, value in answer.items() if name not in ("rows", "gone", "newest_first")}}
            for name, rows in answer["rows"].items():
                by_id = {row["id"]: row for row in old[name] if row["id"] not in answer["gone"][name]}
                by_id.update({row["id"]: row for row in rows})
                new[name] = sorted(by_id.values(), key=lambda row: row["id"], reverse=name in answer["newest_first"])
            return new

        def same(page):
            self.assertEqual({**page, "now": 0}, {**state(), "now": 0})

        first = state()
        self.assertEqual(len(first["tasks"]), 2)
        # Nothing happened, so there is nothing to say but the time.
        quiet = state(first["version"])
        self.assertEqual(quiet, {"version": first["version"], "now": quiet["now"], "rows": {}, "gone": {}, "newest_first": []})

        self.crew("note", "Half done", cwd=ada)
        self.crew("done", "ok", cwd=ada)
        second = state(first["version"])
        self.assertNotEqual(second["version"], first["version"])
        self.assertEqual(sorted(second), ["agents", "gone", "newest_first", "now", "rows", "version"])
        self.assertEqual({name: [row["id"] for row in rows] for name, rows in second["rows"].items()},
                         {"tasks": [1], "claims": [first["claims"][0]["id"]], "events": [6, 7], "notes": [2, 1]})
        self.assertEqual((second["gone"], second["newest_first"]), ({name: [] for name in second["rows"]}, ["notes"]))
        page = merged(first, second)
        same(page)

        # A page that is behind gets everything since its own version, and one that is up to date only the latest.
        self.lead("announce", "Well done")
        self.crew("claim", cwd=ada)
        third = state(second["version"])
        self.assertEqual({name: [row["id"] for row in rows] for name, rows in third["rows"].items()},
                         {"tasks": [2], "claims": [9], "events": [8, 9], "announcements": [2]})
        same(merged(page, third))
        same(merged(first, state(first["version"])))

        # The board only has the latest events, so the older ones go as newer ones come.
        db = sqlite3.connect(self.root / ".crew/live.db")
        db.executemany("INSERT INTO events (at, agent, action) VALUES (1, 'ada', 'x')", [()] * 295)
        db.commit()
        db.close()
        fourth = state(third["version"])
        self.assertEqual((fourth["gone"]["events"], len(fourth["rows"]["events"])), ([1, 2, 3, 4], 295))
        same(merged(merged(page, third), fourth))

        # A page that this server cannot follow gets everything.
        for version in ("1.1-3", "x", fourth["version"].rsplit("-", 1)[0] + "-999"):
            self.assertEqual(len(state(version)["tasks"]), 2)

    def test_the_board_shows_reviews(self):
        self.crew("add", "one")
        self.crew("add", "two")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.assertEqual([agent["role"] for agent in self.board_state()["agents"]], ["helper", "reviewer"])
        for name in ("one", "two"):
            self.crew("claim", cwd=ada)
            self.submit(ada, f"{name}.txt")
        self.crew("review", "1", cwd=lin)
        self.lead("review", "2")
        state = self.board_state()
        self.assertEqual(state["repo"], "https://github.com/owner/project")
        shown = [[task[key] for key in ("state", "owner", "author", "branch", "pr")] for task in state["tasks"]]
        self.assertEqual(shown, [["review", "lin", "ada", "crew/1-one", 34], ["review", "lead", "ada", "crew/2-two", 35]])
        self.assertEqual([(agent["name"], agent["role"]) for agent in state["agents"]],
                         [("ada", "helper"), ("lin", "reviewer"), ("lead", "lead")])
        self.crew("land", "1", cwd=lin)
        self.lead("return", "2", "Too slow")
        self.crew("claim", cwd=ada)
        self.crew("submit", "35", cwd=ada)
        self.lead("review", "2", "--human")
        state = self.board_state()
        self.assertEqual([(claim["task"], claim["agent"], claim["kind"], claim["outcome"]) for claim in state["claims"]], [
            (1, "ada", "work", "submit"), (2, "ada", "work", "submit"), (1, "lin", "review", "land"), (2, "lead", "review", "return"),
            (2, "ada", "work", "submit"), (2, "human", "review", "live")])
        self.assertEqual([(row["agent"], row["reviewer"]) for row in state["landed"]], [("ada", "lin")])
        self.assertEqual([agent["name"] for agent in state["agents"]], ["ada", "lin", "lead"])  # A human is not one of them.
        self.change("INSERT INTO events (at, agent, action, task) VALUES (NOW, 'human', 'land-start', 2)")
        self.assertEqual(self.board_state()["tasks"][1]["state"], "landing")
        for address, repo in (("https://github.com/a/b.c.git", "https://github.com/a/b.c"), ("https://example.com/a/b", None)):
            self.git("remote", "set-url", "origin", address)
            self.assertEqual(self.board_state()["repo"], repo)

    def test_a_fresh_clone_goes_on_with_what_was_in_review(self):
        self.crew("add", "one")
        ada, lin = self.join("ada"), self.join("lin", "--reviewer")
        self.crew("claim", cwd=ada)
        number = self.submit(ada)
        self.crew("review", "1", cwd=lin)
        self.crew("snapshot")
        self.push_main("save the database")
        clone = self.root.parent / "clone"
        self.git("clone", "-q", "git@github.com:owner/project.git", str(clone))
        self.crew("init", cwd=clone)
        self.assertIn(f"#1 one [waiting for a reviewer, PR {number}]", self.crew("tree", cwd=clone))
        self.crew("join", "kay", "--reviewer", cwd=clone)
        self.crew("review", "1", cwd=clone / ".crew/worktrees/kay")
        self.crew("return", "1", "Not yet", cwd=clone / ".crew/worktrees/kay")
        self.crew("join", "alan", cwd=clone)
        self.assertIn("Branch: crew/1-one.", self.crew("claim", cwd=clone / ".crew/worktrees/alan"))
        self.assertTrue((clone / ".crew/worktrees/alan/feature.txt").exists())


if __name__ == "__main__":
    sys.exit(unittest.main())
