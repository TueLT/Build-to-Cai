"""Trao đổi giữa agent (Spec 037) trên PostgreSQL + HTTP + runner thật, Template `_sample` biến thể K1.

Cây K1: điều phối giao `stock-analyst` (gọi `read_metrics` rồi giao tiếp `policy-reader`), tổng hợp, trả lời. Kiểm:
mỗi delegation một trao đổi (lồng nhau), kết quả cuối của run con thuộc trao đổi, câu hỏi và phiếu duyệt của run con
vẫn ở hội thoại chính có gắn trao đổi, trả lời resume đúng run con, con người không gửi được vào trao đổi, quyền đọc,
history của model không đổi, và backfill của migration 0031. Spec 055 §2: phòng (`GET …/messages`) trả cả tin giữa agent
(giao việc, câu tiến độ và kết quả của run con) kèm `thread_id`, `addressed_to`, `requester_ref`. Model giả, dữ liệu tổng
hợp của Template; không gọi model/network thật.
"""

from alembic import command
from sqlalchemy import select

from domain.message_report import text_with_report
from harness.coordination import runner
from harness.runtime.types import FinalOutcome, HumanRequestOutcome, StepApprovalOutcome
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import assignments, messages, runs, turn_requests
from test_effect_routing import start_chat
from test_template_platform import ANALYST, MANAGER, NO_ROLE, ORCH, ORG, READER, REVIEWER, sample, seed  # noqa: F401
from test_unified_graph_flow import UnifiedFlowModel, analyst_delegates_template, settings_for, tree

ROOT_TEXT = "Phân tích đơn xuất trễ ở kho-a (Spec 037)."


class ThreadFlowModel(UnifiedFlowModel):
    """Như K1; lượt sau của điều phối (có history) trả lời ngay để đọc history mà model nhận."""

    def decide(self, c):
        if c.agent_id == ORCH and c.history:
            type(self).contexts.append(c)
            return FinalOutcome(summary="Lượt 2 đã xem history")
        return super().decide(c)


class AskingAnalystModel(UnifiedFlowModel):
    """`stock-analyst` hỏi người trước (input); có câu trả lời của người trong history thì kết thúc."""

    def decide(self, c):
        if c.agent_id == ANALYST:
            type(self).contexts.append(c)
            if not any(message.author_ref == MANAGER for message in c.history):
                return HumanRequestOutcome(wait_reason="input", question="Kho nào cần xem? (tổng hợp)")
            return FinalOutcome(summary="Kho-a ổn định theo dữ liệu tổng hợp")
        if c.agent_id == ORCH and c.child_results:
            return FinalOutcome(summary="Đã tổng hợp (không trích số liệu)")
        return super().decide(c)


class ApprovingAnalystModel(UnifiedFlowModel):
    """`stock-analyst` xin duyệt một bước trước khi làm, được duyệt thì kết thúc."""

    def decide(self, c):
        if c.agent_id == ANALYST:
            type(self).contexts.append(c)
            if c.phase == "act":
                return StepApprovalOutcome(description="Đọc số liệu đơn xuất trễ mọi kho (tổng hợp)",
                                           reason="Phạm vi chưa rõ")
            return FinalOutcome(summary="Đã làm bước được duyệt")
        if c.agent_id == ORCH and c.child_results:
            return FinalOutcome(summary="Đã tổng hợp (không trích số liệu)")
        return super().decide(c)


def _worker(engine, cp):
    return runner.build_worker(engine, cp, settings_for())


def _start(client, headers, engine, monkeypatch, model):
    seed(engine, analyst_delegates_template())
    model.contexts = []
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", model)
    start_chat(client, lambda user: headers(user), MANAGER, ORCH, ROOT_TEXT)


def _conversation_of(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(select(runs.c.conversation_id).where(runs.c.run_id == run_id)).scalar_one()


def _threads(client, headers, conversation_id, user=MANAGER):
    response = client.get(f"/api/v1/conversations/{conversation_id}/threads", headers=headers(user))
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _thread(client, headers, conversation_id, thread_id, user=MANAGER):
    response = client.get(f"/api/v1/conversations/{conversation_id}/threads/{thread_id}", headers=headers(user))
    assert response.status_code == 200, response.text
    return response.json()


def _room(client, headers, conversation_id, user=MANAGER):
    """Mọi tin của hội thoại (Spec 055: cả tin giữa agent)."""
    response = client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(user))
    assert response.status_code == 200, response.text
    return response.json()["items"]


# Spec 055 §2: tin giữa agent (thuộc việc của agent, không phải luồng người ↔ agent gốc).
DIALOGUE = {"delegation", "progress", "result", "ask_parent", "answer_child", "guidance"}


def _main(client, headers, conversation_id, user=MANAGER):
    """Luồng người ↔ agent gốc như trước Spec 055: bỏ tin giữa agent (có `thread_id` và là loại hội thoại agent)."""
    return [m for m in _room(client, headers, conversation_id, user)
            if not (m["thread_id"] and m["kind"] in DIALOGUE)]


def test_thread_per_delegation_nested_and_child_results_only_in_threads(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    _start(client, headers, engine, monkeypatch, ThreadFlowModel)
    with postgres_checkpointer(database_url) as cp:
        root = _worker(engine, cp).poll_once()
    assert root.status == "succeeded", root
    children = tree(engine, root.run_id)
    analyst, reader = children[ANALYST].run_id, children[READER].run_id
    conversation_id = _conversation_of(engine, root.run_id)

    threads = _threads(client, headers, conversation_id)
    assert [(t["from_agent_ref"], t["to_agent_ref"], t["depth"], t["status"], t["child_run_id"]) for t in threads] == [
        (ORCH, ANALYST, 0, "done", analyst), (ANALYST, READER, 1, "done", reader)]
    top, nested = threads
    assert top["parent_thread_id"] is None and nested["parent_thread_id"] == top["thread_id"]
    assert top["request_id"] == nested["request_id"] == root.request_id
    assert top["root_run_id"] == nested["root_run_id"] == root.run_id
    # message_count: tin giao việc + 2 câu tiến độ của stock-analyst (gọi tool, giao tiếp) + kết quả của nó.
    assert top["objective_preview"] == "Việc test cho stock-analyst" and top["message_count"] == 4
    assert top["requester_ref"] == nested["requester_ref"] == MANAGER
    # Q37.2/Q37.4: gốc đã xong → "xong"; trích đoạn kết quả cho bảng tiến độ.
    assert (top["with_state"], top["with_ref"]) == (nested["with_state"], nested["with_ref"]) == ("done", None)
    assert top["result_preview"].startswith("Số liệu + quy định")
    assert nested["result_preview"] == "Đã đối chiếu quy định kho trong context"
    listed = client.get("/api/v1/conversations", headers=headers(MANAGER)).json()["items"]
    assert next(item for item in listed if item["conversation_id"] == conversation_id)["thread_count"] == 2

    # Luồng người ↔ agent gốc: tin của người, câu tiến độ (Spec 054) và câu trả lời của agent gốc.
    main = _main(client, headers, conversation_id)
    assert [(m["author_ref"], m["kind"], m["thread_id"]) for m in main] == [
        (MANAGER, "message", None), (ORCH, "progress", None), (ORCH, "result", None)]
    # Spec 055 §2: phòng có cả tin giữa agent theo thứ tự xảy ra — giao việc (cha → @con, chữ = objective), câu tiến độ
    # của con gửi cha (mỗi lượt gọi tool/giao việc một câu), kết quả của con gửi cha; mọi tin gắn request gốc.
    room = _room(client, headers, conversation_id)
    assert [(m["author_ref"], m["kind"], m["thread_id"], m["addressed_to"]) for m in room] == [
        (MANAGER, "message", None, []), (ORCH, "progress", None, []),
        (ORCH, "delegation", top["thread_id"], [f"agent:{ANALYST}"]),
        (ANALYST, "progress", top["thread_id"], [f"agent:{ORCH}"]),
        (ANALYST, "progress", top["thread_id"], [f"agent:{ORCH}"]),
        (ANALYST, "delegation", nested["thread_id"], [f"agent:{READER}"]),
        (READER, "result", nested["thread_id"], [f"agent:{ANALYST}"]),
        (ANALYST, "result", top["thread_id"], [f"agent:{ORCH}"]),
        (ORCH, "result", None, [])]
    delegation = room[2]
    assert (delegation["message_id"], delegation["run_id"], delegation["text"]) == (
        f"msg:{root.run_id}:delegation:{top['thread_id']}", root.run_id, "Việc test cho stock-analyst")
    assert {m["request_id"] for m in room if m["author_ref"] != MANAGER} == {root.request_id}
    assert {m["requester_ref"] for m in room} == {MANAGER}

    # Trao đổi cấp 1: việc giao → việc giao tiếp (trỏ trao đổi con) → kết quả (chỉ ở đây).
    view = _thread(client, headers, conversation_id, top["thread_id"])
    assert view["objective"] == "Việc test cho stock-analyst"
    # Spec 055: tin giao việc không lặp mục `handoff`; câu tiến độ của con nằm trong việc của nó (câu của lượt giao
    # việc ghi trước khi assignment được tạo).
    assert [(i["kind"], i["author_ref"], i["to_agent_ref"], i["sub_thread_id"], i["in_main_conversation"])
            for i in view["items"]] == [
        ("handoff", ORCH, ANALYST, None, False),
        ("progress", ANALYST, None, None, False),
        ("progress", ANALYST, None, None, False),
        ("delegation", ANALYST, READER, nested["thread_id"], False),
        ("result", ANALYST, None, None, False)]
    assert view["items"][-1]["text"].startswith("Số liệu + quy định")
    assert view["items"][-1]["source_refs"], "kết quả giữ nguồn (lineage) như message cũ"
    deep = _thread(client, headers, conversation_id, nested["thread_id"])
    assert [(i["kind"], i["author_ref"]) for i in deep["items"]] == [("handoff", ANALYST), ("result", READER)]
    assert deep["items"][-1]["text"] == "Đã đối chiếu quy định kho trong context"

    # Lưu trữ: tin giữa agent là message của hội thoại người (cùng dãy sequence, gắn request gốc) nhưng có `thread_id`.
    with engine.connect() as conn:
        stored = conn.execute(select(messages.c.author_ref, messages.c.text, messages.c.thread_id,
                                     messages.c.request_id)
                              .where(messages.c.conversation_id == conversation_id)
                              .order_by(messages.c.sequence)).all()
    assert [(row.author_ref, row.thread_id) for row in stored] == [
        (m["author_ref"], m["thread_id"]) for m in room]
    assert all(row.request_id == root.request_id for row in stored)

    # Model input (Q37.3): run con chỉ nhận objective, history rỗng; agent gốc nhận kết quả con qua kênh kết quả con
    # (`child_results`) trong chính run đã giao việc; agent con nhận kết quả của agent cháu cũng qua kênh đó.
    assert all(c.history == [] for c in ThreadFlowModel.contexts if c.agent_id in {ANALYST, READER})
    assert {c.objective for c in ThreadFlowModel.contexts if c.agent_id == ANALYST} == {"Việc test cho stock-analyst"}
    (orch_synth,) = [c for c in ThreadFlowModel.contexts if c.agent_id == ORCH and c.phase == "synthesize"]
    assert [result.summary for result in orch_synth.child_results.values()] == ["Số liệu + quy định"]
    (analyst_synth,) = [c for c in ThreadFlowModel.contexts if c.agent_id == ANALYST and c.phase == "synthesize"]
    assert [result.summary for result in analyst_synth.child_results.values()] == [
        "Đã đối chiếu quy định kho trong context"]

    # Lượt sau của agent gốc: history chỉ gồm message của hội thoại chính; message của trao đổi không bao giờ vào.
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(MANAGER),
                         json={"target_agent_id": ORCH, "text": "Tóm tắt lại giúp tôi."})
    assert posted.status_code == 202, posted.text
    with postgres_checkpointer(database_url) as cp:
        second = _worker(engine, cp).poll_once()
    assert second.status == "succeeded", second
    second_context = ThreadFlowModel.contexts[-1]
    assert second_context.agent_id == ORCH
    # Spec 054: câu tiến độ không vào history; câu trả lời vào kèm report nối dòng (model không mất observation).
    main_only = [(MANAGER, ROOT_TEXT), (ORCH, text_with_report(main[-1]["text"], main[-1]["report"]))]
    assert [(m.author_ref, m.text) for m in second_context.history] == main_only
    expected = services.history_for_request(MANAGER, request_id=second.request_id)
    assert [(m["author_ref"], m["text"]) for m in expected] == main_only
    assert not {ANALYST, READER} & {m.author_ref for m in second_context.history}


def test_child_question_stays_in_main_labelled_and_reply_resumes_child(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    _start(client, headers, engine, monkeypatch, AskingAnalystModel)
    with postgres_checkpointer(database_url) as cp:
        worker = _worker(engine, cp)
        root = worker.poll_once()
        assert root.status == "waiting_children", root
        analyst = tree(engine, root.run_id)[ANALYST].run_id
        conversation_id = _conversation_of(engine, root.run_id)
        (thread,) = _threads(client, headers, conversation_id)
        assert (thread["status"], thread["wait_reason"], thread["child_run_id"]) == ("waiting_human", "input", analyst)
        assert (thread["with_state"], thread["with_ref"], thread["result_preview"]) == ("answer", MANAGER, None)

        # Câu hỏi của agent con ở hội thoại chính, có tác giả là agent con và gắn trao đổi.
        question = _main(client, headers, conversation_id)[-1]
        assert (question["author_ref"], question["kind"], question["thread_id"], question["run_id"]) == (
            ANALYST, "question", thread["thread_id"], analyst)
        child = client.get(f"/api/v1/runs/{analyst}", headers=headers(MANAGER)).json()
        assert question["message_id"] == f"msg:{analyst}:wait:{child['wait_id']}:{child['wait_revision']}"

        # Trả lời đúng wait của run con → resume cùng run con, không tạo request mới.
        replied = client.post(f"/api/v1/runs/{analyst}/replies", headers=headers(MANAGER), json={
            "wait_id": child["wait_id"], "wait_revision": child["wait_revision"], "text": "Kho-a"})
        assert replied.status_code == 202, replied.text
        resumed = worker.resume_replied_runs()
        assert [item.run_id for item in resumed][:1] == [analyst]
    with engine.connect() as conn:
        statuses = dict(conn.execute(select(runs.c.run_id, runs.c.status).where(
            runs.c.run_id.in_([root.run_id, analyst]))).all())
        requests = conn.execute(select(turn_requests.c.request_id).where(
            turn_requests.c.conversation_id == conversation_id)).scalars().all()
    assert statuses == {root.run_id: "succeeded", analyst: "succeeded"}
    assert requests == [root.request_id]

    main = _main(client, headers, conversation_id)
    assert [(m["author_ref"], m["kind"], m["thread_id"]) for m in main] == [
        (MANAGER, "message", None), (ORCH, "progress", None), (ANALYST, "question", thread["thread_id"]),
        (MANAGER, "message", thread["thread_id"]), (ORCH, "result", None)]
    # Câu hỏi của agent con không phải tin giữa agent: không gửi ai qua `addressed_to` (người trả lời ở hội thoại chính).
    assert [m["addressed_to"] for m in main] == [[], [], [], [], []]
    view = _thread(client, headers, conversation_id, thread["thread_id"])
    assert view["status"] == "done"
    assert [(i["kind"], i["author_ref"], i["in_main_conversation"]) for i in view["items"]] == [
        ("handoff", ORCH, False), ("question", ANALYST, True), ("reply", MANAGER, True), ("result", ANALYST, False)]
    assert view["items"][2]["text"] == "Kho-a"
    # Agent con tiếp tục cùng assignment chỉ thấy trao đổi của chính nó (câu nó hỏi + câu trả lời), không thấy history
    # của hội thoại người (ví dụ tin yêu cầu ban đầu).
    last_analyst = [c for c in AskingAnalystModel.contexts if c.agent_id == ANALYST][-1]
    assert [(m.author_ref, m.text) for m in last_analyst.history] == [
        (ANALYST, "Kho nào cần xem? (tổng hợp)"), (MANAGER, "Kho-a")]
    assert last_analyst.objective == "Việc test cho stock-analyst"


def test_child_approval_stays_in_main_and_decision_resumes_child(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    _start(client, headers, engine, monkeypatch, ApprovingAnalystModel)
    with postgres_checkpointer(database_url) as cp:
        worker = _worker(engine, cp)
        root = worker.poll_once()
        analyst = tree(engine, root.run_id)[ANALYST].run_id
        conversation_id = _conversation_of(engine, root.run_id)
        (thread,) = _threads(client, headers, conversation_id)
        assert (thread["status"], thread["wait_reason"]) == ("waiting_human", "approval")
        assert (thread["with_state"], thread["with_ref"]) == ("approval", MANAGER)  # người duyệt = requester
        approval = _main(client, headers, conversation_id)[-1]
        assert (approval["author_ref"], approval["kind"], approval["thread_id"]) == (
            ANALYST, "approval", thread["thread_id"])
        # Phiếu thuộc run con (không copy lên gốc); API trả proposal_id của run con.
        child = client.get(f"/api/v1/runs/{analyst}", headers=headers(MANAGER)).json()
        root_view = client.get(f"/api/v1/runs/{root.run_id}", headers=headers(MANAGER)).json()
        assert child["proposal_id"] and root_view["proposal_id"] is None and root_view["status"] == "waiting_children"
        view = client.get(f"/api/v1/approvals/{child['proposal_id']}", headers=headers(MANAGER)).json()
        decided = client.post(f"/api/v1/approvals/{child['proposal_id']}/decisions", headers=headers(MANAGER), json={
            "proposal_revision": view["revision"], "expected_version": view["version"], "choice": "approve"})
        assert decided.status_code == 202, decided.text
        worker.resume_decided_runs()
    detail = _thread(client, headers, conversation_id, thread["thread_id"])
    assert [(i["kind"], i["in_main_conversation"]) for i in detail["items"]] == [
        ("handoff", False), ("approval", True), ("result", False)]
    assert detail["status"] == "done"
    # Spec 054: lượt giao việc của agent gốc có một câu tiến độ (tin của ORCH ngay sau tin giao việc).
    assert [m["author_ref"] for m in _main(client, headers, conversation_id)] == [MANAGER, ORCH, ANALYST, ORCH]
    # Spec 055: tin giao việc ngay sau câu tiến độ; kết quả của con trước câu trả lời của gốc.
    assert [(m["author_ref"], m["kind"]) for m in _room(client, headers, conversation_id)] == [
        (MANAGER, "message"), (ORCH, "progress"), (ORCH, "delegation"), (ANALYST, "approval"), (ANALYST, "result"),
        (ORCH, "result")]


def test_threads_are_read_only_and_follow_conversation_access(sample, engine, database_url, monkeypatch):
    client, services, headers = sample
    _start(client, headers, engine, monkeypatch, ThreadFlowModel)
    with postgres_checkpointer(database_url) as cp:
        root = _worker(engine, cp).poll_once()
    conversation_id = _conversation_of(engine, root.run_id)
    top = _threads(client, headers, conversation_id)[0]
    base = f"/api/v1/conversations/{conversation_id}/threads"

    posted = client.post(f"{base}/{top['thread_id']}/messages", headers=headers(MANAGER), json={"text": "Chen vào"})
    assert posted.status_code == 409 and posted.json()["code"] == "agent_thread_read_only", posted.text
    with engine.connect() as conn:
        assert conn.execute(select(messages.c.message_id).where(
            messages.c.conversation_id == conversation_id, messages.c.text == "Chen vào")).first() is None

    for user in (NO_ROLE, REVIEWER):  # không phải thành viên hội thoại
        assert client.get(base, headers=headers(user)).status_code == 403
        assert client.get(f"{base}/{top['thread_id']}", headers=headers(user)).status_code == 403
        assert client.post(f"{base}/{top['thread_id']}/messages", headers=headers(user),
                           json={"text": "x"}).status_code == 403
    assert client.get(f"{base}/asg_khong_ton_tai", headers=headers(MANAGER)).status_code == 404

    # Trao đổi của hội thoại khác không đọc được qua hội thoại này.
    other = client.post("/api/v1/conversations", json={"target_agent_id": ORCH}, headers=headers(MANAGER)).json()
    assert client.get(f"/api/v1/conversations/{other['conversation_id']}/threads/{top['thread_id']}",
                      headers=headers(MANAGER)).status_code == 404
    assert _threads(client, headers, other["conversation_id"]) == []


def test_migration_backfills_existing_child_results_into_threads(sample, engine, database_url, monkeypatch,
                                                                 alembic_config):
    client, services, headers = sample
    _start(client, headers, engine, monkeypatch, ThreadFlowModel)
    with postgres_checkpointer(database_url) as cp:
        root = _worker(engine, cp).poll_once()
    conversation_id = _conversation_of(engine, root.run_id)
    with engine.connect() as conn:
        placed = dict(conn.execute(select(messages.c.message_id, messages.c.thread_id).where(
            messages.c.conversation_id == conversation_id)).all())
    # Kết quả của hai run con + hai tin giao việc + hai câu tiến độ của stock-analyst (Spec 055) đều gắn việc.
    assert sum(1 for value in placed.values() if value) == 6

    # Dữ liệu trước Spec 037: chưa có cột; quay về 0029 rồi nâng lại head → kết quả con được gắn lại trao đổi.
    command.downgrade(alembic_config, "0029")
    command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        backfilled = dict(conn.execute(select(messages.c.message_id, messages.c.thread_id).where(
            messages.c.conversation_id == conversation_id)).all())
        expected = dict(conn.execute(select(assignments.c.child_run_id, assignments.c.assignment_id).where(
            assignments.c.parent_run_id.in_([root.run_id, tree(engine, root.run_id)[ANALYST].run_id]))).all())
    # Kết quả cuối của run con gắn đúng trao đổi; tin của người và câu trả lời của gốc vẫn ở hội thoại chính. Backfill
    # của 0031 chỉ biết kết quả con: tin giao việc/câu tiến độ của run con (Spec 055) mất `thread_id` khi hạ dưới 0031.
    dialogue = {key for key, value in placed.items() if value and not key.endswith(":final")}
    assert len(dialogue) == 4
    assert {key: value for key, value in backfilled.items() if key not in dialogue} == {
        key: value for key, value in placed.items() if key not in dialogue}
    assert {f"msg:{run}:final": thread for run, thread in expected.items()}.items() <= backfilled.items()
    assert backfilled[f"msg:{root.run_id}:final"] is None
    assert [(m["author_ref"], m["kind"]) for m in _main(client, headers, conversation_id)
            if m["message_id"] not in dialogue] == [(MANAGER, "message"), (ORCH, "progress"), (ORCH, "result")]
