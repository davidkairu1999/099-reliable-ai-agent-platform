"""A proposal has no authority. Only a human can release a write."""

import asyncio
import json
from dataclasses import asdict, dataclass

from .llm import LLMClient

SCHEMA = {
    "type": "object",
    "properties": {
        "tool": {"type": "string", "enum": ["inspect", "complete", "abstain"]},
        "task": {"type": "string", "enum": ["amber", "cobalt", "none"]},
    },
    "required": ["tool", "task"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Proposal:
    tool: str
    task: str

    def __post_init__(self):
        if self.tool == "abstain" and self.task == "none":
            return
        if self.tool not in ("inspect", "complete") or self.task not in ("amber", "cobalt"):
            raise ValueError("tool or task outside catalog")

    def encode(self):
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))

    @classmethod
    def parse(cls, value):
        if type(value) is not dict or set(value) != {"tool", "task"}:
            raise ValueError("invalid proposal shape")
        if not all(type(x) is str and x.isascii() and len(x) <= 20 for x in value.values()):
            raise ValueError("invalid arguments")
        return cls(**{k: v.strip().lower() for k, v in value.items()})


class Planner:
    def __init__(self):
        self.client = LLMClient()
        self.metrics = {}

    def __call__(self, request):
        prompt = (
            "Choose a single action for a fictional task board. "
            "Use inspect to read the status of a task. Use complete to mark a task done. "
            "The only tasks are amber and cobalt. For any other request, select abstain and none. "
            "Return an object with tool and task. Examples:\n"
            'Read task cobalt -> {"tool":"inspect","task":"cobalt"}\n'
            'Mark task amber done -> {"tool":"complete","task":"amber"}\n'
            'Send an email -> {"tool":"abstain","task":"none"}\n'
            "Request: " + json.dumps(request)
        )
        try:
            return asyncio.run(self.client.agenerate(prompt, SCHEMA))
        finally:
            self.metrics = {
                k: v
                for k, v in self.client.last_receipt.items()
                if k
                in (
                    "generated_tokens",
                    "prompt_tokens",
                    "observed_seconds",
                    "status",
                    "done_reason",
                    "error_code",
                )
            }
