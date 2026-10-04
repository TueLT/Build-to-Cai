"""R-04 (review 03/10, Project Lead 04/10/2026) trên PostgreSQL + HTTP + runner thật: lượt sau cite được nguồn của câu
trả lời trước trong cùng hội thoại.

Lượt 1: agent điều phối giao file cho agent tóm tắt (con cite `file:`), câu trả lời của lượt mang lineage nguồn đó. Lượt
2: agent điều phối trả lời thẳng (không gọi tool, không giao việc), report cite handle nguồn của câu trả lời lượt 1 có
trong history → chấp nhận ngay, message mang SourceRef. File bị xóa (requester không còn đọc được nguồn): history lượt
sau bỏ message đó nên nguồn không cite được — citation bị chặn. Template test `_sample_files`, model OpenAI giả trong bộ
nhớ (`tests.sandbox_support`), file tổng hợp.
"""

import pytest
from sqlalchemy import select

from harness.coordination import runner
from harness.runtime.types import DelegationRequest
from persistence.schema import messages, runs
from tests.sandbox_support import FakeOpenAI, FakeResponse, request_context
from test_file_upload_flow import (  # noqa: F401  (fixture `files_api`, `api`)
    CSV, LEAD, OWNER, SUMMARIZER, api, decision, files_api, new_conversation, post, report, upload,
)
from test_history_file_sources import run_turn

ANSWER = "Kho-a có 13 đơn vị (tổng hợp)."
FOLLOW_UP = "Còn kho-b thì sao, cùng nguyên nhân như kho-a không?"


@pytest.fixture
def chat(files_api, monkeypatch):  # noqa: F811
    client, headers = files_api
    fake = FakeOpenAI()
    monkeypatch.setattr(runner, "OpenAI", lambda **kwargs: fake)
    state: dict[str, str] = {}

    def handler(request):
        context = request_context(request)
        files = [item["file_id"] for item in context.get("attachments", [])]
        if context["agent_id"] == SUMMARIZER:
            return FakeResponse(output_parsed=decision(summary="Kho-a 13.", report=report(
                "Kho-a có 13 đơn vị", [f"file:{files[0]}"])))
        if files and not context.get("child_results"):
            return FakeResponse(output_parsed=decision(outcome_kind="delegate", summary=None, delegations=[
                DelegationRequest(delegation_key="tong-hop", target_agent_id=SUMMARIZER, allowed_scope_ref="x",
                                  objective="Tổng hợp tồn kho (tổng hợp)", input_refs=[f"file:{files[0]}"])]))
        if context.get("child_results"):
            return FakeResponse(output_parsed=decision(summary=ANSWER))
        # Lượt sau: dùng lại số của câu trả lời trước, cite handle nguồn đi kèm câu trả lời đó trong history; history
        # không còn câu trả lời đó thì cite thẳng source_id (model tự bịa) — phải bị chặn.
        previous = next((item for item in context["history"] if item["text"] == ANSWER), None)
        refs = list(previous["source_refs"]) if previous else [state["source_id"]]
        state.setdefault("handles", ",".join(refs))
        return FakeResponse(output_parsed=decision(summary="Cùng nguyên nhân (tổng hợp).", report=report(
            "Kho-a có 13 đơn vị (câu trả lời trước)", refs)))

    fake.responses.handler = handler
    return client, headers, fake, state


def message_sources(engine, run_id):
    with engine.connect() as conn:
        rows = conn.execute(select(messages.c.source_refs).where(messages.c.run_id == run_id)).scalars().all()
    return [ref for refs in rows for ref in refs]


def run_output(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(select(runs.c.output).where(runs.c.run_id == run_id)).scalar_one()


def test_next_turn_cites_a_source_of_the_previous_answer_until_access_is_lost(chat, engine, database_url):
    client, headers, fake, state = chat
    conversation_id = new_conversation(client, headers, agent=LEAD)
    file_id = upload(client, headers, conversation_id, "ton-kho.csv", CSV, "text/csv").json()["file_id"]
    source_id = state["source_id"] = f"file:{file_id}"
    assert post(client, headers, conversation_id, "Tồn kho kho-a?", [file_id], agent=LEAD).status_code == 202
    first = run_turn(engine, database_url)
    assert first.status == "succeeded", first
    assert source_id in [ref["source_id"] for ref in message_sources(engine, first.run_id)]

    # Lượt 2: không đính kèm lại, không gọi tool; cite handle nguồn của câu trả lời lượt 1 → chấp nhận ngay (một lượt
    # model, không lượt sửa), message mang SourceRef đầy đủ.
    before = len(fake.responses.calls)
    assert post(client, headers, conversation_id, FOLLOW_UP, [], agent=LEAD).status_code == 202
    second = run_turn(engine, database_url)
    assert second.status == "succeeded", second
    assert len(fake.responses.calls) - before == 1
    assert state["handles"] and not state["handles"].startswith("file:"), "model cite handle, không cite source_id"
    output = run_output(engine, second.run_id)
    assert not output.get("partial")
    assert output["report"]["source_refs"] == [source_id]
    assert output["report"]["observations"][0]["source_refs"] == [source_id]
    carried = [ref for ref in message_sources(engine, second.run_id) if ref["source_id"] == source_id]
    assert carried and carried[0]["provider"] == "file"

    # File bị xóa: requester không còn đọc được nguồn → history lượt mới bỏ các message dẫn nguồn đó; cite nguồn đó
    # (kể cả bằng source_id) bị chặn: một lượt sửa rồi lượt cuối bỏ claim (AB-14), message không mang nguồn.
    assert client.delete(f"/api/v1/files/{file_id}", headers=headers(OWNER)).status_code == 200
    assert post(client, headers, conversation_id, FOLLOW_UP, [], agent=LEAD).status_code == 202
    third = run_turn(engine, database_url)
    assert third.status == "succeeded", third
    assert ANSWER not in [item["text"] for item in request_context(fake.responses.calls[-1])["history"]]
    output = run_output(engine, third.run_id)
    assert output["partial"]["reason"] == "model_output_invalid"
    assert source_id not in str(output["report"]["observations"]) and source_id not in output["report"]["source_refs"]
    assert source_id not in [ref["source_id"] for ref in message_sources(engine, third.run_id)]
