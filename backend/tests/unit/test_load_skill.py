"""Spec 062 (D24): skill nạp theo nhu cầu bằng built-in `skill_load` (progressive disclosure). Dữ liệu FIXTURE tổng hợp.

- Protocol native: prompt chỉ có danh sách skill (id, tên, khi nào dùng), không có thân; `/<skill_id>` vẫn nạp sẵn thân
  skill được yêu cầu. Protocol decision giữ khối đầy đủ (test_template_skills).
- `skill_load` chỉ đọc skill bind cho agent trong snapshot đã pin; skill không bind → lỗi có cấu trúc.
- Graph: lời gọi `skill_load` là một lời gọi tool như built-in khác (dòng hoạt động "đọc kỹ năng <tên>", kết quả vào
  `tool_results`); skill được yêu cầu bằng `/<skill_id>` có dòng hoạt động "dùng kỹ năng … (được yêu cầu)" ở bước 0.
"""

import test_harness_topology as topo
from harness.runtime import native_protocol as native
from harness.runtime.openai_model import OpenAIModelPort
from harness.runtime.progress import tool_activity_label
from harness.runtime.skills import SkillLoader, skill_list_block, skill_parts
from harness.runtime.types import LOAD_SKILL_TOOL_ID, ModelContext, SkillQuery, ToolRequestOutcome
from test_run_activity import RecordingActivity
from test_template_skills import ANALYST, ORCH, _snapshot, _template

from agents.snapshot import SnapshotAgentRegistry

PLAN_TEXT = "Lập kế hoạch FIXTURE\nKhi dùng: Trước khi giao việc nhiều bước\n\nGhi đủ các bước FIXTURE."
SKILLS = {topo.COORDINATOR: [("planning-work", PLAN_TEXT)]}


def loader(skills=None, cap: int = 10_000) -> SkillLoader:
    table = SKILLS if skills is None else skills
    return SkillLoader(lambda agent_id: table.get(agent_id, []), lambda: cap)


def native_prompt(objective: str = "Rà soát kho HN", agent_id: str = ANALYST) -> str:
    registry = SnapshotAgentRegistry(_snapshot(_template(extra=True)))
    model = OpenAIModelPort(None, registry, max_output_tokens=100, request_timeout_seconds=10, protocol="native")
    context = ModelContext(run_id="r", agent_id=agent_id, phase="act", objective=objective, scope_ref="s")
    return model._instructions(registry.get(agent_id).instructions, context)


# --- Prompt ---


def test_native_prompt_lists_skills_without_bodies():
    text = native_prompt()
    assert "- stock-review: Rà soát tồn kho theo kho — khi dùng: Dùng khi được giao rà soát" in text
    assert "- stock-recount: Kiểm đếm lại — khi dùng: Khi số liệu hai kỳ lệch lớn" in text
    # Thân skill không nằm trong prompt: model đọc bằng skill_load.
    assert "Gọi metrics_query cho tồn kho" not in text and "Đọc lại số liệu từng ngày" not in text
    assert "<<<skill" not in text and "skill_load(skill_id)" in text
    assert "Tool khả dụng theo config:" in text and "skill_load" in text.split("Tool khả dụng theo config:")[1]
    # Danh sách giống nhau ở mọi run của agent (prefix cho prompt cache).
    assert text == native_prompt(objective="Việc khác hoàn toàn")
    # Agent không bind skill: không có khối skill, không có skill_load.
    other = native_prompt(agent_id=ORCH)
    assert "Skill của agent" not in other and "skill_load(skill_id)" not in other


def test_native_requested_skill_body_is_preloaded_after_the_list():
    text = native_prompt(objective="/stock-recount kho HN tuần này")
    assert "Requester yêu cầu skill 'stock-recount' cho lượt này" in text
    assert "<<<skill stock-recount>>>\nĐọc lại số liệu từng ngày trước khi kết luận.\n<<<hết skill stock-recount>>>" in text
    # Danh sách vẫn đứng trước, đúng thứ tự bind; skill không được yêu cầu vẫn chỉ có tên.
    assert text.index("- stock-review:") < text.index("- stock-recount:") < text.index("<<<skill stock-recount>>>")
    assert "Gọi metrics_query cho tồn kho" not in text
    # Không bind / không ở đầu tin: chữ bình thường.
    assert "Requester yêu cầu skill" not in native_prompt(objective="/ghost kho HN")


def test_skill_parts_and_list_block_fallbacks():
    assert skill_parts(PLAN_TEXT) == ("Lập kế hoạch FIXTURE", "Trước khi giao việc nhiều bước", "Ghi đủ các bước FIXTURE.")
    assert skill_parts("chỉ có thân") == ("", "", "chỉ có thân")
    assert skill_list_block([], None, 100) == ""
    assert "- raw: raw\n" in skill_list_block([("raw", "chỉ có thân")], None, 100)


# --- Function + port ---


def test_load_skill_function_maps_to_tool_request():
    catalog = native.build_catalog(ModelContext(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s"),
                                   {LOAD_SKILL_TOOL_ID})
    assert "skill_load" in [item.name for item in catalog.functions]
    outcome = catalog.parse([native.FunctionCall(name="skill_load", arguments='{"skill_id": "planning-work"}',
                                                 call_id="c1")],
                            ModelContext(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s"))
    (call,) = outcome["calls"]  # tool lấy dữ liệu: lô (gọi được cùng lượt với tool đọc khác)
    assert ToolRequestOutcome.model_validate(call).skill_query == SkillQuery(skill_id="planning-work")
    # Không bind skill: không có function.
    bare = native.build_catalog(ModelContext(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s"), set())
    assert "skill_load" not in [item.name for item in bare.functions]


def test_loader_returns_bound_body_and_refuses_unbound():
    port = loader()
    ok = port.run(SkillQuery(skill_id="planning-work"), agent_id=topo.COORDINATOR, call_id="c1")
    assert ok.status == "ok" and ok.evidence == []  # không phải nguồn để cite, không bị lược khỏi context
    assert ok.limitations == ["<<<skill planning-work — Lập kế hoạch FIXTURE>>>\nGhi đủ các bước FIXTURE.\n"
                              "<<<hết skill planning-work>>>"]
    # Skill của agent khác / không có: lỗi có cấu trúc, không đọc skill của agent khác.
    other = port.run(SkillQuery(skill_id="planning-work"), agent_id=topo.KB, call_id="c2")
    assert other.status == "error" and other.error.code == "not_allowed" and other.limitations == []
    ghost = port.run(SkillQuery(skill_id="ghost"), agent_id=topo.COORDINATOR, call_id="c3")
    assert ghost.error.code == "not_allowed" and "planning-work" in ghost.error.message
    # Trần kích thước hiện hành bị hạ sau khi seed: không trả thân.
    assert loader(cap=1).run(SkillQuery(skill_id="planning-work"), agent_id=topo.COORDINATOR).status == "error"
    assert port.names(topo.COORDINATOR) == {"planning-work": "Lập kế hoạch FIXTURE"}


def test_activity_label_uses_skill_name():
    outcome = {"outcome_kind": "tool_request", "tool": LOAD_SKILL_TOOL_ID, "skill_query": {"skill_id": "planning-work"}}
    assert tool_activity_label(outcome, skill_names={"planning-work": "Lập kế hoạch"}) == "đọc kỹ năng Lập kế hoạch"
    assert tool_activity_label(outcome) == "đọc kỹ năng planning-work"


# --- Graph ---


def test_graph_runs_load_skill_as_builtin_tool_with_activity_line():
    seen = []

    def act(ctx: ModelContext):
        seen.append(ctx)
        if not ctx.tool_results:
            return ToolRequestOutcome(tool="skill_load", skill_query=SkillQuery(skill_id="planning-work"))
        return topo.plan_delegate(ctx)

    activity = RecordingActivity()
    h = topo.make_harness({(topo.COORDINATOR, "act"): act}, activity=activity, skills=loader())
    root = topo.run_to_approval(h)
    assert (root.status, root.wait_reason) == ("waiting_human", "approval")
    # Lượt sau thấy thân skill trong kết quả tool.
    (result,) = seen[1].tool_results
    assert result.tool_id == LOAD_SKILL_TOOL_ID and "Ghi đủ các bước FIXTURE." in result.limitations[0]
    started = [item for item in activity.of("tool.call_started") if item["run_id"] == root.run_id]
    assert [(item["tool_id"], item["activity_label"]) for item in started] == [
        (LOAD_SKILL_TOOL_ID, "đọc kỹ năng Lập kế hoạch FIXTURE")]
    finished = [item for item in activity.of("tool.call_finished") if item["run_id"] == root.run_id]
    assert [item["status"] for item in finished] == ["ok"]


def test_graph_without_skills_returns_tool_unavailable():
    seen = []

    def act(ctx: ModelContext):
        seen.append(ctx)
        if len(seen) == 1:
            return ToolRequestOutcome(tool="skill_load", skill_query=SkillQuery(skill_id="planning-work"))
        return topo.plan_delegate(ctx)

    h = topo.make_harness({(topo.COORDINATOR, "act"): act})
    topo.run_to_approval(h)
    # Không bind skill: hành động bị trả lại model kèm tool khả dụng, không chạy.
    assert "skill_load" in (seen[1].feedback or "") and not seen[1].tool_results


def test_requested_skill_is_one_activity_line_at_step_zero():
    activity = RecordingActivity()
    h = topo.make_harness(activity=activity, skills=loader())
    root = h.coordinator.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR,
                                   objective="/planning-work FIXTURE điều tra", scope_ref="FIXTURE_scope",
                                   input_refs=["FIXTURE_alert"], task_id="FIXTURE_task")
    h.coordinator.dispatch_pending(root.run_id)
    started = [item for item in activity.of("tool.call_started") if item["run_id"] == root.run_id]
    assert [(item["step_no"], item["tool_id"], item["activity_label"]) for item in started] == [
        (0, LOAD_SKILL_TOOL_ID, "dùng kỹ năng Lập kế hoạch FIXTURE (được yêu cầu)")]
    # Không yêu cầu skill: không có dòng.
    plain = RecordingActivity()
    topo.run_to_approval(topo.make_harness(activity=plain, skills=loader()))
    assert not [item for item in plain.of("tool.call_started") if item["tool_id"] == LOAD_SKILL_TOOL_ID]



def test_parallel_calls_of_one_turn_are_separate_activity_lines():
    """Spec 062 (D19): mỗi lời gọi của một lô song song là một dòng hoạt động (lời gọi đầu giữ khóa cũ)."""
    from harness.runtime.types import ToolBatchOutcome
    from persistence.run_activity import tool_step_id

    def act(ctx: ModelContext):
        if not ctx.tool_results:
            return ToolBatchOutcome(calls=[
                ToolRequestOutcome(tool="skill_load", skill_query=SkillQuery(skill_id="planning-work")),
                ToolRequestOutcome(tool="skill_load", skill_query=SkillQuery(skill_id="ghost"))],
                call_refs=["c1", "c2"])
        return topo.plan_delegate(ctx)

    activity = RecordingActivity()
    h = topo.make_harness({(topo.COORDINATOR, "act"): act}, activity=activity, skills=loader())
    root = topo.run_to_approval(h)
    finished = [item for item in activity.of("tool.call_finished") if item["run_id"] == root.run_id]
    assert [(item.get("call_index", 0), item["status"]) for item in finished] == [(0, "ok"), (1, "error")]
    assert tool_step_id("r", 3) == "r:tool:3" and tool_step_id("r", 3, 1) == "r:tool:3:1"
