import argparse
import json
from pathlib import Path

from .engine import Engine
from .planner import Planner
from .runtime import OwnedRuntime


def main():
    p = argparse.ArgumentParser(
        description="Operate a synthetic amber/cobalt task board from this directory"
    )
    sub = p.add_subparsers(dest="operation", required=True)
    start = sub.add_parser("plan", help="Record a request and ask the verified local model once")
    start.add_argument("request")
    start.add_argument("--budget", type=int, default=3)
    for action in ("show", "advance", "review", "cancel"):
        sub.add_parser(action).add_argument("id", type=int)
    args = p.parse_args()
    root = Path.cwd()
    engine = Engine(root / ".scratch" / "agentdesk")
    rid = engine.start(args.request, args.budget) if args.operation == "plan" else args.id
    if args.operation in {"plan", "advance"}:
        if engine.view(rid)["state"] in {"new", "planning"}:
            runtime = OwnedRuntime(root)
            with runtime.running():
                engine.advance(rid, Planner())
            if not all(runtime.receipt["cleanup"].values()):
                raise RuntimeError("check owned runtime cleanup")
        else:
            engine.advance(rid)
    elif args.operation == "review":
        pending = engine.pending(rid)
        print("Synthetic request", repr(engine.view(rid)["request"]))
        print("Exact change", pending["binding"], "at revision", pending["revision"])
        decision = input("Enter APPROVE to release this change or DENY to reject it. ")
        if decision not in {"APPROVE", "DENY"}:
            p.error("expected APPROVE or DENY, approval still pending")
        engine.decide(rid, pending["token"], json.loads(pending["binding"]), decision == "APPROVE")
    elif args.operation == "cancel":
        engine.cancel(rid)
    print(json.dumps(engine.view(rid), indent=2))


if __name__ == "__main__":
    main()
