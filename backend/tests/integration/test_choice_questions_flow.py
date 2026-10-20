"""Câu hỏi trắc nghiệm qua HTTP + worker + PostgreSQL thật (Spec 086); model scripted chỉ cho test.

Tin câu hỏi mang `choices`, reply bằng `choice_answers` được server kiểm theo đúng câu đã hỏi và dựng chữ của tin trả lời,
worker chạy tiếp và model đọc "câu hỏi → phương án". Dữ liệu FIXTURE tổng hợp.
"""

from sqlalchemy import select

from harness.runtime.types import FinalOutcome, HumanRequestOutcome
from persistence.schema import messages, run_replies
from test_basic_chat import ScriptedModel, chat  # noqa: F401 (fixture)

AUDIENCE = {"header": "Đối tượng", "question": "FIXTURE skill dành cho ai?", "multi_select": False, "options": [
    {"label": "Quản lý", "description": "FIXTURE người duyệt", "recommended": True},
    {"label": "Tài xế", "description": "FIXTURE người chạy xe", "recommended": False}]}
CHANNELS = {"header": "Kênh", "question": "FIXTURE gửi qua kênh nào?", "multi_select": True, "options": [
    {"label": "Email", "description": "", "recommended": False},
    {"label": "Chat", "description": "", "recommended": False}]}
LEAD = "FIXTURE mình cần chốt hai điểm."


def ask(*finals):
    return ScriptedModel([HumanRequestOutcome(wait_reason="input", question=LEAD, choices=[AUDIENCE, CHANNELS]),
                          *finals])


def waiting(chat, model):
    chat.send("FIXTURE viết skill")
    with chat.worker(model) as worker:
        processed = worker.poll_once()
    run = chat.client.get(f"/api/v1/runs/{processed.run_id}", headers=chat.headers).json()
    assert run["wait_reason"] == "input", run
    return run


def post_reply(chat, run, key, **body):
    return chat.client.post(f"/api/v1/runs/{run['run_id']}/replies",
                            json={"wait_id": run["wait_id"], "wait_revision": run["wait_revision"], **body},
                            headers=chat.headers | {"Idempotency-Key": key})


def stored_replies(chat, run_id):
    with chat.engine.connect() as conn:
        return conn.execute(select(run_replies).where(run_replies.c.run_id == run_id)).all()


def test_choice_card_reply_end_to_end(chat):
    model = ask(FinalOutcome(summary="FIXTURE đã chốt"))
    run = waiting(chat, model)
    question = chat.history()[-1]
    assert question["text"] == LEAD and question["kind"] == "question"
    assert [item["header"] for item in question["choices"]] == ["Đối tượng", "Kênh"]
    assert question["choices"][0]["options"][0] == {"label": "Quản lý", "description": "FIXTURE người duyệt",
                                                     "recommended": True}

    answers = [{"question_index": 0, "selected": [1]},
               {"question_index": 1, "selected": [0], "other_text": "FIXTURE nhóm Zalo"}]
    response = post_reply(chat, run, "choice-once", choice_answers=answers)
    assert response.status_code == 202, response.text
    reply = chat.history()[-1]
    assert reply["author_ref"] == chat.owner and reply["choices"] is None
    assert reply["text"] == "Đối tượng: Tài xế\nKênh: Email, FIXTURE nhóm Zalo"
    # Web hiện thẻ hỏi–đáp: từng câu hỏi kèm lựa chọn (không dựng lại từ chữ).
    assert reply["choice_answers"] == [
        {"header": "Đối tượng", "question": "FIXTURE skill dành cho ai?", "answers": ["Tài xế"], "other_text": None},
        {"header": "Kênh", "question": "FIXTURE gửi qua kênh nào?", "answers": ["Email"],
         "other_text": "FIXTURE nhóm Zalo"}]
    assert question["choice_answers"] is None
    (stored,) = stored_replies(chat, run["run_id"])
    assert stored.choice_answers == [{"question_index": 0, "selected": [1], "other_text": None},
                                     {"question_index": 1, "selected": [0], "other_text": "FIXTURE nhóm Zalo"}]

    with chat.worker(model) as worker:
        (resumed,) = worker.resume_replied_runs()
    assert resumed.status == "succeeded"
    asked, answered = model.contexts[-1].history[-2:]
    assert asked.text.startswith(LEAD) and "1. Quản lý (đề xuất): FIXTURE người duyệt" in asked.text
    assert answered.text == ("FIXTURE skill dành cho ai? → Tài xế\n"
                             "FIXTURE gửi qua kênh nào? → Email, FIXTURE nhóm Zalo")
    # Replay cùng key + cùng lựa chọn sau khi run đã chạy tiếp: cùng receipt.
    replay = post_reply(chat, run, "choice-once", choice_answers=answers)
    assert replay.status_code == 202 and replay.json()["message_id"] == response.json()["message_id"]


def test_choice_answers_that_do_not_match_are_422_and_nothing_is_recorded(chat):
    run = waiting(chat, ask())
    for key, answers in [("missing", [{"question_index": 0, "selected": [0]}]),
                         ("range", [{"question_index": 0, "selected": [2]}, {"question_index": 1, "selected": [0]}]),
                         ("two", [{"question_index": 0, "selected": [0, 1]}, {"question_index": 1, "selected": [0]}]),
                         ("none", [{"question_index": 0, "selected": [0]}, {"question_index": 1, "selected": []}])]:
        response = post_reply(chat, run, key, choice_answers=answers)
        assert response.status_code == 422 and response.json()["code"] == "invalid_choice_answer", (key, response.text)
    both = post_reply(chat, run, "both", text="FIXTURE", choice_answers=[{"question_index": 0, "selected": [0]}])
    assert both.status_code == 422
    stale = chat.client.post(f"/api/v1/runs/{run['run_id']}/replies", headers=chat.headers | {"Idempotency-Key": "s"},
                             json={"wait_id": run["wait_id"], "wait_revision": run["wait_revision"] + 1,
                                   "choice_answers": [{"question_index": 0, "selected": [0]},
                                                      {"question_index": 1, "selected": [0]}]})
    assert stale.status_code == 409
    assert stored_replies(chat, run["run_id"]) == []


def test_choice_answers_for_a_text_question_are_422(chat):
    chat.send("FIXTURE báo cáo")
    model = ScriptedModel([HumanRequestOutcome(wait_reason="input", question="FIXTURE khu vực nào?")])
    with chat.worker(model) as worker:
        processed = worker.poll_once()
    run = chat.client.get(f"/api/v1/runs/{processed.run_id}", headers=chat.headers).json()
    assert chat.history()[-1]["choices"] is None
    response = post_reply(chat, run, "no-choices", choice_answers=[{"question_index": 0, "selected": [0]}])
    assert response.status_code == 422 and response.json()["code"] == "invalid_choice_answer"


def test_typed_reply_to_a_choice_question_is_accepted(chat):
    model = ask(FinalOutcome(summary="FIXTURE xong"))
    run = waiting(chat, model)
    response = post_reply(chat, run, "typed", text="1, chat")
    assert response.status_code == 202, response.text
    (stored,) = stored_replies(chat, run["run_id"])
    assert stored.choice_answers is None
    # Trả lời bằng chữ: tin thường, không có thẻ hỏi–đáp.
    assert chat.history()[-1]["choice_answers"] is None
    with chat.worker(model) as worker:
        (resumed,) = worker.resume_replied_runs()
    assert resumed.status == "succeeded"
    asked, answered = model.contexts[-1].history[-2:]
    assert "2. Tài xế: FIXTURE người chạy xe" in asked.text and answered.text == "1, chat"
    with chat.engine.connect() as conn:
        assert conn.execute(select(messages.c.choices).where(messages.c.message_id == stored.message_id)
                            ).scalar_one() is None


def test_later_turns_read_the_question_with_its_options(chat):
    """Lượt sau trong cùng hội thoại: history từ DB có câu hỏi kèm phương án đánh số (tin chỉ lưu câu dẫn) và câu trả lời
    server dựng."""
    model = ask(FinalOutcome(summary="FIXTURE đã chốt"), FinalOutcome(summary="FIXTURE nhắc lại"))
    run = waiting(chat, model)
    answers = [{"question_index": 0, "selected": [0]}, {"question_index": 1, "selected": [1]}]
    assert post_reply(chat, run, "later", choice_answers=answers).status_code == 202
    with chat.worker(model) as worker:
        (resumed,) = worker.resume_replied_runs()
        assert resumed.status == "succeeded"
        chat.send("FIXTURE nhắc lại lựa chọn")
        assert worker.poll_once().status == "succeeded"
    texts = [item.text for item in model.contexts[-1].history]
    assert any(text.startswith(LEAD) and "1. Quản lý (đề xuất)" in text for text in texts), texts
    assert "Đối tượng: Quản lý\nKênh: Chat" in texts
