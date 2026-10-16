"""Phòng nhiều người (Spec 055 slice 4): `rooms.yaml` của Template, function `ask_member` của protocol native và câu hỏi
cho thành viên trong graph (người được hỏi, nhãn câu trả lời, câu hỏi không dùng được trả lại model).

Integration trên PostgreSQL (membership theo role, route `/rooms`, xem riêng/chia sẻ, trả lời của người được hỏi):
`tests/integration/test_rooms.py`. Dữ liệu FIXTURE tổng hợp.
"""

import json
import shutil
from pathlib import Path

import pytest
import yaml
from langgraph.checkpoint.memory import InMemorySaver

import test_harness_topology as topo
from harness.coordination.graphs import build_agent_graph
from harness.coordination.orchestrator import Coordinator
from harness.runtime import native_protocol as native
from harness.runtime.types import FinalOutcome, HumanRequestOutcome, MemberCard, ModelContext
from template.errors import TemplateError
from template.loader import export_template_dir, template_digest
from tests.template_fixtures import load_template_dir
from task_services.rooms import member_color, room_conversation_id
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
TEMPLATES = FIXTURE_TEMPLATES
ROOM = {"id": "phong-kho", "name": "Phòng kho", "roles": ["ops-manager", "reviewer"],
        "agents": ["sample-orchestrator", "stock-analyst", "policy-reader"], "lead": "sample-orchestrator"}


def sample_with_rooms(tmp_path: Path, *rooms: dict) -> Path:
    target = tmp_path / "_sample"
    shutil.copytree(TEMPLATES / "_sample", target)
    (target / "rooms.yaml").write_text(yaml.safe_dump({"rooms": list(rooms)}, allow_unicode=True), encoding="utf-8")
    return target


# --- rooms.yaml ---


def test_rooms_load_and_round_trip_export(tmp_path):
    template = load_template_dir(sample_with_rooms(tmp_path, ROOM))
    (room,) = template.rooms
    assert (room.id, room.lead, room.roles) == ("phong-kho", "sample-orchestrator", ("ops-manager", "reviewer"))
    export_template_dir(template, tmp_path / "out")
    assert (tmp_path / "out" / "rooms.yaml").is_file()
    assert template_digest(load_template_dir(tmp_path / "out")) == template_digest(template)


def test_template_without_rooms_keeps_digest_and_export_layout(tmp_path):
    """`rooms.yaml` tùy chọn: Template cũ không có phòng giữ nguyên nội dung/digest, export không thêm file."""
    template = load_template_dir(TEMPLATES / "_sample")
    assert template.rooms == () and "rooms" not in template.model_dump(mode="json")
    export_template_dir(template, tmp_path / "out")
    assert not (tmp_path / "out" / "rooms.yaml").exists()


@pytest.mark.parametrize(("change", "expected"), [
    ({"roles": ["ops-manager", "ghost"]}, "rooms.yaml: rooms[0].roles[1]: role 'ghost' không tồn tại"),
    ({"roles": ["stock-analyst"]}, "rooms.yaml: rooms[0].roles[0]: role 'stock-analyst' không tồn tại"),
    ({"agents": ["sample-orchestrator", "ghost"]}, "rooms.yaml: rooms[0].agents[1]: agent 'ghost' không tồn tại"),
    ({"agents": ["sample-orchestrator", "stock-analyst", "stock-analyst"]},
     "rooms.yaml: rooms[0].agents[2]: agent 'stock-analyst' khai trùng"),
    ({"lead": "stock-analyst", "agents": ["sample-orchestrator", "policy-reader"]},
     "rooms.yaml: rooms[0].lead: lead 'stock-analyst' phải nằm trong agents của phòng"),
    # Lead phải giao được cho agent khác của phòng (delegates); không bắt buộc ngược lại.
    ({"lead": "stock-analyst", "agents": ["stock-analyst", "policy-reader"]},
     "rooms.yaml: rooms[0].agents[1]: agent 'policy-reader' không nằm trong delegates của lead 'stock-analyst'"),
    ({"roles": []}, "rooms.yaml: rooms[0].roles: Tuple should have at least 1 item"),
    ({"name": ""}, "rooms.yaml: rooms[0].name: String should have at least 1 character"),
    ({"extra": 1}, "rooms.yaml: rooms[0].extra: Extra inputs are not permitted"),
])
def test_room_validation_reports_file_and_field(tmp_path, change, expected):
    with pytest.raises(TemplateError) as exc:
        load_template_dir(sample_with_rooms(tmp_path, ROOM | change))
    assert expected in str(exc.value)


def test_duplicate_room_id_is_rejected(tmp_path):
    with pytest.raises(TemplateError) as exc:
        load_template_dir(sample_with_rooms(tmp_path, ROOM, ROOM | {"name": "Phòng khác"}))
    assert "rooms.yaml: rooms[1].id: id phòng 'phong-kho' trùng" in str(exc.value)


def test_room_ids_and_colors_are_deterministic():
    assert room_conversation_id("org-a", "phong-kho") == room_conversation_id("org-a", "phong-kho")
    assert room_conversation_id("org-a", "phong-kho") != room_conversation_id("org-b", "phong-kho")
    assert all(0 <= member_color(f"user-{i}") < 8 for i in range(50))
    assert member_color("user-1") == member_color("user-1")


# --- Protocol native: ask_member ---


def member(principal_id: str, *relations: str) -> MemberCard:
    return MemberCard(principal_id=principal_id, kind="user", display_name=principal_id, position="FIXTURE",
                      availability="available", relations=list(relations))


def context(*members: MemberCard) -> ModelContext:
    return ModelContext(run_id="run-1", agent_id="a", phase="act", objective="o", scope_ref="s", members=list(members))


def test_ask_member_is_offered_only_in_a_room_with_other_members():
    direct = native.build_catalog(context(member("user-req", "requester", "approver")), set())
    assert "ask_member" not in [item.name for item in direct.functions]
    room = context(member("user-req", "requester", "approver"), member("user-xuong", "room_member"))
    names = [item.name for item in native.build_catalog(room, set()).functions]
    assert "ask_member" in names and "ask_requester" in names
    assert "room_member" in native.native_rules(room) and "room_member" not in native.native_rules(context())


def test_ask_member_call_maps_to_input_wait_with_addressee_and_back():
    room = context(member("user-xuong", "room_member"))
    cat = native.build_catalog(room, set())
    outcome = cat.parse([native.FunctionCall(name="ask_member", call_id="c1", arguments=json.dumps(
        {"member": "user-xuong", "question": "FIXTURE xe nào đang chờ phụ tùng?"}, ensure_ascii=False))], room)
    assert outcome == {"outcome_kind": "human_request", "wait_reason": "input", "addressee": "user-xuong",
                       "question": "FIXTURE xe nào đang chờ phụ tùng?", "report": None, "proposal": None}
    assert HumanRequestOutcome.model_validate(outcome).addressee == "user-xuong"
    assert cat.arguments_for(outcome) == ("ask_member", {"member": "user-xuong",
                                                         "question": "FIXTURE xe nào đang chờ phụ tùng?"})
    # Câu hỏi requester (không addressee) vẫn là ask_requester; addressee không ghi khi None.
    plain = {"outcome_kind": "human_request", "wait_reason": "input", "question": "q", "report": None, "proposal": None}
    assert cat.arguments_for(plain)[0] == "ask_requester"
    assert "addressee" not in HumanRequestOutcome.model_validate(plain).model_dump()


def test_addressee_only_for_input_waits():
    with pytest.raises(ValueError):
        HumanRequestOutcome(wait_reason="access", addressee="user-xuong")


# --- Graph: câu hỏi cho thành viên ---


class FakeMemberQuestions:
    def __init__(self, problems: dict[str, str] | None = None):
        self.problems = problems or {}
        self.asked: list[tuple[str, str]] = []

    def problem(self, run_id: str, addressee: str) -> str | None:
        self.asked.append((run_id, addressee))
        return self.problems.get(addressee)

    def display_name(self, run_id: str, principal_id: str) -> str:
        return {"user-xuong": "Trưởng xưởng FIXTURE"}.get(principal_id, principal_id)


def harness(script, port):
    journal: list[str] = []
    model = topo.FakeModel(journal, script)
    graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), effect_catalog=topo.FIXTURE_CATALOG,
                              member_questions=port)
    runs = topo.FakeRunStore(journal)
    counter = iter(range(1, 100))
    coordinator = Coordinator(coordinator_agent_id=topo.COORDINATOR, graphs={topo.COORDINATOR: graph}, runs=runs,
                              assignments=topo.FakeAssignmentStore(journal),
                              new_id=lambda prefix: f"{prefix}_{next(counter)}")
    return coordinator, model, runs


def start(coordinator):
    return coordinator.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR, objective="FIXTURE",
                                 scope_ref="FIXTURE_scope")


def test_ask_member_waits_for_the_member_and_labels_the_answer_as_data():
    def act(ctx):
        if ctx.history:
            return FinalOutcome(summary="FIXTURE xong")
        return HumanRequestOutcome(wait_reason="input", question="FIXTURE lịch xưởng?", addressee="user-xuong")

    port = FakeMemberQuestions()
    coordinator, model, runs = harness({(topo.COORDINATOR, "act"): act}, port)
    run = start(coordinator)
    assert (run.status, run.wait_reason) == ("waiting_human", "input")
    assert run.wait_id == f"{run.run_id}:member:1" and run.output == {"question": "FIXTURE lịch xưởng?"}
    assert getattr(run, "wait_addressee", None) == "user-xuong"
    assert port.asked == [(run.run_id, "user-xuong")]

    done = coordinator.reply(run.run_id, wait_id=run.wait_id, wait_revision=run.wait_revision, actor_id="user-xuong",
                             text="FIXTURE thứ năm")
    assert done.status == "succeeded"
    answer = model.calls[-1].history[-1]
    assert answer.author_ref == "user-xuong"
    assert answer.text.startswith("[Trả lời của Trưởng xưởng FIXTURE") and answer.text.endswith("FIXTURE thứ năm")


def test_requester_answering_instead_is_labelled():
    def act(ctx):
        if ctx.history:
            return FinalOutcome(summary="FIXTURE xong")
        return HumanRequestOutcome(wait_reason="input", question="FIXTURE?", addressee="user-xuong")

    coordinator, model, _ = harness({(topo.COORDINATOR, "act"): act}, FakeMemberQuestions())
    run = start(coordinator)
    coordinator.reply(run.run_id, wait_id=run.wait_id, wait_revision=run.wait_revision,
                      actor_id=topo.FIXTURE_INITIATOR, text="FIXTURE bỏ chờ")
    assert model.calls[-1].history[-1].text.startswith("[Requester trả lời thay Trưởng xưởng FIXTURE")


def test_unusable_member_question_goes_back_to_the_model_as_an_error():
    """Quá trần / không phải thành viên → lỗi model thấy được, model sửa (hỏi requester) — không tạo wait cho người đó."""
    limit = "Đã hỏi đủ 3 người trong yêu cầu này; hỏi requester bằng ask_requester."

    def act(ctx):
        if ctx.feedback and limit in ctx.feedback:
            return HumanRequestOutcome(wait_reason="input", question="FIXTURE hỏi requester")
        return HumanRequestOutcome(wait_reason="input", question="FIXTURE?", addressee="user-xuong")

    coordinator, model, _ = harness({(topo.COORDINATOR, "act"): act}, FakeMemberQuestions({"user-xuong": limit}))
    run = start(coordinator)
    assert run.status == "waiting_human" and run.wait_id == f"{run.run_id}:input:1"
    assert getattr(run, "wait_addressee", None) is None
    assert limit in model.calls[-1].feedback
