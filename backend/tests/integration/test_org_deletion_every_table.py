"""Job xóa tổ chức trên MỌI bảng có cột org (Spec 113 §3, plan B6), không chỉ danh sách bảng của test_org_deletion.py.

Bảng mới của PR sau (một bảng có cột `org_id` là bảng của tenant) phải được job xóa dọn mà không ai nhớ thêm vào test.
Test sinh một dòng cho mỗi bảng có cột org mà fixture chưa có dòng, theo metadata (cột bắt buộc, khóa ngoại tới dòng
đã có của org, CHECK dạng `IN (...)`), rồi lên lịch xóa, tới hạn, chạy job: không còn dòng nào của tenant. Bảng không
sinh được dòng làm test đỏ (thêm cách sinh ở `_value`, hoặc khai bảng ở `KEPT_TABLES` kèm lý do nếu nó được giữ lại).
Nguồn: buổi diễn tập tích hợp ngày 23/10/2026 (mọi PR đang mở trên một nhánh).
"""

import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import (
    ARRAY, BigInteger, Boolean, CheckConstraint, Date, Float, Integer, LargeBinary, Numeric, SmallInteger, Text,
    insert, select,
)
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.exc import DBAPIError

from persistence.blobs import default_blob_store
from persistence.org_deletion import KEPT_TABLES
from persistence.schema import PgVector, metadata, orgs
from test_org_deletion import URL, FakeForget, deletion_row, drain, make_due, rows_of
from test_spaces import ADMIN, h, root  # noqa: F401

# Lần thử đầu chỉ gửi cột bắt buộc: SQLAlchemy cảnh báo khóa chính chưa có giá trị trước khi lần thử sau gửi đủ cột.
pytestmark = [pytest.mark.goal("B6"), pytest.mark.filterwarnings("ignore::sqlalchemy.exc.SAWarning")]

_IN = re.compile(r"\"?(\w+)\"?\s+IN\s*\(([^)]*)\)", re.IGNORECASE)
_PEOPLE = ("principal_id", "created_by", "updated_by", "requested_by", "actor_id", "user_id")


def _org_columns(table) -> list:
    return [c for c in table.columns if "org" in c.name and isinstance(c.type, Text)]


def _choices(table) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for constraint in table.constraints:
        if isinstance(constraint, CheckConstraint):
            for column, values in _IN.findall(str(constraint.sqltext)):
                out.setdefault(column, re.findall(r"'([^']*)'", values))
    return out


class _Parents:
    """Dòng cha cho khóa ngoại: dòng vừa sinh của test, không thì dòng đã có của org (fixture). Một dòng cho mỗi bảng
    cha, nên khóa ngoại nhiều cột trỏ đúng một dòng."""

    def __init__(self, owner_engine, org: str):
        self.owner_engine, self.org = owner_engine, org
        self.rows: dict[str, dict] = {}

    def value(self, column):
        parent = next(iter(column.foreign_keys)).column
        if parent.table.name == "principals":
            return ADMIN
        if parent.table.name not in self.rows:
            org_cols = _org_columns(parent.table)
            if not org_cols:
                return None
            with self.owner_engine.connect() as conn:
                row = conn.execute(select(parent.table).where(org_cols[0] == self.org).limit(1)).mappings().first()
            if row is None:
                return None
            self.rows[parent.table.name] = dict(row)
        return self.rows[parent.table.name].get(parent.name)


def _value(column, table, org: str, parents: _Parents, choices: dict[str, list[str]]):
    if isinstance(column.type, Text) and "org" in column.name:
        return org
    if column.foreign_keys:
        return parents.value(column)
    if choices.get(column.name):
        return choices[column.name][0]
    kind = column.type
    if isinstance(kind, Text) and column.name.endswith(_PEOPLE):
        return ADMIN
    if isinstance(kind, ARRAY):
        return [org]
    if isinstance(kind, Text):
        return f"rh-{table.name[:12]}-{column.name[:12]}-{uuid.uuid4().hex[:10]}"
    if isinstance(kind, Boolean):
        return False
    if isinstance(kind, (Integer, BigInteger, SmallInteger, Numeric, Float)):
        return 1
    if isinstance(kind, TIMESTAMP):
        return datetime.now(UTC) + timedelta(days=1)
    if isinstance(kind, Date):
        return datetime.now(UTC).date()
    if isinstance(kind, JSONB):
        return {}
    if isinstance(kind, LargeBinary):
        return b"x"
    if isinstance(kind, PG_UUID):
        return uuid.uuid4()
    if isinstance(kind, PgVector):
        return "[" + ",".join(["0"] * kind.dimension) + "]"
    return None


def _seed(owner_engine, org: str) -> dict[str, str]:
    """Một dòng cho mỗi bảng có cột org mà fixture chưa có dòng; trả lỗi của bảng không sinh được."""
    parents = _Parents(owner_engine, org)
    failed: dict[str, str] = {}
    present = rows_of(owner_engine, [org])
    for table in metadata.sorted_tables:  # cha trước con
        org_cols = _org_columns(table)
        if not org_cols or table.name in KEPT_TABLES or table.name in present or table is orgs:
            continue
        choices = _choices(table)
        required = {c.name: _value(c, table, org, parents, choices) for c in table.columns
                    if (not c.nullable and c.server_default is None and c.autoincrement is not True) or c in org_cols}
        everything = {c.name: _value(c, table, org, parents, choices) for c in table.columns
                      if c.server_default is None or c in org_cols}
        error = None
        for values in ({k: v for k, v in required.items() if v is not None},
                       {k: v for k, v in everything.items() if v is not None}):
            try:
                with owner_engine.begin() as conn:
                    conn.execute(insert(table).values(**values))
                parents.rows[table.name] = values
                error = None
                break
            except DBAPIError as exc:
                error = str(exc.orig).splitlines()[0][:160]
        if error:
            failed[table.name] = error
    return failed


def test_purge_removes_a_row_from_every_table_with_an_org_column(root, engine, owner_engine):
    client, org = root
    failed = _seed(owner_engine, org)
    assert not failed, f"không sinh được dòng cho bảng có cột org (sửa `_value` hoặc khai KEPT_TABLES): {failed}"
    tenant_tables = {table.name for table in metadata.sorted_tables
                     if _org_columns(table) and table.name not in KEPT_TABLES and table is not orgs}
    before = rows_of(owner_engine, [org], skip=set(KEPT_TABLES))
    assert tenant_tables <= set(before), sorted(tenant_tables - set(before))

    with engine.connect() as conn:
        name = conn.execute(select(orgs.c.name).where(orgs.c.org_id == org)).scalar_one()
    assert client.post(URL, headers=h(ADMIN, org), json={"confirm_org_name": name}).status_code == 202
    make_due(engine, org)
    drain(engine, default_blob_store(), FakeForget())
    row = deletion_row(engine, org)
    assert row["status"] == "purged", (row["status"], row["error_code"])
    assert rows_of(owner_engine, [org], skip=set(KEPT_TABLES)) == {}
