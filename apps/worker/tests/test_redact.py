from worker.redact import redact_url


def test_url_without_password_is_unchanged() -> None:
    assert redact_url("redis://localhost:6379/0") == "redis://localhost:6379/0"


def test_password_is_replaced_but_host_is_kept() -> None:
    redacted = redact_url("redis://default:supersecret@redis.internal:6380/2")

    assert "supersecret" not in redacted
    assert redacted == "redis://default:***@redis.internal:6380/2"


def test_password_only_url_is_masked() -> None:
    redacted = redact_url("postgresql+asyncpg://agentforge:hunter2@db:5432/agentforge")

    assert "hunter2" not in redacted
    assert redacted == "postgresql+asyncpg://agentforge:***@db:5432/agentforge"
