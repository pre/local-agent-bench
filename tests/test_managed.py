import hashlib
import json
import os
import signal
import socket
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from fakes import FakePodman
from llm_eval import guard as guard_module
from llm_eval import server as server_module
from llm_eval.config import load_config
from llm_eval.server import ManagedServer, ServerError, llama_server_args, open_server
from llm_eval.stop import GuardStop, end_guard_stop, send_guard_signal, stop_on_signals
from test_server import http_server  # noqa: F401  (fixture)

NAME = "llm-eval-server"

CONFIG = """
name = "small"

[server]
mode = "managed"
image = "example.org/llama@sha256:abc"
models_dir = "{models}"
model_file = "q4/m-00001-of-00002.gguf"
model = "m"
context_tokens = 4096
api_key_file = "{key}"
port = {port}
chat_template = "templates/t.jinja"
gtt_max_used_mib = 1000
start_timeout_s = {timeout}

[server.args]
-ngl = 999
--jinja = true
--temp = 0.6
--no-mmap = false

[server.draft]
model_file = "mtp/d.gguf"
args = {{ --spec-type = "draft-mtp", --spec-draft-n-max = 3 }}
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def repo(tmp_path) -> Path:
    root = tmp_path / "repo"
    (root / "templates").mkdir(parents=True)
    (root / "templates" / "t.jinja").write_text("{{ messages }}\n")
    models = tmp_path / "models"
    (models / "q4").mkdir(parents=True)
    (models / "mtp").mkdir()
    (models / "q4" / "m-00001-of-00002.gguf").write_bytes(b"x" * 10)
    (models / "q4" / "m-00002-of-00002.gguf").write_bytes(b"x" * 20)
    (models / "mtp" / "d.gguf").write_bytes(b"x" * 5)
    (tmp_path / "key").write_text("k1\n")
    return root


def write_config(repo: Path, url: str | None = None, timeout: int = 5, **replace: str) -> Path:
    port = int(url.rsplit(":", 1)[1]) if url else free_port()
    text = CONFIG.format(models=repo.parent / "models", key=repo.parent / "key", port=port, timeout=timeout)
    for old, new in replace.items():
        text = text.replace(old, new)
    path = repo / "configs" / "c.toml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(text)
    return path


def managed(repo, podman, gtt_mib=500, replace=False, gtt_used=None, gtt_total_mib=100000, sleep=None,
            mem_available_mib=50000, **kw) -> ManagedServer:
    cfg = load_config(write_config(repo, **kw))
    return open_server(cfg.server, repo / "scratch", podman=podman, root=repo, out_dir=repo / "run",
                       replace=replace, gtt_used=gtt_used or (lambda: gtt_mib), gtt_total=lambda: gtt_total_mib,
                       sleep=sleep or (lambda s: None), mem_available=lambda: mem_available_mib,
                       guard_interval_s=0.01)


def sequence(*values: int):
    """A reader that gives the values one after the other, then the last value again for the memory guard."""
    rest = list(values)

    def read() -> int:
        return rest.pop(0) if len(rest) > 1 else rest[0]

    return read


def test_llama_server_args(repo):
    cfg = load_config(write_config(repo))

    assert llama_server_args(cfg.server) == [
        "--host", "0.0.0.0", "--port", "8080", "--api-key-file", "/run/api-key",
        "-m", "/models/q4/m-00001-of-00002.gguf", "--alias", "m", "-c", "4096",
        "-ngl", "999", "--jinja", "--temp", "0.6",
        "--chat-template-file", "/run/chat-template.jinja",
        "-md", "/models/mtp/d.gguf", "--spec-type", "draft-mtp", "--spec-draft-n-max", "3",
    ]


def test_life_cycle(repo, http_server):
    podman = FakePodman()
    podman.server_log = "server log k1\n"

    readings = sequence(500, 900, 800)  # before the start, at the health check, after the load

    with managed(repo, podman, url=http_server, gtt_used=readings) as server:
        assert podman.containers[NAME]["labels"] == {"llm-eval.role": "server"}
        assert server.agent_access().network == "none"
        info = server.describe()

    assert NAME not in podman.containers
    (run,) = [c for c in podman.calls if c[:2] == ["run", "-d"]]
    gpu = "--runtime crun --device /dev/kfd --device /dev/dri/renderD128 --group-add keep-groups"
    assert f"{gpu} --security-opt seccomp=unconfined" in " ".join(run)
    port = http_server.rsplit(":", 1)[1]
    assert run[run.index("-p") + 1] == f"127.0.0.1:{port}:8080"
    volumes = [run[i + 1] for i, a in enumerate(run) if a == "-v"]
    assert volumes == [f"{repo.parent / 'models'}:/models:ro", f"{repo.parent / 'key'}:/run/api-key:ro",
                       f"{repo / 'templates' / 't.jinja'}:/run/chat-template.jinja:ro"]
    assert run[run.index("example.org/llama@sha256:abc") + 1] == "llama-server"
    assert ["stop", "-t", "60", NAME] in podman.calls
    assert (repo / "run" / "server.log").read_text() == "server log <redacted>\n"

    assert info["mode"] == "managed"
    assert info["container"] == NAME
    assert info["image"] == "example.org/llama@sha256:abc"
    assert info["image_digest"] == "sha256:serverdigest"
    assert info["llama_server_version"] == "version: 1.0.0-dev (build 12531, commit e4b620af1)"
    assert info["llama_server_args"] == llama_server_args(load_config(repo / "configs" / "c.toml").server)
    assert info["podman_args"] == run
    assert info["model_files"] == [{"name": "q4/m-00001-of-00002.gguf", "bytes": 10},
                                   {"name": "q4/m-00002-of-00002.gguf", "bytes": 20}]
    assert info["draft_model_files"] == [{"name": "mtp/d.gguf", "bytes": 5}]
    template_sha = hashlib.sha256(b"{{ messages }}\n").hexdigest()
    assert info["chat_template"] == {"path": "templates/t.jinja", "sha256": template_sha}
    assert info["load_seconds"] >= 0
    assert info["gtt_used_before_start_mib"] == 500
    assert info["gtt_used_after_load_mib"] == 800
    assert info["gtt_used_load_peak_mib"] == 900
    assert info["gtt_total_mib"] == 100000
    json.dumps(info)


def test_server_is_removed_when_the_body_raises(repo, http_server):
    podman = FakePodman()

    with pytest.raises(KeyboardInterrupt):
        with managed(repo, podman, url=http_server):
            raise KeyboardInterrupt

    assert NAME not in podman.containers


def test_gtt_guard_names_the_running_containers(repo):
    podman = FakePodman()
    podman.containers["llama-qwen38"] = {"labels": {}, "running": True}

    with pytest.raises(ServerError, match=r"(?s)GTT used is 2000 MiB.*1000.*llama-qwen38"):
        managed(repo, podman, gtt_mib=2000).__enter__()

    assert "llama-qwen38" in podman.containers
    assert not any(c[0] in ("run", "stop", "rm") for c in podman.calls)


def test_guard_kills_the_server_between_two_health_polls(repo, capsys):
    podman = FakePodman()
    readings = iter([500, 60000, 70000, 80000, 96000])  # before the start, then each 0.2 s
    sleeps, health_polls = [], []
    server = managed(repo, podman, gtt_used=lambda: next(readings), timeout=60, sleep=sleeps.append)

    def check_health():
        health_polls.append(len(sleeps))
        raise ServerError("loading model")

    server.check_health = check_health

    with pytest.raises(ServerError, match=r"GTT used is 96000 MiB of 100000 MiB.*server.gtt_min_margin_mib = 4096"):
        server.__enter__()

    assert server.guard is None  # the memory guard starts when the server is healthy
    assert health_polls == [0]
    assert sleeps == [0.2, 0.2, 0.2]
    commands = [c[0] for c in podman.calls]
    assert ["kill", "-s", "KILL", NAME] in podman.calls
    assert commands.index("kill") < commands.index("stop") < commands.index("rm")
    assert NAME not in podman.containers
    assert (repo / "run" / "server.log").exists()


def test_health_poll_is_each_second_and_gtt_each_fifth_of_a_second(repo, http_server):
    podman = FakePodman()
    readings = sequence(500, 1000, 3000, 2000, 1500, 1200, 900, 800)
    sleeps, health_polls = [], []
    server = managed(repo, podman, url=http_server, gtt_used=readings, sleep=sleeps.append)
    real_check = server.check_health

    def check_health():
        health_polls.append(len(sleeps))
        if len(health_polls) == 1:
            raise ServerError("loading model")
        real_check()

    server.check_health = check_health

    with server:
        info = server.describe()

    assert health_polls == [0, 5]
    assert sleeps == [0.2] * 5
    assert info["gtt_used_load_peak_mib"] == 3000
    assert info["gtt_used_after_load_mib"] == 800
    assert not any(c[0] == "kill" for c in podman.calls)


def test_gtt_margin_comes_from_the_configuration(repo, http_server):
    readings = sequence(500, 99000, 99000)
    margin = "gtt_min_margin_mib = 512\nstart_timeout_s"

    with managed(repo, FakePodman(), url=http_server, gtt_used=readings,
                 **{"start_timeout_s": margin}) as server:
        assert server.describe()["gtt_used_load_peak_mib"] == 99000


def test_server_that_stops_during_the_start(repo):
    podman = FakePodman()
    podman.server_runs = False
    podman.server_log = "error: failed to load model\n"

    with pytest.raises(ServerError, match="(?s)stopped during the start.*failed to load model"):
        managed(repo, podman).__enter__()

    assert NAME not in podman.containers
    assert (repo / "run" / "server.log").exists()


def test_server_that_is_not_healthy_in_time(repo):
    podman = FakePodman()

    with pytest.raises(ServerError, match="not healthy after 0 s"):
        managed(repo, podman, timeout=0).__enter__()

    assert NAME not in podman.containers


def test_podman_run_failure(repo):
    podman = FakePodman()
    podman.run_exit_code = 125

    with pytest.raises(ServerError, match="podman run"):
        managed(repo, podman).__enter__()


def test_container_from_an_earlier_run_needs_replace(repo, http_server):
    podman = FakePodman()
    podman.containers[NAME] = {"labels": {"llm-eval.role": "server"}, "running": False}

    with pytest.raises(ServerError, match="--replace"):
        managed(repo, podman, url=http_server).__enter__()
    assert NAME in podman.containers

    with managed(repo, podman, url=http_server, replace=True):
        assert podman.containers[NAME]["running"] is True
    assert ["rm", NAME] in podman.calls


def test_foreign_container_is_never_removed(repo, http_server):
    podman = FakePodman()
    podman.containers[NAME] = {"labels": {}, "running": True}

    with pytest.raises(ServerError, match="did not start it"):
        managed(repo, podman, url=http_server, replace=True).__enter__()

    assert podman.containers[NAME]["running"] is True
    assert not any(c[0] in ("stop", "rm") for c in podman.calls)


@pytest.mark.parametrize("file", ["q4/m-00002-of-00002.gguf", "mtp/d.gguf"])
def test_missing_model_file(repo, file):
    podman = FakePodman()
    (repo.parent / "models" / file).unlink()

    with pytest.raises(ServerError, match=file):
        managed(repo, podman).__enter__()

    assert not any(c[0] == "run" for c in podman.calls)


def test_missing_chat_template(repo):
    (repo / "templates" / "t.jinja").unlink()

    with pytest.raises(ServerError, match="t.jinja"):
        managed(repo, FakePodman()).__enter__()


def test_template_comes_from_the_repository_of_the_configuration(repo, tmp_path, http_server):
    cfg = load_config(write_config(repo, url=http_server)).server

    with open_server(cfg, tmp_path / "scratch", podman=FakePodman(), root=tmp_path / "other", out_dir=repo / "run",
                     gtt_used=lambda: 500, gtt_total=lambda: 100000, mem_available=lambda: 50000) as server:
        assert f"{repo / 'templates' / 't.jinja'}:/run/chat-template.jinja:ro" in server.info["podman_args"]


def test_failed_remove_is_reported(repo, http_server, capsys):
    podman = FakePodman()
    real_call = podman.call

    def call(args):
        if args[0] == "rm":
            podman.calls.append(args)
            return 2, "Error: helper stopped with SIGSYS\n"
        return real_call(args)

    podman.call = call

    with managed(repo, podman, url=http_server):
        pass

    err = capsys.readouterr().err
    assert "could not remove llm-eval-server" in err and "SIGSYS" in err


def test_second_ctrl_c_does_not_stop_the_cleanup(repo, http_server, capsys):
    podman = FakePodman()
    real_call = podman.call

    def call(args):
        if args[0] == "stop":
            os.kill(os.getpid(), signal.SIGINT)  # a second Ctrl-C
        return real_call(args)

    podman.call = call

    with stop_on_signals():
        with pytest.raises(KeyboardInterrupt):
            with managed(repo, podman, url=http_server):
                os.kill(os.getpid(), signal.SIGHUP)
                sum(range(100))

    assert NAME not in podman.containers
    assert (repo / "run" / "server.log").exists()
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler
    assert f"stopping {NAME}" in capsys.readouterr().err


def test_server_stops_when_the_run_directory_cannot_be_written(repo, http_server):
    podman = FakePodman()
    (repo / "run").write_text("")  # a file, not a directory: run.log and server.log fail

    with managed(repo, podman, url=http_server):
        pass

    assert ["stop", "-t", "60", NAME] in podman.calls
    assert NAME not in podman.containers


def test_signal_during_the_normal_cleanup_stops_the_run_after_it(repo, http_server):
    podman = FakePodman()
    real_call = podman.call

    def call(args):
        if args[0] == "stop":
            os.kill(os.getpid(), signal.SIGTERM)
        return real_call(args)

    podman.call = call

    with stop_on_signals():
        with pytest.raises(KeyboardInterrupt, match="SIGTERM"):
            with managed(repo, podman, url=http_server):
                pass

    assert NAME not in podman.containers
    assert (repo / "run" / "server.log").exists()


@pytest.mark.parametrize("stop", [KeyboardInterrupt, GuardStop])
def test_signal_just_before_the_cleanup_defers_the_signals(repo, http_server, monkeypatch, stop):
    real_defer = server_module.defer_stop_signals
    entered = []

    @contextmanager
    def defer_with_an_early_signal():
        entered.append(1)
        if len(entered) == 1:
            raise stop()  # the signal came before the block
        with real_defer():
            yield

    monkeypatch.setattr(server_module, "defer_stop_signals", defer_with_an_early_signal)
    podman = FakePodman()

    with pytest.raises(stop):
        with managed(repo, podman, url=http_server) as server:
            pass

    assert NAME not in podman.containers
    assert not server.guard.thread.is_alive()


def test_memory_guard_runs_from_the_health_to_the_stop(repo, http_server):
    podman = FakePodman()

    with managed(repo, podman, url=http_server) as server:
        assert server.guard.thread.is_alive()

    assert not server.guard.thread.is_alive()
    assert server.guard.trip is None
    assert not any(c[0] == "kill" for c in podman.calls)


def test_memory_guard_kills_and_removes_the_server(repo, http_server):
    podman = FakePodman()
    podman.server_log = "server log k1\n"
    gtt = {"used": 500}

    with stop_on_signals():
        with pytest.raises(GuardStop):
            with managed(repo, podman, url=http_server, gtt_used=lambda: gtt["used"]) as server:
                server.phase = "probes"
                gtt["used"] = 96000  # 100000 MiB total, margin 4096 MiB
                time.sleep(5)

    commands = [c[0] for c in podman.calls]
    assert commands.index("kill") < commands.index("stop") < commands.index("rm")
    assert NAME not in podman.containers
    assert (repo / "run" / "server.log").read_text() == "server log <redacted>\n"
    assert server.guard.trip["reason"] == "gtt_margin"
    assert server.guard.trip["gtt_used_mib"] == 96000
    assert server.guard.trip["phase"] == "probes"
    assert "MEMORY GUARD: GTT used is 96000 MiB of 100000 MiB" in (repo / "run" / "run.log").read_text()


def test_memory_guard_trip_at_the_healthy_start_removes_the_server(repo, http_server):
    podman = FakePodman()
    limit = "mem_available_min_mib = 60000\nstart_timeout_s"
    server = managed(repo, podman, url=http_server, **{"start_timeout_s": limit})

    with stop_on_signals():
        with pytest.raises(GuardStop):
            with server:
                time.sleep(5)

    assert NAME not in podman.containers
    assert server.guard.trip["phase"] == "start"
    assert server.guard.trip["mem_available_mib"] == 50000
    assert server.guard.trip["limit_mib"] == 60000


def test_stop_signal_after_a_guard_stop_before_the_cleanup_removes_the_server(repo, http_server, monkeypatch):
    real_remove = ManagedServer._remove
    calls = []

    def remove(self):
        calls.append(1)
        if len(calls) == 1:
            send_guard_signal()  # the guard trips before _remove defers the signals
            sum(range(100))
        os.kill(os.getpid(), signal.SIGINT)  # a stop signal before the second try defers the signals
        sum(range(100))
        real_remove(self)

    monkeypatch.setattr(ManagedServer, "_remove", remove)
    podman = FakePodman()

    with stop_on_signals():
        with pytest.raises(GuardStop):
            with managed(repo, podman, url=http_server):
                pass
        with pytest.raises(KeyboardInterrupt, match="SIGINT"):
            end_guard_stop()

    assert NAME not in podman.containers
    assert (repo / "run" / "server.log").exists()


def test_stop_signal_before_the_guard_thread_starts_removes_the_server(repo, http_server, monkeypatch):
    def start(self):
        raise KeyboardInterrupt("SIGINT")  # the handler ran before start_thread started the thread

    monkeypatch.setattr(guard_module.MemoryGuard, "start", start)
    podman = FakePodman()

    with pytest.raises(KeyboardInterrupt):
        with managed(repo, podman, url=http_server):
            pass

    assert NAME not in podman.containers
    assert (repo / "run" / "server.log").exists()


def test_memory_guard_starts_when_the_server_is_healthy(repo, http_server):
    podman = FakePodman()
    server = managed(repo, podman, url=http_server)
    real_call = podman.call
    guard_ran = []

    def call(args):
        if "--version" in args:  # after the healthy /health, during the collection of the server values
            guard_ran.append(server.guard is not None and server.guard.thread.is_alive())
        return real_call(args)

    podman.call = call

    with server:
        pass

    assert guard_ran == [True]
