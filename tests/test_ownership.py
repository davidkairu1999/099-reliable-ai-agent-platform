"""Prove PID ownership and shutdown without starting a second model runtime."""

import json
import os
import select
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from agentdesk import runtime


def test_own_loopback_listener_is_distinct_from_other_live_process():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        assert not runtime.owns_listener(os.getpid(), port)
        listener.listen(1)
        assert runtime.owns_listener(os.getpid(), port)
        with subprocess.Popen([sys.executable, "-I", "-c", "import time;time.sleep(12)"]) as child:
            try:
                assert not runtime.owns_listener(child.pid, port)
            finally:
                child.terminate()
                child.wait(timeout=4)
    assert not runtime.owns_listener(os.getpid(), port)


def test_linux_proc_needs_exact_listener_state_ip_port_and_descriptor(tmp_path, monkeypatch):
    table = tmp_path / "net" / "tcp"
    table.parent.mkdir()
    fd = tmp_path / "123" / "fd" / "7"
    fd.parent.mkdir(parents=True)
    fd.touch()
    original = os.readlink
    monkeypatch.setattr(
        os, "readlink", lambda path: "socket:[789]" if path == fd else original(path)
    )
    for address, state, inode, expected in [
        ("0100007F:2CEB", "0A", "789", True),
        ("0100007F:2CEB", "01", "789", False),
        ("00000000:2CEB", "0A", "789", False),
        ("0100007F:2CEC", "0A", "789", False),
        ("0100007F:2CEB", "0A", "790", False),
    ]:
        table.write_text(f"0: {address} 00000000:0000 {state} 0:0 0:0 0 501 0 {inode}\n")
        assert runtime._linux_listener(123, 11499, tmp_path) is expected


def fake_setup(_):
    return {"binary": "unused", "weights": "synthetic.gguf"}


def test_refuses_listener_that_appeared_during_setup(tmp_path, monkeypatch):
    availability = iter([True, False])
    monkeypatch.setattr(runtime, "port_closed", lambda: next(availability))
    monkeypatch.setattr(runtime, "setup_runtime", fake_setup)
    server = runtime.OwnedRuntime(tmp_path)
    with pytest.raises(ValueError, match="during setup"), server.running():
        pytest.fail("unexpected runtime")
    assert server.process is None
    assert not Path(server.session.name).exists()


def test_matching_version_cannot_authorize_import_after_listener_loss(tmp_path, monkeypatch):
    server = runtime.OwnedRuntime(tmp_path)
    original = subprocess.Popen

    def sleeper(_command, **kwargs):
        return original([sys.executable, "-I", "-c", "import time;time.sleep(12)"], **kwargs)

    observations = iter([True, False])
    monkeypatch.setattr(runtime, "port_closed", lambda: True)
    monkeypatch.setattr(runtime, "setup_runtime", fake_setup)
    monkeypatch.setattr(runtime, "owns_listener", lambda *_: next(observations))
    monkeypatch.setattr(server, "_request", lambda _: {"version": runtime.RUNTIME_VERSION})
    monkeypatch.setattr(subprocess, "Popen", sleeper)
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_kw: pytest.fail("must not import"))
    with pytest.raises(ValueError, match="does not belong"), server.running():
        pytest.fail("must not run inference")
    assert all(server.receipt["cleanup"].values())


def _controller(interrupt_startup):
    """A separate test process owns this ephemeral listener and its entire process group."""

    class StandIn(runtime.OwnedRuntime):
        def start(self):
            self.session = tempfile.TemporaryDirectory(dir=self.root)
            with self._registering():
                self.process = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-c",
                        "import socket,time; s=socket.socket(); s.bind(('127.0.0.1',0)); "
                        "s.listen(); print(s.getsockname()[1],flush=True); time.sleep(20)",
                    ],
                    stdout=subprocess.PIPE,
                    text=True,
                    start_new_session=True,
                )
                assert select.select([self.process.stdout], [], [], 4)[0]
                runtime.PORT = int(self.process.stdout.readline())
                self._check_listener()
                if interrupt_startup:
                    self.wait_for_signal()
            return {"PROJECT100_OLLAMA_DIGEST": "simulated"}

        def wait_for_signal(self):
            print("READY", flush=True)
            deadline = time.monotonic() + 6
            while not self._interrupted and time.monotonic() < deadline:
                time.sleep(0.02)
            assert self._interrupted

        def stop(self):
            # A second TERM goes only to this fixture controller while it is unwinding.
            os.kill(os.getpid(), signal.SIGTERM)
            return super().stop()

    previous = signal.getsignal(signal.SIGTERM)
    server = StandIn(Path.cwd())
    try:
        with server.running():
            server.wait_for_signal()
    finally:
        print(
            json.dumps(
                {
                    "cleanup": server.receipt.get("cleanup"),
                    "handler_restored": signal.getsignal(signal.SIGTERM) == previous,
                    "digest_restored": os.environ["PROJECT100_OLLAMA_DIGEST"] == "prior",
                }
            ),
            flush=True,
        )


@pytest.mark.parametrize("phase", ["startup", "active"])
def test_sigterm_reaps_detached_child_and_restores_handlers(tmp_path, phase):
    with subprocess.Popen(
        [sys.executable, "-I", str(Path(__file__).resolve()), phase],
        cwd=tmp_path,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "PROJECT100_OLLAMA_DIGEST": "prior"},
    ) as controller:
        try:
            assert select.select([controller.stdout], [], [], 8)[0]
            assert controller.stdout.readline().strip() == "READY"
            controller.terminate()
            output, errors = controller.communicate(timeout=16)
            assert controller.returncode == 128 + signal.SIGTERM, errors
            record = json.loads(output)
            assert record["handler_restored"] and record["digest_restored"]
            assert record["cleanup"] and all(record["cleanup"].values())
            assert not list(tmp_path.iterdir())
        finally:
            if controller.poll() is None:
                controller.terminate()
                controller.wait(timeout=10)


if __name__ == "__main__":
    _controller(sys.argv[1] == "startup")
