"""Exercise real child processes without network access or lab dependencies."""

import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from netops_ai.backend.process import run_worker

_SLEEPER = """
import os, pathlib, sys, time
pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))
time.sleep(12)
"""

_WORKER = """
import os, pathlib, subprocess, sys
if os.name == "nt":
    sys.path.insert(0, sys.argv[1])
    from netops_ai.backend.windows_job import join_diagnostic_job
    join_diagnostic_job()
root = pathlib.Path(sys.argv[2])
root.joinpath("worker").write_text(str(os.getpid()))
child = subprocess.Popen(
    [sys.executable, "-B", "-c", sys.argv[3], str(root / "child")],
    stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
)
child.wait()
"""


def _running(pid: int) -> bool:
    if os.name == "nt":
        import ctypes as ct
        from ctypes import wintypes

        kernel = ct.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            if ct.get_last_error() == 87:  # PID no longer exists.
                return False
            raise ct.WinError(ct.get_last_error())
        try:
            return kernel.WaitForSingleObject(handle, 0) != 0
        finally:
            kernel.CloseHandle(handle)

    try:
        # A terminated orphan can briefly await reaping by PID 1.
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):
        # The PID can disappear before open (ENOENT) or during the stat read (ESRCH).
        return False


@unittest.skipUnless(sys.platform in {"win32", "linux"}, "Windows or Linux process checks")
class WorkerProcessTests(unittest.TestCase):
    def test_timeout_stops_worker_and_descendant(self) -> None:
        source = Path(__file__).resolve().parents[1] / "src"
        with TemporaryDirectory() as folder:
            args = [sys.executable, "-B", "-c", _WORKER, str(source), folder, _SLEEPER]
            start = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                run_worker(args, payload=b"{}", env=_environment(), timeout=3)
            self.assertLess(time.monotonic() - start, 8)
            pids = [int(Path(folder, name).read_text()) for name in ("worker", "child")]
            deadline = time.monotonic() + 2
            while any(map(_running, pids)) and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertFalse(any(map(_running, pids)))

    def test_success_returns_worker_output(self) -> None:
        args = [sys.executable, "-B", "-c", "import sys; print(sys.stdin.read())"]
        output = run_worker(args, payload=b"ok", env=_environment(), timeout=5)
        self.assertEqual(output.strip(), b"ok")


def _environment() -> dict[str, str]:
    return {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR") if key in os.environ}
