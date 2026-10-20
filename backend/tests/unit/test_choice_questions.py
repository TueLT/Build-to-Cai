"""Câu hỏi trắc nghiệm trên thẻ câu hỏi của agent (Spec 086): kiểm `choices` của model, kiểm `choice_answers` của reply,
chữ của tin trả lời, bản cho history của model, function `ask_requester`/`ask_member` và graph chờ input.

Integration trên PostgreSQL (route reply, tin câu hỏi mang thẻ, worker chạy tiếp): `tests/integration/
test_choice_questions_flow.py`. Dữ liệu FIXTURE tổng hợp.
"""

import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import ValidationError

import test_harness_topology as topo
from api.schemas.commands import RunReplyCommand
from domain.choices import (
    InvalidChoiceAnswer,
    answer_items,
    answer_text,
    check_answers,
    model_answer_text,
    parse_choices,
    render_choices_text,
)
from harness.coordination.graphs import build_agent_graph
from harness.coordination.orchestrator import Coordinator
from harness.runtime import native_protocol as native
from harness.runtime.types import FinalOutcome, HumanRequestOutcome, MemberCard, ModelContext
from task_services.platform import reply_payload

AUDIENCE = {"header": "Đối tượng", "question": "FIXTURE skill dành cho ai?", "multi_select": False, "options": [
    {"label": "Quản lý", "description": "FIXTURE người duyệt", "recommended": True},
    {"label": "Tài xế", "description": "FIXTURE người chạy xe", "recommended": False},
    {"label": "Kế toán", "description": "", "recommended": False}]}
CHANNELS = {"header": "Kênh", "question": "FIXTURE gửi qua kênh nào?", "multi_select": True, "options": [
    {"label": "Email", "description": "", "recommended": False},
    {"label": "Chat", "description": "", "recommended": False}]}


def answer(index, *selected, other=None):
    return {"question_index": index, "selected": list(selected), "other_text": other}


# --- choices của model ---


def test_parse_choices_accepts_one_to_four_questions():
    assert [item.header for item in parse_choices([AUDIENCE, CHANNELS])] == ["Đối tượng", "Kênh"]
    with pytest.raises(ValueError):
        parse_choices([])
    with pytest.raises(ValueError):
        parse_choices([AUDIENCE] * 5)


@pytest.mark.parametrize("change", [
    {"options": AUDIENCE["options"][:1]},  # 1 phương án
    {"options": [*AUDIENCE["options"], {"label": "Khác", "description": ""}]},  # 5 phương án
    {"options": [AUDIENCE["options"][0], {"label": "quản lý", "description": ""}]},  # nhãn trùng
    {"options": [AUDIENCE["options"][1], {"label": "Khác:", "description": ""}]},  # nhãn dành riêng
    {"options": [AUDIENCE["options"][1], {"label": "Other…", "description": ""}]},
    {"options": [{**AUDIENCE["options"][0]}, {**AUDIENCE["options"][1], "recommended": True}]},  # hai đề xuất
    {"header": "Một header quá dài vượt mười sáu"},
    {"header": "  "},
    {"options": [AUDIENCE["options"][0], {"label": "x" * 41, "description": ""}]},
    {"options": [AUDIENCE["options"][0], {"label": "B", "description": "d" * 121}]},
])
def test_parse_choices_rejects_bad_questions(change):
    with pytest.raises(ValueError):
        parse_choices([{**AUDIENCE, **change}])


# --- choice_answers của reply ---


def test_answers_build_one_line_per_question_with_other_text():
    answers = [answer(1, 1, other="  FIXTURE   tin nhắn  "), answer(0, 0)]
    assert answer_text([AUDIENCE, CHANNELS], answers) == "Đối tượng: Quản lý\nKênh: Chat, FIXTURE tin nhắn"
    assert model_answer_text([AUDIENCE, CHANNELS], answers) == (
        "FIXTURE skill dành cho ai? → Quản lý\nFIXTURE gửi qua kênh nào? → Chat, FIXTURE tin nhắn")


def test_answer_items_keep_question_and_choices_for_the_answer_card():
    answers = [answer(1, 1, other="  FIXTURE   tin nhắn  "), answer(0, 0)]
    assert answer_items([AUDIENCE, CHANNELS], answers) == [
        {"header": "Đối tượng", "question": "FIXTURE skill dành cho ai?", "answers": ["Quản lý"], "other_text": None},
        {"header": "Kênh", "question": "FIXTURE gửi qua kênh nào?", "answers": ["Chat"], "other_text": "FIXTURE tin nhắn"},
    ]


def test_other_text_is_the_answer_not_the_word_other():
    assert answer_text([AUDIENCE], [answer(0, other="mỗi tuần một lần")]) == "Đối tượng: mỗi tuần một lần"


@pytest.mark.parametrize("answers", [
    [answer(0, 0)],  # thiếu câu 1
    [answer(0, 0), answer(1, 0), answer(2, 0)],  # câu ngoài khoảng
    [answer(0, 0), answer(0, 1), answer(1, 0)],  # trả lời hai lần
    [answer(0, 3), answer(1, 0)],  # phương án ngoài khoảng
    [answer(0, 0, 1), answer(1, 0)],  # hai lựa chọn ở câu chọn một
    [answer(0, 0, other="FIXTURE"), answer(1, 0)],  # phương án + Khác ở câu chọn một
    [answer(0), answer(1, 0)],  # không chọn gì
    [answer(0, 0), answer(1, other="   ")],  # Khác rỗng ở câu chọn nhiều
    [answer(0, 0), answer(1, 1, 1)],  # chọn trùng
    [{"question_index": 0, "selected": [0], "extra": 1}, answer(1, 0)],  # sai dạng
])
def test_answers_that_do_not_match_the_questions_are_rejected(answers):
    with pytest.raises(InvalidChoiceAnswer):
        check_answers([AUDIENCE, CHANNELS], answers)


def test_render_choices_text_numbers_options_for_the_model():
    text = render_choices_text("FIXTURE mình cần chốt hai điểm.", [AUDIENCE, CHANNELS])
    assert text.startswith("FIXTURE mình cần chốt hai điểm.\n\n1/2 **Đối tượng**: FIXTURE skill dành cho ai? (chọn một)")
    assert "1. Quản lý (đề xuất): FIXTURE người duyệt\n2. Tài xế: FIXTURE người chạy xe\n3. Kế toán\nKhác:" in text
    assert "2/2 **Kênh**: FIXTURE gửi qua kênh nào? (chọn nhiều)" in text
    assert render_choices_text("FIXTURE?", None) == "FIXTURE?"


# --- Outcome và function native ---


def context(*members: MemberCard) -> ModelContext:
    return ModelContext(run_id="run-1", agent_id="a", phase="act", objective="o", scope_ref="s", members=list(members))


def call(cat, ctx, name, args):
    return cat.parse([native.FunctionCall(name=name, call_id="c1", arguments=json.dumps(args, ensure_ascii=False))],
                     ctx)


def test_ask_requester_with_choices_maps_to_input_wait_and_back():
    ctx = context()
    cat = native.build_catalog(ctx, set())
    outcome = call(cat, ctx, "ask_requester", {"question": "FIXTURE chốt hai điểm.", "choices": [AUDIENCE, CHANNELS]})
    assert outcome["wait_reason"] == "input" and outcome["question"] == "FIXTURE chốt hai điểm."
    assert [item["header"] for item in outcome["choices"]] == ["Đối tượng", "Kênh"]
    parsed = HumanRequestOutcome.model_validate(outcome)
    assert parsed.choices[1].multi_select is True
    assert cat.arguments_for(outcome) == ("ask_requester", {"question": "FIXTURE chốt hai điểm.",
                                                            "choices": outcome["choices"]})
    # Không có choices: như cũ, `choices` không ghi vào outcome.
    plain = call(cat, ctx, "ask_requester", {"question": "FIXTURE?", "choices": None})
    assert "choices" not in plain and "choices" not in HumanRequestOutcome.model_validate(plain).model_dump()


def test_ask_member_with_choices_keeps_addressee():
    room = context(MemberCard(principal_id="user-xuong", kind="user", display_name="Xưởng", position="FIXTURE",
                              availability="available", relations=["room_member"]))
    cat = native.build_catalog(room, set())
    outcome = call(cat, room, "ask_member", {"member": "user-xuong", "question": "FIXTURE?", "choices": [AUDIENCE]})
    assert outcome["addressee"] == "user-xuong" and outcome["choices"][0]["header"] == "Đối tượng"
    assert cat.arguments_for(outcome)[1]["choices"] == outcome["choices"]


@pytest.mark.parametrize("choices", [
    [AUDIENCE] * 5,
    [{**AUDIENCE, "options": AUDIENCE["options"][:1]}],
    [{**AUDIENCE, "options": [AUDIENCE["options"][1], {"label": "Khác", "description": "", "recommended": False}]}],
])
def test_bad_choices_are_sent_back_to_the_model(choices):
    ctx = context()
    with pytest.raises(native.NativeOutputError):
        call(native.build_catalog(ctx, set()), ctx, "ask_requester", {"question": "FIXTURE?", "choices": choices})


def test_choices_schema_is_strict_and_bounded():
    schema = next(item for item in native.build_catalog(context(), set()).functions
                  if item.name == "ask_requester").tool()["parameters"]
    assert schema["required"] == ["question", "choices"]
    array = next(item for item in schema["properties"]["choices"]["anyOf"] if item.get("type") == "array")
    assert (array["minItems"], array["maxItems"]) == (1, 4)


def test_choices_only_with_input_waits():
    with pytest.raises(ValueError):
        HumanRequestOutcome(wait_reason="access", choices=[AUDIENCE])


# --- API: lệnh reply và digest ---


def test_reply_command_takes_text_or_choice_answers():
    assert RunReplyCommand(wait_id="w", wait_revision=1, text="FIXTURE").choice_answers is None
    command = RunReplyCommand(wait_id="w", wait_revision=1, choice_answers=[answer(0, 1)])
    assert command.text is None and command.choice_answers[0].selected == [1]
    for body in ({}, {"text": "x", "choice_answers": [answer(0, 1)]},
                 {"choice_answers": []}, {"choice_answers": [answer(0, 4)]},
                 {"choice_answers": [answer(0, 1)], "judgment": {"choice": "more_round"}}):
        with pytest.raises(ValidationError):
            RunReplyCommand(wait_id="w", wait_revision=1, **body)


def test_reply_digest_binds_choice_answers_not_server_text():
    answers = [answer(0, 1)]
    assert reply_payload("w", 1, "Đối tượng: Tài xế", choice_answers=answers) == reply_payload(
        "w", 1, None, choice_answers=answers) == {"wait_id": "w", "wait_revision": 1, "choice_answers": answers}
    assert reply_payload("w", 1, "FIXTURE") == {"wait_id": "w", "wait_revision": 1, "text": "FIXTURE"}


# --- Graph: chờ input có choices ---


def harness(script):
    journal: list[str] = []
    model = topo.FakeModel(journal, script)
    graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), effect_catalog=topo.FIXTURE_CATALOG)
    runs = topo.FakeRunStore(journal)
    counter = iter(range(1, 100))
    coordinator = Coordinator(coordinator_agent_id=topo.COORDINATOR, graphs={topo.COORDINATOR: graph}, runs=runs,
                              assignments=topo.FakeAssignmentStore(journal),
                              new_id=lambda prefix: f"{prefix}_{next(counter)}")
    return coordinator, model


def ask_then_finish(ctx):
    if ctx.history:
        return FinalOutcome(summary="FIXTURE xong")
    return HumanRequestOutcome(wait_reason="input", question="FIXTURE chốt hai điểm.", choices=[AUDIENCE, CHANNELS])


def start(coordinator):
    return coordinator.start_run(org_id=topo.ORG, initiator_id=topo.FIXTURE_INITIATOR, objective="FIXTURE",
                                 scope_ref="FIXTURE_scope")


def test_wait_carries_choices_and_model_reads_question_to_option():
    coordinator, model = harness({(topo.COORDINATOR, "act"): ask_then_finish})
    run = start(coordinator)
    assert (run.status, run.wait_reason) == ("waiting_human", "input")
    assert run.output["question"] == "FIXTURE chốt hai điểm."
    assert [item["header"] for item in run.output["choices"]] == ["Đối tượng", "Kênh"]

    answers = [answer(0, 0), answer(1, 0, 1)]
    done = coordinator.reply(run.run_id, wait_id=run.wait_id, wait_revision=run.wait_revision,
                             actor_id=topo.FIXTURE_INITIATOR, text=answer_text([AUDIENCE, CHANNELS], answers),
                             choice_answers=answers)
    assert done.status == "succeeded"
    question, reply = model.calls[-1].history[-2:]
    assert question.text == render_choices_text("FIXTURE chốt hai điểm.", [AUDIENCE, CHANNELS])
    assert reply.text == "FIXTURE skill dành cho ai? → Quản lý\nFIXTURE gửi qua kênh nào? → Email, Chat"


def test_typed_reply_to_a_choice_question_keeps_the_rendered_options_as_context():
    coordinator, model = harness({(topo.COORDINATOR, "act"): ask_then_finish})
    run = start(coordinator)
    coordinator.reply(run.run_id, wait_id=run.wait_id, wait_revision=run.wait_revision,
                      actor_id=topo.FIXTURE_INITIATOR, text="1, chat")
    question, reply = model.calls[-1].history[-2:]
    assert "1. Quản lý (đề xuất)" in question.text and reply.text == "1, chat"
