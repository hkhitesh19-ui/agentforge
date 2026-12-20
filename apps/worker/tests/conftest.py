from __future__ import annotations

import os

# Tests use a dedicated Redis database so a running dev worker cannot steal jobs.
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")
