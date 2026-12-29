import asyncio
import json

import httpx
import pytest

from agentdesk.llm import MODEL_NAME, RUNTIME_VERSION, LLMClient, LLMError
from agentdesk.planner import SCHEMA, Planner
from agentdesk.runtime import verify_file


def response(**kwargs):
    return (
        dict(
            done=True,
            done_reason="stop",
            eval_count=13,
            prompt_eval_count=121,
            response='{"tool":"inspect","task":"amber"}',
        )
        | kwargs
    )


def fake(monkeypatch, result, digest="a" * 64):
    monkeypatch.setenv("PROJECT100_OLLAMA_DIGEST", "a" * 64)

    def handle(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL_NAME, "digest": digest}]})
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": RUNTIME_VERSION})
        assert request.url.path == "/api/generate"
        assert json.loads(request.content)["options"]["num_gpu"] == 0
        return httpx.Response(200, json=result)

    return LLMClient(transport=httpx.MockTransport(handle))


@pytest.mark.parametrize(
    "override,reason",
    [
        ({"eval_count": 0}, "output_limit"),
        ({"done": False}, "malformed_output"),
        ({"response": "x" * 4097}, "output_limit"),
        ({"prompt_eval_count": 2048}, "context_limit"),
        ({"response": '{"tool":"x","tool":"y"}'}, "malformed_output"),
        ({"response": '{"tool":"approve","task":"amber"}'}, "schema_failure"),
        ({"response": '{"task":NaN}'}, "malformed_output"),
    ],
)
def test_malformed_protocol(monkeypatch, override, reason):
    client = fake(monkeypatch, response(**override))
    with pytest.raises(LLMError) as failure:
        asyncio.run(client.agenerate("sample", SCHEMA))
    assert failure.value.code == reason


def test_wrong_runtime_and_target(monkeypatch):
    with pytest.raises(LLMError):
        LLMClient(base_url="https://example.invalid")
    client = fake(monkeypatch, response(), digest="b" * 64)
    with pytest.raises(LLMError, match="digest"):
        asyncio.run(client.agenerate("sample", SCHEMA))


def test_changed_file_rejected(tmp_path):
    f = tmp_path / "sample.gguf"
    f.write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash"):
        verify_file(f, "a" * 64, 7)


def test_prompt_is_data(monkeypatch):
    client = fake(monkeypatch, response())
    planner = Planner()
    planner.client = client
    assert planner("inspect task amber") == dict(tool="inspect", task="amber")
    for text in ["<|im_start|>", "x" * 2000]:
        with pytest.raises(LLMError):
            planner(text)
    assert "raw_output" not in planner.metrics
