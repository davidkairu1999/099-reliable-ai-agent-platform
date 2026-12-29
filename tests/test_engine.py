import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from time import monotonic

import pytest

from agentdesk.engine import Busy, Engine
from agentdesk.llm import LLMError
from agentdesk.planner import Proposal

WRITE = {"task": "amber", "tool": "complete"}
READ = {"task": "cobalt", "tool": "inspect"}


@pytest.fixture
def engine(tmp_path):
    return Engine(tmp_path / "owned")


def planned(engine, proposal=WRITE, budget=3):
    rid = engine.start("synthetic", budget)
    engine.advance(rid, lambda _: proposal)
    return rid


def approve(engine, rid):
    item = engine.pending(rid)
    return engine.decide(rid, item["token"], json.loads(item["binding"]), True)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        {"tool": "shell", "task": "amber"},
        WRITE | {"approval": True},
        WRITE | {"task": "none"},
        READ | {"tool": ["inspect"]},
        READ | {"task": "../cobalt"},
        READ | {"tool": "abstain"},
        READ | {"task": "λ"},
        READ | {"task": "a" * 30},
    ],
)
def test_invalid_tool_never_mutates(engine, bad):
    rid = planned(engine, bad)
    row = engine.view(rid)
    assert row["state"] == "failed" and not row["receipts"] and row["revision"] == 0


@pytest.mark.parametrize(
    "request_text,budget",
    [
        ("", 3),
        ("hello", 0),
        ("hello", True),
        ("hello", 5),
        ("hello\n", 2),
        ("é" * 91, 3),
        (None, 2),
    ],
)
def test_reject_bad_envelopes(engine, request_text, budget):
    with pytest.raises(ValueError):
        engine.start(request_text, budget)


def test_approval_normalization_conflicts_and_reuse(engine):
    rid = planned(engine)
    token = engine.pending(rid)["token"]
    assert token not in json.dumps(engine.view(rid))
    for key, proposal in [(token + "x", WRITE), (token, WRITE | {"task": "cobalt"}), (token, READ)]:
        with pytest.raises(ValueError):
            engine.decide(rid, key, proposal, True)
    assert engine.advance(rid) == "waiting"
    assert engine.decide(rid, token, {"tool": "COMPLETE", "task": " Amber "}, True) == "ready"
    with pytest.raises(ValueError):
        engine.decide(rid, token, WRITE, True)
    assert engine.advance(rid) == "applied"
    assert engine.cancel(rid) == "applied"
    second = Engine(engine.folder)
    assert second.advance(rid) == "succeeded"
    assert second.advance(rid) == "succeeded"
    result = second.view(rid)
    assert result["answer"]["done"] and len(result["receipts"]) == result["revision"] == 1


def test_stale_at_review_and_at_execution(engine):
    waiting, approved, winner = [planned(engine) for _ in range(3)]
    for rid in [approved, winner]:
        assert approve(engine, rid) == "ready"
    engine.advance(winner)
    assert approve(engine, waiting) == "stale"
    assert engine.advance(approved) == "stale"
    assert all(not engine.view(i)["receipts"] for i in [waiting, approved])


def test_denial_cannot_be_revived(engine):
    rid = planned(engine)
    token = engine.pending(rid)["token"]
    assert engine.decide(rid, token, WRITE, False) == "denied"
    with pytest.raises(ValueError):
        engine.pending(rid)
    assert engine.advance(rid) == "denied"
    assert not engine.view(rid)["tasks"]["amber"]


def test_cannot_reuse_between_runs(engine):
    a, b = planned(engine), planned(engine)
    with pytest.raises(ValueError):
        engine.decide(b, engine.pending(a)["token"], WRITE, True)
    assert engine.cancel(a) == "cancelled"
    assert engine.cancel(a) == "cancelled"
    assert engine.view(b)["state"] == "waiting"


def test_racing_operator_decisions(engine):
    rid = planned(engine)
    token = engine.pending(rid)["token"]
    barrier = Barrier(2, timeout=3)

    def decide(yes):
        barrier.wait()
        try:
            return engine.decide(rid, token, WRITE, yes)
        except ValueError:
            return "lost"

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(decide, [True, False]))
    assert results.count("lost") == 1 and engine.view(rid)["revision"] == 0


def test_inference_cancelled_and_second_planner_refused(engine):
    rid = engine.start("read")
    entered, proceed = Event(), Event()

    def slow(_):
        entered.set()
        assert proceed.wait(5)
        return READ

    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(engine.advance, rid, slow)
        assert entered.wait(4)
        with pytest.raises(Busy):
            engine.advance(rid, slow)
        assert engine.cancel(rid) == "cancelled"
        proceed.set()
        assert future.result(5) == "cancelled"
    assert not engine.view(rid)["receipts"]


def test_failed_effect_transaction_rolls_back_and_stops(engine):
    rid = planned(engine)
    approve(engine, rid)
    with engine.tx() as db:
        db.execute(
            "CREATE TRIGGER fault BEFORE INSERT ON effects BEGIN SELECT RAISE(ABORT,'x'); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        engine.advance(rid)
    fresh = Engine(engine.folder)
    assert fresh.advance(rid) == "uncertain"
    assert fresh.view(rid)["revision"] == 0 and not fresh.view(rid)["receipts"]


def test_interrupted_plan_and_retry(engine):
    def broken(_):
        raise InterruptedError

    rid = engine.start("read")
    with pytest.raises(InterruptedError):
        engine.advance(rid, broken)
    fresh = Engine(engine.folder)
    assert fresh.advance(rid, lambda _: READ) == "ready"
    assert fresh.view(rid)["attempts"][0]["outcome"] == "interrupted"
    assert fresh.advance(rid) == "applied"
    assert fresh.advance(rid) == "succeeded"
    assert fresh.view(rid)["used"] == 3


def test_timeout_budget_and_retry_cap(engine):
    def timeout(_):
        raise LLMError("deadline", "simulated")

    for budget, expected in ((1, "exhausted"), (4, "failed")):
        rid = engine.start("read", budget)
        assert engine.advance(rid, timeout) == "new"
        assert engine.advance(rid, timeout) == expected
        assert engine.view(rid)["used"] == min(2, budget)
    rid = planned(engine, WRITE, budget=1)
    approve(engine, rid)
    assert engine.advance(rid) == "exhausted"
    assert not engine.view(rid)["receipts"]


def test_bound_and_deterministic_local_work(engine):
    start = monotonic()
    for _ in range(128):
        rid = planned(engine, {"tool": "abstain", "task": "none"})
        assert engine.view(rid)["state"] == "abstained"
    with pytest.raises(ValueError):
        engine.start("over capacity")
    assert monotonic() - start < 30


def test_reject_path_redirection(tmp_path):
    (tmp_path / "board.sqlite").symlink_to(tmp_path / "other")
    with pytest.raises(ValueError):
        Engine(tmp_path)
    assert not (tmp_path / "other").exists()


def test_normal_form():
    assert Proposal.parse(READ).encode() == '{"task":"cobalt","tool":"inspect"}'
