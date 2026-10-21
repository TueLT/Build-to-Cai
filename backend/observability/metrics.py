"""Metric của app dạng CloudWatch Embedded Metric Format (Spec 103 §3): một dòng JSON trên stdout, driver awslogs của ECS
đưa vào CloudWatch Logs và CloudWatch tách thành metric (namespace `cAI`, dimension `Environment`). Không cần SDK hay
quyền PutMetricData. Bật bằng `CAI_WORKER_METRICS_ENABLED=true` (worker leader); local không ghi gì.
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Mapping

NAMESPACE = "cAI"
ENABLED_ENV = "CAI_WORKER_METRICS_ENABLED"


def metrics_enabled(environ=None) -> bool:
    return (environ or os.environ).get(ENABLED_ENV, "").strip().lower() in ("1", "true", "yes")


def emf_line(metrics: Mapping[str, float], *, units: Mapping[str, str] | None = None,
             environment: str | None = None, timestamp_ms: int | None = None) -> str:
    environment = environment or os.environ.get("CAI_DEPLOYMENT_NAME") or "local"
    units = units or {}
    document: dict[str, object] = {
        "_aws": {
            "Timestamp": timestamp_ms if timestamp_ms is not None else int(time.time() * 1000),
            "CloudWatchMetrics": [{
                "Namespace": NAMESPACE,
                "Dimensions": [["Environment"]],
                "Metrics": [{"Name": name, "Unit": units.get(name, "Count")} for name in metrics],
            }],
        },
        "Environment": environment,
    }
    document.update({name: float(value) for name, value in metrics.items()})
    return json.dumps(document, separators=(",", ":"))


def emit(metrics: Mapping[str, float], *, units: Mapping[str, str] | None = None, stream=None) -> None:
    if not metrics:
        return
    out = stream or sys.stdout
    out.write(emf_line(metrics, units=units) + "\n")
    out.flush()
