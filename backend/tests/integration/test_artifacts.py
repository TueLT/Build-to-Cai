"""Workspace theo người (Spec 068 phase 1–2) qua API thật trên PostgreSQL: artifact cá nhân, bố cục, state, thẻ Template.

Phủ acceptance 1–9 phần chạy tự động được: ghim thẻ rồi đọc lại từ một client khác (trình duyệt khác) — cùng thẻ, vị trí,
cỡ; state; `dev:clear-chats` xoá hội thoại + file nguồn mà thẻ vẫn còn HTML (blob không bị dọn); "Dựng lại" ra version 2,
version cũ bất biến, state của version cũ không dùng nữa (Q1); hai tab cùng sửa bố cục (409 kèm bản hiện hành → gộp → lưu
lại); người khác nhận 404; kiểm file/HTML/state (422/413, không nhận `html`); header của route content; thẻ Template theo
role (Q3), cùng state gắn digest. Org `org-sample-files` dùng bản sao `_sample_files` có thêm thư mục `artifacts/`.

Số liệu làm mới được (Spec 068 §7, acceptance 12–16; org `org-sample-b` dùng `_sample_b` + thư mục `artifacts/`): ghim thẻ
có `sources` (kiểm với Template hiện hành), "Làm mới" qua gate thật (run neo không model, audit `tool_call` mang run neo,
quyền người xem, nguồn lỗi theo `code`, snapshot theo người xem, 429, 422, 404). `call_tool` của gate được thay bằng server
giả trả JSON; một test chạy fixture MCP server thật (kết quả không phải JSON).

Dữ liệu tổng hợp; không gọi model/Docker.
"""

import json
import shutil
import subprocess
import uuid

import pytest
from fastapi.testclient import TestClient
from mcp.types import CallToolResult, TextContent
from sqlalchemy import insert, select, text

from api.main import create_app
from harness.runtime.sandbox import docker_backend
from harness.runtime.types import artifact_document
from integrations import mcp_gateway as gateway_module
from persistence import workspace as workspace_repo
from persistence.blobs import default_blob_store
from persistence.sandbox import PgRunConversationFiles
from persistence.schema import (
    artifact_data, artifact_states, artifact_versions, artifacts, audit_events, conversation_files, conversations,
    execution_scopes, runs, template_current, workspace_layouts,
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
ARTIFACTS = "/api/v1/me/artifacts"
CARD = '<div class="k-grid"><div class="k-stat"><div class="k-label">Đơn trễ</div><div class="k-value">12</div></div></div>'
TODO = ('<ul class="k-list"><li><label><input type="checkbox"> Việc 1</label></li></ul>'
        '<script>var cai = window.caiCard; cai.saveState({done: [true]});</script>')
ORG_CARD = '<!--cai-artifact {"title": "Báo cáo file", "description": "Thẻ mẫu", "roles": ["file-owner"]}-->\n<p>chỉ owner</p>\n'
SHARED_CARD = ('<!--cai-artifact {"title": "Hướng dẫn chung", "default_size": "s", "default_in_workspace": true}-->\n'
               '<p>mọi member</p>\n')


def headers(user: str) -> dict[str, str]:
    return {"X-Dev-User": user, "Idempotency-Key": uuid.uuid4().hex}


def seed(engine, directory, org: str = ORG) -> int:
    template = load_template_dir(directory)
    with engine.connect() as conn:
        seeded = conn.execute(select(template_current.c.version).where(template_current.c.org_id == org)).scalar_one_or_none()
    profiles = bind_people(load_people_file(FIXTURE_PEOPLE), template)
    return TemplateStore(engine).seed(template, profiles, created_by="test", force_new_version=seeded is not None).version


def reset_workspace(engine) -> None:
    """Bố cục và state của người trong org (bảng đổi được); artifact/version bất biến nên test không giả định thư viện rỗng."""
    with engine.begin() as conn:
        for table in (workspace_layouts, artifact_states):
            conn.execute(table.delete().where(table.c.org_id == ORG))


@pytest.fixture(scope="module")
def template_dir(tmp_path_factory):
    directory = tmp_path_factory.mktemp("tpl") / "_sample_files"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample_files", directory)
    (directory / "artifacts").mkdir()
    (directory / "artifacts" / "bao-cao-file.artifact.html").write_text(ORG_CARD, encoding="utf-8", newline="\n")
    (directory / "artifacts" / "huong-dan-chung.artifact.html").write_text(SHARED_CARD, encoding="utf-8", newline="\n")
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


def agent_file(engine, conversation, html: str, *, title: str = "Đơn trễ", name: str | None = None,
               agent_id: str = "file-lead", **header) -> str:
    """File thẻ agent lưu vào hội thoại; `header`: `sources`, `data`, `data_as_of` ở dòng đầu (Spec 068 §7)."""
    files = PgRunConversationFiles(engine, max_file_bytes=200_000, max_saved_per_run=50)
    row = files.save(run_id=conversation["run_id"], agent_id=agent_id, name=name or f"{uuid.uuid4().hex[:8]}.artifact.html",
                     content=artifact_document(title, html, **header).encode(), sources=[])
    return row["file_id"]


def pin(client, file_id: str, user: str = OWNER, **body):
    return client.post(ARTIFACTS, headers=headers(user), json={"file_id": file_id, **body})


def test_pinned_card_is_the_same_in_another_browser_with_html_and_safe_headers(client, engine, conversation):
    file_id = agent_file(engine, conversation, CARD)
    created = pin(client, file_id, prompt="Đơn trễ tuần này")
    assert created.status_code == 201, created.text
    artifact, layout = created.json()["artifact"], created.json()["layout"]
    assert artifact["ref"] == f"user:{artifact['artifact_id']}" and artifact["version"] == 1 and artifact["title"] == "Đơn trễ"
    assert artifact["source"] == {"kind": "artifact_render", "file_id": file_id,
                                "conversation_id": conversation["conversation_id"], "run_id": conversation["run_id"],
                                "agent_id": "file-lead", "prompt": "Đơn trễ tuần này"}
    assert layout["items"][0] == {"ref": artifact["ref"], "x": 0, "y": 0, "w": 6, "h": 6}  # góc trên trái, cỡ vừa
    # Ghim lại cùng file: không tạo artifact mới.
    again = pin(client, file_id)
    assert again.status_code == 201 and again.json()["artifact"]["artifact_id"] == artifact["artifact_id"]
    # Đổi cỡ + dời xuống cuối rồi đọc ở "trình duyệt khác" (client mới, cùng người): giống hệt.
    others = [item for item in layout["items"] if item["ref"] != artifact["ref"]]
    bottom = max((item["y"] + item["h"] for item in others), default=0)
    items = compact_layout([*others, {"ref": artifact["ref"], "x": 0, "y": bottom, "w": 12, "h": 9}])
    saved = client.put(f"{WS}/layout", headers=headers(OWNER), json={"items": items, "expected_version": layout["version"]})
    assert saved.status_code == 200, saved.text
    with TestClient(client.app) as other_browser:
        view = other_browser.get(WS, headers=headers(OWNER)).json()
        content = other_browser.get(f"{ARTIFACTS}/{artifact['ref']}/content", headers=headers(OWNER))
    assert view["layout"] == saved.json()
    assert artifact["artifact_id"] in {item["artifact_id"] for item in view["artifacts"]}
    assert "html" not in view["artifacts"][0]  # GET /me/workspace không kèm HTML
    assert content.status_code == 200 and content.text == CARD  # chỉ đoạn HTML, bỏ dòng đầu <!--cai-artifact …-->
    assert content.headers["content-type"] == "text/html; charset=utf-8"
    assert content.headers["content-security-policy"] == "default-src 'none'; sandbox"
    assert content.headers["x-content-type-options"] == "nosniff"
    assert content.headers["cache-control"].startswith("private")
    assert content.headers["etag"] == f'"{artifact["html_sha256"]}"'
    cached = client.get(f"{ARTIFACTS}/{artifact['ref']}/content",
                        headers={**headers(OWNER), "If-None-Match": content.headers["etag"]})
    assert cached.status_code == 304


def test_card_state_survives_reload_and_conflicts_return_the_server_copy(client, engine, conversation):
    artifact = pin(client, agent_file(engine, conversation, TODO, title="Việc cần làm")).json()["artifact"]
    url = f"{ARTIFACTS}/{artifact['ref']}/state"
    state = {"done": [True, True, False], "added": ["Gọi kho"], "filter": "all"}
    first = client.put(url, headers=headers(OWNER), json={"state": state, "artifact_version": "1", "expected_version": 0})
    assert first.status_code == 200 and first.json() == {"state": state, "version": 1, "artifact_version": "1"}
    assert client.get(WS, headers=headers(OWNER)).json()["states"][artifact["ref"]] == first.json()
    stale = client.put(url, headers=headers(OWNER), json={"state": {"done": []}, "artifact_version": "1", "expected_version": 0})
    assert stale.status_code == 409 and stale.json()["code"] == "version_conflict"
    assert stale.json()["current"] == first.json()
    too_large = client.put(url, headers=headers(OWNER), json={
        "state": {"note": "x" * 20_001}, "artifact_version": "1", "expected_version": 1})
    assert too_large.status_code == 413 and too_large.json()["code"] == "state_too_large"
    # Widget platform không phải artifact, không có state: `ref` của route artifact chỉ nhận `user:` / `template:`.
    assert client.put(f"{ARTIFACTS}/platform:action/state", headers=headers(OWNER), json={
        "state": {}, "artifact_version": "1", "expected_version": 0}).status_code == 422


def test_rebuild_adds_immutable_version_and_starts_with_empty_state(client, engine, conversation):
    artifact = pin(client, agent_file(engine, conversation, TODO, title="Việc cần làm")).json()["artifact"]
    ref = artifact["ref"]
    client.put(f"{ARTIFACTS}/{ref}/state", headers=headers(OWNER), json={"state": {"done": [True]}, "artifact_version": "1",
                                                                     "expected_version": 0})
    rebuilt = client.post(f"{ARTIFACTS}/{artifact['artifact_id']}/versions", headers=headers(OWNER),
                          json={"file_id": agent_file(engine, conversation, CARD, title="Việc cần làm (mới)")})
    assert rebuilt.status_code == 201, rebuilt.text
    assert rebuilt.json()["artifact"]["version"] == 2 and rebuilt.json()["artifact"]["title"] == "Việc cần làm (mới)"
    with engine.connect() as conn:
        versions = conn.execute(select(artifact_versions.c.version).where(
            artifact_versions.c.artifact_id == artifact["artifact_id"]).order_by(
            artifact_versions.c.version)).scalars().all()
    assert versions == [1, 2]
    for statement in ("UPDATE artifact_versions SET title = 'sửa' WHERE artifact_id = :w AND version = 1",
                      "DELETE FROM artifact_versions WHERE artifact_id = :w AND version = 1"):
        with pytest.raises(Exception, match="immutable"), engine.begin() as conn:
            conn.execute(text(statement), {"w": artifact["artifact_id"]})
    assert client.get(f"{ARTIFACTS}/{ref}/content", headers=headers(OWNER)).text == CARD
    # Q1: state của version 1 không dùng cho version 2; lưu với artifact_version cũ → 409.
    state = client.get(WS, headers=headers(OWNER)).json()["states"][ref]
    assert state == {"state": None, "version": 1, "artifact_version": None}
    old = client.put(f"{ARTIFACTS}/{ref}/state", headers=headers(OWNER), json={"state": {"x": 1}, "artifact_version": "1",
                                                                           "expected_version": 1})
    assert old.status_code == 409 and old.json()["code"] == "artifact_version_conflict"
    fresh = client.put(f"{ARTIFACTS}/{ref}/state", headers=headers(OWNER), json={"state": {"x": 1}, "artifact_version": "2",
                                                                             "expected_version": 1})
    assert fresh.status_code == 200 and fresh.json()["artifact_version"] == "2"


def test_version_limit(client, engine, conversation, monkeypatch):
    monkeypatch.setattr(workspace_service, "MAX_VERSIONS", 2)
    artifact = pin(client, agent_file(engine, conversation, CARD)).json()["artifact"]
    url = f"{ARTIFACTS}/{artifact['artifact_id']}/versions"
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
    # Web gộp theo ref: giữ artifact tab A vừa thêm, áp thay đổi cỡ của tab B, rồi lưu lần nữa.
    merged = [{**item, "w": 4, "h": 6} if item["ref"] == "platform:agents" else item for item in current["items"]]
    saved = client.put(f"{WS}/layout", headers=headers(OWNER), json={"items": merged, "expected_version": current["version"]})
    assert saved.status_code == 200 and saved.json()["items"] == merged
    assert pinned["artifact"]["ref"] in {item["ref"] for item in saved.json()["items"]}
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
        {"ref": "platform:action", "x": 0, "y": 9, "w": 4, "h": 6},  # artifact đã xoá bị bỏ trước khi xếp
        {"ref": "platform:overview", "x": 4, "y": 9, "w": 6, "h": 6},
    ]}
    saved = client.put(f"{WS}/layout", headers=headers(OWNER), json={"items": layout["items"], "expected_version": 1})
    assert saved.status_code == 200, saved.text
    with engine.connect() as conn:
        assert workspace_repo.load_layout(conn, ORG, OWNER).items == layout["items"]


def test_data_saved_before_the_rename_still_shows_and_pins(client, engine, conversation):
    """Spec 084: file hội thoại `.widget.html` (dòng đầu `<!--cai-widget`) lưu trước khi đổi tên vẫn ghim được; version cũ
    giữ `widget_render` trong DB (bất biến) nhưng API trả `artifact_render`."""
    files = PgRunConversationFiles(engine, max_file_bytes=200_000, max_saved_per_run=50)
    old_file = artifact_document("Bản cũ", CARD).replace("<!--cai-artifact ", "<!--cai-widget ", 1)
    row = files.save(run_id=conversation["run_id"], agent_id="file-lead", name=f"{uuid.uuid4().hex[:8]}.widget.html",
                     content=old_file.encode(), sources=[])
    pinned = pin(client, row["file_id"])
    assert pinned.status_code == 201, pinned.text
    artifact = pinned.json()["artifact"]
    assert artifact["title"] == "Bản cũ" and artifact["source"]["kind"] == "artifact_render"
    assert client.get(f"{ARTIFACTS}/{artifact['ref']}/content", headers=headers(OWNER)).text == CARD
    # Version lưu trước migration 0068: dòng mang `widget_render`.
    old_id = f"wg_{uuid.uuid4().hex[:12]}"
    with engine.begin() as conn:
        conn.execute(insert(artifacts).values(org_id=ORG, artifact_id=old_id, owner_principal_id=OWNER, current_version=1))
        conn.execute(insert(artifact_versions).values(
            org_id=ORG, artifact_id=old_id, version=1, title="Thẻ cũ", html_sha256=artifact["html_sha256"],
            size_bytes=artifact["size_bytes"], source_kind="widget_render", created_by=OWNER))
    view = client.get(WS, headers=headers(OWNER)).json()
    old = next(item for item in view["artifacts"] if item["artifact_id"] == old_id)
    assert old["source"]["kind"] == "artifact_render" and old["title"] == "Thẻ cũ"
    assert client.get(f"{ARTIFACTS}/user:{old_id}/content", headers=headers(OWNER)).text == CARD


def test_archive_hides_artifact_and_removes_it_from_layout(client, engine, conversation):
    artifact = pin(client, agent_file(engine, conversation, CARD)).json()["artifact"]
    archived = client.patch(f"{ARTIFACTS}/{artifact['artifact_id']}", headers=headers(OWNER), json={"archived": True})
    assert archived.status_code == 200 and archived.json()["artifact"]["archived"] is True
    view = client.get(WS, headers=headers(OWNER)).json()
    assert artifact["artifact_id"] not in {item["artifact_id"] for item in view["artifacts"]}
    assert artifact["ref"] not in {item["ref"] for item in view["layout"]["items"]}
    assert client.get(f"{ARTIFACTS}/{artifact['ref']}/content", headers=headers(OWNER)).status_code == 404
    renamed = client.patch(f"{ARTIFACTS}/{artifact['artifact_id']}", headers=headers(OWNER),
                           json={"archived": False, "title": "Tên tự đặt"})
    assert renamed.json()["artifact"]["archived"] is False and renamed.json()["artifact"]["title"] == "Tên tự đặt"


def test_other_member_gets_404_and_never_sees_the_owners_artifacts(client, engine, conversation):
    file_id = agent_file(engine, conversation, CARD)
    artifact = pin(client, file_id).json()["artifact"]
    calls = [
        ("GET", f"{ARTIFACTS}/{artifact['ref']}/content", None),
        ("POST", f"{ARTIFACTS}/{artifact['artifact_id']}/versions", {"file_id": file_id}),
        ("PATCH", f"{ARTIFACTS}/{artifact['artifact_id']}", {"archived": True}),
        ("PUT", f"{ARTIFACTS}/{artifact['ref']}/state", {"state": {}, "artifact_version": "1", "expected_version": 0}),
        ("POST", ARTIFACTS, {"file_id": file_id}),  # file thuộc hội thoại OTHER không đọc được
    ]
    for method, url, body in calls:
        response = client.request(method, url, json=body, headers=headers(OTHER))
        assert response.status_code == 404, (method, url, response.text)
    view = client.get(WS, headers=headers(OTHER)).json()
    assert view["artifacts"] == [] and not [item for item in view["layout"]["items"] if item["ref"].startswith("user:")]
    other_layout = client.put(f"{WS}/layout", headers=headers(OTHER), json={
        "items": [{"ref": artifact["ref"], "x": 0, "y": 0, "w": 6, "h": 6}], "expected_version": view["layout"]["version"]})
    assert other_layout.status_code == 422


def test_only_agent_artifact_files_with_clean_html_are_accepted(client, engine, conversation):
    upload = client.post(f"/api/v1/conversations/{conversation['conversation_id']}/files", headers=headers(OWNER),
                         files={"file": ("bang.csv", b"a,b\n1,2\n", "text/csv")})
    assert upload.status_code == 201, upload.text
    not_artifact = pin(client, upload.json()["file_id"])
    assert not_artifact.status_code == 422 and not_artifact.json()["code"] == "not_an_artifact_file"
    plain_agent = PgRunConversationFiles(engine, max_file_bytes=200_000, max_saved_per_run=50).save(
        run_id=conversation["run_id"], agent_id="file-lead", name="ghi-chu.txt", content=b"x", sources=[])
    assert pin(client, plain_agent["file_id"]).json()["code"] == "not_an_artifact_file"
    for html, needle in (("<script>fetch('/api/v1/tasks')</script>", "fetch"),
                         ('<link href="http://evil.example/a.css">', "http"),
                         ("<script>localStorage.setItem('a', 1)</script>", "localStorage")):
        rejected = pin(client, agent_file(engine, conversation, html))
        assert rejected.status_code == 422 and rejected.json()["code"] == "artifact_html_invalid", html
        assert needle in rejected.json()["message"]
    smuggled = client.post(ARTIFACTS, headers=headers(OWNER), json={"file_id": "cf_x", "html": "<p>x</p>"})
    assert smuggled.status_code == 422  # extra=forbid: server không nhận HTML từ client


def test_template_cards_follow_roles_and_keep_state_by_digest(client, engine, template_dir):
    owner = client.get(WS, headers=headers(OWNER)).json()
    other = client.get(WS, headers=headers(OTHER)).json()
    assert {item["ref"] for item in owner["template_artifacts"]} == {"template:bao-cao-file", "template:huong-dan-chung"}
    assert {item["ref"] for item in other["template_artifacts"]} == {"template:huong-dan-chung"}  # roles rỗng = mọi member
    card = next(item for item in owner["template_artifacts"] if item["ref"] == "template:bao-cao-file")
    assert card["title"] == "Báo cáo file" and card["description"] == "Thẻ mẫu" and card["default_size"] == "m"
    assert client.get(f"{ARTIFACTS}/template:bao-cao-file/content", headers=headers(OWNER)).text == "<p>chỉ owner</p>\n"
    assert client.get(f"{ARTIFACTS}/template:bao-cao-file/content", headers=headers(OTHER)).status_code == 404
    saved = client.put(f"{ARTIFACTS}/template:bao-cao-file/state", headers=headers(OWNER), json={
        "state": {"seen": True}, "artifact_version": card["revision"], "expected_version": 0})
    assert saved.status_code == 200 and saved.json()["artifact_version"] == card["html_sha256"]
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
    (broken / "artifacts" / "goi-mang.artifact.html").write_text(
        '<!--cai-artifact {"title": "Gọi mạng", "roles": ["khong-co-role"]}-->\n<script>fetch("https://x.example")</script>\n',
        encoding="utf-8", newline="\n")
    with pytest.raises(TemplateError) as error:
        load_template_dir(broken)
    lines = str(error.value).splitlines()
    assert any(line.startswith("artifacts/goi-mang.artifact.html: <root>:") and "mạng" in line for line in lines), lines
    assert any(line.startswith("artifacts/goi-mang.artifact.html: roles[0]:") for line in lines), lines


def test_clear_chats_keeps_pinned_card_and_its_html(client, engine, conversation, database_url, monkeypatch, tmp_path):
    from scripts import clear_conversations

    html = f'<div class="k-note">Thẻ riêng {uuid.uuid4().hex}</div>'
    file_id = agent_file(engine, conversation, html)
    artifact = pin(client, file_id).json()["artifact"]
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
    assert artifact["ref"] in {item["ref"] for item in view["layout"]["items"]}
    content = client.get(f"{ARTIFACTS}/{artifact['ref']}/content", headers=headers(OWNER))
    assert content.status_code == 200 and content.text == html
    assert default_blob_store().exists(ORG, artifact["html_sha256"])


# --- Spec 068 §7: số liệu làm mới được (org-sample-b, `_sample_b` + thư mục `artifacts/`) ---

ORG_B = "org-sample-b"
DESK_HEAD, DESK_DEPUTY, OPS_LEAD = "user-b-desk-head", "user-b-desk-deputy", "user-b-ops-lead"
TRIAGE, KB, ORCH = "triage-lead", "kb-researcher", "desk-orchestrator"
TICKET = {"key": "ticket", "agent_id": KB, "tool_id": "ticket_lookup", "args": {"ticket_id": "TCK-1001"}}
VIA_TRIAGE = {"key": "triage", "agent_id": TRIAGE, "tool_id": "ticket_lookup", "args": {"ticket_id": "TCK-2002"}}


def card_text(title: str, sources: list[dict] | None = None, **header) -> str:
    fields = {"title": title, **header, **({"sources": sources} if sources is not None else {})}
    return f'<!--cai-artifact {json.dumps(fields, ensure_ascii=False)}-->\n<div id="n"></div>\n'


@pytest.fixture(scope="module")
def desk_template_dir(tmp_path_factory):
    """`_sample_b` + hai thẻ Template có nguồn và một thẻ không nguồn. Triage-lead bind thêm `ticket_lookup` và ops-lead được
    chạy triage-lead (không chạy kb-researcher): người xem có quyền ở agent này mà không có ở agent kia."""
    directory = tmp_path_factory.mktemp("desk") / "_sample_b"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample_b", directory)
    triage = directory / "agents" / "triage-lead.yaml"
    triage.write_text(triage.read_text(encoding="utf-8").replace("tools: []", "tools: [ticket_lookup]"), encoding="utf-8")
    roles = directory / "roles.yaml"
    roles.write_text(roles.read_text(encoding="utf-8").replace(
        "    permissions: []\n\n  - role_id: field-tech",
        "    permissions:\n      - {action: agent.execute, resource: agent:triage-lead}\n\n  - role_id: field-tech", 1),
        encoding="utf-8")
    artifacts = directory / "artifacts"
    artifacts.mkdir()
    for name, text_ in {
        "ticket": card_text("Ticket bàn dịch vụ", [TICKET], description="Thẻ có nguồn"),
        "ticket-desk": card_text("Ticket cho quản lý", [TICKET], roles=["desk-manager"]),
        "hai-nguon": card_text("Hai nguồn", [TICKET, VIA_TRIAGE]),
        "khong-nguon": card_text("Không nguồn"),
    }.items():
        (artifacts / f"{name}.artifact.html").write_text(text_, encoding="utf-8", newline="\n")
    return directory


def reset_desk(engine) -> None:
    with engine.begin() as conn:
        for table in (workspace_layouts, artifact_states, artifact_data):
            conn.execute(table.delete().where(table.c.org_id == ORG_B))


@pytest.fixture(scope="module")
def desk(engine, desk_template_dir):
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
        monkeypatch.setenv("CAI_ENV", "test")
        seed(engine, desk_template_dir, ORG_B)
        reset_desk(engine)
        app = create_app()
        app.state.services = PlatformServices(engine, policies=policy_repository(engine))
        with TestClient(app) as test_client:
            yield test_client
        reset_desk(engine)
        seed(engine, FIXTURE_TEMPLATES / "_sample_b", ORG_B)


class JsonDesk:
    """Thay `call_tool` của gate (server MCP giả trả JSON): ghi lời gọi; `broken`/`plain` đổi kết quả theo ticket."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict, bool]] = []
        self.open = 3
        self.broken: set[str] = set()
        self.plain: dict[str, str] = {}

    def __call__(self, target, settings, remote_tool, args, *, verify=None, meta=None):
        ticket = args.get("ticket_id")
        self.calls.append((remote_tool, dict(args), verify is not None))
        if ticket in self.broken:
            return CallToolResult(content=[TextContent(type="text", text="lỗi server")], isError=True)
        if ticket in self.plain:
            return CallToolResult(content=[TextContent(type="text", text=self.plain[ticket])])
        return CallToolResult(content=[TextContent(type="text", text=json.dumps({"ticket_id": ticket, "open": self.open}))])


@pytest.fixture
def server(monkeypatch):
    fake = JsonDesk()
    monkeypatch.setattr(gateway_module, "call_tool", fake)
    workspace_service._RECENT_REFRESH.clear()
    yield fake
    workspace_service._RECENT_REFRESH.clear()


@pytest.fixture
def desk_conversation(engine):
    """Hội thoại riêng của DESK_HEAD với triage-lead (agent dựng thẻ) có một run gốc đã xong."""
    suffix = uuid.uuid4().hex[:10]
    conversation_id, scope, run_id = f"conv-desk-{suffix}", f"scope-desk-{suffix}", f"run-desk-{suffix}"
    with engine.begin() as conn:
        conn.execute(insert(conversations).values(conversation_id=conversation_id, org_id=ORG_B, created_by=DESK_HEAD,
                                                  target_agent_id=TRIAGE))
        conn.execute(insert(execution_scopes).values(scope_ref=scope, org_id=ORG_B, initiator_user_id=DESK_HEAD))
        conn.execute(insert(runs).values(run_id=run_id, org_id=ORG_B, initiator_id=DESK_HEAD, agent_id=TRIAGE,
                                         execution_scope_ref=scope, conversation_id=conversation_id,
                                         objective="FIXTURE", status="succeeded"))
    return {"conversation_id": conversation_id, "run_id": run_id}


def anchor_runs(engine, agent_id: str, user: str = DESK_HEAD, after=None) -> list:
    """Run neo của "Làm mới" (không hội thoại, không request) của `user` trên `agent_id`, cũ trước mới sau."""
    statement = select(runs).where(runs.c.org_id == ORG_B, runs.c.initiator_id == user, runs.c.agent_id == agent_id,
                                   runs.c.objective.like("Làm mới thẻ%")).order_by(runs.c.created_at)
    with engine.connect() as conn:
        rows = conn.execute(statement).mappings().all()
    return [row for row in rows if after is None or row["run_id"] not in after]


def refresh(client, ref: str, user: str = DESK_HEAD):
    return client.post(f"{ARTIFACTS}/{ref}/refresh", headers=headers(user))


def refresh_now(client, ref: str, user: str = DESK_HEAD):
    """Làm mới không bị thời gian chờ 5 giây (đặt về 0 trong lúc gọi): test không chờ thật và `fetched_at` giữ nguyên."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(workspace_service, "REFRESH_COOLDOWN_SECONDS", 0)
        return refresh(client, ref, user)


def test_template_card_refreshes_with_the_viewers_permissions_through_an_anchor_run(desk, engine, server):
    """Acceptance 13, 15: thẻ Template có nguồn → member đúng role thấy; làm mới gọi lại tool qua gate, audit mang run neo."""
    view = desk.get(WS, headers=headers(DESK_HEAD)).json()
    cards = {item["ref"]: item for item in view["template_artifacts"]}
    assert {"template:ticket", "template:ticket-desk", "template:hai-nguon", "template:khong-nguon"} <= set(cards)
    assert [cards[ref]["refreshable"] for ref in ("template:ticket", "template:hai-nguon", "template:khong-nguon")] == [
        True, True, False]
    ops = {item["ref"] for item in desk.get(WS, headers=headers(OPS_LEAD)).json()["template_artifacts"]}
    assert "template:ticket" in ops and "template:ticket-desk" not in ops  # `roles: [desk-manager]` chỉ cho quản lý
    ref = "template:ticket"
    empty = desk.get(f"{ARTIFACTS}/{ref}/data", headers=headers(DESK_HEAD))
    assert empty.status_code == 200 and empty.json() == {"data": None, "data_as_of": None, "errors": []}
    before = {row["run_id"] for row in anchor_runs(engine, KB)}

    done = refresh(desk, ref)
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["data"] == {"ticket": {"ticket_id": "TCK-1001", "open": 3}} and body["errors"] == []
    assert body["data_as_of"]
    assert server.calls == [("lookup_ticket", {"ticket_id": "TCK-1001"}, True)]  # args đã lưu; lần gọi đầu kiểm manifest
    (anchor,) = anchor_runs(engine, KB, after=before)
    assert (anchor["status"], anchor["conversation_id"], anchor["request_id"]) == ("succeeded", None, None)
    with engine.connect() as conn:
        scope = conn.execute(select(execution_scopes).where(execution_scopes.c.scope_ref == anchor["execution_scope_ref"])
                             ).mappings().one()
        tool_audit = conn.execute(select(audit_events).where(audit_events.c.run_id == anchor["run_id"],
                                                             audit_events.c.event == "tool_call")).mappings().all()
        refreshed = conn.execute(select(audit_events).where(
            audit_events.c.event == "artifact.refreshed", audit_events.c.resource_id == ref,
            audit_events.c.actor_id == DESK_HEAD).order_by(audit_events.c.created_at.desc())).mappings().first()
    assert (scope["initiator_user_id"], scope["agent_id"], scope["parent_scope_ref"]) == (DESK_HEAD, KB, None)
    assert [(row["resource_id"], row["decision"], row["reason_code"], row["agent_id"], row["actor_id"])
            for row in tool_audit] == [("ticket_lookup", "allow", "ok", KB, DESK_HEAD)]
    assert refreshed["reason_code"] == "ok_1_error_0" and "TCK-1001" not in json.dumps(dict(refreshed), default=str)
    assert desk.get(f"{ARTIFACTS}/{ref}/data", headers=headers(DESK_HEAD)).json() == body
    with engine.connect() as conn:  # snapshot theo người xem
        owners = conn.execute(select(artifact_data.c.principal_id).where(
            artifact_data.c.ref == ref, artifact_data.c.org_id == ORG_B)).scalars().all()
    assert owners == [DESK_HEAD]
    # Số liệu đổi ở nguồn: làm mới lần sau (sau thời gian chờ) thấy số mới; thẻ không dựng lại (revision giữ nguyên).
    server.open = 7
    again = refresh_now(desk, ref).json()
    assert again["data"] == {"ticket": {"ticket_id": "TCK-1001", "open": 7}}
    assert desk.get(WS, headers=headers(DESK_HEAD)).json()["template_artifacts"] == view["template_artifacts"]


def test_refreshing_twice_within_five_seconds_is_429_with_retry_after(desk, engine, server):
    """Acceptance 16."""
    ref = "template:ticket"
    first = refresh_now(desk, ref, DESK_DEPUTY)  # snapshot của test trước (nếu có) có thể còn trong thời gian chờ
    assert first.status_code == 200, first.text
    second = refresh(desk, ref, DESK_DEPUTY)
    assert second.status_code == 429, second.text
    assert second.json()["code"] == "refresh_too_soon" and 1 <= second.json()["retry_after"] <= 5
    assert second.headers["retry-after"] == str(second.json()["retry_after"])
    assert len(server.calls) == 1  # lần dồn không gọi tool
    # Khóa theo (người xem, thẻ): cooldown của DESK_DEPUTY không chặn người khác.
    assert refresh_now(desk, ref, DESK_HEAD).status_code == 200
    assert refresh_now(desk, ref, DESK_DEPUTY).status_code == 200


def test_viewer_without_agent_execute_gets_denied_for_that_source_only(desk, engine, server):
    """Acceptance 14: nguồn qua agent không có `agent.execute` lỗi `denied`, nguồn khác vẫn cập nhật, số không lộ ra."""
    ref = "template:hai-nguon"
    ops = refresh(desk, ref, OPS_LEAD)
    assert ops.status_code == 200, ops.text
    assert ops.json()["data"] == {"triage": {"ticket_id": "TCK-2002", "open": 3}}
    assert [(error["key"], error["code"]) for error in ops.json()["errors"]] == [("ticket", "denied")]
    assert server.calls == [("lookup_ticket", {"ticket_id": "TCK-2002"}, True)]  # kb-researcher không được gọi
    assert anchor_runs(engine, KB, OPS_LEAD) == []  # từ chối trước khi tạo run neo
    assert [row["status"] for row in anchor_runs(engine, TRIAGE, OPS_LEAD)] == ["succeeded"]
    # Quản lý chạy được cả hai agent: đủ hai nguồn; snapshot của ops-lead không lẫn số của quản lý và ngược lại.
    both = refresh(desk, ref, DESK_HEAD).json()
    assert set(both["data"]) == {"ticket", "triage"} and both["errors"] == []
    mine = desk.get(f"{ARTIFACTS}/{ref}/data", headers=headers(OPS_LEAD)).json()
    assert set(mine["data"]) == {"triage"} and [error["code"] for error in mine["errors"]] == ["denied"]
    denied_view = json.dumps(mine)
    assert "TCK-1001" not in denied_view


def test_pinned_card_keeps_formula_refreshes_per_viewer_and_keeps_numbers_of_failing_sources(
        desk, engine, server, desk_conversation):
    """Acceptance 12, 13: thẻ agent dựng có `sources` + `data`; ghim lưu công thức; làm mới theo quyền người xem; nguồn
    lỗi giữ số trước và mốc cũ; dựng lại version mới thì snapshot cũ bỏ."""
    second = {**TICKET, "key": "other", "args": {"ticket_id": "TCK-1002"}}
    initial = {"ticket": {"ticket_id": "TCK-1001", "open": 2}, "other": {"ticket_id": "TCK-1002", "open": 2}}
    file_id = agent_file(engine, desk_conversation, "<div id='n'></div>", title="Ticket mở", agent_id=TRIAGE,
                         sources=[TICKET, second], data=initial, data_as_of="2026-01-01T00:00:00+00:00")
    pinned = pin(desk, file_id, DESK_HEAD)
    assert pinned.status_code == 201, pinned.text
    artifact = pinned.json()["artifact"]
    ref = artifact["ref"]
    assert artifact["refreshable"] is True and artifact["source"]["agent_id"] == TRIAGE
    with engine.connect() as conn:
        stored = conn.execute(select(artifact_versions.c.data_sources).where(
            artifact_versions.c.artifact_id == artifact["artifact_id"])).scalar_one()
    assert stored == [TICKET, second]
    # Chưa làm mới: số đầu ở header + mốc `data_as_of`.
    head = desk.get(f"{ARTIFACTS}/{ref}/data", headers=headers(DESK_HEAD)).json()
    assert head == {"data": initial, "data_as_of": "2026-01-01T00:00:00Z", "errors": []}
    before = {row["run_id"] for row in anchor_runs(engine, KB)}

    done = refresh(desk, ref)
    assert done.status_code == 200, done.text
    assert done.json()["data"] == {"ticket": {"ticket_id": "TCK-1001", "open": 3},
                                   "other": {"ticket_id": "TCK-1002", "open": 3}}
    assert done.json()["data_as_of"] > "2026-01-01T00:00:00Z"
    (anchor,) = anchor_runs(engine, KB, after=before)  # một run neo cho mỗi agent nguồn, hai nguồn dùng chung
    assert len(server.calls) == 2 and [call[2] for call in server.calls] == [True, False]  # manifest chỉ kiểm lần đầu
    with engine.connect() as conn:
        scope = conn.execute(select(execution_scopes).where(execution_scopes.c.scope_ref == anchor["execution_scope_ref"])
                             ).mappings().one()
        parent = conn.execute(select(execution_scopes).where(execution_scopes.c.scope_ref == scope["parent_scope_ref"])
                              ).mappings().one()
    # scope = người xem ∩ agent dựng thẻ (triage-lead) ∩ agent nguồn (kb-researcher), như delegation.
    assert (scope["agent_id"], parent["agent_id"], parent["initiator_user_id"]) == (KB, TRIAGE, DESK_HEAD)
    stamp = done.json()["data_as_of"]

    # Một nguồn lỗi: số của nguồn đó giữ nguyên số lần trước, nguồn kia cập nhật, mốc theo lần có số mới.
    server.open = 9
    server.broken.add("TCK-1002")
    partial = refresh_now(desk, ref).json()
    assert partial["data"] == {"ticket": {"ticket_id": "TCK-1001", "open": 9}, "other": {"ticket_id": "TCK-1002", "open": 3}}
    assert [(error["key"], error["code"]) for error in partial["errors"]] == [("other", "tool_error")]
    assert partial["data_as_of"] >= stamp
    # Mọi nguồn lỗi: vẫn 200, số và mốc cũ giữ nguyên (không dán nhãn "mới" lên số cũ), lỗi hiện ở snapshot.
    server.broken.add("TCK-1001")
    failed = refresh_now(desk, ref).json()
    assert failed["data"] == partial["data"] and failed["data_as_of"] == partial["data_as_of"]
    assert sorted(error["key"] for error in failed["errors"]) == ["other", "ticket"]
    assert desk.get(f"{ARTIFACTS}/{ref}/data", headers=headers(DESK_HEAD)).json() == failed
    assert [row["status"] for row in anchor_runs(engine, KB, after=before)] == ["succeeded", "succeeded", "failed"]

    # "Dựng lại" ra version mới (không có nguồn): snapshot của version cũ bỏ, thẻ không còn làm mới được.
    rebuilt = desk.post(f"{ARTIFACTS}/{artifact['artifact_id']}/versions", headers=headers(DESK_HEAD),
                        json={"file_id": agent_file(engine, desk_conversation, "<p>không nguồn</p>", agent_id=TRIAGE)})
    assert rebuilt.status_code == 201 and rebuilt.json()["artifact"]["refreshable"] is False
    assert desk.get(f"{ARTIFACTS}/{ref}/data", headers=headers(DESK_HEAD)).json() == {
        "data": None, "data_as_of": None, "errors": []}
    expired = refresh(desk, ref)
    assert expired.status_code == 422 and expired.json()["code"] == "artifact_not_refreshable"


def test_pinning_rejects_sources_the_current_template_does_not_allow(desk, engine, desk_conversation):
    cases = {
        "bind cho agent": [{**TICKET, "agent_id": ORCH}],
        "không có trong Template": [{**TICKET, "agent_id": "khong-co"}],
        "không được bind": [{**TICKET, "tool_id": "update_desk_ticket"}],                    # tool ghi
        "không phải tool connector": [{**TICKET, "tool_id": "knowledge_search"}],           # built-in
        "sources[0]: args": [{**TICKET, "args": "ticket_id=1"}],                              # sai schema
        "key khai trùng": [TICKET, TICKET],
        "tối đa 8": [{**TICKET, "key": f"k{i}"} for i in range(9)],
    }
    for needle, sources in cases.items():
        rejected = pin(desk, agent_file(engine, desk_conversation, "<p>x</p>", agent_id=TRIAGE, sources=sources), DESK_HEAD)
        assert rejected.status_code == 422 and rejected.json()["code"] == "artifact_html_invalid", (needle, rejected.text)
        assert needle in rejected.json()["message"], (needle, rejected.json()["message"])
    # Thẻ có HTML `fetch(` vẫn bị từ chối như cũ dù có nguồn hợp lệ (acceptance 17).
    network = pin(desk, agent_file(engine, desk_conversation, "<script>fetch('/x')</script>", agent_id=TRIAGE,
                                   sources=[TICKET]), DESK_HEAD)
    assert network.status_code == 422 and "fetch" in network.json()["message"]


def test_refresh_and_data_hide_other_members_cards_and_reject_cards_without_sources(desk, engine, server,
                                                                                      desk_conversation):
    mine = pin(desk, agent_file(engine, desk_conversation, "<p>x</p>", agent_id=TRIAGE, sources=[TICKET]), DESK_HEAD).json()
    plain = pin(desk, agent_file(engine, desk_conversation, "<p>y</p>", agent_id=TRIAGE), DESK_HEAD).json()["artifact"]
    assert desk.get(f"{ARTIFACTS}/{mine['artifact']['ref']}/data", headers=headers(OPS_LEAD)).status_code == 404
    assert refresh(desk, mine["artifact"]["ref"], OPS_LEAD).status_code == 404  # thẻ của người khác
    assert refresh(desk, "user:wg_khong-co").status_code == 404
    assert refresh(desk, "platform:action").status_code == 422  # widget platform không phải artifact
    assert refresh(desk, "template:khong-co").status_code == 404
    assert refresh(desk, "template:ticket-desk", OPS_LEAD).status_code == 404  # thẻ Template ngoài role của người xem
    for ref in (plain["ref"], "template:khong-nguon"):
        response = refresh(desk, ref)
        assert response.status_code == 422 and response.json()["code"] == "artifact_not_refreshable", ref
        data = desk.get(f"{ARTIFACTS}/{ref}/data", headers=headers(DESK_HEAD))
        assert data.status_code == 200 and data.json() == {"data": None, "data_as_of": None, "errors": []}
    assert server.calls == []  # không lần nào gọi tool


def test_source_errors_are_reported_by_code(desk, engine, server, desk_conversation):
    """`not_json` (kết quả không phải JSON), `tool_error` (server báo lỗi); lỗi một nguồn không chặn nguồn khác."""
    sources = [TICKET, {**TICKET, "key": "text", "args": {"ticket_id": "TCK-TEXT"}},
               {**TICKET, "key": "boom", "args": {"ticket_id": "TCK-BOOM"}},
               {**TICKET, "key": "scalar", "args": {"ticket_id": "TCK-SCALAR"}}]
    server.plain = {"TCK-TEXT": "Không có ticket TCK-TEXT.", "TCK-SCALAR": "42"}
    server.broken = {"TCK-BOOM"}
    artifact = pin(desk, agent_file(engine, desk_conversation, "<p>x</p>", agent_id=TRIAGE, sources=sources), DESK_HEAD).json()
    body = refresh(desk, artifact["artifact"]["ref"]).json()
    assert list(body["data"]) == ["ticket"]
    assert {error["key"]: error["code"] for error in body["errors"]} == {
        "text": "not_json", "boom": "tool_error", "scalar": "not_json"}
    assert all(error["message"] for error in body["errors"])


def test_tool_removed_from_the_current_template_is_source_unavailable(desk, engine, server, desk_conversation,
                                                                      desk_template_dir, tmp_path):
    """Q11: làm mới chạy theo Template hiện hành — tool đã gỡ khỏi agent thì nguồn lỗi `source_unavailable`, không gọi."""
    artifact = pin(desk, agent_file(engine, desk_conversation, "<p>x</p>", agent_id=TRIAGE, sources=[TICKET]), DESK_HEAD
                 ).json()["artifact"]
    variant = tmp_path / "_sample_b"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample_b", variant)
    kb = variant / "agents" / "kb-researcher.yaml"
    kb.write_text(kb.read_text(encoding="utf-8").replace("tools: [knowledge_search, ticket_lookup]",
                                                         "tools: [knowledge_search]"), encoding="utf-8")
    seed(engine, variant, ORG_B)
    try:
        body = refresh(desk, artifact["ref"]).json()
    finally:
        seed(engine, desk_template_dir, ORG_B)
    assert [(error["key"], error["code"]) for error in body["errors"]] == [("ticket", "source_unavailable")]
    assert server.calls == [] and "tool" in body["errors"][0]["message"]


def test_refresh_against_the_real_gateway_and_fixture_server_reports_not_json(desk, engine, mcp_fixture_server):
    """Không thay `call_tool`: gate thật (binding, inputSchema, drift, egress, credential) gọi fixture MCP server — kết quả
    của `lookup_ticket` là văn bản nên nguồn lỗi `not_json`; lời gọi vẫn được audit với run neo."""
    before = {row["run_id"] for row in anchor_runs(engine, KB, DESK_DEPUTY)}
    body = refresh_now(desk, "template:ticket", DESK_DEPUTY)
    assert body.status_code == 200, body.text
    assert [(error["key"], error["code"]) for error in body.json()["errors"]] == [("ticket", "not_json")]
    (anchor,) = anchor_runs(engine, KB, DESK_DEPUTY, after=before)
    assert anchor["status"] == "failed" and anchor["failure"]["code"] == "not_json"
    with engine.connect() as conn:
        audit = conn.execute(select(audit_events).where(audit_events.c.run_id == anchor["run_id"],
                                                        audit_events.c.event == "tool_call")).mappings().all()
    assert [(row["resource_id"], row["decision"], row["reason_code"]) for row in audit] == [("ticket_lookup", "allow", "ok")]


# --- Spec 068 §8.1: `artifact_render artifact_key` trên PostgreSQL thật (thẻ Template của run đã pin, roles, ghim, làm mới) ---


def _pinned_template(engine):
    from template.repository import current_pin, load_template

    with engine.connect() as conn:
        pin_ = current_pin(conn, ORG_B)
        return pin_.version, load_template(conn, ORG_B, pin_.version)


def _run_of(engine, user: str) -> str:
    """Một run (không hội thoại) của `user` để kiểm thẻ Template theo requester của run."""
    suffix = uuid.uuid4().hex[:10]
    with engine.begin() as conn:
        conn.execute(insert(execution_scopes).values(scope_ref=f"scope-wk-{suffix}", org_id=ORG_B, initiator_user_id=user))
        conn.execute(insert(runs).values(run_id=f"run-wk-{suffix}", org_id=ORG_B, initiator_id=user, agent_id=KB,
                                         execution_scope_ref=f"scope-wk-{suffix}", objective="FIXTURE", status="succeeded"))
    return f"run-wk-{suffix}"


def test_template_cards_for_the_run_follow_the_requesters_roles_and_copy_the_blob_html(desk, engine):
    """Thẻ Template của version run đã pin: `roles` theo requester của run (như GET /me/workspace); HTML đọc từ kho blob
    (phần sau dòng đầu), nguồn theo khai của thẻ; không có / không thấy → None (tool trả artifact_not_found)."""
    from harness.coordination.runner import template_cards_for
    from harness.runtime.types import parse_artifact_header

    version, template = _pinned_template(engine)
    cards = template_cards_for(engine, template, ORG_B, version)
    head_run, ops_run = _run_of(engine, DESK_HEAD), _run_of(engine, OPS_LEAD)
    card = cards(head_run, "ticket-desk")                       # roles: [desk-manager]: DESK_HEAD giữ role này
    assert card is not None and (card.artifact_key, card.title) == ("ticket-desk", "Ticket cho quản lý")
    assert card.html == '<div id="n"></div>\n' and [tuple(source) for source in card.sources] == [("ticket", KB, "ticket_lookup")]
    stored = default_blob_store().get(ORG_B, next(w for w in template.artifacts if w.artifact_key == "ticket-desk").file.sha256)
    assert parse_artifact_header(stored.decode())[1] == card.html
    assert cards(ops_run, "ticket-desk") is None                # OPS_LEAD không giữ role: như thẻ không tồn tại
    assert cards(ops_run, "ticket") is not None                 # thẻ không khai roles: mọi member
    assert cards(head_run, "khong-co") is None and cards("run-khong-co", "ticket-desk") is None
    assert cards(head_run, "khong-nguon").sources == ()         # thẻ không nguồn: tool từ chối bằng artifact_data_invalid


def test_artifact_key_file_pins_with_the_template_html_and_refreshes_without_changing_the_layout(
        desk, engine, server, desk_conversation):
    """Acceptance 19, 20: `artifact_render artifact_key` lưu file = HTML thẻ Template chép nguyên + header {title, artifact_key,
    sources (args thật), data, data_as_of}; ghim được (nguồn kiểm với Template hiện hành), HTML của thẻ ghim giống thẻ Template,
    Làm mới ra số mới mà không đổi HTML; lỗi (không thấy theo roles / sai key nguồn) không lưu file."""
    import re
    from datetime import UTC, datetime

    from harness.coordination.runner import template_cards_for
    from harness.runtime.conversation_files import ConversationFilesTool
    from harness.runtime.types import (
        ConversationFilesQuery, Evidence, SourceRef, ToolCallResult, ArtifactDataRef, parse_artifact_header,
    )
    from harness.runtime.artifact_data import ArtifactDataContext
    from persistence.sandbox import PgSandboxStore
    from template.validate import artifact_source_problem

    version, template = _pinned_template(engine)
    run_id = desk_conversation["run_id"]
    call_id = uuid.uuid4().hex
    source_id = f"mcp:ticket_lookup:{call_id}"
    excerpt = json.dumps({"ticket_id": "TCK-1001", "open": 2})
    result = ToolCallResult(tool_id="ticket_lookup", call_id=call_id, status="ok", args={"ticket_id": "TCK-1001"}, evidence=[Evidence(
        evidence_id=f"{call_id}:0", passage_locator="tool_result", excerpt=excerpt, retrieved_at=datetime.now(UTC),
        source_ref=SourceRef(source_id=source_id, connection_ref="mcp:ticket_lookup", provider="mcp", locator=source_id,
                             source_version="v", content_hash="h", citation_ref=source_id, synthetic=False,
                             access_ref="tool:ticket_lookup"))])
    context = ArtifactDataContext(own_results=[result.model_dump(mode="json")],
                                source_problem=lambda agent, tool: artifact_source_problem(template, agent, tool))
    tool = ConversationFilesTool(PgSandboxStore(engine, max_file_bytes=200_000, max_files=50),
                                 PgRunConversationFiles(engine, max_file_bytes=200_000, max_saved_per_run=50),
                                 permits=lambda scope, source: True, readable=lambda scope, file_id, conversation: True,
                                 max_chars=8000).with_template_cards(template_cards_for(engine, template, ORG_B, version))

    def render(artifact_key: str, key: str = "ticket", run: str = run_id):
        query = ConversationFilesQuery(op="artifact", name=f"{artifact_key}.artifact.html", artifact_key=artifact_key,
                                       content=artifact_document("", ""), data=[ArtifactDataRef(key=key, source_id=source_id)])
        return tool.run(query, run_id=run, agent_id=KB, scope_ref="scope", call_id=uuid.uuid4().hex, artifact_data=context)

    def saved_names() -> int:
        with engine.connect() as conn:
            return len(conn.execute(select(conversation_files.c.file_id).where(
                conversation_files.c.conversation_id == desk_conversation["conversation_id"])).all())

    before = saved_names()
    assert render("khong-co").error.code == "artifact_not_found"
    assert render("ticket", key="khac").error.code == "artifact_data_invalid"
    assert render("ticket-desk", run=_run_of(engine, OPS_LEAD)).error.code == "artifact_not_found"  # không thấy theo roles
    assert saved_names() == before  # không lưu file ở mọi trường hợp lỗi

    done = render("ticket")
    assert done.status == "ok", done
    file_id = re.search(r"file_id (cf_\w+)", done.limitations[0]).group(1)
    with engine.connect() as conn:
        raw = default_blob_store().get(ORG_B, conn.execute(select(conversation_files.c.sha256).where(
            conversation_files.c.file_id == file_id)).scalar_one()).decode()
    header, html = parse_artifact_header(raw)
    assert html == '<div id="n"></div>\n'                       # đúng HTML của thẻ Template `ticket`
    assert (header["title"], header["artifact_key"]) == ("Ticket bàn dịch vụ", "ticket")
    assert header["sources"] == [{"key": "ticket", "agent_id": KB, "tool_id": "ticket_lookup", "args": {"ticket_id": "TCK-1001"}}]
    assert header["data"] == {"ticket": {"ticket_id": "TCK-1001", "open": 2}}

    pinned = pin(desk, file_id, DESK_HEAD)
    assert pinned.status_code == 201, pinned.text
    artifact = pinned.json()["artifact"]
    assert artifact["refreshable"] is True and artifact["title"] == "Ticket bàn dịch vụ"
    layout_before = desk.get(WS, headers=headers(DESK_HEAD)).json()["layout"]["items"]
    content = desk.get(f"{ARTIFACTS}/{artifact['ref']}/content", headers=headers(DESK_HEAD))
    assert content.status_code == 200 and content.text == html  # bố cục luôn đúng thẻ Template vì HTML không do model viết
    server.open = 7
    refreshed = refresh(desk, artifact["ref"])
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["data"] == {"ticket": {"ticket_id": "TCK-1001", "open": 7}}  # số đổi theo dữ liệu
    assert desk.get(f"{ARTIFACTS}/{artifact['ref']}/content", headers=headers(DESK_HEAD)).text == html  # bố cục không đổi
    assert [item for item in desk.get(WS, headers=headers(DESK_HEAD)).json()["layout"]["items"]
            if item["ref"] == artifact["ref"]] == [item for item in layout_before if item["ref"] == artifact["ref"]]
