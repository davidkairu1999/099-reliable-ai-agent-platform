# Boundaries and failure semantics

## Inference and trust

A pinned binary imports the verified [Qwen2.5 0.5B Instruct GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/9217f5db79a29953eb74d5343926648285ec7e67) into a fresh store. See the [artifact pins](../agentdesk/llm-provenance.json) for Apache-2.0 attribution, model revision, SHA-256, embedded Qwen2 tokenizer, runtime source and platform hashes. The packaging includes the pins only. Ollama 0.40.19 uses raw ChatML, seed 99, temperature 0, two threads, num_gpu 0, 2048 context tokens, up to 192 generated tokens, and keep_alive 0. A fixed endpoint, version check, imported manifest, model-layer digest and quantization check tie generation to the imported bytes. Hardware execution can differ by platform.

The runtime adapter builds on Project 080's verified download and JSON-client design. This repository owns its complete implementation. Setup never enables remote Python code. An isolated environment, temporary home, process group and model store scope cleanup. The API is only for a trusted local host. Process isolation does not defend against another process with the same OS privileges.

Only a request up to 180 printable UTF-8 bytes enters the fixed prompt. The client rejects reserved framing, duplicate keys, malformed results, wrong manifests, oversize bodies and token overrun. It has a 30-second inference deadline. Model selection is constrained to a JSON object with tool and task. The policy independently validates the closed pairs inspect/complete with amber/cobalt, or abstain with none. No approval field, SQL, path or URL is accepted. Prompt injection can still cause wrong proposals. Operator review remains essential.

## Listener ownership and shutdown

The controller checks port 11499 before and after artifact setup. A matching model-server version alone cannot authorize import. On macOS it matches the spawned PID and exact loopback listening address with the system `lsof`. On Linux it matches the IPv4 listening socket inode in `/proc/net/tcp` to a descriptor in `/proc/<pid>/fd`. If ownership cannot be established, startup fails closed. The controller checks ownership before contacting the server, immediately before import, after import and before releasing the verified runtime for inference.

Both the CLI and evaluation install temporary SIGTERM and SIGINT handlers for the foreground runtime lifetime. If termination arrives while acquiring the temporary directory or launching the server, the controller records the handle first. It then unwinds, stops only the session it launched, removes the private store and restores the prior signal handlers and environment. A second termination request cannot interrupt that cleanup. A forced SIGKILL or host loss cannot run Python cleanup.

## Checkpoint protocol

Each SQLite database holds two board rows, a monotonic workspace revision, at most 128 runs and their steps, attempts, approvals and effect receipts. The coordinator takes a nonblocking per-workspace file lock across advance. Short BEGIN IMMEDIATE transactions protect durable transitions. Inference takes place outside the transaction, so cancellation can win before commit.

* new → planning reserves one attempt. An interruption, deadline or backend outage permits at most one further inference, subject to the total budget of one to four attempts. Invalid proposals fail closed.
* planning → ready for a read, abstained for no tool, or waiting for a write. Each single-use approval binds a random identifier, run, canonical JSON and board revision. The interactive CLI displays the binding and consumes the identifier internally after the operator answers. The model never sees it.
* waiting → ready, denied or stale. A mismatched binding is refused. Approval is consumed once. Cancellation invalidates pending decisions. The commit transaction checks revision and authorization again.
* ready → executing consumes another attempt. The fixed tool, revision update, unique per-run receipt, attempt outcome and applied checkpoint commit together. Completing an already completed item leaves the revision unchanged. If an executing checkpoint lacks a trusted receipt after interruption it becomes uncertain. An operator must inspect it. There is no blind retry.
* applied → succeeded copies the stored structured answer. This transition is safe to repeat. exhausted, failed, uncertain, cancelled, denied, stale, abstained and succeeded are terminal. Cancellation after commit cannot undo an effect.

A new CLI invocation reads committed state from the current working directory. Pending approvals have no time expiry. There is no distributed lock, production authentication, durability across storage corruption or exactly-once promise for external effects.
