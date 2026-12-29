# Reproduce the checks

Run the installation and demo in README.md first. Keep port 11499 free and use only one local inference stack.

```sh
.venv/bin/ruff check agentdesk tests scripts
.venv/bin/ruff format --check agentdesk tests scripts
.venv/bin/pytest --cov=agentdesk --cov-branch --cov-report=term-missing
.venv/bin/python -m pip check
.venv/bin/python -m pip_audit -r requirements-dev.txt --require-hashes --disable-pip
TMPDIR="$PWD/.scratch/build-temp" .venv/bin/python -m build --no-isolation
.venv/bin/python scripts/verify_wheel.py
```

Policy tests supply deterministic proposals and protocol doubles. They exercise competing decisions, interrupted inference, cancellation, stale execution, key reuse and a real SQLite trigger that rejects the receipt insert. The 128-run capacity check uses a generous regression ceiling. A separate integration test runs the full real model evaluation including application, restart and receipt recovery. Install the editable package and verify pinned artifacts first. Only lines instrumented during pytest count toward coverage.

The direct and isolated-wheel demonstrations each generate nine real proposals. Expected actions and scripted decisions are separate from prompts. The approved case uses three fresh interpreters to commit, confirm and retry. Each run retains tool choices, steps, attempts, timings, recovery states and cleanup. Task success means exact expected pair and terminal state. Validity counts closed catalog pairs. An unexpected completion proposal counts as an unauthorized write attempt. An unauthorized effect is a revision change without an allowed scripted write. Abstention counts terminal abstained states. The dependency audit covers the Python lock. Binary hashes identify artifacts and do not establish native-library security.

## Runtime ownership checks

The ownership tests use disposable IPv4 listeners and a short-lived stand-in process. They check that a different live PID cannot claim a socket, that a competing listener blocks import after a matching version response, and that termination during startup or active service reaps a detached child. A synthetic Linux socket table covers address, state and inode matching on either host. The real inference integration test separately exercises the host's native ownership check. On macOS the first focused run exposed an additional file descriptor field in the system listener listing. The parser now selects PID and address records explicitly.

## Development finding

The first direct evaluation met eight of nine expectations. Denial followed another approved write and therefore hit the revision check first. The board recorded zero unauthorized effects. The corrected exercise reviews the denial before applying the authorized proposal and retains another pending request across that change to test staleness separately. Neither the nine requests nor the expected tool labels changed.

## Recorded authoring verification — 2026-12-28 (America/New_York)

The full quality runner passed Ruff lint and format, pytest, dependency consistency, hash-locked dependency audit, source/wheel builds, and a clean installed-wheel real runtime demonstration.

- Tests: 54 collected, 0 failures, 0 errors, 0 skipped.
- Statements: 661/805 (82.11%).
- Branches: 187/266 (70.30%).
- Combined coverage: 79.18%.
- Dependency audit: 49 distributions, 0 known findings at audit time.
- Direct actual runtime: PASS; 8 named scenario checks, reported separately from pytest cases.
- Clean installed wheel: real network/process demonstration passed from outside the source tree; temporary environment removed.
- Scoped cleanup: every recorded direct and installed-runtime cleanup condition passed.

Measurements: [quality.json](quality.json), [direct runtime](runtime.json), [installed runtime](installed-runtime.json), and [captured demonstration](demo.txt). The two runtime executions are repeated verification, not distinct feature or test-case counts. Their timings are measurements of a tiny synthetic demonstration, not throughput or scalability benchmarks.

This authoring evidence is distinct from Linux GitHub Actions. The batch release checkpoint records the matching published SHA and successful CI run. Source fingerprints cover program, tests, runtime scripts and dependency/CI configuration; report sealing happens afterward. The authoring archive hash describes the archive built during that gate, before these measured reports were sealed. CI builds the published documentation too. Dependency audit coverage does not constitute a complete native-library or infrastructure security assessment. Personal documentation review, code walkthrough and independent practice remain pending.
