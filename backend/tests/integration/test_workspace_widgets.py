"""Workspace theo người (Spec 068 phase 1–2) qua API thật trên PostgreSQL: thẻ widget cá nhân, bố cục, state, thẻ Template.

Phủ acceptance 1–9 phần chạy tự động được: ghim thẻ rồi đọc lại từ một client khác (trình duyệt khác) — cùng thẻ, vị trí,
cỡ; state; `dev:clear-chats` xoá hội thoại + file nguồn mà thẻ vẫn còn HTML (blob không bị dọn); "Dựng lại" ra version 2,
version cũ bất biến, state của version cũ không dùng nữa (Q1); hai tab cùng sửa bố cục (409 kèm bản hiện hành → gộp → lưu
lại); người khác nhận 404; kiểm file/HTML/state (422/413, không nhận `html`); header của route content; thẻ Template theo
role (Q3), cùng state gắn digest. Org `org-sample-files` dùng bản sao `_sample_files` có thêm thư mục `widgets/`.

Dữ liệu tổng hợp; không gọi model/Docker.
"""

import shutil
import subprocess
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select, text

from api.main import create_app
from harness.runtime.sandbox import docker_backend
from harness.runtime.types import widget_document
from persistence import workspace as workspace_repo
from persistence.blobs import default_blob_store
from persistence.sandbox import PgRunConversationFiles
from persistence.schema import (
    conversation_files, conversations, execution_scopes, runs, template_current, workspace_layouts,
    workspace_widget_states, workspace_widget_versions,
)
from task_services import workspace as workspace_service
from task_services.workspace import compact_layout
from task_services.platform import PlatformServices
from template.errors import TemplateError
from template.loader import load_template_dir
from template.people import bind_people, load_people_file
from template.repository import policy_repository
from template.store import TemplateStore
from tests.template_fixtures import FIXTURE_PEOPLE, FIXTURE_TEMPLATES

ORG = "org-sample-files"
OWNER, OTHER, ADMIN = "user-files-owner", "user-files-other", "user-files-admin"
WS = "/api/v1/me/workspace"
CARD = '<div class="k-grid"><div class="k-stat"><div class="k-label">Đơn trễ</div><div class="k-value">12</div></div></div>'
TODO = ('<ul class="k-list"><li><label><input type="checkbox"> Việc 1</label></li></ul>'
        '<script>var cai = window.caiCard; cai.saveState({done: [true]});</script>')
ORG_CARD = '<!--cai-widget {"title": "Báo cáo file", "description": "Thẻ mẫu", "roles": ["file-owner"]}-->\n<p>chỉ owner</p>\n'
SHARED_CARD = ('<!--cai-widget {"title": "Hướng dẫn chung", "default_size": "s", "default_in_workspace": true}-->\n'
               '<p>mọi member</p>\n')


def headers(user: str) -> dict[str, str]:
    return {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex}


def seed(engine, directory) -> int:
    template = load_template_dir(directory)
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(template_current.c.org_id == ORG)).scalar_one_or_none()
    profiles = bind_people(load_people_file(FIXTURE_PEOPLE), template)
    return TemplateStore(engine).seed(template, profiles, created_by="test", force_new_version=seeded is not None).version


def reset_workspace(engine) -> None:
    """Bố cục và state của người trong org (bảng đổi được); widget/version bất biến nên test không giả định thư viện rỗng."""
    with engine.begin() as conn:
        for table in (workspace_layouts, workspace_widget_states):
            conn.execute(table.delete().where(table.c.org_id == ORG))


@pytest.fixture(scope="module")
def template_dir(tmp_path_factory):
    directory = tmp_path_factory.mktemp("tpl") / "_sample_files"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample_files", directory)
    (directory / "widgets").mkdir()
    (directory / "widgets" / "bao-cao-file.widget.html").write_text(ORG_CARD, encoding="utf-8", newline="\n")
    (directory / "widgets" / "huong-dan-chung.widget.html").write_text(SHARED_CARD, encoding="utf-8", newline="\n")
    return directory


@pytest.fixture(scope="module")
def client(engine, template_dir):
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
        monkeypatch.setenv("CAI_ENV", "test")
        monkeypatch.setenv("CAI_SANDBOX_BACKEND", "openai_code_interpreter")  # `_sample_files` bind sandbox_run
        seed(engine, template_dir)
        reset_workspace(engine)
        app = create_app()
        app.state.services = PlatformServices(engine, policies=policy_repository(engine))
        with TestClient(app) as test_client:
            yield test_client
        reset_workspace(engine)
        seed(engine, FIXTURE_TEMPLATES / "_sample_files")


@pytest.fixture
def conversation(engine):
    """Hội thoại riêng của OWNER có một run gốc đã xong (agent lưu file thẻ vào hội thoại qua run này)."""
    suffix = uuid.uuid4().hex[:10]
    conversation_id, scope, run_id = f"conv-ws-{suffix}", f"scope-ws-{suffix}", f"run-ws-{suffix}"
    with engine.begin() as conn:
        conn.execute(insert(conversations).values(conversation_id=conversation_id, org_id=ORG, created_by=OWNER,
                                                  target_agent_id="file-lead"))
        conn.execute(insert(execution_scopes).values(scope_ref=scope, org_id=ORG, initiator_user_id=OWNER))
        conn.execute(insert(runs).values(run_id=run_id, org_id=ORG, initiator_id=OWNER, agent_id="file-lead",
                                         execution_scope_ref=scope, conversation_id=conversation_id,
                                         objective="FIXTURE", status="succeeded"))
    return {"conversation_id": conversation_id, "run_id": run_id}


def agent_file(engine, conversation, html: str, *, title: str = "Đơn trễ", name: str | None = None) -> str:
    files = PgRunConversationFiles(engine, max_file_bytes=200_000, max_saved_per_run=50)
    row = files.save(run_id=conversation["run_id"], agent_id="file-lead", name=name or f"{uuid.uuid4().hex[:8]}.widget.html",
                     content=widget_document(title, html).encode(), sources=[])
    return row["file_id"]


def pin(client, file_id: str, user: str = OWNER, **body):
    return client.post(f"{WS}/widgets", headers=headers(user), json={"file_id": file_id, **body})


def test_pinned_card_is_the_same_in_another_browser_with_html_and_safe_headers(client, engine, conversation):
    file_id = agent_file(engine, conversation, CARD)
    created = pin(client, file_id, prompt="Đơn trễ tuần này")
    assert created.status_code == 201, created.text
    widget, layout = created.json()["widget"], created.json()["layout"]
    assert widget["ref"] == f"user:{widget['widget_id']}" and widget["version"] == 1 and widget["title"] == "Đơn trễ"
    assert widget["source"] == {"kind": "widget_render", "file_id": file_id,
                                "conversation_id": conversation["conversation_id"], "run_id": conversation["run_id"],
                                "agent_id": "file-lead", "prompt": "Đơn trễ tuần này"}
    assert layout["items"][0] == {"ref": widget["ref"], "x": 0, "y": 0, "w": 6, "h": 6}  # góc trên trái, cỡ vừa
    # Ghim lại cùng file: không tạo widget mới.
    again = pin(client, file_id)
    assert again.status_code == 201 and again.json()["widget"]["widget_id"] == widget["widget_id"]
    # Đổi cỡ + dời xuống cuối rồi đọc ở "trình duyệt khác" (client mới, cùng người): giống hệt.
    others = [item for item in layout["items"] if item["ref"] != widget["ref"]]
    bottom = max((item["y"] + item["h"] for item in others), default=0)
    items = compact_layout([*others, {"ref": widget["ref"], "x": 0, "y": bottom, "w": 12, "h": 9}])
    saved = client.put(f"{WS}/layout", headers=headers(OWNER), json={"items": items, "expected_version": layout["version"]})
    assert saved.status_code == 200, saved.text
    with TestClient(client.app) as other_browser:
        view = other_browser.get(WS, headers=headers(OWNER)).json()
        content = other_browser.get(f"{WS}/widgets/{widget['ref']}/content", headers=headers(OWNER))
    assert view["layout"] == saved.json()
    assert widget["widget_id"] in {item["widget_id"] for item in view["widgets"]}
    assert "html" not in view["widgets"][0]  # GET /me/workspace không kèm HTML
    assert content.status_code == 200 and content.text == CARD  # chỉ đoạn HTML, bỏ dòng đầu <!--cai-widget …-->
    assert content.headers["content-type"] == "text/html; charset=utf-8"
    assert content.headers["content-security-policy"] == "default-src 'none'; sandbox"
    assert content.headers["x-content-type-options"] == "nosniff"
    assert content.headers["cache-control"].startswith("private")
    assert content.headers["etag"] == f'"{widget["html_sha256"]}"'
    cached = client.get(f"{WS}/widgets/{widget['ref']}/content",
                        headers={**headers(OWNER), "If-None-Match": content.headers["etag"]})
    assert cached.status_code == 304


def test_card_state_survives_reload_and_conflicts_return_the_server_copy(client, engine, conversation):
    widget = pin(client, agent_file(engine, conversation, TODO, title="Việc cần làm")).json()["widget"]
    url = f"{WS}/states/{widget['ref']}"
    state = {"done": [True, True, False], "added": ["Gọi kho"], "filter": "all"}
    first = client.put(url, headers=headers(OWNER), json={"state": state, "widget_version": "1", "expected_version": 0})
    assert first.status_code == 200 and first.json() == {"state": state, "version": 1, "widget_version": "1"}
    assert client.get(WS, headers=headers(OWNER)).json()["states"][widget["ref"]] == first.json()
    stale = client.put(url, headers=headers(OWNER), json={"state": {"done": []}, "widget_version": "1", "expected_version": 0})
    assert stale.status_code == 409 and stale.json()["code"] == "version_conflict"
    assert stale.json()["current"] == first.json()
    too_large = client.put(url, headers=headers(OWNER), json={
        "state": {"note": "x" * 20_001}, "widget_version": "1", "expected_version": 1})
    assert too_large.status_code == 413 and too_large.json()["code"] == "state_too_large"
    # Widget platform không có state.
    assert client.put(f"{WS}/states/platform:action", headers=headers(OWNER), json={
        "state": {}, "widget_version": "1", "expected_version": 0}).status_code == 404


def test_rebuild_adds_immutable_version_and_starts_with_empty_state(client, engine, conversation):
    widget = pin(client, agent_file(engine, conversation, TODO, title="Việc cần làm")).json()["widget"]
    ref = widget["ref"]
    client.put(f"{WS}/states/{ref}", headers=headers(OWNER), json={"state": {"done": [True]}, "widget_version": "1",
                                                                     "expected_version": 0})
    rebuilt = client.post(f"{WS}/widgets/{widget['widget_id']}/versions", headers=headers(OWNER),
                          json={"file_id": agent_file(engine, conversation, CARD, title="Việc cần làm (mới)")})
    assert rebuilt.status_code == 201, rebuilt.text
    assert rebuilt.json()["widget"]["version"] == 2 and rebuilt.json()["widget"]["title"] == "Việc cần làm (mới)"
    with engine.connect() as conn:
        versions = conn.execute(select(workspace_widget_versions.c.version).where(
            workspace_widget_versions.c.widget_id == widget["widget_id"]).order_by(
            workspace_widget_versions.c.version)).scalars().all()
    assert versions == [1, 2]
    for statement in ("UPDATE workspace_widget_versions SET title = 'sửa' WHERE widget_id = :w AND version = 1",
                      "DELETE FROM workspace_widget_versions WHERE widget_id = :w AND version = 1"):
        with pytest.raises(Exception, match="immutable"), engine.begin() as conn:
            conn.execute(text(statement), {"w": widget["widget_id"]})
    assert client.get(f"{WS}/widgets/{ref}/content", headers=headers(OWNER)).text == CARD
    # Q1: state của version 1 không dùng cho version 2; lưu với widget_version cũ → 409.
    state = client.get(WS, headers=headers(OWNER)).json()["states"][ref]
    assert state == {"state": None, "version": 1, "widget_version": None}
    old = client.put(f"{WS}/states/{ref}", headers=headers(OWNER), json={"state": {"x": 1}, "widget_version": "1",
                                                                           "expected_version": 1})
    assert old.status_code == 409 and old.json()["code"] == "widget_version_conflict"
    fresh = client.put(f"{WS}/states/{ref}", headers=headers(OWNER), json={"state": {"x": 1}, "widget_version": "2",
                                                                             "expected_version": 1})
    assert fresh.status_code == 200 and fresh.json()["widget_version"] == "2"


def test_version_limit(client, engine, conversation, monkeypatch):
    monkeypatch.setattr(workspace_service, "MAX_VERSIONS", 2)
    widget = pin(client, agent_file(engine, conversation, CARD)).json()["widget"]
    url = f"{WS}/widgets/{widget['widget_id']}/versions"
    assert client.post(url, headers=headers(OWNER), json={"file_id": agent_file(engine, conversation, CARD)}).status_code == 201
    third = client.post(url, headers=headers(OWNER), json={"file_id": agent_file(engine, conversation, CARD)})
    assert third.status_code == 422 and third.json()["code"] == "too_many_versions"


def test_two_tabs_editing_layout_merge_after_409(client, engine, conversation):
    reset_workspace(engine)
    base = client.get(WS, headers=headers(OWNER)).json()["layout"]
    assert base["version"] == 0  # chưa lưu: bố cục mặc định (platform + thẻ Template default_in_workspace)
    assert [item["ref"] for item in base["items"]][-1] == "template:huong-dan-chung"
    # Tab A ghim một thẻ mới (góc trên trái); tab B (bản cũ) đổi cỡ một widget platform.
    pinned = pin(client, agent_file(engine, conversation, CARD)).json()
    tab_b = [{**item, "w": 4, "h": 6} if item["ref"] == "platform:agents" else item for item in base["items"]]
    conflict = client.put(f"{WS}/layout", headers=headers(OWNER), json={"items": tab_b, "expected_version": 0})
    assert conflict.status_code == 409 and conflict.json()["code"] == "version_conflict"
    current = conflict.json()["current"]
    assert current == pinned["layout"]
    # Web gộp theo ref: giữ widget tab A vừa thêm, áp thay đổi cỡ của tab B, rồi lưu lần nữa.
    merged = [{**item, "w": 4, "h": 6} if item["ref"] == "platform:agents" else item for item in current["items"]]
    saved = client.put(f"{WS}/layout", headers=headers(OWNER), json={"items": merged, "expected_version": current["version"]})
    assert saved.status_code == 200 and saved.json()["items"] == merged
    assert pinned["widget"]["ref"] in {item["ref"] for item in saved.json()["items"]}
    invalid = client.put(f"{WS}/layout", headers=headers(OWNER), json={
        "items": [{"ref": "user:wg_khong-co", "x": 0, "y": 0, "w": 6, "h": 6}], "expected_version": saved.json()["version"]})
    assert invalid.status_code == 422 and invalid.json()["code"] == "layout_invalid"


def test_layout_saved_before_the_grid_converts_on_read_and_is_saved_as_grid(client, engine):
    """Bố cục cũ `{ref, size}` trong JSONB: đọc ra dạng lưới (cỡ → ô, xếp theo thứ tự đã lưu), không migration; lần lưu
    sau ghi dạng mới."""
    reset_workspace(engine)
    old = [{"ref": "platform:agents", "size": "l"}, {"ref": "user:wg_da-xoa", "size": "m"},
           {"ref": "platform:action", "size": "s"}, {"ref": "platform:overview", "size": "m"}]
    with engine.begin() as conn:
        assert workspace_repo.save_layout(conn, ORG, OWNER, old, 0) == 1
    layout = client.get(WS, headers=headers(OWNER)).json()["layout"]
    assert layout == {"version": 1, "items": [
        {"ref": "platform:agents", "x": 0, "y": 0, "w": 12, "h": 9},
        {"ref": "platform:action", "x": 0, "y": 9, "w": 4, "h": 6},  # widget đã xoá bị bỏ trước khi xếp
        {"ref": "platform:overview", "x": 4, "y": 9, "w": 6, "h": 6},
    ]}
    saved = client.put(f"{WS}/layout", headers=headers(OWNER), json={"items": layout["items"], "expected_version": 1})
    assert saved.status_code == 200, saved.text
    with engine.connect() as conn:
        assert workspace_repo.load_layout(conn, ORG, OWNER).items == layout["items"]


def test_archive_hides_widget_and_removes_it_from_layout(client, engine, conversation):
    widget = pin(client, agent_file(engine, conversation, CARD)).json()["widget"]
    archived = client.patch(f"{WS}/widgets/{widget['widget_id']}", headers=headers(OWNER), json={"archived": True})
    assert archived.status_code == 200 and archived.json()["widget"]["archived"] is True
    view = client.get(WS, headers=headers(OWNER)).json()
    assert widget["widget_id"] not in {item["widget_id"] for item in view["widgets"]}
    assert widget["ref"] not in {item["ref"] for item in view["layout"]["items"]}
    assert client.get(f"{WS}/widgets/{widget['ref']}/content", headers=headers(OWNER)).status_code == 404
    renamed = client.patch(f"{WS}/widgets/{widget['widget_id']}", headers=headers(OWNER),
                           json={"archived": False, "title": "Tên tự đặt"})
    assert renamed.json()["widget"]["archived"] is False and renamed.json()["widget"]["title"] == "Tên tự đặt"


def test_other_member_gets_404_and_never_sees_the_owners_widgets(client, engine, conversation):
    file_id = agent_file(engine, conversation, CARD)
    widget = pin(client, file_id).json()["widget"]
    calls = [
        ("GET", f"{WS}/widgets/{widget['ref']}/content", None),
        ("POST", f"{WS}/widgets/{widget['widget_id']}/versions", {"file_id": file_id}),
        ("PATCH", f"{WS}/widgets/{widget['widget_id']}", {"archived": True}),
        ("PUT", f"{WS}/states/{widget['ref']}", {"state": {}, "widget_version": "1", "expected_version": 0}),
        ("POST", f"{WS}/widgets", {"file_id": file_id}),  # file thuộc hội thoại OTHER không đọc được
    ]
    for method, url, body in calls:
        response = client.request(method, url, json=body, headers=headers(OTHER))
        assert response.status_code == 404, (method, url, response.text)
    view = client.get(WS, headers=headers(OTHER)).json()
    assert view["widgets"] == [] and not [item for item in view["layout"]["items"] if item["ref"].startswith("user:")]
    other_layout = client.put(f"{WS}/layout", headers=headers(OTHER), json={
        "items": [{"ref": widget["ref"], "x": 0, "y": 0, "w": 6, "h": 6}], "expected_version": view["layout"]["version"]})
    assert other_layout.status_code == 422


def test_only_agent_widget_files_with_clean_html_are_accepted(client, engine, conversation):
    upload = client.post(f"/api/v1/conversations/{conversation['conversation_id']}/files", headers=headers(OWNER),
                         files={"file": ("bang.csv", b"a,b\n1,2\n", "text/csv")})
    assert upload.status_code == 201, upload.text
    not_widget = pin(client, upload.json()["file_id"])
    assert not_widget.status_code == 422 and not_widget.json()["code"] == "not_a_widget_file"
    plain_agent = PgRunConversationFiles(engine, max_file_bytes=200_000, max_saved_per_run=50).save(
        run_id=conversation["run_id"], agent_id="file-lead", name="ghi-chu.txt", content=b"x", sources=[])
    assert pin(client, plain_agent["file_id"]).json()["code"] == "not_a_widget_file"
    for html, needle in (("<script>fetch('/api/v1/tasks')</script>", "fetch"),
                         ('<link href="http://evil.example/a.css">', "http"),
                         ("<script>localStorage.setItem('a', 1)</script>", "localStorage")):
        rejected = pin(client, agent_file(engine, conversation, html))
        assert rejected.status_code == 422 and rejected.json()["code"] == "widget_html_invalid", html
        assert needle in rejected.json()["message"]
    smuggled = client.post(f"{WS}/widgets", headers=headers(OWNER), json={"file_id": "cf_x", "html": "<p>x</p>"})
    assert smuggled.status_code == 422  # extra=forbid: server không nhận HTML từ client


def test_template_cards_follow_roles_and_keep_state_by_digest(client, engine, template_dir):
    owner = client.get(WS, headers=headers(OWNER)).json()
    other = client.get(WS, headers=headers(OTHER)).json()
    assert {item["ref"] for item in owner["template_widgets"]} == {"template:bao-cao-file", "template:huong-dan-chung"}
    assert {item["ref"] for item in other["template_widgets"]} == {"template:huong-dan-chung"}  # roles rỗng = mọi member
    card = next(item for item in owner["template_widgets"] if item["ref"] == "template:bao-cao-file")
    assert card["title"] == "Báo cáo file" and card["description"] == "Thẻ mẫu" and card["default_size"] == "m"
    assert client.get(f"{WS}/widgets/template:bao-cao-file/content", headers=headers(OWNER)).text == "<p>chỉ owner</p>\n"
    assert client.get(f"{WS}/widgets/template:bao-cao-file/content", headers=headers(OTHER)).status_code == 404
    saved = client.put(f"{WS}/states/template:bao-cao-file", headers=headers(OWNER), json={
        "state": {"seen": True}, "widget_version": card["revision"], "expected_version": 0})
    assert saved.status_code == 200 and saved.json()["widget_version"] == card["html_sha256"]
    bottom = max((item["y"] + item["h"] for item in owner["layout"]["items"]), default=0)
    added = client.put(f"{WS}/layout", headers=headers(OWNER), json={
        "items": [*owner["layout"]["items"], {"ref": "template:bao-cao-file", "x": 0, "y": bottom, "w": 12, "h": 9}],
        "expected_version": owner["layout"]["version"]})
    assert added.status_code == 200, added.text
    # Blob HTML của thẻ Template nằm trong kho của org, `template_blobs` giữ nó khỏi GC.
    assert default_blob_store().exists(ORG, card["html_sha256"])


def test_template_with_invalid_card_is_rejected_with_the_file_named(template_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "openai_code_interpreter")
    broken = tmp_path / "_sample_files"
    shutil.copytree(template_dir, broken)
    (broken / "widgets" / "goi-mang.widget.html").write_text(
        '<!--cai-widget {"title": "Gọi mạng", "roles": ["khong-co-role"]}-->\n<script>fetch("https://x.example")</script>\n',
        encoding="utf-8", newline="\n")
    with pytest.raises(TemplateError) as error:
        load_template_dir(broken)
    lines = str(error.value).splitlines()
    assert any(line.startswith("widgets/goi-mang.widget.html: <root>:") and "mạng" in line for line in lines), lines
    assert any(line.startswith("widgets/goi-mang.widget.html: roles[0]:") for line in lines), lines


def test_clear_chats_keeps_pinned_card_and_its_html(client, engine, conversation, database_url, monkeypatch, tmp_path):
    from scripts import clear_conversations

    html = f'<div class="k-note">Thẻ riêng {uuid.uuid4().hex}</div>'
    file_id = agent_file(engine, conversation, html)
    widget = pin(client, file_id).json()["widget"]
    # Docker CLI giả (không container nào): script vẫn dọn sandbox mồ côi như thật nhưng không gọi Docker của máy dev.
    monkeypatch.setattr(docker_backend, "cli_runner",
                        lambda args, *, timeout=None: subprocess.CompletedProcess(args, 0, b"", b""))
    monkeypatch.setenv("CAI_SANDBOX_WORKSPACE_DIR", str(tmp_path / "ws"))
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_DATABASE_URL", database_url)
    assert clear_conversations.main(["--conversation", conversation["conversation_id"], "--yes", "--force"]) == 0
    with engine.connect() as conn:
        assert conn.execute(select(conversation_files.c.file_id).where(conversation_files.c.file_id == file_id)).first() is None
        assert conn.execute(select(runs.c.run_id).where(runs.c.run_id == conversation["run_id"])).first() is None
    # Thẻ vẫn trong thư viện và bố cục, HTML vẫn đọc được (blob cùng sha256 với file đã xoá không bị dọn).
    view = client.get(WS, headers=headers(OWNER)).json()
    assert widget["ref"] in {item["ref"] for item in view["layout"]["items"]}
    content = client.get(f"{WS}/widgets/{widget['ref']}/content", headers=headers(OWNER))
    assert content.status_code == 200 and content.text == html
    assert default_blob_store().exists(ORG, widget["html_sha256"])
