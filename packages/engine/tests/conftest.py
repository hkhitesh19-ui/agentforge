from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
FIXTURES_DIR = REPO_ROOT / "packages" / "shared-schema" / "fixtures"

# Tests use a dedicated Redis database so a running dev worker cannot steal jobs.
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")


@pytest.fixture
def load_fixture() -> Callable[[str], Any]:
    def _load(relative_path: str) -> Any:
        return json.loads((FIXTURES_DIR / relative_path).read_text(encoding="utf-8"))

    return _load
