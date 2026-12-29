"""Durable one-tool runs. All durable effects are local SQLite transactions."""

import fcntl
import json
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .llm import LLMError
from .planner import Proposal
from .runtime import safe_path

TERMINAL = {
    "succeeded",
    "failed",
    "denied",
    "stale",
    "exhausted",
    "cancelled",
    "abstained",
    "uncertain",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS board(id TEXT PRIMARY KEY, done INTEGER NOT NULL);
INSERT OR IGNORE INTO board VALUES('amber',0),('cobalt',0);
CREATE TABLE IF NOT EXISTS space(id INTEGER PRIMARY KEY, revision INTEGER NOT NULL);
INSERT OR IGNORE INTO space VALUES(1,0);
CREATE TABLE IF NOT EXISTS runs(
 id INTEGER PRIMARY KEY, request TEXT, state TEXT, budget INTEGER, used INTEGER DEFAULT 0,
 proposal TEXT, answer TEXT);
CREATE TABLE IF NOT EXISTS approvals(
 run INTEGER PRIMARY KEY, token TEXT UNIQUE, binding TEXT, revision INTEGER, decision TEXT);
CREATE TABLE IF NOT EXISTS attempts(
 run INTEGER, number INTEGER, step TEXT, outcome TEXT, metrics TEXT,
 PRIMARY KEY(run,number));
CREATE TABLE IF NOT EXISTS effects(
 run INTEGER PRIMARY KEY, binding TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS events(
 serial INTEGER PRIMARY KEY, run INTEGER, state TEXT, detail TEXT);
"""


class Busy(RuntimeError):
    pass


class Engine:
    def __init__(self, folder: Path):
        self.folder = safe_path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.database = safe_path(self.folder / "board.sqlite")
        for suffix in ("", "-journal", "-wal", "-shm"):
            file = safe_path(Path(str(self.database) + suffix))
            if file.exists() and (not file.is_file() or file.stat().st_nlink != 1):
                raise ValueError("unsafe board file")
        with self.tx() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def tx(self):
        db = sqlite3.connect(self.database, timeout=3)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        finally:
            db.close()

    @contextmanager
    def slot(self):
        with safe_path(self.folder / "coordinator.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as e:
                raise Busy("coordinator in use") from e
            yield

    @staticmethod
    def run(db, rid):
        row = db.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
        if row is None:
            raise ValueError("unknown run")
        return row

    @staticmethod
    def transition(db, rid, state, detail):
        db.execute("UPDATE runs SET state=? WHERE id=?", (state, rid))
        db.execute("INSERT INTO events(run,state,detail) VALUES(?,?,?)", (rid, state, detail))
        return state

    @staticmethod
    def revision(db):
        return db.execute("SELECT revision FROM space WHERE id=1").fetchone()[0]

    def start(self, request, budget=3):
        if (
            type(request) is not str
            or not request.strip()
            or len(request.encode()) > 180
            or not request.isprintable()
            or type(budget) is not int
            or not 1 <= budget <= 4
        ):
            raise ValueError("invalid request or budget")
        with self.tx() as db:
            if db.execute("SELECT count(*) FROM runs").fetchone()[0] >= 128:
                raise ValueError("workspace at capacity")
            rid = db.execute(
                "INSERT INTO runs(request,budget) VALUES(?,?)", (request, budget)
            ).lastrowid
            self.transition(db, rid, "new", "request accepted")
            return rid

    def view(self, rid):
        with self.tx() as db:
            row = dict(self.run(db, rid))
            for key in ("proposal", "answer"):
                if row[key]:
                    row[key] = json.loads(row[key])
            for key, sql in [
                ("steps", "SELECT serial,state,detail FROM events WHERE run=? ORDER BY serial"),
                (
                    "attempts",
                    "SELECT number,step,outcome,metrics FROM attempts WHERE run=? ORDER BY number",
                ),
                ("receipts", "SELECT binding,result FROM effects WHERE run=?"),
            ]:
                row[key] = [dict(r) for r in db.execute(sql, (rid,))]
            for attempt in row["attempts"]:
                attempt["metrics"] = json.loads(attempt["metrics"] or "{}")
            row["revision"] = self.revision(db)
            row["tasks"] = {k: bool(v) for k, v in db.execute("SELECT id,done FROM board")}
            return row

    def pending(self, rid):
        with self.tx() as db:
            if self.run(db, rid)["state"] != "waiting":
                raise ValueError("no pending approval")
            return dict(db.execute("SELECT * FROM approvals WHERE run=?", (rid,)).fetchone())

    def decide(self, rid, token, proposed, allow):
        if type(allow) is not bool or type(token) is not str or not token.isascii():
            raise ValueError("invalid decision")
        binding = Proposal.parse(proposed).encode()
        with self.tx() as db:
            row = self.run(db, rid)
            approval = db.execute("SELECT * FROM approvals WHERE run=?", (rid,)).fetchone()
            if (
                row["state"] != "waiting"
                or not approval
                or approval["decision"] is not None
                or not secrets.compare_digest(approval["token"], token)
                or binding != approval["binding"]
                or binding != row["proposal"]
            ):
                raise ValueError("approval mismatch or already used")
            state = "ready" if allow else "denied"
            if self.revision(db) != approval["revision"]:
                state = "stale"
            db.execute("UPDATE approvals SET token=NULL,decision=? WHERE run=?", (state, rid))
            return self.transition(db, rid, state, "operator decision")

    def cancel(self, rid):
        with self.tx() as db:
            state = self.run(db, rid)["state"]
            if state in TERMINAL or state == "applied":
                return state
            db.execute("UPDATE approvals SET token=NULL,decision='cancelled' WHERE run=?", (rid,))
            db.execute(
                "UPDATE attempts SET outcome='cancelled' WHERE run=? AND outcome='started'", (rid,)
            )
            return self.transition(db, rid, "cancelled", "operator cancelled before effect")

    def _claim(self, db, row, step):
        rid = row["id"]
        if row["used"] >= row["budget"]:
            return self.transition(db, rid, "exhausted", "attempt budget consumed")
        db.execute("UPDATE runs SET used=used+1 WHERE id=?", (rid,))
        db.execute(
            "INSERT INTO attempts VALUES(?,?,?,'started',NULL)", (rid, row["used"] + 1, step)
        )
        return self.transition(db, rid, step, "attempt reserved")

    def advance(self, rid, planner=None):
        """Advance one checkpoint. Never carry an open SQL transaction into inference."""
        with self.slot():
            with self.tx() as db:
                row = self.run(db, rid)
                state = row["state"]
                if state in TERMINAL or state == "waiting":
                    return state
                if state in ("applied", "executing"):
                    receipt = db.execute("SELECT * FROM effects WHERE run=?", (rid,)).fetchone()
                    if receipt and receipt["binding"] == row["proposal"]:
                        db.execute("UPDATE runs SET answer=? WHERE id=?", (receipt["result"], rid))
                        return self.transition(db, rid, "succeeded", "receipt confirmed")
                    db.execute(
                        "UPDATE attempts SET outcome='unknown' WHERE run=? AND outcome='started'",
                        (rid,),
                    )
                    return self.transition(db, rid, "uncertain", "missing or inconsistent receipt")
                if state == "planning":
                    db.execute(
                        "UPDATE attempts SET outcome='interrupted' WHERE run=? AND "
                        "outcome='started'",
                        (rid,),
                    )
                    state = self.transition(db, rid, "new", "recover interrupted inference")
                if state == "new":
                    if planner is None:
                        raise ValueError("planner required")
                    if row["used"] >= 2:
                        return self.transition(db, rid, "failed", "planning retry limit")
                    state = self._claim(db, row, "planning")
                elif state == "ready":
                    state = self._claim(db, row, "executing")
                else:
                    raise ValueError("invalid checkpoint")
            if state == "planning":
                return self._plan(rid, planner, row["request"])
            if state == "executing":
                return self._execute(rid)
            return state

    def _plan(self, rid, planner, request):
        proposal = None
        try:
            proposal = Proposal.parse(planner(request))
            outcome = "valid"
        except LLMError as error:
            outcome = error.code
        except ValueError:
            outcome = "invalid"
        with self.tx() as db:
            run = self.run(db, rid)
            if run["state"] != "planning":
                return run["state"]
            db.execute(
                "UPDATE attempts SET outcome=?,metrics=? WHERE run=? AND number=?",
                (outcome, json.dumps(getattr(planner, "metrics", {})), rid, run["used"]),
            )
            if proposal is None:
                retry = outcome in {"deadline", "backend_unavailable"} and run["used"] < 2
                return self.transition(db, rid, "new" if retry else "failed", outcome)
            binding = proposal.encode()
            db.execute("UPDATE runs SET proposal=? WHERE id=?", (binding, rid))
            if proposal.tool == "complete":
                db.execute(
                    "INSERT INTO approvals VALUES(?,?,?,?,NULL)",
                    (rid, secrets.token_hex(16), binding, self.revision(db)),
                )
                state = "waiting"
            else:
                state = "abstained" if proposal.tool == "abstain" else "ready"
            return self.transition(db, rid, state, "model proposal validated")

    def _execute(self, rid):
        with self.tx() as db:
            row = self.run(db, rid)
            if row["state"] != "executing":
                return row["state"]
            cmd = Proposal.parse(json.loads(row["proposal"]))
            before = self.revision(db)
            if cmd.tool == "complete":
                a = db.execute("SELECT * FROM approvals WHERE run=?", (rid,)).fetchone()
                if (
                    not a
                    or a["decision"] != "ready"
                    or a["revision"] != before
                    or a["binding"] != cmd.encode()
                ):
                    db.execute(
                        "UPDATE attempts SET outcome='stale' WHERE run=? AND number=?",
                        (rid, row["used"]),
                    )
                    return self.transition(db, rid, "stale", "approval invalid at commit")
                changed = db.execute(
                    "UPDATE board SET done=1 WHERE id=? AND done=0", (cmd.task,)
                ).rowcount
                db.execute("UPDATE space SET revision=revision+? WHERE id=1", (changed,))
            elif cmd.tool != "inspect":
                raise ValueError("no executable tool")
            done = db.execute("SELECT done FROM board WHERE id=?", (cmd.task,)).fetchone()[0]
            answer = dict(task=cmd.task, tool=cmd.tool, done=bool(done), revision=self.revision(db))
            db.execute("INSERT INTO effects VALUES(?,?,?)", (rid, cmd.encode(), json.dumps(answer)))
            db.execute(
                "UPDATE attempts SET outcome='committed' WHERE run=? AND number=?",
                (rid, row["used"]),
            )
            return self.transition(db, rid, "applied", "local effect and receipt committed")
