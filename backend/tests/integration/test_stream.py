"""SSE + outbox dispatcher trên PostgreSQL thật (Spec 003 §6, Spec 004 §5, ADR 004 D02).

Database test dùng chung nên mỗi module tự tạo org/principal riêng và chỉ khẳng định trên
dữ liệu của mình. Thông số stream ở đây là giá trị TẠM cho test; giá trị thật thuộc T08.
"""

import json
import threading
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update

from api.main import create_app
from api.stream import StreamSettings
from governance.auth.policy import load_policy
from governance.auth.repository import FilePolicyRepository
from persistence import outbox as outbox_module
from persistence.outbox import DELIVERY_LOCK_KEY, OutboxDispatcher, append_event
from persistence.schema import outbox_events
from task_services.platform import PlatformServices
from task_services.stream import encode_cursor
from persistence.tenancy import in_current_scope

SUFFIX = uuid.uuid4().hex[:8]
ORG = f"org-stream-{SUFFIX}"
OPS = f"user-stream-ops-{SUFFIX}"
HR = f"user-stream-hr-{SUFFIX}"
AGENT = f"agent-stream-{SUFFIX}"
BATCH = 50

# Tham số stream cho test: đủ ngắn để một request kết thúc nhanh, không phải giá trị đề xuất.
STREAM_ENV = {
    "CAI_STREAM_HEARTBEAT_SECONDS": "0.2",
    "CAI_STREAM_POLL_SECONDS": "0.05",
    "CAI_STREAM_MAX_DURATION_SECONDS": "0.8",
    "CAI_STREAM_RETENTION_SECONDS": "3600",
    "CAI_STREAM_BATCH_LIMIT": "100",
}


def grant(grant_id, principal_id, action, resource_type, resource_id):
    return {
        "grant_id": grant_id,
        "principal_type": "user",
        "principal_id": principal_id,
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
    }


def policy_document():
    return {
        "org_id": ORG,
        "grants": [
            grant("g-ops-read", OPS, "conversation.read", "conversation", OPS),
            grant("g-ops-write", OPS, "conversation.write", "conversation", OPS),
            grant("g-ops-execute", OPS, "agent.execute", "agent", AGENT),
            grant("g-ops-effect-read", OPS, "effect.read", "effect", OPS),
            grant("g-hr-task-read", HR, "task.read", "task", HR),
        ],
        "approval_rules": [],
    }


@pytest.fixture(scope="module")
def policies(tmp_path_factory):
    directory = tmp_path_factory.mktemp("stream-policies")
    (directory / f"{ORG}.json").write_text(json.dumps(policy_document()), encoding="utf-8")
    return FilePolicyRepository(directory)


@pytest.fixture
def services(engine, policies):
    services = PlatformServices(engine, policies=policies)
    for principal_id, kind in ((OPS, "user"), (HR, "user"), (AGENT, "agent")):
        services.identities.ensure_principal(
            org_id=ORG, principal_id=principal_id, kind=kind, display_name=principal_id
        )
    return services


@pytest.fixture
def restore_policy(policies):
    """Trả policy về nguyên trạng sau test thu hồi quyền."""
    yield
    policies._cache[ORG] = load_policy(policy_document())


@pytest.fixture
def dispatcher(engine):
    return OutboxDispatcher(engine)


@pytest.fixture(autouse=True)
def stream_environment(monkeypatch):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    for name, value in STREAM_ENV.items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def client(services):
    app = create_app()
    app.state.services = services
    with TestClient(app) as test_client:
        yield test_client


# --- Helper ---


def emit(engine, *, event_type, aggregate_type, aggregate_id, payload, audience, aggregate_version=None):
    with engine.begin() as conn:
        return append_event(
            conn,
            org_id=ORG,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            aggregate_version=aggregate_version,
            event_type=event_type,
            payload=payload,
            audience=audience,
            correlation_id=f"corr-{uuid.uuid4().hex[:8]}",
        )


def emit_task_for_hr(engine, task_id=None):
    task_id = task_id or f"task-{uuid.uuid4().hex[:8]}"
    return emit(
        engine,
        event_type="task.created",
        aggregate_type="task",
        aggregate_id=task_id,
        aggregate_version=0,
        payload={"task_id": task_id},
        audience={"user_ids": [HR]},
    )


def emit_effect_for_ops(engine):
    effect_id = f"ef-{uuid.uuid4().hex[:8]}"
    return emit(
        engine,
        event_type="effect.status_changed",
        aggregate_type="effect",
        aggregate_id=effect_id,
        aggregate_version=1,
        payload={
            "effect_id": effect_id,
            "proposal_id": f"prop-{effect_id}",
            "proposal_revision": 1,
            "status": "succeeded",
        },
        audience={"user_ids": [OPS]},
    )


def seq_of(engine, event_id):
    with engine.connect() as conn:
        return conn.execute(
            select(outbox_events.c.delivery_seq, outbox_events.c.dispatched_at, outbox_events.c.created_at).where(
                outbox_events.c.event_id == event_id
            )
        ).one()


def parse_frames(body):
    """(event_name, data, id) cho từng frame; heartbeat là comment nên data/id là None."""
    frames = []
    for block in body.split("\n\n"):
        if not block.strip():
            continue
        if block.startswith(":"):
            frames.append(("heartbeat", None, None))
            continue
        name = data = event_id = None
        for line in block.split("\n"):
            if line.startswith("event: "):
                name = line[len("event: ") :]
            elif line.startswith("data: "):
                data = json.loads(line[len("data: ") :])
            elif line.startswith("id: "):
                event_id = line[len("id: ") :]
        frames.append((name, data, event_id))
    return frames


def open_stream(client, user_id, cursor=None):
    headers = {"X-Dev-User": user_id}
    if cursor is not None:
        headers["Last-Event-ID"] = cursor
    response = client.get("/api/v1/stream", headers=headers)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return parse_frames(response.text)


def from_start(user_id):
    """Cursor 0: replay mọi event còn retained của viewer này."""
    return encode_cursor(org_id=ORG, viewer_id=user_id, delivery_seq=0)


def cursor_at_head(engine, user_id):
    """Cursor ở head hiện tại: chỉ nhận event phát sau thời điểm gọi."""
    return encode_cursor(
        org_id=ORG, viewer_id=user_id, delivery_seq=outbox_module.stream_head(engine, org_id=ORG)
    )


def event_ids(frames, name=None):
    return [
        data["event_id"]
        for frame_name, data, _ in frames
        if data is not None and "event_id" in data and name in (None, frame_name)
    ]


# --- Dispatcher ---


def test_delivery_seq_theo_thu_tu_commit_khong_theo_created_at(engine, dispatcher):
    """Transaction mở trước nhưng commit sau phải nhận delivery_seq LỚN hơn (Spec 003 §6)."""
    slow = engine.connect()
    slow_tx = slow.begin()
    slow_event = append_event(
        slow,
        org_id=ORG,
        aggregate_type="task",
        aggregate_id=f"task-slow-{SUFFIX}",
        aggregate_version=0,
        event_type="task.created",
        payload={"task_id": f"task-slow-{SUFFIX}"},
        audience={"user_ids": [HR]},
        correlation_id="corr-slow",
    )
    time.sleep(0.01)
    fast_event = emit_task_for_hr(engine)

    dispatcher.drain(batch_size=BATCH)
    with engine.connect() as conn:  # transaction chưa commit thì dispatcher không thấy row
        assert conn.execute(
            select(outbox_events.c.event_id).where(outbox_events.c.event_id == slow_event)
        ).all() == []

    slow_tx.commit()
    slow.close()
    dispatcher.drain(batch_size=BATCH)

    slow_row, fast_row = seq_of(engine, slow_event), seq_of(engine, fast_event)
    assert slow_row.created_at < fast_row.created_at  # bắt đầu trước
    assert slow_row.delivery_seq > fast_row.delivery_seq  # nhưng commit sau nên phát sau


def test_commit_truoc_publish_roi_crash_khong_mat_event(engine, dispatcher, services):
    """Dispatcher chết giữa chừng: event đã commit vẫn được gán seq ở lượt sau."""
    event_id = emit_task_for_hr(engine)

    # Mô phỏng crash: lấy lock, gán seq, rồi rollback thay vì commit.
    with engine.connect() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": DELIVERY_LOCK_KEY})
        conn.execute(
            text("UPDATE outbox_events SET delivery_seq = -1, dispatched_at = now() WHERE event_id = :id"),
            {"id": event_id},
        )
        conn.rollback()
    assert seq_of(engine, event_id).delivery_seq is None

    dispatcher.drain(batch_size=BATCH)
    row = seq_of(engine, event_id)
    assert row.delivery_seq > 0 and row.dispatched_at is not None

    from task_services.stream import StreamService
    from datetime import timedelta

    batch = StreamService(services, retention=timedelta(hours=1)).next_batch(
        HR, after_seq=row.delivery_seq - 1, limit=BATCH
    )
    assert event_id in [item.row["event_id"] for item in batch.events]


def test_dispatch_lai_khong_doi_seq_va_khong_tao_row_moi(engine, dispatcher):
    event_id = emit_task_for_hr(engine)
    dispatcher.drain(batch_size=BATCH)
    first = seq_of(engine, event_id)

    assert dispatcher.dispatch_once(batch_size=BATCH) == 0  # không còn gì để phát
    dispatcher.drain(batch_size=BATCH)

    with engine.connect() as conn:
        count = conn.execute(
            select(outbox_events.c.event_id).where(outbox_events.c.event_id == event_id)
        ).all()
    assert len(count) == 1 and seq_of(engine, event_id).delivery_seq == first.delivery_seq


# --- Stream theo viewer ---


def test_bootstrap_gui_ready_kem_cursor(client, engine, dispatcher):
    emit_effect_for_ops(engine)
    dispatcher.drain(batch_size=BATCH)

    frames = open_stream(client, OPS)

    name, data, _ = frames[0]
    assert name == "ready" and data["frame_type"] == "ready" and data["cursor"]
    # Bootstrap bắt đầu ở head: event cũ không replay, FE lấy snapshot rồi reconcile.
    assert event_ids(frames) == []


def test_replay_roi_chuyen_live_khong_ho(client, engine, dispatcher):
    cursor = cursor_at_head(engine, OPS)
    replayed = emit_effect_for_ops(engine)
    dispatcher.drain(batch_size=BATCH)
    live_holder = {}

    def emit_while_streaming():
        time.sleep(0.2)
        live_holder["event_id"] = emit_effect_for_ops(engine)
        dispatcher.drain(batch_size=BATCH)

    emitter = threading.Thread(target=in_current_scope(emit_while_streaming))
    emitter.start()
    frames = open_stream(client, OPS, cursor=cursor)
    emitter.join()

    ids = event_ids(frames, "effect.status_changed")
    # Replay trước, live sau, trong cùng một kết nối và không mất event ở ranh giới.
    assert ids == [replayed, live_holder["event_id"]]


def test_khong_lo_event_cua_nguoi_khac(client, engine, dispatcher):
    ops_event = emit_effect_for_ops(engine)
    hr_event = emit_task_for_hr(engine)
    dispatcher.drain(batch_size=BATCH)

    ops_ids = event_ids(open_stream(client, OPS, cursor=from_start(OPS)))
    hr_ids = event_ids(open_stream(client, HR, cursor=from_start(HR)))

    assert ops_event in ops_ids and ops_event not in hr_ids
    assert hr_event in hr_ids and hr_event not in ops_ids


def test_task_status_changed_den_nguoi_duoc_grant_bo_qua_nguoi_khong_quyen(
    client, engine, dispatcher
):
    """Producer mới (PgRunStore) phát task.status_changed; quyền xem vẫn do TASK_READ quyết định."""
    task_id = f"task-status-{SUFFIX}"
    event_id = emit(
        engine,
        event_type="task.status_changed",
        aggregate_type="task",
        aggregate_id=task_id,
        aggregate_version=3,
        payload={"task_id": task_id},
        audience={"user_ids": [OPS, HR]},
    )
    dispatcher.drain(batch_size=BATCH)

    hr_ids = event_ids(open_stream(client, HR, cursor=from_start(HR)))
    ops_ids = event_ids(open_stream(client, OPS, cursor=from_start(OPS)))

    # HR có grant task.read trên 'HR' nên nhận; OPS không có grant task.read nên bị skip.
    assert event_id in hr_ids and event_id not in ops_ids


def test_event_conversation_chi_den_thanh_vien(client, services, engine, dispatcher):
    conversation = services.create_conversation(OPS, target_agent_id=AGENT)["conversation_id"]
    services.post_message(
        OPS,
        conversation_id=conversation,
        text="sự kiện của conversation này",
        target_agent_id=AGENT,
        idempotency_key=uuid.uuid4().hex,
    )
    dispatcher.drain(batch_size=BATCH)

    ops_frames = open_stream(client, OPS, cursor=from_start(OPS))
    hr_frames = open_stream(client, HR, cursor=from_start(HR))

    ops_names = {name for name, data, _ in ops_frames if data and "event_id" in data}
    assert {"message.created", "request.status_changed"} <= ops_names
    conversations_in_hr = [
        data
        for _, data, _ in hr_frames
        if data and data.get("payload", {}).get("conversation_id") == conversation
    ]
    assert conversations_in_hr == []


def test_replay_khong_tra_noi_dung_cu_sau_khi_thu_hoi_quyen(
    client, engine, dispatcher, policies, restore_policy
):
    event_id = emit_task_for_hr(engine)
    dispatcher.drain(batch_size=BATCH)
    assert event_id in event_ids(open_stream(client, HR, cursor=from_start(HR)))

    revoked = {**policy_document(), "grants": [g for g in policy_document()["grants"] if g["principal_id"] != HR]}
    policies._cache[ORG] = load_policy(revoked)

    # Cùng cursor, cùng event đã phát: quyền hiện hành mới là thứ quyết định.
    assert event_id not in event_ids(open_stream(client, HR, cursor=from_start(HR)))


def test_nhip_im_lang_khong_resolve_danh_tinh_nhung_lo_co_event_van_loc_theo_quyen(
    services, engine, dispatcher, policies, restore_policy, monkeypatch
):
    """Spec 150 §7: nhịp poll không có event mới của org đã biết bỏ bước resolve danh tính (đắt nhất khi nhiều tab mở);
    có event thì vẫn resolve và lọc theo quyền hiện hành."""
    from datetime import timedelta

    from task_services.stream import StreamService

    stream = StreamService(services, retention=timedelta(hours=1))
    head = outbox_module.stream_head(engine, org_id=ORG)
    resolved = []
    real_viewer = services.viewer
    monkeypatch.setattr(services, "viewer", lambda *args, **kwargs: resolved.append(args) or real_viewer(*args, **kwargs))

    quiet = stream.next_batch(HR, after_seq=head, limit=BATCH, org_id=ORG, check_identity=False)
    assert (quiet.events, quiet.delivery_seq, quiet.identity_checked, resolved) == ([], head, False, [])

    event_id = emit_task_for_hr(engine)
    dispatcher.drain(batch_size=BATCH)
    batch = stream.next_batch(HR, after_seq=head, limit=BATCH, org_id=ORG, check_identity=False)
    assert event_id in [item.row["event_id"] for item in batch.events] and batch.identity_checked and resolved

    revoked = {**policy_document(), "grants": [g for g in policy_document()["grants"] if g["principal_id"] != HR]}
    policies._cache[ORG] = load_policy(revoked)
    hidden = stream.next_batch(HR, after_seq=head, limit=BATCH, org_id=ORG, check_identity=False)
    assert event_id not in [item.row["event_id"] for item in hidden.events]
    assert hidden.delivery_seq >= seq_of(engine, event_id).delivery_seq  # cursor vẫn tiến qua event bị lọc


def test_lo_event_kiem_quyen_doc_moi_conversation_mot_lan(services, engine, dispatcher, monkeypatch):
    """Spec 150 §7: một run phát nhiều event cho cùng hội thoại; lô kiểm quyền đọc hội thoại đó một lần (và người ngoài
    vẫn không thấy gì)."""
    from datetime import timedelta

    from task_services.stream import StreamService

    head = outbox_module.stream_head(engine, org_id=ORG)
    conversation = services.create_conversation(OPS, target_agent_id=AGENT)["conversation_id"]
    for index in range(3):
        services.post_message(OPS, conversation_id=conversation, text=f"tin {index}", target_agent_id=AGENT,
                              idempotency_key=uuid.uuid4().hex)
    dispatcher.drain(batch_size=BATCH)
    checks = []
    real_check = services.is_conversation_member
    monkeypatch.setattr(services, "is_conversation_member",
                        lambda *args, **kwargs: checks.append(args[1]) or real_check(*args, **kwargs))
    stream = StreamService(services, retention=timedelta(hours=1))

    batch = stream.next_batch(OPS, after_seq=head, limit=BATCH, org_id=ORG)
    mine = [item for item in batch.events if item.row["audience"].get("conversation_id") == conversation]
    assert len(mine) >= 4 and checks.count(conversation) == 1  # 3 message.created + request.status_changed
    checks.clear()
    outsider = stream.next_batch(HR, after_seq=head, limit=BATCH, org_id=ORG)
    assert not [item for item in outsider.events if item.row["audience"].get("conversation_id") == conversation]
    assert checks.count(conversation) == 1


def test_nhip_kiem_danh_tinh_reset_nguoi_khong_con_trong_org_ca_khi_im_lang(services, engine):
    from datetime import timedelta

    from task_services.platform import Denied
    from task_services.stream import StreamService

    stream = StreamService(services, retention=timedelta(hours=1))
    head = outbox_module.stream_head(engine, org_id=ORG)
    quiet = stream.next_batch("user-khong-ton-tai", after_seq=head, limit=BATCH, org_id=ORG, check_identity=False)
    assert quiet.events == [] and not quiet.identity_checked
    with pytest.raises(Denied):
        stream.next_batch("user-khong-ton-tai", after_seq=head, limit=BATCH, org_id=ORG, check_identity=True)
    with pytest.raises(Denied):  # danh tính hợp lệ nhưng stream mở ở org khác: reset thay vì đọc org đó
        stream.next_batch(OPS, after_seq=0, limit=BATCH, org_id=f"org-khac-{SUFFIX}", check_identity=True)


def test_cursor_khong_hop_le_hoac_cua_nguoi_khac_yeu_cau_reset(client, engine, dispatcher):
    emit_effect_for_ops(engine)
    dispatcher.drain(batch_size=BATCH)

    for cursor in ("cursor-bia-dat", from_start(HR)):
        frames = open_stream(client, OPS, cursor=cursor)
        assert [name for name, _, _ in frames[:2]] == ["reset_required", "ready"]
        assert frames[1][1]["cursor"]


def test_cursor_het_han_yeu_cau_reset(client, engine, dispatcher, monkeypatch):
    emit_effect_for_ops(engine)
    dispatcher.drain(batch_size=BATCH)
    monkeypatch.setenv("CAI_STREAM_RETENTION_SECONDS", "60")
    # Dùng timestamp hết hạn thật; config retention=0 giờ là không hợp lệ.
    with engine.begin() as conn:
        conn.execute(update(outbox_events).where(outbox_events.c.org_id == ORG).values(
            dispatched_at=text("now() - interval '2 minutes'")
        ))

    frames = open_stream(client, OPS, cursor=from_start(OPS))

    assert frames[0][0] == "reset_required" and frames[1][0] == "ready"
    assert event_ids(frames) == []  # reset xong bootstrap lại ở head, không replay


def test_nhan_trung_khong_tao_effect(client, engine, dispatcher, services):
    """At-least-once: đọc lại cùng cursor cho đúng event_id cũ, không sinh thêm gì."""
    event_id = emit_effect_for_ops(engine)
    dispatcher.drain(batch_size=BATCH)

    first = event_ids(open_stream(client, OPS, cursor=from_start(OPS)))
    second = event_ids(open_stream(client, OPS, cursor=from_start(OPS)))

    assert first == second and first.count(event_id) == 1
    with engine.connect() as conn:
        total = conn.execute(
            select(outbox_events.c.event_id).where(outbox_events.c.org_id == ORG)
        ).all()
    assert len(total) == len({row.event_id for row in total})


def test_tham_so_stream_sai_tra_503(client, monkeypatch):
    """Spec 177: thiếu biến thì dùng mặc định trong code (registry); giá trị sai thì stream không mở (503)."""
    monkeypatch.delenv("CAI_STREAM_HEARTBEAT_SECONDS")
    assert StreamSettings.from_env().heartbeat_seconds == 15
    monkeypatch.setenv("CAI_STREAM_HEARTBEAT_SECONDS", "0")
    response = client.get("/api/v1/stream", headers={"X-Dev-User": OPS})
    assert response.status_code == 503 and response.json()["code"] == "dependency_unavailable"


def test_danh_tinh_khong_hop_le_khong_mo_duoc_stream(client):
    assert client.get("/api/v1/stream").status_code == 401
    assert client.get("/api/v1/stream", headers={"X-Dev-User": "user-khong-ton-tai"}).status_code == 403


# --- Spec 021: delta câu trả lời tạm qua LISTEN/NOTIFY ---


def insert_run(engine, services, run_id, *, conversation_id, parent_run_id=None):
    from persistence.schema import runs

    scope = services.prepare_execution_scope(org_id=ORG, requester_id=OPS, agent_id=AGENT)
    with engine.begin() as conn:
        conn.execute(runs.insert().values(
            run_id=run_id, org_id=ORG, conversation_id=conversation_id, initiator_id=OPS, agent_id=AGENT,
            execution_scope_ref=scope, parent_run_id=parent_run_id, objective="FIXTURE stream", status="running"))


def stream_answer_later(engine, run_id, words, *, delay=0.35, final=True, then=None, subscribers=1,
                        subscribe_timeout=3.0):
    """Worker giả: sau `delay` giây phát từng từ (mỗi từ một NOTIFY), kết thúc stream rồi gọi `then`.

    Chờ thêm (tối đa `subscribe_timeout` giây) tới khi đủ `subscribers` stream đã đăng ký nhận delta ở hub LISTEN
    của process, để máy chậm (hay nhiều worker pytest-xdist) không làm stream lỡ các từ đầu; stream tắt delta thì
    không đăng ký, hết thời gian chờ vẫn phát như cũ.
    """
    from persistence.answer_stream import PgAnswerStream, answer_delta_hub

    def work():
        time.sleep(delay)
        hub = answer_delta_hub(engine)
        deadline = time.monotonic() + subscribe_timeout
        while len(hub._subscribers) < subscribers and time.monotonic() < deadline:
            time.sleep(0.02)
        sink = PgAnswerStream(engine, flush_seconds=0).open(run_id)
        for word in words:
            sink.emit(word)
        sink.finish(final=final)
        if then is not None:
            then()

    thread = threading.Thread(target=in_current_scope(work), daemon=True)
    thread.start()
    return thread


def deltas(frames, run_id=None):
    return [data for name, data, event_id in frames
            if name == "message.delta" and event_id is None and (run_id is None or data["run_id"] == run_id)]


@pytest.fixture
def answer_streaming(monkeypatch):
    monkeypatch.setenv("CAI_ANSWER_STREAMING", "true")
    monkeypatch.setenv("CAI_STREAM_MAX_DURATION_SECONDS", "2")


def test_delta_chi_run_goc_co_conversation(engine, services):
    from persistence.answer_stream import PgAnswerStream

    conversation = services.create_conversation(OPS, target_agent_id=AGENT)["conversation_id"]
    root, child, loose = (f"run-delta-{name}-{uuid.uuid4().hex[:6]}" for name in ("root", "child", "loose"))
    insert_run(engine, services, root, conversation_id=conversation)
    insert_run(engine, services, child, conversation_id=conversation, parent_run_id=root)
    insert_run(engine, services, loose, conversation_id=None)
    port = PgAnswerStream(engine)
    assert port.open(root) is not None
    assert port.open(child) is None and port.open(loose) is None and port.open("run-khong-co") is None


def test_delta_theo_thu_tu_roi_tin_nhan_hoan_chinh_chi_toi_thanh_vien(
    client, services, engine, dispatcher, answer_streaming
):
    conversation = services.create_conversation(OPS, target_agent_id=AGENT)["conversation_id"]
    run_id = f"run-delta-{uuid.uuid4().hex[:8]}"
    insert_run(engine, services, run_id, conversation_id=conversation)
    words = ["Kết ", "quả ", "FIXTURE ", "đã ", "tổng ", "hợp."]
    message_id = f"msg-delta-{uuid.uuid4().hex[:6]}"

    def publish_final_message():
        emit(engine, event_type="message.created", aggregate_type="message", aggregate_id=message_id,
             payload={"conversation_id": conversation, "message_id": message_id, "sequence": 1},
             audience={"conversation_id": conversation})
        dispatcher.drain(batch_size=BATCH)

    results = {}

    def read_hr():
        results["hr"] = open_stream(client, HR, cursor=cursor_at_head(engine, HR))

    hr_reader = threading.Thread(target=in_current_scope(read_hr))
    hr_reader.start()
    worker = stream_answer_later(engine, run_id, words, then=publish_final_message, subscribers=2)
    ops_frames = open_stream(client, OPS, cursor=cursor_at_head(engine, OPS))
    worker.join()
    hr_reader.join()

    received = deltas(ops_frames, run_id)
    assert [item["seq"] for item in received] == list(range(len(received)))
    assert "".join(item["delta"] for item in received) == "".join(words)
    assert received[-1]["done"] is True and received[-1]["final"] is True
    assert {item["conversation_id"] for item in received} == {conversation}
    assert all("org_id" not in item for item in received)
    # Tin nhắn hoàn chỉnh tới sau phần tạm và là event bền (có id); delta không có id.
    names = [name for name, data, _ in ops_frames if name in {"message.delta", "message.created"}
             and (name == "message.delta" or data["payload"]["message_id"] == message_id)]
    assert names[-1] == "message.created" and names.index("message.created") > 0
    # HR không đọc được conversation: không nhận delta nào.
    assert deltas(results["hr"]) == []


def test_delta_khong_replay_khi_ket_noi_lai(client, services, engine, dispatcher, answer_streaming):
    conversation = services.create_conversation(OPS, target_agent_id=AGENT)["conversation_id"]
    run_id = f"run-delta-{uuid.uuid4().hex[:8]}"
    insert_run(engine, services, run_id, conversation_id=conversation)
    cursor = cursor_at_head(engine, OPS)
    worker = stream_answer_later(engine, run_id, ["tạm ", "thời"], final=False)
    first = open_stream(client, OPS, cursor=cursor)
    worker.join()
    received = deltas(first, run_id)
    assert received and received[-1]["done"] is True and received[-1]["final"] is False

    # Reconnect bằng cursor cũ: chỉ event bền được replay, không có delta.
    assert deltas(open_stream(client, OPS, cursor=cursor), run_id) == []


def test_tat_streaming_khong_co_delta(client, services, engine, monkeypatch):
    monkeypatch.setenv("CAI_ANSWER_STREAMING", "false")
    monkeypatch.setenv("CAI_STREAM_MAX_DURATION_SECONDS", "1.2")
    conversation = services.create_conversation(OPS, target_agent_id=AGENT)["conversation_id"]
    run_id = f"run-delta-{uuid.uuid4().hex[:8]}"
    insert_run(engine, services, run_id, conversation_id=conversation)
    worker = stream_answer_later(engine, run_id, ["không ", "hiện"], subscribe_timeout=0)
    frames = open_stream(client, OPS, cursor=cursor_at_head(engine, OPS))
    worker.join()
    assert deltas(frames) == []
