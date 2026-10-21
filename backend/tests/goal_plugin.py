"""Gắn test với goal check của scorecard production (plan production 21/10/2026).

Test chứng minh một check được đánh dấu `@pytest.mark.goal("B1")` (một hoặc nhiều mã check). Runner
`tools/goal/run.mjs` chạy `pytest -m goal --goal-report=<file>` rồi gộp kết quả theo mã check cùng E2E
(`@goal:<mã>` trong tên test Playwright). Chạy được với pytest-xdist: mã check đi theo report qua
`user_properties`, chỉ tiến trình điều phối ghi file.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

GOAL_PROPERTY = "goal"
_RESULTS: list[dict] = []


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--goal-report",
        default=None,
        help="Ghi kết quả các test có marker goal ra file JSON (theo mã check của scorecard).",
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "goal(*ids): test chứng minh goal check của scorecard production, ví dụ goal('B1')"
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        ids = sorted({check for marker in item.iter_markers("goal") for check in marker.args})
        if ids:
            item.user_properties.append((GOAL_PROPERTY, ids))


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    ids = next((value for key, value in report.user_properties if key == GOAL_PROPERTY), None)
    if not ids:
        return
    # Một test có ba pha: ghi pha call, và pha setup/teardown khi pha đó hỏng hoặc skip test.
    if report.when == "call" or report.failed or (report.when == "setup" and report.skipped):
        _RESULTS.append({"nodeid": report.nodeid, "checks": list(ids), "outcome": report.outcome, "when": report.when})


def pytest_sessionfinish(session: pytest.Session) -> None:
    path = session.config.getoption("--goal-report")
    if not path or hasattr(session.config, "workerinput"):
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"tests": _RESULTS}, ensure_ascii=False, indent=2), encoding="utf-8")
