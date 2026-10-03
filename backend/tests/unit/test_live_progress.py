"""Spec 054 slice 1 (điều người dùng thấy) — phần harness, không DB, không gọi model thật. Dữ liệu FIXTURE tổng hợp.

- Câu tiến độ của agent gốc (§3b): chữ model trả cùng lời gọi là câu tiến độ; không có chữ thì platform dựng câu từ sự
  kiện (giao việc cho ai việc gì, con nào xong kèm câu đầu kết quả, tool đang gọi); đúng một câu mỗi lượt có giao
  việc/tool; run con không có câu; lượt trả kết quả/đề xuất effect không có câu.
- Nhãn việc đang làm của lời gọi tool (`activity_label`, §3).
- Report tách khỏi chữ của tin (§4): `message_report`, `text_with_report` (kênh chỉ có chữ, history của model).
- Tin kế hoạch dùng tên hiển thị, không `agent_id` (§6).
- Loại message `progress` theo ID ổn định; tin chờ duyệt trỏ đúng proposal + revision.
"""

from types import SimpleNamespace

import test_harness_topology as topo
from domain.message_report import message_report, report_lines, text_with_report
from harness.runtime.native_protocol import PROGRESS_RULE, native_rules
from harness.runtime.planning import plan_question
from harness.runtime.progress import (
    ACTIVITY_LABEL_CHARS, PROGRESS_NOTE_CHARS, clean_note, fallback_note, first_sentence, model_text_capture,
    publish_model_text, reset_model_text, response_text, tool_activity_label,
)
from harness.runtime.types import ModelContext, PlanStep, PlanVersion
from persistence.message_kinds import approval_wait_of, progress_message_id, published_message_kind
from test_run_activity import RecordingActivity

NAMES = {topo.SHAREPOINT: "Chuyên viên số liệu", topo.KB: "Chuyên viên tài liệu"}


class ProgressActivity(RecordingActivity):
    def progress_noted(self, **kwargs):
        self._record("progress", **kwargs)


def notes(activity: ProgressActivity) -> list[dict]:
    return activity.of("progress")


# --- Câu tiến độ qua graph ---


def test_delegating_root_turn_without_model_text_gets_one_platform_note_children_none():
    activity = ProgressActivity()
    h = topo.make_harness(activity=activity)
    root = topo.run_to_approval(h)
    assert (root.status, root.wait_reason) == ("waiting_human", "approval")

    (note,) = notes(activity)
    # Chỉ lượt giao việc của run gốc (bước 1); lượt đề xuất effect và mọi lượt của run con không có câu tiến độ.
    assert (note["run_id"], note["step_no"], note["source"]) == (root.run_id, 1, "platform")
    assert note["text"] == f"Đang giao song song cho {topo.SHAREPOINT}, {topo.KB}."
    assert len(note["text"]) <= PROGRESS_NOTE_CHARS


def test_model_text_wins_over_platform_note_and_is_cleaned():
    def act(ctx: ModelContext):
        publish_model_text("  Tiền đề cần kiểm (S1, S2).\nĐang giao hai chuyên viên song song.  ")
        return topo.plan_delegate(ctx)

    activity = ProgressActivity()
    h = topo.make_harness({(topo.COORDINATOR, "act"): act}, activity=activity)
    topo.run_to_approval(h)
    (note,) = notes(activity)
    assert note["source"] == "model"
    assert note["text"] == "Tiền đề cần kiểm. Đang giao hai chuyên viên song song."


def test_next_round_note_names_finished_children_with_first_sentence_once():
    def coordinator(ctx: ModelContext):
        if not ctx.child_results:
            return topo.plan_delegate(ctx)
        if len(ctx.child_results) == 2:
            return topo._kb_round("FIXTURE hỏi thêm định nghĩa")
        return topo.synthesize_ok(ctx)

    def kb(ctx: ModelContext):
        return topo.FinalOutcome(summary=f"FIXTURE đã trả lời. Chi tiết dài phía sau cho {ctx.objective}")

    activity = ProgressActivity()
    h = topo.make_harness({(topo.COORDINATOR, "act"): coordinator, (topo.COORDINATOR, "synthesize"): coordinator,
                           (topo.KB, "act"): kb, (topo.SHAREPOINT, "act"): lambda ctx: topo.FinalOutcome(
                               summary="**FIXTURE số liệu giảm 15%.** Thêm chi tiết.")}, activity=activity)
    topo.run_to_approval(h)
    first, second = notes(activity)
    assert first["step_no"] == 1 and second["step_no"] == 2
    assert second["text"].startswith(
        f"{topo.SHAREPOINT} xong: FIXTURE số liệu giảm 15%. {topo.KB} xong: FIXTURE đã trả lời.")
    assert "Đang giao" in second["text"] or second["text"].endswith("…")
    assert len(second["text"]) <= PROGRESS_NOTE_CHARS
    # Lượt cuối (đề xuất effect sau vòng 2) không có câu; con đã nhắc không được nhắc lại ở câu sau.
    assert len(notes(activity)) == 2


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
        {"outcome_kind": "tool_request", "tool": "read_metrics", "metric_query": {"metric_id": "FIXTURE_metric_a"}},
        {"outcome_kind": "tool_call", "tool_id": "fixture-db.export_rows", "args": {"window": "04-06", "area": "A"}}]}
    assert fallback_note(batch, [], name) == "Đang đọc số liệu FIXTURE_metric_a; gọi export_rows 04-06 · A."
    failed = [{"agent_id": topo.KB, "status": "failed"}]
    assert fallback_note({"outcome_kind": "final"}, failed, name) == "Chuyên viên tài liệu không hoàn thành phần việc."
    assert fallback_note({"outcome_kind": "final"}, [], name) is None


def test_tool_activity_label_is_short_and_has_no_result():
    long_args = {"query": "FIXTURE " * 40}
    label = tool_activity_label({"outcome_kind": "tool_request", "tool": "retrieve_evidence",
                                 "knowledge_query": long_args})
    assert label.startswith("tra cứu tài liệu FIXTURE") and len(label) <= ACTIVITY_LABEL_CHARS
    assert tool_activity_label({"outcome_kind": "tool_call", "tool_id": "fixture.list", "args": {}}) == "gọi list"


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
