"""Trạng thái tài liệu của space và tự nạp corpus Drive (Spec 093) trên PostgreSQL + HTTP thật.

Spec 176: kho tri thức đã tháo (hàng space không còn trạng thái corpus, worker không tự nạp); test legacy gọi thẳng
`CorpusAutoloader` và bật lại đường kho tri thức cho mục cần chú ý của Tổng quan.

Org gốc dựng từ `_sample` có 7 corpus Drive (`tai-lieu-1`…`tai-lieu-7`, mỗi corpus một thư mục tổng hợp); admin mở một
space từ cùng định nghĩa. Loader giả (thư mục `folder-5`…`folder-7` lỗi `google_reauth_required`), không gọi Google;
trạng thái tài khoản Google của org lấy từ server Google fake của phiên test (chưa link = `not_connected`).
"""

import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import create_app
from knowledge.chunking import Document
from knowledge.corpus_autoload import AUTOLOAD_ACTOR, CorpusAutoloader
from knowledge.documents import SourceUnavailable
from knowledge.drive_corpus import HINTS, CorpusSnapshotStore, CorpusSourceError, LoadedCorpus, pinned_documents
from persistence.schema import corpus_snapshots, corpus_states, orgs
from task_services.corpora import drive_statuses
from task_services.platform import PlatformServices
from template.loader import load_definition_dir
from template.people import MemberProfile
from template.repository import current_pin, load_template, policy_repository
from template.store import TemplateStore
from tests.mcp_support import link_fake_account
from tests.template_fixtures import FIXTURE_TEMPLATES

# Spec 176: kho tri thức legacy.
pytestmark = pytest.mark.usefixtures("legacy_knowledge")

REPO = Path(__file__).resolve().parents[3]
ADMIN, TEACHER = "user-sd-admin", "user-sd-teacher"
V1 = "/api/v1/admin/spaces"
OVERVIEW = "/api/v1/admin/overview"
CORPORA = [f"tai-lieu-{n}" for n in range(1, 8)]
BROKEN = {"folder-5", "folder-6", "folder-7"}


def definition_with_seven_corpora(tmp_path: Path):
    directory = tmp_path / "_sample"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample", directory)
    template_file = directory / "template.yaml"
    data = yaml.safe_load(template_file.read_text(encoding="utf-8"))
    data["slots"] = {"kho": {"type": "drive_folder"}}
    template_file.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    corpora = directory / "corpora.yaml"
    extra = "".join(f"""
  - corpus_id: {corpus_id}
    description: Tài liệu tổng hợp {n}
    source:
      connector: workspace_drive
      params: {{server_ref: "directory:google-workspace", folder_id: "folder-{n}"}}
    strategy: full_context
    max_tokens: 2000
    readers: [ops-manager, org-admin]
""" for n, corpus_id in enumerate(CORPORA, start=1))
    corpora.write_text(corpora.read_text(encoding="utf-8") + extra, encoding="utf-8")
    return load_definition_dir(directory)


def user(principal_id: str, name: str, roles: list[str]) -> MemberProfile:
    return MemberProfile(principal_id=principal_id, kind="user", display_name=name, position="Người mẫu",
                         responsibilities="", reports_to_principal_id=None, supervisor_principal_id=None,
                         availability="available", role_ids=tuple(roles))


def h(principal: str, org: str | None = None) -> dict[str, str]:
    return {"X-Dev-User": principal, "Idempotency-Key": uuid.uuid4().hex} | ({"X-CAI-Org": org} if org else {})


class FakeLoader:
    """Mỗi thư mục một tài liệu tổng hợp; thư mục trong `broken` lỗi với `code`."""

    def __init__(self, broken: set[str] = frozenset(), code: str = "google_reauth_required") -> None:
        self.broken, self.code, self.calls = set(broken), code, []

    def load(self, org_id, params):
        self.calls.append((org_id, params.folder_id))
        if params.folder_id in self.broken:
            raise CorpusSourceError(self.code, "lỗi tổng hợp của test")
        return LoadedCorpus(documents=[Document(document_id=f"doc-{params.folder_id}", title="Tài liệu",
                                                text="Nội dung tổng hợp.", version="v1")],
                            entries=[{"name": "Tài liệu"}], skipped=[])


@pytest.fixture
def space(engine, monkeypatch, tmp_path):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_CONFIG_DIR", str(REPO / "configs"))
    org = f"org-sd-{uuid.uuid4().hex[:8]}"
    definition = definition_with_seven_corpora(tmp_path)
    template = definition.render(org, {"kho": "folder-root"})
    people = (user(ADMIN, "Quản trị trường", ["org-admin", "ops-manager"]), user(TEACHER, "Giảng viên", []))
    agents = tuple(MemberProfile(principal_id=a.member_id, kind="agent", display_name=a.display_name,
                                 position=a.position, responsibilities="", reports_to_principal_id=None,
                                 supervisor_principal_id=ADMIN, availability="available", role_ids=())
                   for a in template.agents)
    TemplateStore(engine).seed(template, people + agents, created_by="test", definition=definition,
                               slot_values={"kho": "folder-root"})
    app = create_app()
    app.state.services = PlatformServices(engine, policies=policy_repository(engine))
    with TestClient(app) as client:
        with engine.connect() as conn:
            template_id = conn.execute(select(orgs.c.template_id).where(orgs.c.org_id == org)).scalar_one()
        opened = client.post(V1, headers=h(ADMIN, org), json={
            "name": "Lớp A", "template_id": template_id, "slot_values": {"kho": "folder-a"},
            "members": [{"member_id": TEACHER, "role_ids": ["ops-manager"]}]})
        assert opened.status_code == 201, opened.text
        yield client, org, opened.json()["org_id"]


def space_row(client, org: str, space_id: str) -> dict:
    response = client.get(V1, headers=h(ADMIN, org))
    assert response.status_code == 200, response.text
    return next(item for item in response.json()["items"] if item["org_id"] == space_id)


def statuses(engine, org: str):
    with engine.connect() as conn:
        template = load_template(conn, org, current_pin(conn, org).version)
    return {item.corpus.corpus_id: item for item in drive_statuses(engine, template)}


def test_space_row_and_overview_show_documents_not_loaded(space, engine, google_fake_server):
    """AC1–AC2: space mới → 7 corpus chưa thử; một lượt tự nạp nạp 4, 3 lỗi kết nối lại → "4/7" + gợi ý, Tổng quan có
    mục tài liệu của space và mục kết nối Google (org gốc chưa kết nối)."""
    client, org, space_id = space
    assert "corpora" not in space_row(client, org, space_id)  # Spec 176: hàng space không còn trạng thái corpus
    assert [(corpus_id, item.ready, item.attempted) for corpus_id, item in statuses(engine, space_id).items()] == [
        (corpus_id, False, False) for corpus_id in CORPORA]

    loader = FakeLoader(BROKEN)
    summaries = CorpusAutoloader(engine, org_id=org, loader=loader, account=lambda *args: False).run_once()
    mine = [item for item in summaries if item["org_id"] == space_id]
    assert sorted((item["corpus_id"], item["ok"]) for item in mine) == [
        (corpus_id, n <= 4) for n, corpus_id in enumerate(CORPORA, start=1)]
    # Org gốc và space cùng 7 corpus; cả hai đọc Drive qua kết nối của org gốc (Spec 087 §8).
    assert sorted(loader.calls) == sorted([(org, f"folder-{n}") for n in range(1, 8)] * 2)
    with engine.connect() as conn:
        creators = set(conn.execute(select(corpus_snapshots.c.created_by)
                                    .where(corpus_snapshots.c.org_id == space_id)).scalars())
    assert creators == {AUTOLOAD_ACTOR}

    loaded = statuses(engine, space_id)
    assert sorted(corpus_id for corpus_id, item in loaded.items() if item.ready) == CORPORA[:4]
    assert all(item.attempted and item.error_code == "google_reauth_required"
               for corpus_id, item in loaded.items() if corpus_id in {"tai-lieu-5", "tai-lieu-6", "tai-lieu-7"})

    body = client.get(OVERVIEW, headers=h(ADMIN, org)).json()
    documents = {item["org_id"]: item for item in body["attention"] if item["kind"] == "documents_not_loaded"}
    assert documents[space_id] == {
        "kind": "documents_not_loaded", "org_id": space_id, "name": "Lớp A", "detail": "google_reauth_required",
        "hint": HINTS["google_reauth_required"], "pending": 3, "total": 7}
    assert documents[org]["pending"] == 3  # org gốc dùng cùng định nghĩa, cùng loader giả
    (connection,) = [item for item in body["attention"] if item["kind"] == "connection_needs_reconnect"]
    assert (connection["org_id"], connection["detail"], connection["hint"]) == (
        org, "not_connected", HINTS["google_not_connected"])

    # Kết nối Google của org gốc → mục kết nối biến mất; sửa xong tài liệu → mục tài liệu biến mất.
    assert link_fake_account(google_fake_server, org).status_code == 303
    loader.broken.clear()
    later = datetime.now(UTC) + timedelta(seconds=61)
    CorpusAutoloader(engine, org_id=org, loader=loader, account=lambda *args: True, now=lambda: later).run_once()
    body = client.get(OVERVIEW, headers=h(ADMIN, org)).json()
    assert body["attention"] == []
    assert all(item.ready for item in statuses(engine, space_id).values())


def test_overview_has_no_documents_item_once_knowledge_is_unwired(space, engine, monkeypatch):
    """Spec 176: kho tri thức đã tháo → Tổng quan không nhắc nạp tài liệu (cả org gốc lẫn space) dù corpus chưa nạp, và
    kết nối Google chỉ dùng cho corpus không còn là "đang dùng"."""
    from knowledge import legacy

    monkeypatch.setattr(legacy, "WIRED", False)
    client, org, _ = space
    body = client.get(OVERVIEW, headers=h(ADMIN, org)).json()
    assert body["attention"] == []


def test_autoload_waits_for_the_google_account_and_backs_off_other_errors(space, engine):
    """AC3: lỗi Google → chỉ nạp khi tài khoản kết nối và cách lần trước ≥ 60 giây; lỗi khác → sau 15 phút; hỏi tài
    khoản một lần mỗi lượt cho mỗi org kết nối. Version Template mới (đổi người) → thử lại ngay."""
    client, org, space_id = space
    loader = FakeLoader({f"folder-{n}" for n in range(1, 8)}, code="google_not_connected")
    CorpusAutoloader(engine, org_id=org, loader=loader, account=lambda *args: False).run_once()
    assert all(item.error_code == "google_not_connected" for item in statuses(engine, space_id).values())

    asked: list[tuple[str, str]] = []

    def account(connection, directory_id, connected=True):
        asked.append((connection, directory_id))
        return connected

    loader.calls.clear()
    now = datetime.now(UTC)
    CorpusAutoloader(engine, org_id=org, loader=loader, account=account, now=lambda: now).run_once()
    assert loader.calls == []  # chưa đủ 60 giây
    later = now + timedelta(seconds=61)
    CorpusAutoloader(engine, org_id=org, loader=loader, account=lambda c, d: account(c, d, False),
                     now=lambda: later).run_once()
    assert loader.calls == [] and asked == [(org, "google-workspace")]  # một lần cho org gốc + space

    loader.broken, loader.code = {"folder-7"}, "not_found"
    CorpusAutoloader(engine, org_id=org, loader=loader, account=account, now=lambda: later).run_once()
    assert {item.corpus.corpus_id for item in statuses(engine, space_id).values() if not item.ready} == {"tai-lieu-7"}
    assert statuses(engine, space_id)["tai-lieu-7"].error_code == "not_found"

    loader.calls.clear()
    CorpusAutoloader(engine, org_id=org, loader=loader, account=account,
                     now=lambda: datetime.now(UTC) + timedelta(minutes=5)).run_once()
    assert loader.calls == []
    loader.broken.clear()
    CorpusAutoloader(engine, org_id=org, loader=loader, account=account,
                     now=lambda: datetime.now(UTC) + timedelta(minutes=16)).run_once()
    assert sorted(loader.calls) == [(org, "folder-7"), (org, "folder-7")]  # org gốc và space, qua kết nối org gốc
    assert all(item.ready for item in statuses(engine, space_id).values())

    # Corpus lỗi gặp version mới của space (đổi người): coi như chưa thử, lượt kế nạp ngay dù chưa hết 15 phút.
    loader.broken, loader.code = {"folder-1"}, "not_found"
    with engine.begin() as conn:
        conn.execute(corpus_states.update().where(corpus_states.c.org_id == space_id,
                                                  corpus_states.c.corpus_id == "tai-lieu-1")
                     .values(status="pending", snapshot_id=None, last_error_code="not_found",
                             last_attempt_at=datetime.now(UTC)))
    assert statuses(engine, space_id)["tai-lieu-1"].attempted
    version = space_row(client, org, space_id)["template_version"]
    changed = client.put(f"{V1}/{space_id}/members", headers=h(ADMIN, org), json={
        "members": [{"member_id": TEACHER, "role_ids": ["ops-manager", "reviewer"]}],
        "expected_template_version": version})
    assert changed.status_code == 200, changed.text
    assert statuses(engine, space_id)["tai-lieu-1"].attempted is False
    loader.calls.clear()
    CorpusAutoloader(engine, org_id=org, loader=loader, account=account).run_once()
    assert loader.calls == [(org, "folder-1")]


def test_disabled_space_is_not_autoloaded(space, engine):
    client, org, space_id = space
    version = space_row(client, org, space_id)["template_version"]
    assert client.patch(f"{V1}/{space_id}", headers=h(ADMIN, org),
                        json={"status": "disabled", "expected_template_version": version}).status_code == 200
    loader = FakeLoader()
    CorpusAutoloader(engine, org_id=org, loader=loader, account=lambda *args: True).run_once()
    assert len(loader.calls) == 7  # chỉ 7 corpus của org gốc
    assert {item["org_id"] for item in client.get(OVERVIEW, headers=h(ADMIN, org)).json()["attention"]
            if item["kind"] == "documents_not_loaded"} == set()


def test_agent_in_a_space_is_pointed_to_admin_spaces(space, engine):
    """AC5: corpus chưa nạp → câu cho agent trong space chỉ tới Quản trị › Spaces; org gốc giữ câu trang Kết nối."""
    _, org, space_id = space
    store = CorpusSnapshotStore(engine)
    messages = {}
    for org_id in (org, space_id):
        with engine.connect() as conn:
            template = load_template(conn, org_id, current_pin(conn, org_id).version)
        corpus = next(item for item in template.corpora if item.corpus_id == "tai-lieu-1")
        with pytest.raises(SourceUnavailable) as raised:
            pinned_documents(store, template, corpus, {})
        messages[org_id] = str(raised.value)
    assert "Quản trị › Spaces" in messages[space_id] and "chưa nạp (pending)" in messages[space_id]
    assert "trang Kết nối" in messages[org] and "Spaces" not in messages[org]


def test_new_fields_keep_the_old_permissions(space):
    """AC6: người không có `space.manage` / `admin.view` không đọc được các trường mới (route cũ, quyền cũ)."""
    client, org, space_id = space
    assert client.get(V1, headers=h(TEACHER, org)).status_code == 403
    assert client.get(OVERVIEW, headers=h(TEACHER, org)).status_code == 403
    # Trong space, giảng viên không có admin.view: không thấy mục cần chú ý của space.
    assert client.get(OVERVIEW, headers=h(TEACHER, space_id)).status_code == 403
