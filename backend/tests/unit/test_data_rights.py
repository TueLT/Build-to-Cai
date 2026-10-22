"""Spec 113: ô CSV của bản xuất audit chống CSV injection; hạn tải bản xuất dữ liệu validate lúc khởi động."""

from datetime import UTC, datetime

import pytest

from runtime_config import ConfigurationError, org_export_retention_days
from task_services.admin import csv_cell


@pytest.mark.parametrize(("value", "cell"), [
    ("=SUM(A1)", "'=SUM(A1)"), ("+1", "'+1"), ("-cmd", "'-cmd"), ("@x", "'@x"), ("\tx", "'\tx"), ("\rx", "'\rx"),
    ("bình thường", "bình thường"), (None, ""), (42, "42"),
    (datetime(2026, 10, 22, 1, 2, 3, tzinfo=UTC), "2026-10-22T01:02:03+00:00"),
])
def test_csv_cells_cannot_start_a_formula(value, cell):
    assert csv_cell(value) == cell


def test_export_retention_days_defaults_to_seven_and_rejects_out_of_range(monkeypatch):
    monkeypatch.delenv("CAI_ORG_EXPORT_RETENTION_DAYS", raising=False)
    assert org_export_retention_days() == 7
    monkeypatch.setenv("CAI_ORG_EXPORT_RETENTION_DAYS", "30")
    assert org_export_retention_days() == 30
    for raw in ("0", "31", "x", "-1"):
        monkeypatch.setenv("CAI_ORG_EXPORT_RETENTION_DAYS", raw)
        with pytest.raises(ConfigurationError):
            org_export_retention_days()
