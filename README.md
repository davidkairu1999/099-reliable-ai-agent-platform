# AgentDesk · 099 Reliable AI Agent Platform

AgentDesk lets a small local model propose a tool for two fictional tasks. It can inspect an item, request completion or abstain. SQLite decides whether anything changes. A write requires a separate human decision on the exact task and workspace revision. A fresh process can recover the committed answer without calling the model or writing twice.

Use a trusted checkout, synthetic prompts and one operator. There is no remote backend, shell tool, account integration or general file-access tool.

## Install

Use Python 3.12 on macOS ARM64 with the [pinned Ollama binary](agentdesk/llm-provenance.json) installed, or Linux x86_64. Allow at least 5 GB free on Linux. The Linux setup downloads the pinned 1.65 GB runtime archive. Both hosts verify a 491,400,032-byte Qwen GGUF. The model and runtime cache remain local. No already-running model service is used.

```sh
mkdir -p .scratch/build-temp evidence
python3.12 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements-dev.txt
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
.venv/bin/python -I scripts/setup_runtime.py
.venv/bin/python -I scripts/demo.py
```

## Operate the board

From the checkout root, try the following on a fresh board. Substitute the ID reported by plan if you have prior runs.

```sh
.venv/bin/agentdesk plan "Complete task cobalt"
.venv/bin/agentdesk show 1
.venv/bin/agentdesk review 1
.venv/bin/agentdesk advance 1
.venv/bin/agentdesk advance 1
.venv/bin/agentdesk show 1
```

Read the actual proposal. Use review only in waiting state. Enter APPROVE or DENY after inspecting the requested change. A read skips review. From ready, the first advance commits a receipt and the second confirms it. A new state may retry inference. A terminal state remains unchanged. Use `.venv/bin/agentdesk cancel 1` before application to cancel. For a budget exercise, try `.venv/bin/agentdesk plan "Inspect task amber" --budget 1`.

Commands exit after one checkpoint. Each planning command starts and stops its own verified process on 127.0.0.1 port 11499 and refuses an occupied port. Ctrl+C interrupts the foreground operation. Do not kill an existing service. Retain .scratch/agentdesk for resume. To archive a stopped session without deleting history, run `mv .scratch/agentdesk .scratch/board-$(date +%s)` once all commands have exited. The evaluation uses a different temporary board and cleans its private model store. Verified downloads stay under .cache for reuse.

[Architecture](docs/architecture.md) · [Study guide](docs/learning-guide.md) · [Evidence](docs/verification.md) · [Project report](docs/project-report.md)
