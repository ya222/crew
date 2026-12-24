#!/usr/bin/env python3
"""The team's run that the live demo plays: a lead, 12 helpers and 3 reviewers, one release, about four hours.

    python3 tools/demo.py > replay.json     the whole run, as small steps from an empty board
    python3 tools/demo.py --at 1:32:10      exactly what the board shows 1 h 32 min 10 s in
    python3 tools/demo.py --moments         the key moments and when they happen

The script below decides what each agent does and how long it takes. Everything else is crew itself:
every action runs the real command in a real Git repository, with the clock under control, and the
output comes from crew's own board_state. So a task is claimed, expires, waits, is returned or lands
here only if crew's rules say so. Only GitHub is not real: tools/fake_github stands in for it. The
same script always gives the same run, down to the commit hashes.

To get the state at any moment of the run:
- From Python, call states([SECONDS, ...]), which plays the run and asks crew at each of those times.
- In the browser, see the notes at the top of REPLAY_JS in build_demo.py.

Times are seconds from the start of the run. START is the epoch time of second 0, 09:00 UTC. The
site moves it so that the run starts at 09:00 wherever the visitor is.
"""

import argparse
import contextlib
import heapq
import importlib.util
import io
import itertools
import json
import math
import os
import pty
import random
import subprocess
import sys
import tempfile
import threading
import time
import types
from importlib.machinery import SourceFileLoader
from pathlib import Path

START = 1796720400  # Tuesday 8 December 2026, 09:00 UTC
PROJECT = "shop"
REPO = f"example/{PROJECT}"  # Only exists in tools/fake_github, so the board gets no address to link to.
FAKE_GITHUB = Path(__file__).resolve().parent / "fake_github"
FIRST_PR = 212  # The project is older than this run. Higher than every task, so nobody takes one for the other.
CHECK = "! grep -rq FAILS src"  # A task fails its check here by really committing a file that says so.
TIGHT = ("Index invoices by customer", "Rebuild a shard without downtime", "Write one entry per change", "Load test at twice the peak")
PACE = 1.1  # Stretches or shrinks the time that all work takes.
LIVELY = "1:30:30"  # Where the demo opens.

# The plan. Each task is (title, body, titles it comes after), and the lists under it are its subtasks.
PLAN = [
    ("Billing", "Customers can be invoiced, charged and refunded without help from support.", (), [
        ("Number invoices without gaps",
         "One sequence per legal entity. Two invoices created at once must not share a number.", ()),
        ("Prorate plan changes mid-cycle", "Both directions, upgrade and downgrade. Amounts are in cents.", ()),
        ("Verify webhook signatures", "Reject anything unsigned or older than five minutes.", ()),
        ("Retry failed charges", "A customer whose card fails once should not lose access the same day.", ()),
        ("Round tax per region", "Totals must match the tax tables in fixtures/tax to the cent.", ()),
        ("Issue credit notes", "A credit note refers to its invoice and uses the same numbering.",
         ("Number invoices without gaps",))]),
    ("Search", "Shoppers find the right product in the first five results.", (), [
        ("Highlight matches in results", "Mark the matched words in titles, including inside compounds.", ()),
        ("Tokenize mixed-language titles", "Titles mix Japanese, German and English, often in one line.", ()),
        ("Reindex only what changed", "A price change should be searchable within ten seconds.", ()),
        ("Forgive typos in short words", "One edit for four letters or more. Never for product codes.",
         ("Tokenize mixed-language titles",)),
        ("Read ranking weights from config", "Merchandising changes them weekly. No deploy needed.", ())]),
    ("Accounts", "People control their own sign-in, sessions and data.", (), [
        ("Confirm an email change from both addresses", "The old address can cancel it for 24 hours.", ()),
        ("List and revoke sessions", "Show device, place and last use. Revoking works within a minute.", ()),
        ("Two-factor sign-in", "Authenticator apps only. Text messages are out of scope.", ()),
        ("Export my data", "One archive with orders, addresses and messages, ready within an hour.", ())]),
    ("Catalog import", "A merchant can load 200,000 products from a file and trust the result.", (), [
        ("Stream rows from disk", "Memory stays under 200 MB for a 2 GB file.", ()),
        ("Map columns to product fields", "Guess from the header, let the merchant correct it, remember it.", ()),
        ("Report bad rows by line number", "Import the good rows. List the bad ones with a reason each.", ()),
        ("Resume an import after a crash", "Never import a row twice, never skip one.", ("Stream rows from disk",)),
        ("Skip duplicates by external id", "The last row wins. Report how many were skipped.", ())]),
    ("Admin console", "Support can solve a customer's problem without asking an engineer.", (), [
        ("Audit trail", "Every change made in the console, who made it and when.", ()),
        ("Refund orders in bulk", "Up to 500 orders, with a preview of the total first.",
         ("Issue credit notes",)),
        ("Edit feature flags", "Per customer or for a share of traffic.", ()),
        ("Show a banner while impersonating", "On every page, with a way out.", ("List and revoke sessions",))]),
    ("Release candidate", "Everything we would check by hand before a big day, checked before we ship.",
     ("Billing", "Search", "Accounts", "Catalog import", "Admin console"), [
        ("Check out end to end", "In a real browser against the test payment provider.", ()),
        ("Load test at twice the peak", "The peak was 1,400 requests a second. Hold 2,800 for ten minutes.", ()),
        ("Rehearse the database migration", "On a copy of production, with timings.", ()),
        ("Roll back and forward again", "Old code must run against the new schema.", ()),
        ("Write the release notes", "One page. What changed for shoppers, merchants and support.", ())]),
    ("Ship 2.0", "Tag it, publish it, and tell people.", ("Release candidate",), []),
]
LATER = ("Polish", "Work that needs none of the open branches, for everyone who is waiting.", (), [
    ("Pass with keyboard and screen reader", "Checkout, account and search.", ()),
    ("Try every page on a slow phone", "Usable within three seconds on a mid-range phone.", ()),
    ("Write the upgrade guide", "For merchants who host it themselves.", ())])
ASSIGN = [("Billing", "ada grace edsger"), ("Search", "alan margaret"), ("Accounts", "barbara radia hedy"),
          ("Catalog import", "donald ken linus"), ("Admin console", "dennis")]
TEAM = "ada grace alan edsger barbara donald radia ken margaret dennis hedy linus".split()
REVIEWERS = "katherine niklaus frances".split()  # The lead starts each one when a task waits and the others are busy.

# What wakes someone who has nothing to do, by role.
NEWS = {"helper": {"land", "done", "split", "release", "requeue", "after", "add", "resume", "return"}, "reviewer": {"submit", "release"}}
NEWS["lead"] = NEWS["helper"] | NEWS["reviewer"]


def task(minutes, summary, notes=(), split=(), think=6, code=True, by=None, asks=None, **story):
    """How one task goes. Notes are (share of the way through, text). A split task is first read for
    `think` minutes and split. Its minutes are then for the wrap-up, once its subtasks are done. What else
    can happen: `by` is who reviews it, if not a reviewer; `asks` is what its author tells the reviewer; and
    `returned` is (minutes to fix it, the reason, what the author says when it is fixed)."""
    return types.SimpleNamespace(minutes=minutes, summary=summary, notes=notes, split=split, think=think,
                                 code=code, by=by, asks=asks, story=story)


WORK = {
    # Billing
    "Number invoices without gaps": task(31, "Invoice numbers come from a locked sequence per legal entity", [
        (.4, "SELECT max(number) + 1 races under load. I lock a row in invoice_sequences instead."),
        (.8, "Credit notes can call next_number() as it is. It takes the document type.")], by="lead"),
    "Prorate plan changes mid-cycle": task(9, "Plan changes show the credit and the charge as one amount", split=[
        "Credit the unused days", "Charge the rest of the cycle"]),
    "Credit the unused days": task(24, "Unused days are credited by the second, rounded once", [
        (.5, "Cycles that start on the 31st end on the last day of a short month. Use cycle_end(), not +30 days.")]),
    "Charge the rest of the cycle": task(27, "Upgrades charge the difference for the rest of the cycle"),
    "Verify webhook signatures": task(22, "Webhooks without a valid, recent signature get a 401", [
        (.5, "The provider signs the raw body. Our middleware parses JSON first, so I read the bytes before it does.")],
        returned=(6, "A signature dated in the future passes. verify() only looks for ones that are too old. Refuse"
                     " anything more than five minutes ahead too, with a test.",
                  "Refuses both now, with a test for each side of the five minutes.")),
    "Retry failed charges": task(10, "Failed charges retry four times over two weeks", split=[
        "Space the retries over two weeks", "Stop after a hard decline", "Warn the customer before the last try"]),
    "Space the retries over two weeks": task(29, "Retries on days 1, 3, 7 and 14, at the hour of the first charge"),
    "Stop after a hard decline": task(21, "Stolen and closed cards are never retried", [
        (.6, "The provider answers 200 with an error in the body. Check the payload, not the status.")]),
    "Warn the customer before the last try": task(18, "An email goes out two days before the last retry", [
        (.4, "The email template on {stopped}'s branch was good, so I reviewed and copied it. The mailer is unchanged.")],
        stopped=(11, "Rewriting the mailer, which is outside its task", 27)),
    "Round tax per region": task(28, "Tax rounds per line or per total, as each region requires", [
        (.55, "Some regions round every line, others only the total. That is now a column in the tax table."),
    ], fails=True, returned=(8, "The check fails on main: three regions round half to even. Correct them in the tax table, not in"
                                " the test.", "The table is right now, and the test is as it was.")),
    "Issue credit notes": task(26, "Credit notes refer to their invoice and share its sequence", [
        (.5, "A credit note can cover part of an invoice. Bulk refunds should call credit(lines=...).")]),
    "Billing": task(8, "Billing works end to end: invoice, charge, retry, refund"),
    "Index invoices by customer": task(14, "The invoice list loads in 40 ms for the largest customer"),

    # Search
    "Tokenize mixed-language titles": task(37, "Titles are split with the ICU word breaker", [
        (.3, "Splitting on spaces keeps a Japanese title as one word, so nothing matches. Moving to ICU."),
        (.75, "Offsets are in code points, not bytes. Highlighting needs this.")], by="lead",
        asks="Please look closely at the offsets. Highlighting builds on them."),
    "Reindex only what changed": task(6, "A price change is searchable in four seconds", split=[
        "Record changes in an outbox", "Apply the outbox in order", "Rebuild a shard without downtime"]),
    "Record changes in an outbox": task(22, "Product writes and their outbox rows commit together"),
    "Apply the outbox in order": task(30, "The indexer applies changes in order and survives a restart", [
        (.6, "Two workers can take the same batch. FOR UPDATE SKIP LOCKED fixes it.")]),
    "Rebuild a shard without downtime": task(5, "Shards rebuild in the background", split=[
        "Copy the shard in the background", "Switch readers to the new copy"], think=8),
    "Copy the shard in the background": task(22, "A shard copies at a tenth of the disk's speed"),
    "Switch readers to the new copy": task(16, "Readers move to the new shard between two queries", [
        (.5, "Old readers hold the file open for up to a minute. Delete it on the next run, not right away.")]),
    "Read ranking weights from config": task(23, "Ranking weights reload without a restart", [
        (.7, "A missing weight now stops the reload with its name. It used to count as zero.")]),
    "Forgive typos in short words": task(29, "One typo is forgiven from four letters up, never in product codes"),
    "Highlight matches in results": task(25, "Matches are marked, also inside compound words",
        needs=(7, "Tokenize mixed-language titles",
               "This needs the tokenizer's offsets, so it now comes after that task. Nothing written yet.")),
    "Search": task(8, "Search passes the 300 relevance examples"),
    "Leave out products that are sold out": task(17, "Sold-out products go to the end, as merchandising asked"),

    # Accounts
    "Confirm an email change from both addresses": task(33, "An email change needs both addresses and can be cancelled", [
        (.6, "Links in email are opened by virus scanners. The confirm page needs a button, not just the visit.")]),
    "List and revoke sessions": task(35, "Sessions can be seen and revoked, and end within a minute", [
        (.4, "Tokens were checked only at sign-in. They are now checked against the session table, cached for 30 s.")]),
    "Two-factor sign-in": task(7, "Two-factor sign-in works with authenticator apps", split=[
        "Recovery codes", "Enrol with a QR code", "Remember this device for 30 days"]),
    "Enrol with a QR code": task(30, "Enrolment shows a QR code and asks for one code to finish", [
        (.5, "Phones drift by up to 40 seconds. We accept the code before and after the current one.")]),
    "Recovery codes": task(5, "Ten recovery codes, each good for one sign-in", split=[
        "Generate and hash ten codes", "Spend a code once"], think=9),
    "Generate and hash ten codes": task(20, "Codes are shown once and stored as hashes"),
    "Spend a code once": task(4, "A spent code is refused, even in two tabs at once", split=[
        "Refuse a code that is spent", "Tell the owner when a code is used"], think=10),
    "Refuse a code that is spent": task(18, "Spending a code is one atomic update", [
        (.5, "Two tabs could spend the same code. The UPDATE now says WHERE used_at IS NULL, and I check the row count.")],
        by="lead", asks="The test runs two sign-ins at once. Please check that it really overlaps them."),
    "Tell the owner when a code is used": task(15, "An email goes out when a recovery code is used"),
    "Remember this device for 30 days": task(22, "Trusted devices skip the second step for 30 days", returned=(
        7, "Changing the password does not forget the trusted devices, so a thief stays signed in. Clear them in"
           " change_password(), and test it.", "change_password() clears them now, and the test covers it.")),
    "Export my data": task(34, "People can download their orders, addresses and messages", [
        (.5, "Large accounts took minutes to collect. The archive is now written in parts as the rows arrive.")]),
    "Accounts": task(8, "Sign-in, sessions and export pass on every supported browser"),
    "Stop the session tests from sleeping": task(13, "Session tests use a fake clock and take 2 s instead of 90 s"),

    # Catalog import
    "Stream rows from disk": task(26, "A 2 GB file imports in 140 MB of memory", [
        (.6, "Quoted fields can contain line breaks, so one row is not always one line. The reader yields both numbers.")]),
    "Map columns to product fields": task(32, "Columns are guessed from the header and remembered per merchant"),
    "Report bad rows by line number": task(24, "Bad rows are listed with line number and reason", [
        (.5, "Excel writes a byte order mark, so the first column never matched. The reader now strips it.")], returned=(
        5, "After a field with a line break, the line numbers are too low. Use the number that the reader yields, not a"
           " count of rows.", "Uses the reader's number now. The test file has a field over three lines.")),
    "Resume an import after a crash": task(33, "An import continues from its last committed batch", [
        (.5, "Checkpoints commit in the same transaction as the rows. A crash in between is no longer possible.")]),
    "Skip duplicates by external id": task(27, "Duplicates are skipped by external id, last row wins", [
        (.6, "The fixture has duplicate ids in different letter case. Confirmed with the merchant docs: ids are case-sensitive.")],
        silent=(6, 61, "My session died during #{id}. The task has moved on, so I am taking the next one.")),
    "Accept files with semicolons": task(16, "The separator is detected from the first 20 lines"),
    "Catalog import": task(9, "200,000 products import in under six minutes"),

    # Admin console
    "Audit trail": task(6, "Every change in the console is recorded and can be searched", split=[
        "Write one entry per change", "Filter by person and date"]),
    "Write one entry per change": task(28, "Changes and their audit entries commit together"),
    "Filter by person and date": task(22, "The audit trail filters by person, date and record"),
    "Refund orders in bulk": task(30, "Up to 500 orders are refunded after a preview", [
        (.5, "The provider allows 25 refunds a second. The job slows down to 20 and shows its progress.")],
        by="person", asks="Safe to run twice: each refund has a key of its own, so the provider ignores repeats."),
    "Edit feature flags": task(29, "Flags can be set per customer or for a share of traffic", [
        (.4, "Flags are cached for 10 seconds, so the page says that a change takes a moment.")],
        gives_back=(11, "Needs a decision: may support change a flag in production?",
                    "Yes, support may change flags, but only per customer. A share of traffic needs an engineer.")),
    "Show a banner while impersonating": task(19, "A banner names the customer and ends the session"),
    "Admin console": task(8, "Support can refund, look up and sign in as a customer"),

    # Release
    "Check out end to end": task(4, "Checkout passes in three browsers", split=[
        "Pay with a saved card", "Pay with a card that fails once", "Refund part of an order"], think=5),
    "Pay with a saved card": task(17, "Paying with a saved card takes two clicks"),
    "Pay with a card that fails once": task(19, "A failed card can be replaced without losing the cart", [
        (.5, "Going back from the bank's page emptied the cart. Fixed in cart/session, with a test.")]),
    "Refund part of an order": task(15, "Partial refunds show on the invoice and in the console"),
    "Load test at twice the peak": task(28, "Holds 2,800 requests a second at a p95 of 180 ms", [
        (.45, "At 2,300 a second we ran out of database connections. Pool size is now 40 per node."),
        (.85, "2,800 a second for ten minutes. p95 is 180 ms and no errors.")]),
    "Rehearse the database migration": task(25, "The migration takes 3 min 20 s on a copy of production", [
        (.6, "The new index locked the orders table. Built with CONCURRENTLY it takes longer and blocks nothing.")],
        touches="docs-index", conflicts=(3, "Both tasks added a line to the docs index. I kept both.")),
    "Roll back and forward again": task(23, "Old and new code both run on the new schema"),
    "Pass with keyboard and screen reader": task(26, "Checkout, account and search work without a mouse", [
        (.5, "The two-factor field did not announce its error. It is now linked to the field.")]),
    "Try every page on a slow phone": task(24, "No change needed: every page is usable within 2.6 s", code=False),
    "Write the upgrade guide": task(19, "Upgrade guide for merchants who host it themselves"),
    "Polish": task(4, "Keyboard, slow phones and the upgrade guide are covered"),
    "Write the release notes": task(15, "Release notes for shoppers, merchants and support", touches="docs-index"),
    "Release candidate": task(5, "Every release check passes on main", [
        (.6, "All five checks pass on the same commit. Nothing is left open.")], by="lead"),
    "Ship 2.0": task(4, "Storefront 2.0"),
}


def load_program(path):
    """A program as a module. It has no .py ending, so it needs an explicit loader."""
    loader = SourceFileLoader(f"{path.name}_program", str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    # Loading a module normally leaves a compiled copy beside it. These are programs, so do not.
    before, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = before
    return module


def seconds(text):
    """Turns 1:32:10, 1:32 (hours and minutes) or a number of seconds into seconds."""
    parts = [int(part) for part in str(text).split(":")]
    return parts[0] if len(parts) == 1 else sum(n * unit for n, unit in zip(parts, (3600, 60, 1)))


class Landing(threading.Thread):
    """One `crew land`, which waits in the middle of its check so that others can act meanwhile."""

    def __init__(self, team, *command):
        super().__init__(daemon=True)
        self.team, self.command, self.error = team, command, None
        self.paused, self.go_on = threading.Event(), threading.Event()

    def run(self):
        try:
            self.team.command(*self.command)
        except BaseException as error:  # Raised again on the main thread, by step().
            self.error = error
        self.paused.set()

    def wait_for_check(self):
        self.paused.set()
        self.go_on.wait()

    def step(self):
        """Runs until the check starts or the landing is over. Only one thread ever runs at a time."""
        self.paused.clear()
        self.team.date_commits()
        self.go_on.set() if self.ident else self.start()
        self.paused.wait()
        if self.error:
            self.join()
            raise self.error


class Run:
    """Plays the script. Agents are generators that yield how many seconds until they act again."""

    def __init__(self, folder, probes=()):
        self.crew, self.root, self.github = load_program(FAKE_GITHUB.parents[1] / "crew"), Path(folder) / PROJECT, Path(folder) / "github"
        self.random = random.Random(12)
        self.now, self.order, self.queue, self.waiting = 0, itertools.count(), [], {}
        self.steps, self.moments, self.landing, self.ids, self.begun, self.returned = [], [], None, {}, set(), set()
        self.probes, self.answers = sorted(probes), {}
        self.board = self.stopped = None
        self.fake_the_world()

    # What crew sees of the world

    def fake_the_world(self):
        program = load_program(FAKE_GITHUB / "gh")

        def gh(command, cwd):
            """Runs the stand-in for gh right here, because starting it hundreds of times takes a minute."""
            output, before = io.StringIO(), (os.getcwd(), sys.argv)
            os.chdir(cwd)
            sys.argv = command
            try:
                with contextlib.redirect_stdout(output):
                    program.main()
            except program.Refused as refusal:
                return subprocess.CompletedProcess(command, 1, output.getvalue(), str(refusal))
            finally:
                os.chdir(before[0])
                sys.argv = before[1]
            return subprocess.CompletedProcess(command, 0, output.getvalue(), "")

        def run(command, **options):
            if options.get("shell"):
                self.landing.wait_for_check()
            return gh(command, options["cwd"]) if command[0] == "gh" else subprocess.run(command, **options)

        def write_program(folder):
            # Agents' worktrees must hold crew, but its text would change every hash with each edit to it.
            (folder / "crew").write_text("")

        write_snapshot = self.crew.write_snapshot

        def write_same_snapshot(db, path):
            write_snapshot(db, path)
            data = bytearray(path.read_bytes())
            data[96:100] = bytes(4)  # The version of SQLite that wrote the file. Nothing reads it.
            path.write_bytes(data)

        open_db = self.crew.open_db

        def open_without_waiting(path, mode="rw"):
            db = open_db(path, mode)
            db.execute("PRAGMA synchronous = OFF")
            return db

        self.crew.open_db = open_without_waiting
        self.crew.time = types.SimpleNamespace(time=lambda: START + self.now, strftime=time.strftime, localtime=time.localtime)
        self.crew.subprocess = types.SimpleNamespace(run=run)
        self.crew.copy_program = write_program
        self.crew.write_snapshot = write_same_snapshot
        # During a landing, crew notes a sign of life every 20 seconds of real time, which has no meaning here.
        self.crew.show_life = lambda crew: contextlib.nullcontext()

    def command(self, who, *words):
        """Runs one crew command the way an agent does, from its own worktree."""
        lead = who in ("lead", "person")
        os.chdir(self.root if lead else self.root / ".crew/worktrees" / who)
        os.environ.pop("CLAUDECODE", None)
        if who != "person":
            os.environ["CLAUDECODE"] = "1"
        self.date_commits()
        crew, args = self.crew.Crew(), self.crew.parse([str(word) for word in words])
        args.function(crew, args)
        return crew

    def git(self, cwd, *args):
        self.date_commits()
        return self.crew.git(cwd, *args)

    def date_commits(self):
        os.environ["GIT_AUTHOR_DATE"] = os.environ["GIT_COMMITTER_DATE"] = f"{START + self.now} +0000"

    def set_up(self):
        # From here on, `gh` and `ssh` are the ones in tools/fake_github.
        os.environ.update(PATH=f"{FAKE_GITHUB}{os.pathsep}{os.environ['PATH']}", FAKE_GITHUB=str(self.github))
        there = self.github / f"{REPO}.git"
        there.mkdir(parents=True)
        there.with_suffix(".json").write_text(json.dumps({FIRST_PR - 1: {"branch": "earlier", "state": "MERGED"}}))
        self.git(there, "init", "-q", "--bare", "-b", "main")
        (self.root / "src").mkdir(parents=True)
        (self.root / "src/docs-index").write_text("start\n")
        self.git(self.root, "init", "-q", "-b", "main")
        os.chdir(self.root)
        self.crew.cmd_install(self.crew.parse(["install", str(self.root), "--check", CHECK]))
        self.git(self.root, "add", ".")
        self.git(self.root, "commit", "-qm", "Start")
        # For speed: the hooks only stop commands that bypass crew, which nothing here does, and there is no need
        # to wait for the disk or to tidy up, because all of this is deleted at the end.
        self.git(self.root, "config", "core.hooksPath", "/dev/null")
        for repo in (self.root, there):
            self.git(repo, "config", "core.fsync", "none")
            self.git(repo, "config", "maintenance.auto", "false")
        self.git(there, "config", "receive.autogc", "false")
        self.git(self.root, "remote", "add", "origin", f"git@github.com:{REPO}.git")
        self.git(self.root, "push", "-q", "-u", "origin", "main")
        self.board = self.crew.Crew()

    # The clock

    def play(self):
        self.set_up()
        self.start(self.lead())
        self.record()
        while self.queue:
            at, _, actor, news = heapq.heappop(self.queue)
            if news and actor not in self.waiting:
                continue  # News came first.
            self.waiting.pop(actor, None)
            self.pass_time(at)
            self.now = at
            version, last = self.version(), self.last_event()
            self.act(actor)
            if self.version() == version:
                continue  # The agent only looked.
            changes = [row["action"] for row in self.board.db.execute(
                "SELECT action FROM events WHERE id > ?", (last,))]
            for waiting, (who, _) in list(self.waiting.items()):
                if NEWS[who] & set(changes):
                    self.schedule(waiting, 2 if who == "lead" else self.random.randint(15, 140))
                    del self.waiting[waiting]
            self.record()
        self.pass_time(self.now + 1)
        return self

    def version(self):
        """A number that differs whenever a command has changed the database."""
        return self.board.db.execute("PRAGMA data_version").fetchone()[0]

    def last_event(self):
        return self.board.db.execute("SELECT MAX(id) FROM events").fetchone()[0] or 0

    def start(self, actor, delay=0):
        self.schedule(actor, delay)

    def schedule(self, actor, delay, news=False):
        heapq.heappush(self.queue, (self.now + round(delay), next(self.order), actor, news))

    def act(self, actor):
        wait = next(actor, None)
        if isinstance(wait, tuple):  # Wait for news that matters to this role, but not for longer than this.
            self.waiting[actor] = wait
            self.schedule(actor, wait[1], news=True)
        elif wait is not None:
            self.schedule(actor, wait)

    def pass_time(self, until):
        """Goes to `until`, stopping where a claim expires, because that changes the board by itself."""
        stops = {row["lease_until"] - START for row in self.board.db.execute(
            "SELECT lease_until FROM subtasks WHERE state = 'claimed'")}
        for at in sorted(at for at in stops if self.now < at <= until):
            self.answer(at - 1)
            self.now = at
            self.record()
        self.answer(until - 1)

    def answer(self, last):
        """Asks crew at each requested time up to `last`, when everything up to then has happened."""
        while self.probes and self.probes[0] <= last:
            self.now = self.probes.pop(0)
            events = self.board.db.execute("SELECT DISTINCT agent, task FROM events").fetchall()
            self.answers[self.now] = {"state": self.look(), "history": {
                f"{kind}={value}": self.crew.board_history(self.board, {kind: value})
                for kind in ("agent", "task") for value in sorted({row[kind] for row in events} - {None})}}

    def record(self):
        self.steps.append((self.now, self.look()))

    def look(self):
        """What the board shows now. The project is not on GitHub, so its address would lead nowhere."""
        return {**self.crew.board_state(self.board), "repo": None}

    def moment(self, name, about):
        """Marks a key moment, once."""
        if name not in [moment["name"] for moment in self.moments]:
            self.moments.append({"at": self.now, "name": name, "about": about})

    # The people in the story

    def around(self, minutes):
        """That many minutes, give or take a tenth, because nothing takes exactly 30 minutes."""
        return minutes * 60 * PACE * self.random.uniform(.9, 1.1)

    def allowed(self, title):
        """The minutes that the lead allows for a task: what it takes and time to land, in quarters of an hour."""
        longest = max(WORK[name].minutes for name in (title, *WORK[title].split) if name in WORK) if title in WORK else 15
        return max(15, math.ceil((longest * PACE * 1.1 + 16) / 15) * 15 - (30 if title in TIGHT else 0))

    def add(self, who, title, body="", parent=None, after=()):
        self.command(who, "add", title, "--body", body, "--minutes", self.allowed(title), *(["--parent", self.ids[parent]] if parent else []),
                     *(["--after", *(self.ids[name] for name in after)] if after else []))
        self.remember()

    def add_area(self, title, body, after, children):
        self.add("lead", title, body, None, after)
        yield self.random.randint(5, 9)
        for name, text, needs in children:
            self.add("lead", name, text, title, needs)
            yield self.random.randint(2, 5)

    def remember(self):
        for row in self.board.db.execute("SELECT id, title FROM subtasks"):
            self.ids[row["title"]] = row["id"]

    def is_done(self, title):
        return self.board.db.execute("SELECT state FROM subtasks WHERE title = ?", (title,)).fetchone()["state"] == "done"

    def lead(self):
        yield 20
        for area in PLAN:
            yield from self.add_area(*area)
        yield 25
        self.command("lead", "announce", "The goal is Storefront 2.0 today. Billing and Accounts are the critical path."
                     " Do not change the public API without a note first.")
        self.moment("The plan", "The lead has written the plan and tells the team what matters most.")
        yield 10
        for i, name in enumerate(TEAM):
            self.command("lead", "join", name)
            self.start(self.helper(name), 95 - i * 2 + self.random.randint(0, 50))
            yield self.random.randint(4, 8)
        self.start(self.lead_reviews())
        self.start(self.start_reviewers())
        yield 6
        for title, names in ASSIGN:
            self.command("lead", "assign", self.ids[title], *names.split())
            yield 3
        while not {"Two-factor sign-in", "Reindex only what changed"} <= self.begun:
            yield ("lead", 60)
        yield 5
        self.command("lead", "assign", self.ids["Two-factor sign-in"], "radia")
        self.command("lead", "assign", self.ids["Reindex only what changed"], "margaret", "alan")
        while "Recovery codes" not in self.begun or not self.board.db.execute(
                "SELECT 1 FROM subtasks WHERE parent = ?", (self.ids["Recovery codes"],)).fetchone():
            yield ("lead", 60)
        yield 5
        self.command("lead", "assign", self.ids["Recovery codes"], "radia", "hedy")
        self.command("lead", "announce", "Recovery codes and reindexing have the most steps left."
                     " hedy and radia stay on the first, alan and margaret on the second.")
        while not self.is_done("Number invoices without gaps"):
            yield ("lead", 300)
        self.add("lead", "Leave out products that are sold out", "Merchandising asked for this today.", "Search")
        while not self.is_done("Issue credit notes"):
            yield ("lead", 300)
        yield 60
        self.command("lead", "announce", "Credit notes are on main. If your area has nothing ready, claim with --any.")
        while sum(who == "helper" for who, _ in self.waiting.values()) < 3 or not self.stopped:
            yield ("lead", 60)
        for _ in self.add_area(*LATER):
            pass  # All at once, or someone who is waiting claims the area before its subtasks are there.
        areas = [title for title, _, _, children in PLAN if children and title != "Release candidate"] + ["Polish"]
        self.command("lead", "after", self.ids["Release candidate"], *(self.ids[title] for title in areas))
        self.command("lead", "announce", "Three of you are waiting for others, so I added Polish. It needs none of the open"
                     " branches. The release now waits for it too.")
        while not all(self.is_done(title) for title in areas):
            yield ("lead", 300)
        self.moment("The release opens", "Every area is on main, so all the release checks become ready at once.")
        yield 5
        self.command("lead", "announce", "Every area is on main. Everyone on the release checks now. No new features.")
        for name in TEAM:
            self.command("lead", "assign", self.ids["Release candidate"], name)
        while not self.is_done("Ship 2.0"):
            yield ("lead", 300)
        self.moment("Everything landed", "The last task is on main. Every task is done.")
        yield 25
        self.command("lead", "announce", "Storefront 2.0 is out. Every task is on main. Thank you, everyone.")

    def helper(self, name):
        seen = 0
        while not self.is_done("Ship 2.0"):
            if self.now - seen < 240 and not self.board.db.execute(
                    f"SELECT 1 FROM subtasks t WHERE {self.crew.READY}", {"now": START + self.now}).fetchone():
                yield ("helper", 280)  # Nothing to claim. Crew still hears from it every few minutes.
                continue
            seen = self.now
            try:
                crew = self.command(name, "claim", *(["--any"] if self.idle_area(name) else []))
            except self.crew.CrewError as error:
                if "no task is ready" not in str(error):
                    raise
                yield ("helper", 280)
                continue
            held = crew.held()
            if held["title"] in self.returned:
                yield from self.fix(name, held, crew.here)
            else:
                yield from self.work(name, held["id"], held["title"], crew.here)
            yield self.random.randint(15, 80)

    def lead_reviews(self):
        """The lead's other half: a few central reviews, one that it asks a person for, and some when they pile up."""
        asked = None
        while not self.is_done("Ship 2.0"):
            if asked and self.now >= asked[1]:
                yield from self.land("lead", asked[0])
                asked = None
            elif task := self.to_review("lead"):
                yield self.random.randint(20, 50)
                yield from self.review("lead", task)
            elif task := not asked and self.to_review(more_than=3):
                yield from self.review("lead", task)
            elif task := self.to_review("person"):
                yield 25
                self.command("lead", "review", task["id"], "--person")
                self.moment("A person reviews", "This task moves money, so the lead asks a person to review it.")
                asked = task, self.now + 10 * 60
            else:
                yield ("lead", 60)

    def start_reviewers(self):
        """The lead starts a reviewer when a task waits for one and all the others are busy."""
        for name in REVIEWERS:
            while not self.to_review() or any(who == "reviewer" for who, _ in self.waiting.values()):
                yield ("lead", 60)
            yield self.random.randint(10, 30)
            self.command("lead", "join", name, "--reviewer")
            self.start(self.reviewer(name), self.random.randint(50, 80))
            yield 120

    def reviewer(self, name):
        seen = self.now
        while not self.is_done("Ship 2.0"):
            if task := self.to_review():
                yield from self.review(name, task)
                seen = self.now
                yield self.random.randint(10, 40)
                continue
            if self.now - seen >= 240:
                self.command(name, "status")
                seen = self.now
            yield ("reviewer", 280)

    def to_review(self, by=None, more_than=0):
        """The task that has waited longest for this reviewer: the lead, a person, or anyone who joined as a reviewer.
        With `more_than`, only if more than that many wait."""
        waiting = self.board.db.execute("SELECT s.* FROM subtasks s WHERE state = 'review' AND owner IS NULL ORDER BY"
                                        " (SELECT MAX(id) FROM events WHERE task = s.id AND action = 'submit')")
        waiting = [task for task in waiting.fetchall() if WORK[task["title"]].by == by]
        return waiting[0] if len(waiting) > more_than else None

    def review(self, who, task):
        number, title, plan, again = task["id"], task["title"], WORK[task["title"]], task["title"] in self.returned
        self.command(who, "review", number)
        self.moment("First review", f"A task is ready, so {who} reviews its pull request. {task['author']}, who wrote it, goes on"
                                    " with another task.")
        length = 60 * (4 if again else min(8.5, max(3.5, plan.minutes / 4))) * self.random.uniform(.85, 1.1)
        yield length / 2
        self.command(who, "show", number)
        yield length / 2
        if "returned" in plan.story and not again:
            if "fails" in plan.story:
                yield from self.land(who, task, fails="check failed")
                self.moment("A check fails", "The check fails, so nothing reaches main. The task goes back with the reason.")
                yield 40
            self.returned.add(title)
            self.command(who, "return", number, plan.story["returned"][1])
            self.moment("A task is returned", f"{who} found a mistake. The task goes back to be fixed, on the same branch.")
            return
        if "conflicts" in plan.story:
            minutes, note = plan.story["conflicts"]
            yield from self.land(who, task, fails="does not merge cleanly")
            self.moment("A conflict", "Two tasks changed the same line. Main stays as it was until the reviewer resolves it.")
            yield 60 * minutes
            desk = self.root / ".crew/worktrees" / who
            with contextlib.suppress(self.crew.CrewError):  # Landing proved that this merge conflicts.
                self.git(desk, "merge", "-q", "--no-ff", "origin/main")
            self.commit(desk, plan.story["touches"], "both\n", "Merge main")
            self.git(desk, "push", "-q", "origin", "HEAD")
            self.command(who, "note", note)
            yield 20
        yield from self.land(who, task)

    def idle_area(self, name):
        """Whether nothing is ready in the agent's own area, so that it should look everywhere."""
        return not self.board.db.execute(f"""WITH RECURSIVE tree(id) AS (
            SELECT task FROM assign WHERE agent = :agent UNION SELECT s.id FROM subtasks s JOIN tree ON s.parent = tree.id)
            SELECT 1 FROM subtasks t JOIN tree ON tree.id = t.id WHERE {self.crew.READY}""",
            {"agent": name, "now": START + self.now}).fetchone()

    def work(self, name, number, title, here):
        plan, first = WORK[title], title not in self.begun
        self.begun.add(title)
        story = plan.story if first else {}
        if plan.split and first:
            yield self.around(plan.think)
            self.command(name, "split", *plan.split)
            self.remember()
            if title == "Two-factor sign-in":
                self.moment("Two-factor splits", "A task is too big for one go, so its agent splits it in three. Parts of it split again later.")
            return
        if "needs" in story:
            minutes, other, why = story["needs"]
            yield self.around(minutes)
            self.command(name, "note", why)
            yield 12
            self.command(name, "after", number, self.ids[other])
            return
        if "gives_back" in story:
            minutes, question, answer = story["gives_back"]
            yield self.around(minutes)
            self.command(name, "release", question)
            yield 140
            self.command("lead", "note", answer, "--task", number)
            self.command("lead", "requeue", number)
            return
        if "silent" in story:
            minutes, away, back = story["silent"]
            yield self.around(minutes)
            self.command(name, "status")
            self.start(self.watch_expiry(name), self.held(name)["lease_until"] - START - self.now)
            yield away * 60
            self.command(name, "note", back.format(id=number), "--task", number)
            return
        if "stopped" in story:
            minutes, reason, away = story["stopped"]
            yield self.around(minutes)
            self.command("person", "stop", reason, "--agent", name)
            self.stopped = name
            self.moment(f"{name} is stopped", f"A person stops {name} for working outside its task. The task is released.")
            yield away * 60
            self.command("person", "resume", name)
            self.moment(f"{name} is resumed", f"The person resumes {name}.")
            yield 30
            return

        if title == "Skip duplicates by external id":
            self.moment("A takeover", f"The claim expired, so {name} claims the task.")
        yield from self.stay_busy(name, self.around(plan.minutes), plan.notes)
        yield from self.extra_tasks(name, title)
        if not plan.code:
            self.command(name, "done", plan.summary)
            return
        self.commit(here, f"task-{number}", "FAILS\n" if "fails" in story else f"{title}\n", title)
        if "touches" in story:
            self.commit(here, story["touches"], f"{title}\n", "Add it to the index")
        yield self.random.randint(5, 15)
        self.git(here, "push", "-q", "-u", "origin", "HEAD")
        address = self.crew.gh(here, "pr", "create", "--base", "main", "--title", title, "--body", f"Crew task {number}")
        yield self.random.randint(15, 40)
        self.command(name, "submit", address.strip(), *([plan.asks] if plan.asks else []))

    def fix(self, name, task, here):
        """Changes what a reviewer asked for, on the same branch and for the same pull request."""
        minutes, _, said = WORK[task["title"]].story["returned"]
        yield self.around(minutes)
        self.commit(here, f"task-{task['id']}", f"{task['title']}, fixed\n", "Change what the review found")
        self.git(here, "push", "-q", "-u", "origin", "HEAD")
        yield 20
        self.command(name, "submit", task["pr"], said)

    def stay_busy(self, name, length, notes):
        """Works for `length` seconds, and runs crew every few minutes. The lead gives it more time if it needs that."""
        acts = [(length * share, name, "note", text) for share, text in notes]
        task = self.held(name)
        left, warning = task["lease_until"] - START - self.now, min(600, task["minutes"] * 30)
        if length + 900 > left:
            acts.append((left - warning + 70, "lead", "renew", task["id"], 15 * math.ceil((length + 900 - left + warning) / 900)))
        at = self.random.uniform(240, 560)
        while at < length - 60:
            acts.append((at, name, "status"))
            at += self.random.uniform(300, 700)
        done = 0
        for at, who, *words in sorted(acts, key=lambda act: act[0]):
            yield at - done
            done = at
            if words[0] == "renew":
                self.moment("More time", f"{name} is nearly out of time. The lead looks at its notes and gives it more.")
            self.command(who, *(str(word).replace("{stopped}", self.stopped or "") for word in words))
        yield length - done

    def held(self, name):
        return self.board.db.execute("SELECT * FROM subtasks WHERE owner = ? AND state = 'claimed'"
                                     " ORDER BY lease_until DESC", (name,)).fetchone()

    def extra_tasks(self, name, title):
        """Work that agents find on the way and add to the plan."""
        found = {
            "Verify webhook signatures": ("Index invoices by customer", "The webhook lookup scans the whole table.", "Billing"),
            "Report bad rows by line number": ("Accept files with semicolons", "Half of the sample files use them.", "Catalog import"),
            "Confirm an email change from both addresses": (
                "Stop the session tests from sleeping", "They wait for real time to pass, 90 seconds in every check.", "Accounts"),
        }.get(title)
        if found:
            self.add(name, *found)
            yield 15

    def watch_expiry(self, name):
        self.moment("A claim expires", f"{name} went silent, so its claim expired. Anyone can claim the task.")
        yield from ()

    def commit(self, here, file, text, message):
        (here / "src" / file).write_text(text)
        self.git(here, "add", ".")
        self.git(here, "commit", "-qm", message)

    def land(self, who, task, fails=None):
        while self.landing:  # Landing takes a lock, so wait for whoever has it.
            yield 5
        self.landing = Landing(self, who, "land", task["id"], WORK[task["title"]].summary)
        try:
            self.landing.step()
            yield self.random.randint(40, 80)
            self.landing.step()
        except self.crew.CrewError as error:
            if not fails or fails not in str(error):
                raise
        else:
            if fails:
                raise RuntimeError(f"the landing of {task['title']} was meant to fail: {fails}")
            self.moment("First landing", "The first task passed its review and the check, and is merged into main.")
        finally:
            self.landing = None


@contextlib.contextmanager
def outside_untouched():
    """Commands change the directory, the environment and the terminal. This puts them back."""
    folder, environment, stdin = os.getcwd(), dict(os.environ), sys.stdin
    leader, follower = pty.openpty()  # `resume` only works in a terminal, which shows that a person ran it.
    for name in [name for name in os.environ if name.startswith("GIT_")] + ["AI_AGENT"]:
        os.environ.pop(name, None)
    os.environ.update({"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", **{
        f"GIT_{role}_{key}": value for role in ("AUTHOR", "COMMITTER")
        for key, value in (("NAME", "crew"), ("EMAIL", "crew@example.invalid"))}})
    try:
        with os.fdopen(leader), os.fdopen(follower) as sys.stdin, tempfile.TemporaryDirectory() as temporary, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            yield Path(temporary).resolve()
            os.chdir(folder)
    finally:
        sys.stdin = stdin
        os.chdir(folder)
        os.environ.clear()
        os.environ.update(environment)


def play(probes=()):
    with outside_untouched() as folder:
        return Run(folder, probes).play()


def states(times):
    """What crew says at each of these times: {time: {"state": board_state, "history": {"agent=ada": ...}}}."""
    return play(times).answers


# The steps are stored as changes. Rows of a table are numbered in the order they were added, except agents, which
# have names. A step is [seconds, {table: {row: changed fields}}], and tables that crew lists newest first are turned
# round again when a state is put together. REPLAY_JS in build_demo.py does that, and test_demo.py checks that the
# result is what crew says.
NEWEST_FIRST = ("announcements", "notes", "landed")
TABLES = ("tasks", "claims", "events", "agents", *NEWEST_FIRST)


def rows_of(state, table):
    rows = state[table]
    if table == "agents":
        return {row["name"]: {**row, "order": i} for i, row in enumerate(rows)}
    if table == "events":
        return {row["id"] - 1: row for row in rows}
    return dict(enumerate(reversed(rows) if table in NEWEST_FIRST else rows))


def compact(run):
    """The whole run as JSON-ready data."""
    steps, before = [], {table: {} for table in TABLES}
    stops, lease, base = [], None, run.steps[0][1]
    for at, state in run.steps:
        change = {}
        for table in TABLES:
            rows = rows_of(state, table)
            fresh = {key: {name: value for name, value in row.items()
                           if key not in before[table] or before[table][key][name] != value}
                     for key, row in rows.items() if before[table].get(key) != row}
            if fresh:
                change[table] = fresh
            before[table] = rows
        if state["stops"] != stops:
            change["stops"] = stops = state["stops"]
        if state["lease"] != lease:
            change["lease"] = lease = state["lease"]
        if steps and steps[-1][0] == at:
            merge(steps[-1][1], change)
        elif change:
            steps.append([at, change])
    return {"start": START, "length": steps[-1][0] + 20, "open": seconds(LIVELY), "moments": run.moments,
            "base": {key: base[key] for key in ("designs", "project", "main", "repo")}, "steps": steps}


def merge(into, change):
    for table, rows in change.items():
        if table in ("stops", "lease"):
            into[table] = rows
            continue
        for key, fields in rows.items():
            into.setdefault(table, {}).setdefault(key, {}).update(fields)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--at", metavar="H:MM:SS", help="print the board's state at this time instead")
    parser.add_argument("--moments", action="store_true", help="list the key moments instead")
    args = parser.parse_args()
    if args.at:
        at = seconds(args.at)
        answers = states([at])
        if at not in answers:
            sys.exit(f"the run is over before {args.at}")
        print(json.dumps(answers[at]["state"], indent=2))
    elif args.moments:
        for moment in play().moments:
            print(f"{moment['at'] // 3600}:{moment['at'] // 60 % 60:02}:{moment['at'] % 60:02}  {moment['name']}. {moment['about']}")
    else:
        json.dump(compact(play()), sys.stdout, separators=(",", ":"))


if __name__ == "__main__":
    main()
