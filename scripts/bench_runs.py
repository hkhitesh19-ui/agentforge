"""Repeatable latency benchmark for AgentForge runs (honest sample reporting)."""

from __future__ import annotations

import argparse
import json
import math
import time
import urllib.request


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((p / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 1)


def run_benchmark(*, base_url: str, workflow_id: str, provider: str, model: str | None, samples: int) -> dict[str, object]:
    latencies: list[float] = []
    for _ in range(samples):
        t0 = time.perf_counter()
        payload = {
            "workflowId": workflow_id,
            "provider": provider,
            "model": model,
            "input": {"intent": "order_status", "orderId": "1001", "question": "Where is 1001?"},
        }
        req = urllib.request.Request(
            f"{base_url.rstrip('/')}/api/v1/runs",
            data=json.dumps(payload).encode(),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            run_id = json.loads(resp.read().decode())["runId"]

        while True:
            with urllib.request.urlopen(f"{base_url.rstrip('/')}/api/v1/runs/{run_id}", timeout=20) as poll:
                status = json.loads(poll.read().decode())["status"]
            if status in ("succeeded", "failed", "cancelled"):
                break
            time.sleep(0.05)
        latencies.append((time.perf_counter() - t0) * 1000.0)

    summary: dict[str, object] = {
        "n": samples,
        "provider": provider,
        "model": model,
        "min_ms": round(min(latencies), 1),
        "median_ms": percentile(latencies, 50),
        "max_ms": round(max(latencies), 1),
    }
    if samples >= 20:
        summary["p95_ms"] = percentile(latencies, 95)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--workflow-id", required=True)
    parser.add_argument("--provider", default="mock")
    parser.add_argument("--model", default=None)
    parser.add_argument("--n", type=int, default=20)
    args = parser.parse_args()
    print(json.dumps(run_benchmark(base_url=args.base_url, workflow_id=args.workflow_id, provider=args.provider, model=args.model, samples=args.n)))
