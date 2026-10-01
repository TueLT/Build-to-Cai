"""Spec 032 phía cAI (không DB): tham số connector `workspace_drive` và `allowed_folders`, resolve `env:` fail closed,
header thư mục của gateway, loader corpus Drive qua MCP server Google chế độ fake (token của org, không gọi Google)."""

import json

import pytest
from pydantic import ValidationError

from integrations.mcp_client import ALLOWED_FOLDERS_HEADER, McpCallError, resolve_drive_refs, resolve_server
from knowledge.drive_corpus import CorpusSourceError, WorkspaceDriveLoader, snapshot_id_for
from template.connectors import CONNECTORS, McpParams, WorkspaceDriveParams
from template.model import Corpus
from tests.mcp_support import GOOGLE_TOKEN_ENV, link_fake_account

ORG = "org-drive-corpus-unit"
SERVER = "directory:google-workspace"


def test_workspace_drive_params_need_exactly_one_source():
    assert WorkspaceDriveParams(server_ref=SERVER, folder_id="env:GSM_DRIVE_X").folder_id
    assert WorkspaceDriveParams(server_ref=SERVER, file_ids=["abc", "env:FILE_B"]).file_ids == ("abc", "env:FILE_B")
    for bad in ({}, {"folder_id": "a", "file_ids": ["b"]}, {"file_ids": ["b"], "recursive": True},
                {"folder_id": "không hợp lệ"}, {"folder_id": "a", "extra": 1}):
        with pytest.raises(ValidationError):
            WorkspaceDriveParams.model_validate({"server_ref": SERVER, **bad})
    with pytest.raises(ValidationError):
        WorkspaceDriveParams(server_ref="env:URL", folder_id="a")  # chỉ mục danh mục
    corpus = Corpus.model_validate({"corpus_id": "tai-lieu", "description": "x", "strategy": "full_context",
                                    "max_tokens": 100, "source": {"connector": "workspace_drive", "params": {
                                        "server_ref": SERVER, "file_ids": ["a", "b"]}}})
    assert corpus.source.params["file_ids"] == ["a", "b"]


def test_workspace_drive_file_types_filter_is_optional_and_validated():
    """Spec 034: `file_types` tùy chọn, chỉ với folder_id; không khai = hành vi cũ (nguồn/snapshot không đổi)."""
    assert WorkspaceDriveParams(server_ref=SERVER, folder_id="a").file_types is None
    params = WorkspaceDriveParams(server_ref=SERVER, folder_id="a", recursive=True, file_types=["document", "text"])
    assert params.file_types == ("document", "text")
    for bad in ({"folder_id": "a", "file_types": []}, {"folder_id": "a", "file_types": ["pdf"]},
                {"folder_id": "a", "file_types": ["document", "document"]},
                {"file_ids": ["b"], "file_types": ["document"]}):
        with pytest.raises(ValidationError):
            WorkspaceDriveParams.model_validate({"server_ref": SERVER, **bad})
    # Validate Template dùng model tham số của connector library: Corpus giữ danh sách chuỗi, loại lạ bị từ chối.
    corpus = Corpus.model_validate({"corpus_id": "quy-dinh", "description": "x", "strategy": "full_context",
                                    "max_tokens": 100, "source": {"connector": "workspace_drive", "params": {
                                        "server_ref": SERVER, "folder_id": "a", "file_types": ["document"]}}})
    assert corpus.source.params["file_types"] == ["document"]
    spec = CONNECTORS["workspace_drive"].params
    assert spec.model_validate(corpus.source.params).file_types == ("document",)
    with pytest.raises(ValidationError):
        spec.model_validate({**corpus.source.params, "file_types": ["slides"]})


def test_allowed_folders_param_and_env_resolution(monkeypatch):
    params = McpParams(server_ref=SERVER, remote_tool="drive_read", risk_tier="RX",
                       allowed_folders=["env:GSM_TEST_FOLDER", "raw-folder-id"])
    assert params.allowed_folders == ("env:GSM_TEST_FOLDER", "raw-folder-id")
    with pytest.raises(ValidationError):
        McpParams(server_ref=SERVER, remote_tool="drive_read", risk_tier="RX", allowed_folders=[])
    with pytest.raises(ValidationError):
        McpParams(server_ref=SERVER, remote_tool="drive_read", risk_tier="RX", allowed_folders=["../x"])
    monkeypatch.delenv("GSM_TEST_FOLDER", raising=False)
    with pytest.raises(McpCallError) as missing:
        resolve_drive_refs(params.allowed_folders)
    assert missing.value.code == "config_error" and "GSM_TEST_FOLDER" in missing.value.message
    monkeypatch.setenv("GSM_TEST_FOLDER", "bad value!")
    with pytest.raises(McpCallError):
        resolve_drive_refs(params.allowed_folders)
    monkeypatch.setenv("GSM_TEST_FOLDER", "folder-1")
    assert resolve_drive_refs(params.allowed_folders) == ("folder-1", "raw-folder-id")
    target = resolve_server(McpParams(server_ref=SERVER, remote_tool="drive_read", risk_tier="RX",
                                      auth_ref=f"env:{GOOGLE_TOKEN_ENV}"), environment="test", org_id=ORG,
                            allowed_folders=("folder-1", "raw-folder-id"))
    assert target.headers[ALLOWED_FOLDERS_HEADER] == "folder-1,raw-folder-id"
    assert ALLOWED_FOLDERS_HEADER not in resolve_server(McpParams(
        server_ref=SERVER, remote_tool="drive_read", risk_tier="RX", auth_ref=f"env:{GOOGLE_TOKEN_ENV}"),
        environment="test", org_id=ORG).headers


def test_loader_reads_folder_through_org_connection(google_fake_server, monkeypatch):
    google_fake_server.workspace.data.reset()
    loader = WorkspaceDriveLoader(environment="test")
    monkeypatch.setenv("GSM_TEST_FOLDER", "fake-folder-gsm-chung")
    params = WorkspaceDriveParams(server_ref=SERVER, folder_id="env:GSM_TEST_FOLDER")
    # Org chưa kết nối Google: lỗi có cấu trúc (corpus pending).
    google_fake_server.workspace.accounts.disconnect(ORG)
    with pytest.raises(CorpusSourceError) as error:
        loader.load(ORG, params)
    assert error.value.code == "google_not_connected"
    assert link_fake_account(google_fake_server, ORG).status_code == 303
    loaded = loader.load(ORG, params)
    assert [doc.document_id for doc in loaded.documents] == ["fake-doc-gsm-dinh-nghia"]
    assert loaded.documents[0].title == "Định nghĩa trạng thái xe (tổng hợp)"
    assert loaded.documents[0].version == "2026-09-28T01:00:00.000Z"
    assert loaded.entries[0]["source_id"] == "gdrive:fake-doc-gsm-dinh-nghia@2026-09-28T01:00:00.000Z"
    assert [(item["file_id"], item["reason"]) for item in loaded.skipped] == [
        ("fake-pdf-gsm-bao-cao", "unsupported_file_type")]
    # Sheet thành bảng Markdown; file_ids thay cho thư mục.
    sheet = loader.load(ORG, WorkspaceDriveParams(server_ref=SERVER, file_ids=["fake-sheet-gsm-ke-hoach"]))
    assert "| Điểm | Xe | Số xe |" in sheet.documents[0].text
    # Thư mục trống, biến chưa đặt, file ngoài danh sách.
    with pytest.raises(CorpusSourceError) as empty:
        loader.load(ORG, WorkspaceDriveParams(server_ref=SERVER, folder_id="fake-folder-gsm-trong"))
    assert empty.value.code == "empty"
    monkeypatch.delenv("GSM_TEST_FOLDER")
    with pytest.raises(CorpusSourceError) as unset:
        loader.load(ORG, params)
    assert unset.value.code == "config_error"
    google_fake_server.workspace.accounts.disconnect(ORG)


def test_loader_file_types_keeps_only_declared_kinds(google_fake_server):
    """Spec 034: thư mục phòng ban để Docs cạnh Sheets; corpus khai `file_types: [document]` chỉ nạp Docs (kể cả thư
    mục con khi recursive), Sheet cạnh bên không vào corpus; không khai thì nạp như cũ."""
    google_fake_server.workspace.data.reset()
    assert link_fake_account(google_fake_server, ORG).status_code == 303
    loader = WorkspaceDriveLoader(environment="test")
    folder = "fake-folder-gsm-tinh-trang-xe"  # Doc + Sheet trực tiếp, Doc trong thư mục con
    everything = loader.load(ORG, WorkspaceDriveParams(server_ref=SERVER, folder_id=folder, recursive=True))
    assert {doc.document_id for doc in everything.documents} == {
        "fake-doc-gsm-quy-dinh-khai-thac", "fake-doc-gsm-luu-tru", "fake-sheet-gsm-ke-hoach"}
    docs = loader.load(ORG, WorkspaceDriveParams(server_ref=SERVER, folder_id=folder, recursive=True,
                                                 file_types=["document"]))
    assert {doc.document_id for doc in docs.documents} == {"fake-doc-gsm-quy-dinh-khai-thac", "fake-doc-gsm-luu-tru"}
    assert docs.skipped == []  # bị lọc theo file_types không phải file bị bỏ qua
    sheets = loader.load(ORG, WorkspaceDriveParams(server_ref=SERVER, folder_id=folder, file_types=["spreadsheet"]))
    assert [doc.document_id for doc in sheets.documents] == ["fake-sheet-gsm-ke-hoach"]
    # Loại không đọc được (PDF) vẫn được ghi là bị bỏ qua như trước.
    chung = loader.load(ORG, WorkspaceDriveParams(server_ref=SERVER, folder_id="fake-folder-gsm-chung",
                                                  file_types=["document"]))
    assert [(item["file_id"], item["reason"]) for item in chung.skipped] == [
        ("fake-pdf-gsm-bao-cao", "unsupported_file_type")]
    # Không còn loại nào khớp → `empty` (corpus pending), không nạp nửa chừng.
    with pytest.raises(CorpusSourceError) as empty:
        loader.load(ORG, WorkspaceDriveParams(server_ref=SERVER, folder_id="fake-folder-gsm-chung",
                                              file_types=["spreadsheet"]))
    assert empty.value.code == "empty"
    google_fake_server.workspace.accounts.disconnect(ORG)


def test_snapshot_id_depends_on_source_and_content():
    source = {"connector": "workspace_drive", "params": {"server_ref": SERVER, "folder_id": "env:A"}}
    other = json.loads(json.dumps(source))
    other["params"]["folder_id"] = "env:B"
    assert snapshot_id_for(source, "h1") == snapshot_id_for(json.loads(json.dumps(source)), "h1")
    assert len({snapshot_id_for(source, "h1"), snapshot_id_for(source, "h2"), snapshot_id_for(other, "h1")}) == 3
