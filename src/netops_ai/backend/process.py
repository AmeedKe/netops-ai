"""Run a diagnostic in a private process tree and reap it on timeout."""

import os
import signal
import subprocess
from contextlib import ExitStack, suppress

if os.name == "nt":
    from netops_ai.backend.windows_job import diagnostic_job


def run_worker(args: list[str], *, payload: bytes, env: dict[str, str], timeout: float) -> bytes:
    with ExitStack() as resources:
        if os.name == "nt":
            name = resources.enter_context(diagnostic_job())
            env = {**env, "NETOPS_WORKER_JOB": name}

        with subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=os.name != "nt",
            env=env,
        ) as process:
            try:
                stdout, _ = process.communicate(payload, timeout=timeout)
            except BaseException:
                # Terminate descendants before draining pipes they might still hold.
                if os.name == "nt":
                    resources.close()
                    process.kill()  # Also covers a launcher or a worker still starting.
                else:
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
                raise
            if process.returncode:
                raise subprocess.CalledProcessError(process.returncode, args)
            return stdout
