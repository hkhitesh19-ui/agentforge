"""Run untrusted Python in a subprocess with hard resource limits.

The subprocess gets an isolated interpreter (`-I`), a scrubbed environment, its
own process group, a memory ceiling, a CPU ceiling, a file-size ceiling and a
wall-clock timeout. It runs as the container's unprivileged user.

Residual risk: the sandbox container still shares a Docker network, so code
that opens a socket is not blocked by these limits. Deployments that need
egress isolation must add it at the container or network layer.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import resource
import signal
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

MAX_OUTPUT_BYTES = 16_384
SAFE_ENV = {
    "PATH": "/usr/local/bin:/usr/bin:/bin",
    "PYTHONHASHSEED": "0",
    "PYTHONDONTWRITEBYTECODE": "1",
    "LANG": "C.UTF-8",
}


@dataclass(frozen=True)
class ExecutionResult:
    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool
    duration_ms: int


def _apply_limits(memory_mb: int, cpu_seconds: int) -> None:
    memory = memory_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1024 * 1024, 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _decode(raw: bytes) -> str:
    return raw[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace")


async def execute_python(
    code: str,
    *,
    timeout_seconds: float = 5.0,
    memory_mb: int = 256,
) -> ExecutionResult:
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="agentforge-sandbox-") as tmp:
        script = Path(tmp) / "main.py"
        script.write_text(code, encoding="utf-8")
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            str(script),
            cwd=tmp,
            env={**SAFE_ENV, "HOME": tmp},
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            preexec_fn=lambda: _apply_limits(memory_mb, int(timeout_seconds) + 1),
            start_new_session=True,
        )
        timed_out = False
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout_seconds)
        except TimeoutError:
            timed_out = True
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            stdout, stderr = await process.communicate()

    return ExecutionResult(
        stdout=_decode(stdout),
        stderr=_decode(stderr),
        exit_code=process.returncode if process.returncode is not None else -1,
        timed_out=timed_out,
        duration_ms=int((time.monotonic() - started) * 1000),
    )
