"""Stopping a program that a launcher started, as the ffmpeg shims on Windows do."""

import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from marcarr.common.errors import FFmpegError, JobCancelled

from fanscut import procs
from fanscut.render import ffmpeg
from fanscut.render import plan as rp
from fanscut.render import run as runner

windows = pytest.mark.skipif(sys.platform != "win32", reason="only Windows has these launchers")

# writes down its child's process number, then waits for it like a shim
LAUNCHER = """
import subprocess, sys
child = subprocess.Popen(sys.argv[2:])
open(sys.argv[1], "w").write(str(child.pid))
sys.exit(child.wait())
"""
# holds its output file open and reports progress like ffmpeg, for longer than a test takes
RENDER = """
import sys, time
with open(sys.argv[1], "w") as out:
    for n in range(600):
        print("frame", n, file=out, flush=True)
        print(f"out_time_us={n * 100000}", flush=True)
        time.sleep(0.1)
"""
# says back what it is told, and fails
ECHO = """
import sys
sys.stdout.buffer.write(sys.stdin.buffer.read())
sys.stderr.write("told")
sys.exit(3)
"""


def launched(pid_file: Path, *cmd: str) -> list[str]:
    return [sys.executable, "-c", LAUNCHER, str(pid_file), *cmd]


def is_running(pid: int) -> bool:
    out = subprocess.run(["tasklist", "/NH", "/FO", "CSV", "/FI", f"PID eq {pid}"],
                         capture_output=True, text=True, errors="replace", check=True).stdout
    return f'"{pid}"' in out


@pytest.fixture
def bystander():
    """The same kind of program, started by somebody else."""
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    yield proc
    proc.kill()
    proc.wait()


@windows
def test_cancel_ends_the_program_behind_a_launcher(tmp_path, bystander):
    part, pid = tmp_path / "o.part.mkv", tmp_path / "pid"
    plan = rp.RenderPlan("encode", "", str(tmp_path / "o.mkv"), str(part),
                         launched(pid, sys.executable, "-c", RENDER, str(part)), {}, 60.0)
    cancel = threading.Event()

    def progress(_p):
        if pid.exists() and pid.read_text():
            assert part.exists() and is_running(int(pid.read_text()))
            cancel.set()

    with pytest.raises(JobCancelled):
        runner.execute(plan, tmp_path, progress, cancel)
    assert not part.exists()
    assert not is_running(int(pid.read_text()))
    assert bystander.poll() is None


@windows
def test_timeout_ends_the_program_behind_a_launcher(tmp_path):
    part, pid = tmp_path / "o.part.mkv", tmp_path / "pid"
    for seconds in (3, 10, 20):  # a busy machine may need longer to get to the child
        began = time.monotonic()
        with pytest.raises(FFmpegError, match="timed out"):
            ffmpeg.run_capture(launched(pid, sys.executable, "-c", RENDER, str(part)), seconds)
        assert time.monotonic() - began < seconds + 20  # the child alone would take a minute
        if part.exists() and pid.exists() and pid.read_text():
            break
    assert not is_running(int(pid.read_text()))
    part.unlink()  # nothing has it open


@windows
def test_a_program_still_stops_when_windows_refuses_a_job(monkeypatch):
    monkeypatch.setattr(procs, "_new_job", lambda: None)
    with procs.start([sys.executable, "-c", "import time; time.sleep(60)"]) as running:
        running.stop()
        assert running.proc.wait(timeout=5) != 0


def test_run_is_subprocess_run_with_the_output_captured():
    r = procs.run([sys.executable, "-c", ECHO], 30, input=b"in \xff")
    assert (r.returncode, r.stdout, r.stderr) == (3, b"in \xff", b"told")
    r = procs.run([sys.executable, "-c", "print('text')"], 30, text=True)
    assert (r.returncode, r.stdout.strip(), r.stderr) == (0, "text", "")
    with pytest.raises(FileNotFoundError):
        procs.run(["definitely-not-a-program"], 30)
    with pytest.raises(subprocess.TimeoutExpired):
        procs.run([sys.executable, "-c", "import time; time.sleep(60)"], 0.5)
