"""The fanscut command line: what starts the server, and what is refused."""

import os
import socket
import subprocess
import sys
import time
import urllib.request

import pytest
import uvicorn

from fanscut import cli


@pytest.fixture
def config_file(cfg, tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    path.write_text(
        f"paths:\n  data_dir: {cfg.paths.data_dir}\n  output_dir: {cfg.paths.output_dir}\n"
        "catalogues:\n  offline: true\nmarcarr:\n  url: \"\"\n"
    )
    monkeypatch.delenv("FANSCUT_CONFIG", raising=False)
    monkeypatch.delenv("FANSCUT_DATA_DIR", raising=False)
    monkeypatch.setattr("fanscut.logs.setup", lambda _dir: None)  # no log file left open
    return path


@pytest.fixture
def started(monkeypatch):
    """Every uvicorn.run call, without running a server."""
    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.append(kw))
    return calls


def test_no_command_starts_the_server_like_serve(config_file, started, monkeypatch):
    # The Windows launcher: only FANSCUT_CONFIG is set, and there are no arguments.
    monkeypatch.setenv("FANSCUT_CONFIG", str(config_file))
    assert cli.main([]) == 0
    assert cli.main(["serve"]) == 0
    bare, serve = started
    assert bare == serve
    assert (bare["host"], bare["port"]) == ("127.0.0.1", 6464)
    assert "reload" not in bare


def test_no_command_keeps_the_config_option(config_file, started):
    config_file.write_text(config_file.read_text() + "server:\n  port: 7001\n")
    assert cli.main(["--config", str(config_file)]) == 0
    assert started[0]["port"] == 7001


def test_serve_takes_host_and_port(config_file, started):
    args = ["--config", str(config_file), "serve", "--host", "0.0.0.0", "--port", "7002"]  # noqa: S104
    assert cli.main(args) == 0
    assert (started[0]["host"], started[0]["port"]) == ("0.0.0.0", 7002)  # noqa: S104


@pytest.mark.parametrize("argv", [["nonsense"], ["--nonsense"], ["--port", "7003"]])
def test_an_unknown_command_or_option_is_refused(argv, started, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2
    assert "usage: fanscut" in capsys.readouterr().err
    assert started == []


def test_the_module_without_arguments_answers(config_file, tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    config_file.write_text(config_file.read_text() + f"server:\n  port: {port}\n")
    log = tmp_path / "out.txt"
    with log.open("wb") as out:
        proc = subprocess.Popen([sys.executable, "-m", "fanscut"], stdout=out, stderr=out,
                                env={**os.environ, "FANSCUT_CONFIG": str(config_file)})
        try:
            deadline = time.monotonic() + 60
            while True:
                assert proc.poll() is None, log.read_text(errors="replace")
                try:
                    url = f"http://127.0.0.1:{port}/healthz"
                    with urllib.request.urlopen(url, timeout=2) as r:  # noqa: S310
                        assert r.status == 200
                    break
                except OSError:
                    assert time.monotonic() < deadline, log.read_text(errors="replace")
                    time.sleep(0.2)
        finally:
            proc.kill()
            proc.wait(10)
