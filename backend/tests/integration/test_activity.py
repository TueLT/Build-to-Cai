"""Spec 166 (AC-1): màn Hoạt động — việc đang làm, lịch đang bật, việc đã xong của chính viewer (PostgreSQL + HTTP thật).

Template `_sample` (org-sample), model scripted của `test_template_platform`; dữ liệu tổng hợp. Org dùng chung với file
khác trên cùng database worker nên mọi kiểm tra lọc theo hội thoại/routine do test tạo.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update
from test_effect_routing import worker_for
from test_template_platform import (  # noqa: F401
    ANALYST,
    MANAGER,
    ORCH,
    ORG,
    REVIEWER,
    ROUTINE,
    TemplateFlowModel,
    sample,
)

from harness.coordination import runner
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import routine_occurrences, routines, turn_requests

URL = "/api/v1/activity"


def activity(client, headers, user=MANAGER, **params):
    response = client.get(URL, headers=headers(user), params=params)
    assert response.status_code == 200, response.text
    return response.json()


def conversation(client, headers, text):
    created = client.post("/api/v1/conversations", json={"target_agent_id": ORCH}, headers=headers())
    assert created.status_code == 201, created.text
    cid = created.json()["conversation_id"]
    post(client, headers, cid, text)
    return cid


def post(client, headers, cid, text):
    posted = client.post(f"/api/v1/conversations/{cid}/messages", headers=headers(),
                         json={"target_agent_id": ORCH, "text": text})
    assert posted.status_code == 202, posted.text
    return posted.json()["request_id"]


def of(items, cid):
    return [item for item in items if item["conversation_id"] == cid]


def test_queued_work_stops_into_completed_per_viewer_agent_and_page(sample):  # noqa: F811
    client, _, headers = sample
    cid = conversation(client, headers, "ACTIVITY-1: tổng hợp đơn xuất trễ kho-a " + "rất dài " * 40)
    post(client, headers, cid, "ACTIVITY-2: so với tuần trước")

    first, second = sorted(of(activity(client, headers)["in_progress"], cid), key=lambda item: item["task_number"])
    assert (first["state"], first["stop"], first["agent_id"], first["task_number"]) == ("queued", "cancel", ORCH, 1)
    assert first["text"].startswith("ACTIVITY-1: tổng hợp") and len(first["text"]) == 180 and first["text"].endswith("…")
    assert second["text"] == "ACTIVITY-2: so với tuần trước" and second["finished_at"] is None
    # Lọc theo agent và theo người: agent khác, người khác không thấy.
    assert of(activity(client, headers, agent_id=ANALYST)["in_progress"], cid) == []
    assert of(activity(client, headers, REVIEWER)["in_progress"], cid) == []

    for item in (first, second):
        cancelled = client.post(f"/api/v1/requests/{item['request_id']}/cancel", headers=headers(),
                                json={"expected_version": item["version"]})
        assert cancelled.status_code == 200, cancelled.text
    view = activity(client, headers, limit=1)
    assert of(view["in_progress"], cid) == []
    # Đã xong: mới nhất trước, một mục mỗi trang, trang kế qua cursor.
    (newest,) = view["completed"]
    assert (newest["request_id"], newest["state"], newest["stop"]) == (second["request_id"], "cancelled", None)
    assert newest["finished_at"] is not None and view["next_cursor"]
    (older,) = activity(client, headers, limit=1, cursor=view["next_cursor"])["completed"]
    assert older["request_id"] == first["request_id"]
    assert client.get(URL, headers=headers(), params={"cursor": "khong-hop-le"}).status_code == 422


def test_waiting_and_working_states_routine_runs_and_schedule(sample, engine, database_url, monkeypatch):  # noqa: F811
    client, _, headers = sample
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-sent")
    monkeypatch.setattr(runner, "OpenAIModelPort", TemplateFlowModel)
    TemplateFlowModel.contexts, TemplateFlowModel.instructions = [], []
    cid = conversation(client, headers, "Phân tích đơn xuất trễ ở kho-a (tổng hợp).")
    with postgres_checkpointer(database_url) as cp:
        assert worker_for(engine, cp, ORG).poll_once().status == "waiting_human"
    (waiting,) = of(activity(client, headers)["in_progress"], cid)
    assert (waiting["state"], waiting["stop"]) == ("waiting_you", "cancel_waiting")
    assert waiting["run_id"] and waiting["started_at"]

    # Lượt đang giữ lease (worker đang xử lý) là đang chạy: dừng bằng run gốc.
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == waiting["request_id"]).values(
            lease_expires_at=datetime.now(UTC) + timedelta(minutes=1)))
    (working,) = of(activity(client, headers)["in_progress"], cid)
    assert (working["state"], working["stop"]) == ("working", "stop_run")
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.request_id == waiting["request_id"]).values(
            lease_expires_at=None))
    stopped = client.post(f"/api/v1/requests/{waiting['request_id']}/cancel-waiting", headers=headers(),
                          json={"expected_version": waiting["version"]})
    assert stopped.status_code == 200, stopped.text
    assert of(activity(client, headers)["completed"], cid)[0]["state"] == "cancelled"

    created: list[str] = []
    try:
        for enabled in (True, False):
            response = client.post("/api/v1/routines", headers=headers(), json={
                "agent_id": ORCH, "task_content": f"ACTIVITY-ROUTINE {enabled}", "schedule": "08:00",
                "timezone": "Asia/Ho_Chi_Minh", "enabled": enabled})
            assert response.status_code == 201, response.text
            created.append(response.json()["routine_id"])
        scheduled = [item["routine_id"] for item in activity(client, headers)["scheduled"]]
        # Routine bật có lần chạy tới; routine tắt và routine của Template (bắt đầu tắt, Spec 165) không có.
        assert created[0] in scheduled and created[1] not in scheduled and ROUTINE not in scheduled
        assert activity(client, headers, agent_id=ANALYST)["scheduled"] == []
        assert created[0] not in [item["routine_id"] for item in activity(client, headers, REVIEWER)["scheduled"]]

        # Lần chạy của routine là việc đang làm có `routine_id`, trong hội thoại của routine.
        triggered = client.post(f"/api/v1/routines/{created[0]}/trigger", headers=headers())
        assert triggered.status_code == 202, triggered.text
        routine_cid = client.get(f"/api/v1/routines/{created[0]}", headers=headers()).json()["conversation_id"]
        (run,) = of(activity(client, headers)["in_progress"], routine_cid)
        assert (run["routine_id"], run["state"], run["text"]) == (created[0], "queued", "ACTIVITY-ROUTINE True")
        assert client.post(f"/api/v1/requests/{run['request_id']}/cancel", headers=headers(),
                           json={"expected_version": run["version"]}).status_code == 200
    finally:
        with engine.begin() as conn:
            conn.execute(delete(routine_occurrences).where(routine_occurrences.c.routine_id.in_(created)))
            conn.execute(delete(routines).where(routines.c.routine_id.in_(created)))
            leftover = conn.execute(select(turn_requests.c.request_id).where(
                turn_requests.c.org_id == ORG, turn_requests.c.status == "queued",
                turn_requests.c.requester_id == MANAGER)).scalars().all()
            conn.execute(update(turn_requests).where(turn_requests.c.request_id.in_(leftover)).values(
                status="cancelled"))
