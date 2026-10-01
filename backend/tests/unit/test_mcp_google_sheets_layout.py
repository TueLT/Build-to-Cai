"""MCP server Google — Spec 032: giới hạn thư mục (§2), Sheet "làm cho người đọc" (§3: bố cục, HTML giữ bố cục, tool ghi
có cấu trúc, xem trước/diff, chặn ghi đè công thức, dữ liệu hoàn tác), toàn văn cho corpus (§1).

Chế độ fake qua MCP thật + client/egress guard của cAI (header org + `X-Cai-Allowed-Folders` như gateway đặt). Dữ liệu
tổng hợp `tools/mcp_google/fixtures/drive.json`: cây thư mục GSM giả và Sheet "Kế hoạch bảo dưỡng tuần 40" có ô gộp,
header 2 dòng, màu, ghi chú, công thức, hàng/cột ẩn. Không gọi Google.
"""

import json
import urllib.parse
import re

import pytest

from integrations.mcp_client import IDEMPOTENCY_META_KEY, McpSettings, call_tool, resolve_server, result_text
from template.connectors import McpParams
from tests.mcp_support import GOOGLE_TOKEN_ENV, link_fake_account, load_google_server

server = load_google_server()
layout = server.sys.modules["sheet_layout"]
folders_module = server.sys.modules["folders"]
SETTINGS = McpSettings(timeout_seconds=10, max_response_bytes=2_000_000, max_output_chars=50_000)
PARAMS = McpParams(server_ref="directory:google-workspace", remote_tool="drive_read", risk_tier="RX",
                   auth_ref=f"env:{GOOGLE_TOKEN_ENV}")
ORG = "org-google-layout"
SHEET = "fake-sheet-gsm-ke-hoach"
TAB = "'Tuần 40'"
GSM = "fake-folder-gsm"
XE = "fake-folder-gsm-tinh-trang-xe"
CHUNG = "fake-folder-gsm-chung"
SAC = "fake-folder-gsm-ha-tang-sac"


@pytest.fixture(autouse=True)
def fresh(google_fake_server):
    google_fake_server.workspace.data.reset()
    assert link_fake_account(google_fake_server, ORG).status_code == 303
    yield google_fake_server.workspace.data
    google_fake_server.workspace.data.reset()


def call(tool, args, *, folders=None, key=None):
    target = resolve_server(PARAMS, environment="test", org_id=ORG, allowed_folders=folders)
    result = call_tool(target, SETTINGS, tool, args, meta={IDEMPOTENCY_META_KEY: key} if key else None)
    text, _ = result_text(result)
    return result.is_error, json.loads(text)


def code(result):
    error, body = result
    assert error, body
    return body["error"]["code"]


# --- §2 Giới hạn thư mục ---


def test_read_is_limited_to_allowed_folder_tree_subfolder_yes_sibling_no():
    xe = (XE,)
    # File trực tiếp trong thư mục được phép và file ở thư mục con đều đọc được.
    assert not call("drive_read", {"file_id": "fake-doc-gsm-quy-dinh-khai-thac"}, folders=xe)[0]
    assert not call("drive_read", {"file_id": "fake-doc-gsm-luu-tru"}, folders=xe)[0]
    assert not call("sheets_outline", {"spreadsheet_id": SHEET}, folders=xe)[0]
    # Thư mục anh em, thư mục cha và file ngoài cây GSM bị từ chối.
    assert code(call("drive_read", {"file_id": "fake-doc-gsm-quy-dinh-tram-sac"}, folders=xe)) == "folder_not_allowed"
    assert code(call("drive_read", {"file_id": "fake-doc-gsm-dinh-nghia"}, folders=xe)) == "folder_not_allowed"
    assert code(call("sheets_read", {"spreadsheet_id": "fake-sheet-ticket-tuan", "range": "A1:B2"},
                     folders=xe)) == "folder_not_allowed"
    assert code(call("sheets_export", {"spreadsheet_id": "fake-sheet-lon", "sheet": ""}, folders=xe)) \
        == "folder_not_allowed"
    # Nhiều thư mục: file của 00_chung được phép khi binding khai cả hai.
    assert not call("drive_read", {"file_id": "fake-doc-gsm-dinh-nghia"}, folders=(XE, CHUNG))[0]
    # Không có header = hành vi cũ (không giới hạn).
    assert not call("drive_read", {"file_id": "fake-doc-gsm-quy-dinh-tram-sac"})[0]
    # Header rỗng = không thư mục nào.
    assert code(call("drive_read", {"file_id": "fake-doc-gsm-quy-dinh-khai-thac"}, folders=())) == "folder_not_allowed"


def test_search_only_returns_files_inside_allowed_folders():
    _, everywhere = call("drive_search", {"query": "tổng hợp", "max_results": 25})
    assert {"fake-doc-quy-trinh-may-in", "fake-doc-gsm-quy-dinh-tram-sac"} <= {f["file_id"] for f in everywhere["files"]}
    error, body = call("drive_search", {"query": "tổng hợp", "max_results": 25}, folders=(XE,))
    assert not error
    assert {f["file_id"] for f in body["files"]} == {
        "fake-doc-gsm-quy-dinh-khai-thac", "fake-doc-gsm-luu-tru", SHEET}


def test_writes_and_create_are_refused_outside_allowed_folders(fresh):
    values = json.dumps([["x"]])
    assert code(call("sheets_update_values", {"spreadsheet_id": SHEET, "range": f"{TAB}!F4", "values": values},
                     folders=(SAC,))) == "folder_not_allowed"
    assert code(call("sheets_set_note", {"spreadsheet_id": SHEET, "cell": f"{TAB}!F4", "note": "x"},
                     folders=(CHUNG,))) == "folder_not_allowed"
    assert code(call("drive_create_file", {"name": "Báo cáo (test)", "folder_id": SAC, "content": "x",
                                           "kind": "text"}, folders=(XE,))) == "folder_not_allowed"
    assert code(call("drive_create_file", {"name": "Báo cáo (test)", "folder_id": "", "content": "x",
                                           "kind": "text"}, folders=(XE,))) == "folder_not_allowed"
    assert fresh.write_count() == 0
    # Tạo trong thư mục con của thư mục được phép thì được.
    error, created = call("drive_create_file", {"name": "Ghi chép (test)", "folder_id": "fake-folder-gsm-tinh-trang-xe-luu-tru",
                                                "content": "x", "kind": "text"}, folders=(XE,))
    assert not error and fresh.write_count() == 1
    assert not call("drive_read", {"file_id": created["file_id"]}, folders=(XE,))[0]


def test_ancestry_lookups_are_cached():
    cache = folders_module.AncestryCache(ttl_seconds=60)
    data = server.FakeBackend()
    scope = folders_module.FolderScope(frozenset({GSM}), data, cache, ORG)
    assert scope.contains("fake-doc-gsm-luu-tru") and data.lookups == 3
    assert scope.contains("fake-doc-gsm-luu-tru") and data.lookups == 3  # lần hai không gọi parents()
    assert not folders_module.FolderScope(frozenset({SAC}), data, cache, ORG).contains("fake-doc-gsm-luu-tru")
    with pytest.raises(server.BackendError):
        folders_module.parse_allowed_folders("abc,khong hop le")


def test_list_folder_and_export_text_for_corpus():
    error, body = call("drive_list_folder", {"folder_id": XE}, folders=(XE,))
    assert not error
    names = {item["file_id"]: item for item in body["files"]}
    assert set(names) == {"fake-doc-gsm-quy-dinh-khai-thac", SHEET, "fake-folder-gsm-tinh-trang-xe-luu-tru"}
    error, deep = call("drive_list_folder", {"folder_id": XE, "recursive": True}, folders=(XE,))
    assert not error and any(item["path"].startswith("luu_tru/") for item in deep["files"])
    assert code(call("drive_list_folder", {"folder_id": SAC}, folders=(XE,))) == "folder_not_allowed"
    error, doc = call("drive_export_text", {"file_id": "fake-doc-gsm-quy-dinh-khai-thac"}, folders=(XE,))
    assert not error and doc["kind"] == "document" and doc["content"].startswith("# Quy định khai thác xe")
    assert doc["source_id"] == "gdrive:fake-doc-gsm-quy-dinh-khai-thac@2026-09-28T02:00:00.000Z"
    error, sheet = call("drive_export_text", {"file_id": SHEET}, folders=(XE,))
    assert not error and sheet["kind"] == "spreadsheet"
    assert "## Tuần 40" in sheet["content"] and "(hàng ẩn)" in sheet["content"] and "1,250" in sheet["content"]
    assert code(call("drive_export_text", {"file_id": "fake-pdf-gsm-bao-cao"})) == "unsupported_file_type"
    # Toàn văn không cắt ở 6000 ký tự như drive_read.
    error, long = call("drive_export_text", {"file_id": "fake-doc-nhat-ky-dai"})
    assert not error and len(long["content"]) > 6000 and long["truncated"] is False


# --- §3 Bố cục Sheet ---


def test_outline_detects_title_two_row_header_merges_hidden_formulas_notes():
    error, body = call("sheets_outline", {"spreadsheet_id": SHEET})
    assert not error
    tab = body["sheets"][0]
    assert (tab["title"], tab["used_range"]) == ("Tuần 40", "A1:G12")
    assert tab["hidden_rows"] == [6] and tab["hidden_columns"] == ["G"]
    assert {"A1:G1", "A2:A3", "C2:D2", "A8:B8"} <= set(tab["merges"])
    assert tab["has_colors"] is True and tab["formula_cells"] == 7 and tab["note_cells"] == 2
    main, params = tab["blocks"]
    assert main["range"] == "A1:G8" and main["title"].startswith("KẾ HOẠCH BẢO DƯỠNG")
    assert (main["header_rows"], main["header_range"], main["data_range"]) == (2, "A2:G3", "A4:G8")
    labels = {column["column"]: column["label"] for column in main["columns"]}
    assert labels["C"] == "Số xe / Sẵn sàng" and labels["D"] == "Số xe / Bảo dưỡng" and labels["A"] == "Điểm"
    assert next(c for c in main["columns"] if c["column"] == "G").get("hidden") is True
    assert main["hidden_rows"] == [6] and main["summary_rows"] == [8]
    assert (params["range"], params["header_rows"], params["data_rows"]) == ("A10:B12", 1, 2)
    assert body["sheets"][1]["blocks"][0]["header_rows"] == 1  # tab "Ghi chú": header đậm


def test_read_rendered_keeps_layout():
    error, body = call("sheets_read_rendered", {"spreadsheet_id": SHEET, "range": f"{TAB}!A1:G8"})
    assert not error and body["truncated"] is False and body["sheet"] == "Tuần 40"
    html = body["html"]
    assert re.search(r'<th data-a1="A1" colspan="7" style="[^"]*background:#1f4e78[^"]*">KẾ HOẠCH', html)
    assert '<th data-a1="A2" rowspan="2"' in html and '<th data-a1="C2" colspan="2"' in html
    assert 'data-note="Đếm lúc 06:00 (tổng hợp)"' in html
    assert '<td data-a1="E4" data-formula="=C4+D4" data-format="#,##0">15</td>' in html
    assert ">1,250<" in html  # giữ định dạng số
    assert '<tr data-row="6" data-hidden="row">' in html
    assert 'data-a1="G4" data-hidden="column"' in html
    assert 'style="color:#cc0000"' in html  # màu chữ
    assert html.count("<th ") == 9  # tiêu đề + header 2 dòng: 1 + 6 + 2 (ô bị gộp phủ không xuất)
    # Range cắt giữa bảng vẫn nhận header theo khối của cả sheet; trần ô → truncated.
    _, part = call("sheets_read_rendered", {"spreadsheet_id": SHEET, "range": f"{TAB}!C3:D4"})
    assert '<th data-a1="C3"' in part["html"] and '<td data-a1="C4"' in part["html"]
    grid = server.FakeBackend().grid(SHEET, "Tuần 40")
    _, count, truncated = layout.render_html(grid, max_cells=5)
    assert count == 5 and truncated


# --- §3 Ghi có cấu trúc, xem trước, công thức, hoàn tác ---


def rows(tab="Tuần 40"):
    error, body = call("sheets_read", {"spreadsheet_id": SHEET, "range": tab})
    assert not error
    return body["values"]


def test_update_refuses_formula_cells_unless_allowed_and_returns_undo(fresh):
    args = {"spreadsheet_id": SHEET, "range": f"{TAB}!D4:E4", "values": json.dumps([[4, 99]])}
    assert code(call("sheets_update_values", args, key="k1")) == "formula_protected"
    assert fresh.write_count() == 0
    error, body = call("sheets_update_values", {**args, "allow_formula_overwrite": True}, key="k2")
    assert not error and body["previous_values"] == [[3, "=C4+D4"]]
    assert rows()[3][3:5] == ["4", "99"] and fresh.write_count() == 1


def test_preview_returns_cell_diff_without_writing(fresh):
    args = {"spreadsheet_id": SHEET, "range": f"{TAB}!C4:E4", "values": json.dumps([[12, 5, 17]])}
    error, preview = call("sheets_preview_write", {"tool": "sheets_update_values", "args": json.dumps(args)})
    assert not error and fresh.write_count() == 0
    assert preview["blocked"]["code"] == "formula_protected" and preview["sheet"] == "Tuần 40"
    changes = {item["cell"]: item for item in preview["changes"]}
    assert set(changes) == {"D4", "E4"}  # C4 không đổi (12 → 12)
    assert (changes["D4"]["before"], changes["D4"]["after"]) == ("3", "5")
    assert changes["E4"]["before_formula"] == "=C4+D4" and changes["E4"]["before"] == "15"
    # Preview của cùng lời gọi với allow_formula_overwrite: không chặn, có cảnh báo.
    args["allow_formula_overwrite"] = True
    _, allowed = call("sheets_preview_write", {"tool": "sheets_update_values", "args": json.dumps(args)})
    assert allowed["blocked"] is None and allowed["warnings"]
    assert code(call("sheets_preview_write", {"tool": "drive_create_file", "args": "{}"})) == "preview_not_supported"
    assert code(call("sheets_preview_write", {"tool": "sheets_update_values",
                                              "args": json.dumps({**args, "la": 1})})) == "invalid_argument"
    assert code(call("sheets_preview_write", {"tool": "sheets_update_values", "args": json.dumps(args)},
                     folders=(SAC,))) == "folder_not_allowed"


def test_insert_rows_inherits_format_and_preview_matches(fresh):
    values = json.dumps([["D09", "Model C", 5, 1]])
    args = {"spreadsheet_id": SHEET, "sheet": "Tuần 40", "before_row": 8, "count": 1, "values": values}
    _, preview = call("sheets_preview_write", {"tool": "sheets_insert_rows", "args": json.dumps(args)})
    assert preview["changes"][0] == {"cell": "8:8", "kind": "insert_rows", "before": "", "after": "chèn 1 dòng"}
    assert {"cell": "A8", "before": "(dòng mới)", "after": "D09"} in preview["changes"]
    error, body = call("sheets_insert_rows", args, key="ins-1")
    assert not error and body["undo"]["tool"] == "sheets_delete_rows" and body["undo"]["args"]["start_row"] == 8
    assert rows()[7][:4] == ["D09", "Model C", "5", "1"] and rows()[8][0] == "Tổng"
    # Hàng ẩn và ô gộp dưới chỗ chèn dịch xuống.
    _, outline = call("sheets_outline", {"spreadsheet_id": SHEET})
    tab = outline["sheets"][0]
    assert tab["hidden_rows"] == [6] and "A9:B9" in tab["merges"]
    # Cùng idempotency key → không chèn lần hai.
    assert call("sheets_insert_rows", args, key="ins-1")[1]["replayed"] is True and fresh.write_count() == 1


def test_delete_rows_refuses_formula_rows_and_returns_restore_data(fresh):
    args = {"spreadsheet_id": SHEET, "sheet": "Tuần 40", "start_row": 5, "count": 1}
    assert code(call("sheets_delete_rows", args)) == "formula_protected"
    error, body = call("sheets_delete_rows", {**args, "allow_formula_overwrite": True})
    assert not error and body["deleted_rows"] == [
        {"row": 5, "values": ["D06", "Model A", 1250, 40, "=C5+D5", "Kho lớn (tổng hợp)", "N-02"]}]
    assert body["previous_notes"] == {"B5": "Xe nhận thêm tuần 39 (tổng hợp)"}
    assert body["undo"]["tool"] == "sheets_insert_rows" and body["undo"]["args"]["before_row"] == 5
    assert rows()[4][0] == "D07"
    _, outline = call("sheets_outline", {"spreadsheet_id": SHEET})
    assert outline["sheets"][0]["hidden_rows"] == [5]  # hàng ẩn cũ (6) dịch lên


def test_format_and_note_with_previous_values(fresh):
    args = {"spreadsheet_id": SHEET, "range": f"{TAB}!B11:B12", "background": "#FFF2CC", "bold": "on",
            "number_format": "0.00"}
    _, preview = call("sheets_preview_write", {"tool": "sheets_format_range", "args": json.dumps(args)})
    assert {change["cell"] for change in preview["changes"]} == {"B11", "B12"}
    assert next(c for c in preview["changes"] if c["cell"] == "B12")["value_after"] == "0.90"
    error, body = call("sheets_format_range", args)
    assert not error and body["previous_formats"][1] == {"cell": "B12", "background": None, "bold": False,
                                                         "number_format": "0.0%"}
    grid = fresh.grid(SHEET, "Tuần 40", "B11:B12")
    assert grid.cell(10, 1).background == "#fff2cc" and grid.cell(11, 1).bold
    assert code(call("sheets_format_range", {"spreadsheet_id": SHEET, "range": f"{TAB}!B11"})) == "invalid_argument"
    error, note = call("sheets_set_note", {"spreadsheet_id": SHEET, "cell": f"{TAB}!C2", "note": "Đếm lúc 07:00"})
    assert not error and note["previous_note"] == "Đếm lúc 06:00 (tổng hợp)"
    assert note["undo"]["args"]["note"] == "Đếm lúc 06:00 (tổng hợp)"
    assert fresh.grid(SHEET, "Tuần 40", "C2").cell(1, 2).note == "Đếm lúc 07:00"


# --- Backend Google thật, HTTP giả (không gọi mạng) ---


from tests.unit.test_mcp_google_write import FakeHttp, _Token  # noqa: E402

backend_module = server.sys.modules["google_backend"]


def test_google_backend_grid_parsing_parents_and_search_filter():
    api = backend_module.GoogleApiBackend(_Token(), opener=FakeHttp({"sheets": [{
        "properties": {"sheetId": 7, "title": "Tuần 40", "gridProperties": {"rowCount": 50, "columnCount": 8}},
        "merges": [{"startRowIndex": 0, "endRowIndex": 1, "startColumnIndex": 0, "endColumnIndex": 3}],
        "data": [{"rowMetadata": [{}, {"hiddenByUser": True}], "columnMetadata": [{}, {}, {"hiddenByUser": True}],
                  "rowData": [
                      {"values": [{"formattedValue": "Tiêu đề", "effectiveFormat": {
                          "backgroundColor": {"red": 0.85, "green": 0.92, "blue": 0.83},
                          "textFormat": {"bold": True, "foregroundColor": {}}}}]},
                      {"values": [{"formattedValue": "1,250", "userEnteredValue": {"numberValue": 1250},
                                   "effectiveFormat": {"numberFormat": {"pattern": "#,##0"},
                                                       "backgroundColor": {"red": 1, "green": 1, "blue": 1}}},
                                  {"formattedValue": "15", "userEnteredValue": {"formulaValue": "=A2+1"},
                                   "note": "ghi chú"}]}]}]}]}))
    grid = api.grid("s1", "Tuần 40", "A1:C2")
    request = api._opener.requests[-1]
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(request.full_url).query))
    assert query["ranges"] == "'Tuần 40'!A1:C2" and query["includeGridData"] == "true"
    first, number, formula = grid.cell(0, 0), grid.cell(1, 0), grid.cell(1, 1)
    assert (first.bold, first.background, first.color) == (True, "#d9ebd4", None)
    assert (number.value, number.raw, number.number_format, number.background) == ("1,250", 1250, "#,##0", None)
    assert (formula.formula, formula.note) == ("=A2+1", "ghi chú")
    assert grid.merges == [(0, 1, 0, 3)] and grid.hidden_rows == {1} and grid.hidden_cols == {2}
    http = FakeHttp({"parents": ["p1", "p2"]})
    assert backend_module.GoogleApiBackend(_Token(), opener=http).parents("f1") == ["p1", "p2"]
    http = FakeHttp({"files": []})
    backend_module.GoogleApiBackend(_Token(), opener=http).search("kpi", 5, parents=["f-a", "f-b"])
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(http.requests[-1].full_url).query))["q"]
    assert q.endswith("and ('f-a' in parents or 'f-b' in parents)")


def test_google_backend_structured_writes_use_batch_update():
    http = FakeHttp({"replies": []})
    api = backend_module.GoogleApiBackend(_Token(), opener=http)
    sheet = {"sheet_id": 7, "title": "Tuần 40", "row_count": 50, "column_count": 8}
    api.delete_rows("s1", sheet, 4, 2)
    body = json.loads(http.requests[-1].data)
    assert http.requests[-1].full_url.endswith("/s1:batchUpdate")
    assert body["requests"][0]["deleteDimension"]["range"] == {"sheetId": 7, "dimension": "ROWS", "startIndex": 4,
                                                               "endIndex": 6}
    api.format_range("s1", sheet, (1, 3, 0, 2), background="#ff0000", bold=None, number_format="")
    repeat = json.loads(http.requests[-1].data)["requests"][0]["repeatCell"]
    assert repeat["fields"] == "userEnteredFormat.backgroundColor,userEnteredFormat.numberFormat"
    assert repeat["cell"]["userEnteredFormat"]["backgroundColor"] == {"red": 1.0, "green": 0.0, "blue": 0.0}
    api.set_note("s1", sheet, 2, 1, "n")
    update = json.loads(http.requests[-1].data)["requests"][0]["updateCells"]
    assert update["fields"] == "note" and update["rows"] == [{"values": [{"note": "n"}]}]
    api.insert_rows("s1", sheet, 3, 1, [["a", 1]], 1)
    inserted = json.loads(http.requests[-2].data)["requests"][0]["insertDimension"]
    assert inserted == {"range": {"sheetId": 7, "dimension": "ROWS", "startIndex": 3, "endIndex": 4},
                        "inheritFromBefore": True}
    assert "valueInputOption=RAW" in http.requests[-1].full_url and "B4%3AC4" in http.requests[-1].full_url
