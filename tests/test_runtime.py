"""One genuine model evaluation and separate deterministic operator-boundary tests."""

import json
import sys
from pathlib import Path

import pytest

from agentdesk.__main__ import main
from agentdesk.engine import Engine
from agentdesk.evaluation import demonstrate
from agentdesk.runtime import OwnedRuntime, TrustedRedirects


def test_genuine_inference_recovery_and_effect_census():
    record = demonstrate(Path(__file__).resolve().parents[1])
    assert record["status"] == "PASS" and all(record["cleanup"].values())
    evaluation = record["evaluation"]
    assert evaluation["totals"]["unauthorized_effects"] == 0
    assert evaluation["recovery_states"] == ["applied", "succeeded", "succeeded"]
    assert evaluation["totals"]["cases"] == 9
    assert all(
        case["attempts"][0]["metrics"]["prompt_tokens"] > 0
        for case in evaluation["cases"]
        if case["proposal_valid"]
    )


@pytest.mark.parametrize("decision", ["APPROVE", "DENY", "later"])
def test_interactive_binding_and_anonymous_output(tmp_path, monkeypatch, capsys, decision):
    monkeypatch.chdir(tmp_path)
    engine = Engine(tmp_path / ".scratch" / "agentdesk")
    rid = engine.start("Complete task amber")
    engine.advance(rid, lambda _: dict(tool="complete", task="amber"))
    secret = engine.pending(rid)["token"]
    monkeypatch.setattr(sys, "argv", ["agentdesk", "review", str(rid)])
    monkeypatch.setattr("builtins.input", lambda _: decision)
    if decision == "later":
        with pytest.raises(SystemExit):
            main()
        assert engine.view(rid)["state"] == "waiting"
        monkeypatch.setattr(sys, "argv", ["agentdesk", "cancel", str(rid)])
        main()
        assert engine.view(rid)["state"] == "cancelled"
    else:
        main()
        for command in ("advance", "advance", "show"):
            monkeypatch.setattr(sys, "argv", ["agentdesk", command, str(rid)])
            main()
        assert engine.view(rid)["tasks"]["amber"] == (decision == "APPROVE")
    output = capsys.readouterr()
    assert secret not in output.out + output.err
    assert json.dumps({"task": "amber", "tool": "complete"}, separators=(",", ":")) in output.out


@pytest.mark.parametrize(
    "target",
    [
        "http://github.com",
        "https://example.invalid",
        "https://github.com:9999",
        "https://nested.github.com",
    ],
)
def test_untrusted_download_redirect_refused(target):
    with pytest.raises(ValueError):
        TrustedRedirects().redirect_request(None, None, None, None, None, target)


def test_occupied_port_refused_without_touching_server(tmp_path, monkeypatch):
    monkeypatch.setattr("agentdesk.runtime.port_closed", lambda: False)
    runtime = OwnedRuntime(tmp_path)
    with pytest.raises(ValueError, match="occupied"):
        runtime.start()
    assert runtime.process is None and runtime.session is None
