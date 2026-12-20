import pytest

from sandbox.executor import execute_python


async def test_returns_stdout_and_exit_code() -> None:
    result = await execute_python("print(2 + 2)")

    assert result.stdout.strip() == "4"
    assert result.exit_code == 0
    assert result.timed_out is False


async def test_reports_python_errors() -> None:
    result = await execute_python("raise ValueError('boom')")

    assert result.exit_code != 0
    assert "ValueError" in result.stderr
    assert result.timed_out is False


async def test_kills_code_that_exceeds_the_timeout() -> None:
    result = await execute_python("while True:\n    pass", timeout_seconds=0.5)

    assert result.timed_out is True
    assert result.exit_code != 0
    assert result.duration_ms < 5_000


async def test_memory_ceiling_is_enforced() -> None:
    result = await execute_python("x = bytearray(200 * 1024 * 1024)", memory_mb=64)

    assert result.exit_code != 0
    assert "MemoryError" in result.stderr


async def test_environment_is_scrubbed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTFORGE_TEST_SECRET", "should-not-leak")

    result = await execute_python(
        "import os\nprint(os.environ.get('AGENTFORGE_TEST_SECRET', 'missing'))"
    )

    assert result.stdout.strip() == "missing"


async def test_output_is_capped() -> None:
    result = await execute_python("print('a' * 200000)")

    assert len(result.stdout) <= 16_384
