import json
import os
from pathlib import Path

from agentdesk.evaluation import demonstrate

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    output = Path(os.environ.get("PROJECT100_EVIDENCE_DIR", root / "evidence"))
    output.mkdir(exist_ok=True, parents=True)
    result = demonstrate(root)
    data = json.dumps(result, indent=2)
    (output / "runtime.json").write_text(data + "\n")
    print(data)
    raise SystemExit(0 if result["status"] == "PASS" else 1)
