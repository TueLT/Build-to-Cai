"""Spec 113: ô CSV của bản xuất audit chống CSV injection; hạn tải bản xuất và ân hạn xóa tổ chức validate lúc khởi động;
thứ tự xóa bảng theo khóa ngoại."""

from datetime import UTC, datetime

import pytest

from persistence.org_deletion import KEPT_TABLES, purged_tables
from persistence.org_export import org_column_of
from persistence.schema import metadata
from runtime_config import ConfigurationError, org_deletion_grace_days, org_export_retention_days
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


def test_deletion_grace_days_defaults_to_fourteen_and_rejects_out_of_range(monkeypatch):
    monkeypatch.delenv("CAI_ORG_DELETION_GRACE_DAYS", raising=False)
    assert org_deletion_grace_days() == 14
    monkeypatch.setenv("CAI_ORG_DELETION_GRACE_DAYS", "1")
    assert org_deletion_grace_days() == 1
    for raw in ("0", "31", "x", "-1"):
        monkeypatch.setenv("CAI_ORG_DELETION_GRACE_DAYS", raw)
        with pytest.raises(ConfigurationError):
            org_deletion_grace_days()


def test_purge_covers_every_org_table_and_deletes_referencing_tables_first():
    order = [table.name for table, _column in purged_tables()]
    org_tables = {table.name for table in metadata.sorted_tables if org_column_of(table) is not None}
    assert set(order) == org_tables - set(KEPT_TABLES) - {"orgs"}
    assert set(KEPT_TABLES) <= org_tables
    position = {name: index for index, name in enumerate(order)}
    for table, _column in purged_tables():
        for key in table.foreign_keys:
            target = key.column.table.name
            if target in position and target != table.name:
                assert position[table.name] < position[target], (table.name, target)
