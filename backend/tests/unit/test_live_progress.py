"""Spec 054 slice 1 (điều người dùng thấy) — phần harness, không DB, không gọi model thật. Dữ liệu FIXTURE tổng hợp.

- Câu tiến độ của agent gốc (§3b): chữ model trả cùng lời gọi là câu tiến độ; không có chữ thì platform dựng câu từ sự
  kiện (giao việc cho ai việc gì, con nào xong kèm câu đầu kết quả, tool đang gọi); đúng một câu mỗi lượt có giao
  việc/tool; Spec 055 §2 (Q16): run con cũng có câu (gửi agent cha); lượt trả kết quả/đề xuất effect không có câu.
- Nhãn việc đang làm của lời gọi tool (`activity_label`, §3).
- Report tách khỏi chữ của tin (§4): `message_report`, `text_with_report` (kênh chỉ có chữ, history của model).
- Tin kế hoạch dùng tên hiển thị, không `agent_id` (§6).
- Loại message `progress` theo ID ổn định; tin chờ duyệt trỏ đúng proposal + revision.
"""

from types import SimpleNamespace

import test_harness_topology as topo
from domain.message_report import message_report, report_lines, text_with_report
from harness.runtime.native_protocol import PROGRESS_RULE, native_rules
from harness.runtime.source_handles import PLAIN_LANGUAGE_RULE
from harness.runtime.planning import plan_question
from harness.runtime.source_views import ToolDisplay
from harness.runtime.progress import (
    ACTIVITY_LABEL_CHARS, PROGRESS_NOTE_CHARS, clean_note, fallback_note, first_sentence, model_text_capture,
    publish_model_text, reset_model_text, response_text, tool_activity_label,
)
from harness.runtime.types import ModelContext, PlanStep, PlanVersion
from persistence.message_kinds import (
    agent_ref, approval_wait_of, delegation_message_id, progress_message_id, published_message_kind,
)
from test_run_activity import RecordingActivity

NAMES = {topo.SHAREPOINT: "Chuyên viên số liệu", topo.KB: "Chuyên viên tài liệu"}


class ProgressActivity(RecordingActivity):
    def progress_noted(self, **kwargs):
        self._record("progress", **kwargs)


def notes(activity: ProgressActivity) -> list[dict]:
    return activity.of("progress")


def coordinator_notes(activity: ProgressActivity) -> list[dict]:
    """Câu tiến độ của agent điều phối (run gốc); câu của run con kiểm riêng."""
    return [note for note in notes(activity) if note["agent_id"] == topo.COORDINATOR]


# --- Câu tiến độ qua graph ---


def test_root_turn_without_model_text_has_no_platform_note_children_do():
    activity = ProgressActivity()
    h = topo.make_harness(activity=activity)
    root = topo.run_to_approval(h)
    assert (root.status, root.wait_reason) == ("waiting_human", "approval")

    # Spec 062 (D19): run gốc chỉ ghi câu model viết — dòng vết (giao việc, tool) đã nói điều câu platform dựng sẽ nói.
    assert coordinator_notes(activity) == []
    children = notes(activity)
    # Spec 055 §2 (Q16): lượt gọi tool của run con có đúng một câu (platform dựng khi model không viết chữ).
    assert sorted((item["agent_id"], item["step_no"], item["source"], item["text"]) for item in children) == [
        (topo.KB, 1, "platform", "Đang tra cứu tài liệu FIXTURE query."),
        (topo.SHAREPOINT, 1, "platform", "Đang đọc số liệu FIXTURE_metric_a.")]
    assert all(item["run_id"] != root.run_id for item in children)


def test_model_text_wins_over_platform_note_and_is_cleaned():
    def act(ctx: ModelContext):
        publish_model_text("  Tiền đề cần kiểm (S1, S2).\nĐang giao hai chuyên viên song song.  ")
        return topo.plan_delegate(ctx)

    activity = ProgressActivity()
    h = topo.make_harness({(topo.COORDINATOR, "act"): act}, activity=activity)
    topo.run_to_approval(h)
    (note,) = coordinator_notes(activity)
    assert note["source"] == "model"
    assert note["text"] == "Tiền đề cần kiểm. Đang giao hai chuyên viên song song."


def test_platform_note_names_finished_children_with_first_sentence():
    """Câu platform dựng (run con giao tiếp việc) nêu con vừa xong kèm câu đầu kết quả, rồi việc của lượt."""
    finished = [{"agent_id": topo.SHAREPOINT, "status": "succeeded",
                 "summary": "**FIXTURE số liệu giảm 15%.** Thêm chi tiết."},
                {"agent_id": topo.KB, "status": "succeeded", "summary": "FIXTURE đã trả lời. Chi tiết dài phía sau"}]
    one = {"outcome_kind": "delegate", "assignments": [{"target_agent_id": topo.KB, "objective": "FIXTURE hỏi thêm"}]}
    text = fallback_note(one, finished, name)
    assert text.startswith("Chuyên viên số liệu xong: FIXTURE số liệu giảm 15%. Chuyên viên tài liệu xong: FIXTURE đã "
                           "trả lời.")
    assert "Đang giao" in text and len(text) <= PROGRESS_NOTE_CHARS


def test_capture_resets_between_model_calls():
    with model_text_capture() as captured:
        publish_model_text("lượt sửa trước")
        reset_model_text()
        assert captured.text is None
        publish_model_text("   ")
        assert captured.text is None


# --- Câu platform dựng và nhãn tool ---


def name(ref: str) -> str:
    return NAMES.get(ref, ref)


def test_fallback_note_for_one_delegation_and_tools():
    one = {"outcome_kind": "delegate", "assignments": [
        {"target_agent_id": topo.KB, "objective": "FIXTURE xác minh tiền đề  \n tỷ lệ sẵn sàng 06:00"}]}
    assert fallback_note(one, [], name) == "Đang giao Chuyên viên tài liệu: FIXTURE xác minh tiền đề tỷ lệ sẵn sàng 06:00"
    batch = {"outcome_kind": "tool_batch", "calls": [
        {"outcome_kind": "tool_request", "tool": "metrics_query", "metric_query": {"metric_id": "FIXTURE_metric_a"}},
        {"outcome_kind": "tool_call", "tool_id": "fixture-db.export_rows", "args": {"window": "04-06", "area": "A"}}]}
    assert fallback_note(batch, [], name) == "Đang đọc số liệu FIXTURE_metric_a; đọc dữ liệu."
    tools = {"export_rows": ToolDisplay(title="Bảng mẫu FIXTURE")}
    assert fallback_note(batch, [], name, tools=tools) == ("Đang đọc số liệu FIXTURE_metric_a; đọc dữ liệu: Bảng mẫu "
                                                           "FIXTURE.")
    failed = [{"agent_id": topo.KB, "status": "failed"}]
    assert fallback_note({"outcome_kind": "final"}, failed, name) == "Chuyên viên tài liệu không hoàn thành phần việc."
    assert fallback_note({"outcome_kind": "final"}, [], name) is None


def test_tool_activity_label_is_short_and_has_no_result():
    long_args = {"query": "FIXTURE " * 40}
    label = tool_activity_label({"outcome_kind": "tool_request", "tool": "knowledge_search",
                                 "knowledge_query": long_args})
    assert label.startswith("tra cứu tài liệu FIXTURE") and len(label) <= ACTIVITY_LABEL_CHARS
    assert tool_activity_label({"outcome_kind": "tool_call", "tool_id": "fixture.list", "args": {}}) == "đọc dữ liệu"


def test_files_label_uses_the_file_name_never_the_raw_id():
    """F11 (sửa đổi 12/10/2026): `files_save` theo `file_id` — graph điền tên file trước khi dựng nhãn; không có tên thì
    nhãn không có id `rf_…`."""
    by_id = {"outcome_kind": "tool_request", "tool": "files_save",
             "conversation_files_query": {"op": "keep", "file_id": "rf_fe3da3da0c47450fa6ea04f2f901a825"}}
    assert tool_activity_label(by_id) == "lưu file vào hội thoại"
    named = {**by_id, "conversation_files_query": {**by_id["conversation_files_query"], "name": "Bao-cao.docx"}}
    assert tool_activity_label(named) == "lưu file Bao-cao.docx vào hội thoại"


def test_clean_note_and_first_sentence():
    assert clean_note("x" * 300).endswith("…") and len(clean_note("x" * 300)) == PROGRESS_NOTE_CHARS
    assert clean_note("   ") is None
    assert first_sentence("## Kết luận: tỷ lệ giảm. Nguyên nhân B.") == "Kết luận: tỷ lệ giảm"
    assert first_sentence(None) == ""


def test_response_text_reads_message_items_only():
    output = [{"type": "reasoning", "summary": []},
              SimpleNamespace(type="message", content=[SimpleNamespace(type="output_text", text="Đang kiểm tra.")]),
              {"type": "function_call", "name": "delegate", "arguments": "{}", "call_id": "c1"}]
    assert response_text(output) == "Đang kiểm tra."
    assert response_text([{"type": "function_call"}]) is None


def test_native_rules_have_generic_progress_rule():
    context = ModelContext(run_id="FIXTURE_run", agent_id=topo.COORDINATOR, phase="act", objective="FIXTURE",
                           scope_ref="s")
    rules = native_rules(context)
    assert PROGRESS_RULE in rules and "câu đầu nêu kết luận" in rules


def test_native_rules_ask_for_plain_language_for_the_requester():
    """Review UX 04/10 (#1): chữ người dùng đọc không có mã thô, tên field, cờ chất lượng, dạng ISO; report và trao đổi
    giữa agent vẫn giữ field chính xác. Quy tắc chung của platform (không nêu mã của một use case)."""
    context = ModelContext(run_id="FIXTURE_run", agent_id=topo.COORDINATOR, phase="act", objective="FIXTURE",
                           scope_ref="s")
    rules = native_rules(context)
    assert PLAIN_LANGUAGE_RULE in rules
    for phrase in ("không ghi mã thô", "tên field/cột nội bộ", "cờ chất lượng", "06:10 ngày 29/09/2026",
                   "chỉ viết khi nó làm đổi kết luận", "vẫn giữ field, mã và mốc chính xác"):
        assert phrase in PLAIN_LANGUAGE_RULE, phrase
    assert not any(code in PLAIN_LANGUAGE_RULE for code in ("sim_now", "data_as_of", "SUA_CHUA", "quality_flag"))


# --- Report tách khỏi chữ ---


REPORT = {"observations": [{"statement": "FIXTURE tỷ lệ 116/136 → 100/136", "claim_type": "metric",
                            "source_refs": ["src-1"], "metric_id": "m"}],
          "hypotheses": [{"statement": "FIXTURE trạm sạc lỗi", "basis": "FIXTURE log", "needs_verification": "xưởng"}],
          "limitations": ["FIXTURE chưa có số liệu ca đêm"], "source_refs": ["src-1"]}


def test_message_report_merges_and_dedupes_and_text_with_report_keeps_old_shape():
    payload = {"observations": [REPORT["observations"][0]], "limitations": ["FIXTURE thêm giới hạn"]}
    merged = message_report(REPORT, payload)
    assert [item["statement"] for item in merged["observations"]] == ["FIXTURE tỷ lệ 116/136 → 100/136"]
    assert merged["hypotheses"][0] == {"statement": "FIXTURE trạm sạc lỗi", "basis": "FIXTURE log",
                                       "needs_verification": "xưởng"}
    assert merged["limitations"] == ["FIXTURE chưa có số liệu ca đêm", "FIXTURE thêm giới hạn"]
    assert message_report(None, {}) is None
    assert report_lines(merged)[1:] == ["Giả thuyết: FIXTURE trạm sạc lỗi", "Giới hạn: FIXTURE chưa có số liệu ca đêm",
                                        "Giới hạn: FIXTURE thêm giới hạn"]
    assert text_with_report("Kết luận", merged).splitlines()[0:2] == ["Kết luận", "FIXTURE tỷ lệ 116/136 → 100/136"]
    assert text_with_report(None, None) is None


# --- Tên hiển thị trong tin kế hoạch ---


def test_plan_question_uses_display_names_not_agent_ids():
    version = PlanVersion(revision=1, title="FIXTURE kế hoạch", scope="FIXTURE phạm vi",
                          steps=[PlanStep(step_id="a", title="Xác minh", agent_ref=topo.KB),
                                 PlanStep(step_id="b", title="Tổng hợp", agent_ref=None)])
    question = plan_question(version, topo.COORDINATOR, name=lambda ref: {**NAMES, topo.COORDINATOR: "Điều phối"}
                             .get(ref, ref))
    assert topo.COORDINATOR not in question and topo.KB not in question
    assert question.splitlines()[0] == "Điều phối đề xuất kế hoạch: FIXTURE kế hoạch"
    assert "1. Xác minh — Chuyên viên tài liệu" in question


# --- Loại message theo ID ---


def test_message_kinds_progress_and_approval_wait():
    run = "run_FIXTURE"
    assert published_message_kind(progress_message_id(run, 3), run) == "progress"
    assert published_message_kind(f"msg:{run}:final", run) == "result"
    assert approval_wait_of(f"msg:{run}:proposal:{run}:proposal:2", run) == (f"{run}:proposal", 2)
    assert approval_wait_of(f"msg:{run}:proposal:{run}:plan:1", run) == (f"{run}:plan", 1)
    assert approval_wait_of(f"msg:{run}:final", run) is None
    assert approval_wait_of("msg_abc", None) is None


def test_message_kinds_of_agent_dialogue_spec_055():
    """Spec 055 §2: ID ổn định của tin giữa agent → loại (web xếp vào phòng/khung việc)."""
    run = "run_FIXTURE"
    assert delegation_message_id(run, "asg_1") == f"msg:{run}:delegation:asg_1"
    assert published_message_kind(delegation_message_id(run, "asg_1"), run) == "delegation"
    assert published_message_kind(f"msg:{run}:ask_parent:1", run) == "ask_parent"
    assert published_message_kind(f"msg:{run}:answer_child:asg_1:2", run) == "answer_child"
    assert published_message_kind(f"msg:{run}:guidance:1", run) == "guidance"
    assert published_message_kind(f"msg:{run}:delegation:asg_1", "run_khac") == "message"
    assert agent_ref("stock-analyst") == "agent:stock-analyst"


def test_tool_activity_label_never_shows_connector_tool_ids_or_args():
    """Sửa 12/10/2026 (thay retest 04/10): nhãn tool connector là loại việc + tên đọc được theo Template, không bao giờ tool
    id hay args thô ("Gọi sheets_read raw__geo!A1:H13"); args xem ở chi tiết dòng vết."""
    from harness.runtime.progress import tool_activity_label

    tools = {
        "sheets_read": ToolDisplay(title="Bảng tính FIXTURE"),
        "sheets_describe": ToolDisplay(kind="lookup", title="Bố cục bảng tính FIXTURE"),
        "doc_read": ToolDisplay(kind="document", title="Tài liệu FIXTURE"),
        "export_rows": ToolDisplay(title="Dữ liệu FIXTURE", name_arg="view",
                                   value_titles={"v_status": "Tình trạng FIXTURE"}),
    }
    def label(tool_id: str, args: dict) -> str:
        return tool_activity_label({"outcome_kind": "tool_call", "tool_id": tool_id, "args": args}, tools=tools)

    read = label("sheets_read", {"range": "raw__geo!A1:H13"})
    assert read == "đọc dữ liệu: Bảng tính FIXTURE"
    assert label("google.sheets_describe", {"file_id": "1mvag9iJSDa1rbKVoojC_z2VT5r24vSu4H_v-DV1g?sk"}) == (
        "tra cứu: Bố cục bảng tính FIXTURE")
    assert label("doc_read", {"file_id": "x"}) == "đọc tài liệu: Tài liệu FIXTURE"
    assert label("export_rows", {"view": "fixture.v_status", "at": "2026-09-29 06:00"}) == "đọc dữ liệu: Tình trạng FIXTURE"
    assert label("export_rows", {"view": "v_khac"}) == "đọc dữ liệu: Dữ liệu FIXTURE"
    bare = label("drive_search", {"query": "raw__geo", "limit": 10})
    assert bare == "đọc dữ liệu"
    for text in (read, bare):
        assert "raw__geo" not in text and "sheets_read" not in text and "drive_search" not in text
