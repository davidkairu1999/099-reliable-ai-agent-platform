import json
from pathlib import Path

from agentdesk.runtime import setup_runtime

if __name__ == "__main__":
    pins = setup_runtime(Path(__file__).resolve().parents[1])
    print(json.dumps({k: v for k, v in pins.items() if k not in ("binary", "weights")}))
