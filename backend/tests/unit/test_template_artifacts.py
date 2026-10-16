"""Spec 068 §2: artifact dùng chung trong Template (`artifacts/<artifact_key>.artifact.html`) — load, manifest trong nội dung,
byte giữ kèm cho kho blob, kiểm HTML/role/dòng đầu đúng file, export ghi lại đúng byte, Template không có `artifacts/` giữ
nguyên digest. Kèm contract của route workspace không cần DB (không nhận `html` từ client, state quá lớn → 413).
Dữ liệu tổng hợp."""

import hashlib
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from template.errors import TemplateError
from template.loader import export_template_dir, template_content, template_digest, \
    template_from_content
from tests.template_fixtures import load_template_dir
from tests.template_fixtures import FIXTURE_TEMPLATES

CARD = ('<!--cai-artifact {"title": "Tồn kho theo kho", "description": "Thẻ mẫu", "default_size": "l", '
        '"default_in_workspace": true, "roles": ["ops-manager"]}-->\n<div class="k-stat">42</div>\n').encode()
SHARED = '<!--cai-artifact {"title": "Quy trình chung"}-->\n<p>mọi member</p>\n'.encode()


def _with_artifacts(tmp_path: Path, files: dict[str, bytes]) -> Path:
    directory = tmp_path / "_sample"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample", directory)
    (directory / "artifacts").mkdir()
    for name, content in files.items():
        (directory / "artifacts" / name).write_bytes(content)
    return directory


def test_artifacts_load_as_manifest_with_bytes_for_the_blob_store(tmp_path):
    template = load_template_dir(_with_artifacts(tmp_path, {"ton-kho.artifact.html": CARD, "quy-trinh.artifact.html": SHARED}))
    artifacts = {artifact.artifact_key: artifact for artifact in template.artifacts}
    assert sorted(artifacts) == ["quy-trinh", "ton-kho"]
    card = artifacts["ton-kho"]
    assert (card.title, card.description, card.default_size, card.default_in_workspace, card.roles) == (
        "Tồn kho theo kho", "Thẻ mẫu", "l", True, ("ops-manager",))
    assert card.file.model_dump() == {"path": "artifacts/ton-kho.artifact.html", "sha256": hashlib.sha256(CARD).hexdigest(),
                                      "size": len(CARD)}
    assert (artifacts["quy-trinh"].default_size, artifacts["quy-trinh"].roles) == ("m", ())  # mặc định: cỡ vừa, mọi member
    assert template.skill_blob(card.file.sha256) == CARD and card.file.sha256 in template.blob_digests()
    # Nội dung DB chỉ giữ manifest; dựng lại từ DB không mang byte (đã ở kho blob).
    stored = template_content(template)["artifacts"]
    assert stored[1] == {"artifact_key": "ton-kho", "title": "Tồn kho theo kho", "description": "Thẻ mẫu",
                         "default_size": "l", "default_in_workspace": True, "roles": ["ops-manager"],
                         "file": card.file.model_dump()}
    assert template_from_content(template_content(template)).skill_blob(card.file.sha256) is None


def test_template_without_artifacts_keeps_its_digest(tmp_path):
    plain = load_template_dir(FIXTURE_TEMPLATES / "_sample")
    assert "artifacts" not in template_content(plain)
    empty = _with_artifacts(tmp_path, {})
    assert template_digest(load_template_dir(empty)) == template_digest(plain)


def test_html_change_changes_the_digest(tmp_path):
    first = template_digest(load_template_dir(_with_artifacts(tmp_path / "a", {"ton-kho.artifact.html": CARD})))
    second = template_digest(load_template_dir(_with_artifacts(tmp_path / "b", {"ton-kho.artifact.html": CARD + b"<p>x</p>\n"})))
    assert first != second


@pytest.mark.parametrize(("name", "content", "expected"), [
    ("mang.artifact.html", '<!--cai-artifact {"title": "Mạng"}-->\n<img src="https://x.example/a.png">\n',
     "artifacts/mang.artifact.html: <root>: artifact không được tải/gửi gì qua mạng"),
    ("bo-nho.artifact.html", '<!--cai-artifact {"title": "Bộ nhớ"}-->\n<script>localStorage.x = 1</script>\n',
     "artifacts/bo-nho.artifact.html: <root>: artifact không được tải/gửi gì qua mạng hay dùng bộ nhớ trình duyệt"),
    ("role.artifact.html", '<!--cai-artifact {"title": "Role", "roles": ["khong-co"]}-->\n<p>x</p>\n',
     "artifacts/role.artifact.html: roles[0]: role 'khong-co' không tồn tại"),
    ("dau.artifact.html", "<p>không có dòng đầu</p>\n", "artifacts/dau.artifact.html: <root>: thiếu dòng đầu"),
    ("la.artifact.html", '<!--cai-artifact {"title": "Lạ", "artifact_key": "khac"}-->\n<p>x</p>\n',
     "artifacts/la.artifact.html: artifact_key: field không hỗ trợ ở dòng đầu"),
    ("co.artifact.html", '<!--cai-artifact {"title": "Cỡ", "default_size": "xl"}-->\n<p>x</p>\n',
     "artifacts/co.artifact.html: default_size:"),
    ("Hoa.artifact.html", '<!--cai-artifact {"title": "Hoa"}-->\n<p>x</p>\n', "artifacts/Hoa.artifact.html: file.path:"),
    ("ghi-chu.txt", "x", "artifacts/ghi-chu.txt: <root>: chỉ nhận file artifacts/<artifact_key>.artifact.html"),
], ids=["network", "storage", "unknown-role", "no-header", "unknown-field", "bad-size", "bad-key", "not-a-card"])
def test_invalid_card_is_reported_at_its_file(tmp_path, name, content, expected):
    with pytest.raises(TemplateError) as error:
        load_template_dir(_with_artifacts(tmp_path, {name: content.encode()}))
    assert any(line.startswith(expected) for line in str(error.value).splitlines()), str(error.value)


def test_old_widgets_folder_says_how_to_rename_it(tmp_path):
    """Spec 084: Template soạn trước khi đổi tên (`widgets/*.widget.html`) bị từ chối kèm cách đổi, không âm thầm bỏ qua."""
    directory = _with_artifacts(tmp_path, {})
    (directory / "widgets").mkdir()
    (directory / "widgets" / "ton-kho.widget.html").write_bytes(CARD)
    with pytest.raises(TemplateError) as error:
        load_template_dir(directory)
    assert "widgets: <root>: đổi tên thành artifacts/ và đuôi file .widget.html thành .artifact.html" in str(error.value)


def test_export_writes_cards_back_byte_for_byte(tmp_path):
    template = load_template_dir(_with_artifacts(tmp_path, {"ton-kho.artifact.html": CARD, "quy-trinh.artifact.html": SHARED}))
    out = tmp_path / "out"
    export_template_dir(template, out)
    assert (out / "artifacts" / "ton-kho.artifact.html").read_bytes() == CARD
    assert template_digest(load_template_dir(out)) == template_digest(template)
    # Template đọc từ DB: byte lấy từ kho blob của org.
    stored = template_from_content(template_content(template))
    with pytest.raises(LookupError):
        export_template_dir(stored, tmp_path / "missing")
    blobs = {hashlib.sha256(CARD).hexdigest(): CARD, hashlib.sha256(SHARED).hexdigest(): SHARED}
    export_template_dir(stored, tmp_path / "from-db", blob=blobs.__getitem__)
    assert (tmp_path / "from-db" / "artifacts" / "quy-trinh.artifact.html").read_bytes() == SHARED


# --- Contract route workspace (không cần DB) ---


@pytest.fixture
def stub_client(monkeypatch):
    """Service giả: chỉ có danh tính + authorize (luôn cho phép); route chạm DB thì test lỗi ngay."""
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")

    class Context:
        org_id, initiator_user_id = "org-x", "user-x"

    class Stub:
        @property
        def engine(self):
            return None

        def viewer(self, caller):
            return Context()

        def authorize(self, *args, **kwargs):
            return None

    with TestClient(create_app()) as client:
        client.app.state.services = Stub()
        yield client


def test_routes_never_accept_html_from_the_client(stub_client):
    headers = {"X-Dev-User": "user-x", "Idempotency-Key": "k"}
    assert stub_client.post("/api/v1/me/artifacts", headers=headers,
                            json={"file_id": "cf_1", "html": "<p>x</p>"}).status_code == 422
    assert stub_client.post("/api/v1/me/artifacts/wg_1/versions", headers=headers,
                            json={"file_id": "cf_1", "html": "<p>x</p>"}).status_code == 422
    assert stub_client.patch("/api/v1/me/artifacts/wg_1", headers=headers, json={"html": "<p>x</p>"}).status_code == 422
    assert stub_client.put("/api/v1/me/workspace/layout", headers=headers, json={
        "items": [{"ref": "user:wg_1", "x": 0, "y": 0, "w": 6, "h": 6, "html": "<p>x</p>"}],
        "expected_version": 0}).status_code == 422
    assert stub_client.put("/api/v1/me/workspace/layout", headers=headers, json={
        "items": [{"ref": "khac:x", "x": 0, "y": 0, "w": 6, "h": 6}], "expected_version": 0}).status_code == 422


def test_old_workspace_widget_routes_are_gone_and_artifact_routes_take_only_artifact_refs(stub_client):
    """Spec 084: route cũ `/me/workspace/widgets…` / `/me/workspace/states/…` không còn (FE là client duy nhất); `ref` của
    `/me/artifacts` chỉ nhận `user:` / `template:` — widget platform không có HTML hay state."""
    headers = {"X-Dev-User": "user-x", "Idempotency-Key": "k"}
    assert stub_client.post("/api/v1/me/workspace/widgets", headers=headers, json={"file_id": "cf_1"}).status_code == 404
    assert stub_client.get("/api/v1/me/workspace/widgets/user:wg_1/content", headers=headers).status_code == 404
    assert stub_client.put("/api/v1/me/workspace/states/user:wg_1", headers=headers, json={
        "state": {}, "artifact_version": "1", "expected_version": 0}).status_code == 404
    assert stub_client.get("/api/v1/me/artifacts/platform:action/content", headers=headers).status_code == 422


def test_state_over_the_limit_is_413_before_touching_the_database(stub_client):
    response = stub_client.put("/api/v1/me/artifacts/user:wg_1/state", headers={"X-Dev-User": "user-x"}, json={
        "state": {"note": "ồ" * 20_001}, "artifact_version": "1", "expected_version": 0})
    assert response.status_code == 413 and response.json()["code"] == "state_too_large"


# --- Spec 068 §7.2: nguồn số liệu làm mới được của thẻ Template (`sources` ở dòng đầu) ---

SOURCE = {"key": "ticket", "agent_id": "kb-researcher", "tool_id": "ticket_lookup", "args": {"ticket_id": "TCK-1001"}}


def _sourced_card(sources: list[dict] | str | None, title: str = "Ticket") -> bytes:
    import json

    header = {"title": title, **({"sources": sources} if sources is not None else {})}
    return f"<!--cai-artifact {json.dumps(header, ensure_ascii=False)}-->\n<p>x</p>\n".encode()


def _sample_b_with_artifacts(tmp_path: Path, files: dict[str, bytes]) -> Path:
    directory = tmp_path / "_sample_b"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample_b", directory)
    (directory / "artifacts").mkdir()
    for name, content in files.items():
        (directory / "artifacts" / name).write_bytes(content)
    return directory


def test_card_sources_load_into_the_manifest_and_survive_the_db_round_trip(tmp_path):
    template = load_template_dir(_sample_b_with_artifacts(tmp_path, {"ticket.artifact.html": _sourced_card([SOURCE])}))
    (card,) = template.artifacts
    assert [source.model_dump() for source in card.sources] == [SOURCE]
    stored = template_content(template)["artifacts"][0]
    assert stored["sources"] == [SOURCE]
    assert template_from_content(template_content(template)).artifacts[0].sources == card.sources
    # Export ghi lại đúng byte (dòng đầu mang `sources`).
    export_template_dir(template, tmp_path / "out")
    assert (tmp_path / "out" / "artifacts" / "ticket.artifact.html").read_bytes() == _sourced_card([SOURCE])


def test_template_without_sources_keeps_the_artifact_manifest_and_digest(tmp_path):
    plain = load_template_dir(_sample_b_with_artifacts(tmp_path / "a", {"ticket.artifact.html": _sourced_card(None)}))
    assert "sources" not in template_content(plain)["artifacts"][0]
    assert plain.artifacts[0].sources == ()
    # `sources: []` cũng không ghi gì vào nội dung (giữ nguyên manifest của Template cũ).
    empty = load_template_dir(_sample_b_with_artifacts(tmp_path / "b", {"ticket.artifact.html": _sourced_card([])}))
    assert "sources" not in template_content(empty)["artifacts"][0]
    with_sources = load_template_dir(_sample_b_with_artifacts(tmp_path / "c", {"ticket.artifact.html": _sourced_card([SOURCE])}))
    assert template_digest(with_sources) != template_digest(plain)


@pytest.mark.parametrize(("sources", "expected"), [
    ([{**SOURCE, "agent_id": "triage-lead"}],
     "artifacts/ticket.artifact.html: sources[0]: tool 'ticket_lookup' không được bind cho agent 'triage-lead'"),
    ([{**SOURCE, "agent_id": "khong-co"}],
     "artifacts/ticket.artifact.html: sources[0]: agent 'khong-co' không có trong Template"),
    ([{**SOURCE, "tool_id": "update_desk_ticket"}],
     "artifacts/ticket.artifact.html: sources[0]: tool 'update_desk_ticket' không được bind cho agent 'kb-researcher'"),
    ([{**SOURCE, "tool_id": "knowledge_search"}],
     "artifacts/ticket.artifact.html: sources[0]: tool 'knowledge_search' không phải tool connector"),
    ([SOURCE, {**SOURCE, "tool_id": "knowledge_search", "key": "kb"}],
     "artifacts/ticket.artifact.html: sources[1]: tool 'knowledge_search' không phải tool connector"),
], ids=["not-bound-to-agent", "unknown-agent", "write-tool", "builtin-tool", "second-source"])
def test_card_sources_must_be_read_tools_bound_to_the_agent(tmp_path, sources, expected):
    with pytest.raises(TemplateError) as error:
        load_template_dir(_sample_b_with_artifacts(tmp_path, {"ticket.artifact.html": _sourced_card(sources)}))
    assert any(line.startswith(expected) for line in str(error.value).splitlines()), str(error.value)


@pytest.mark.parametrize(("sources", "expected"), [
    ([{**SOURCE, "args": "ticket_id=1"}], "artifacts/ticket.artifact.html: sources[0].args:"),
    ([{**SOURCE, "key": "Ticket-1"}], "artifacts/ticket.artifact.html: sources[0].key:"),
    ([{**SOURCE, "extra": 1}], "artifacts/ticket.artifact.html: sources[0].extra:"),
    ([SOURCE, SOURCE], "artifacts/ticket.artifact.html: <root>: Value error, sources: key khai trùng"),
    ([{**SOURCE, "key": f"k{i}"} for i in range(9)], "artifacts/ticket.artifact.html: sources:"),
], ids=["args-not-object", "bad-key", "unknown-field", "duplicate-key", "too-many"])
def test_card_sources_schema_errors_are_reported_at_the_file(tmp_path, sources, expected):
    with pytest.raises(TemplateError) as error:
        load_template_dir(_sample_b_with_artifacts(tmp_path, {"ticket.artifact.html": _sourced_card(sources)}))
    assert any(line.startswith(expected) for line in str(error.value).splitlines()), str(error.value)


def test_source_problem_rejects_write_tools_and_file_results():
    """Một luật cho `check_template`, ghim thẻ và cổng của gateway: tool ghi, binding `result: file`, tool built-in."""
    from integrations.mcp_gateway import McpToolGateway
    from template.validate import artifact_source_problem

    template = load_template_dir(FIXTURE_TEMPLATES / "_sample_b")
    assert artifact_source_problem(template, "kb-researcher", "ticket_lookup") is None
    agents = tuple(agent.model_copy(update={"tools": (*agent.tools, "update_desk_ticket")}) if agent.member_id == "kb-researcher"
                   else agent for agent in template.agents)
    with_write = template.model_copy(update={"agents": agents})
    assert "tool ghi (tier W)" in artifact_source_problem(with_write, "kb-researcher", "update_desk_ticket")
    as_file = template.model_copy(update={"tools": tuple(
        tool.model_copy(update={"result": "file"}) if tool.tool_id == "ticket_lookup" else tool for tool in template.tools)})
    assert "result: file" in artifact_source_problem(as_file, "kb-researcher", "ticket_lookup")
    gateway = McpToolGateway(as_file, permits=lambda *args: True, audit=lambda record: None)
    assert "result: file" in gateway.source_problem("kb-researcher", "ticket_lookup")
    assert McpToolGateway(template, permits=lambda *args: True, audit=lambda record: None).source_problem(
        "kb-researcher", "ticket_lookup") is None
