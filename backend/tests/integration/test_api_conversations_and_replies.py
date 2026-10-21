"""Discovery conversation/message và human reply qua HTTP thật (Spec 004 §2, Spec 005 §3).

Không dùng worker ở đây: ba route này chỉ đọc history và ghi intent bền. Run đang chờ input
được dựng thẳng trong DB vì harness tuần 1 mới sinh wait_reason `approval` (graphs.py:
`record_proposal` từ chối wait_reason khác) — API vẫn phải xử lý đúng wait input.

Org và ID của module này tách riêng khỏi test khác để chạy chung một database test.
"""

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select

from api.main import create_app
from governance.auth.repository import FilePolicyRepository
from persistence.schema import audit_events, conversations, messages, routines, run_replies, runs
from task_services.platform import PlatformServices

ORG = "org-api-conversations"
OWNER = "user-conv-owner"
OUTSIDER = "user-conv-outsider"
AGENT = "agent-conv-target"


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
    """Matrix demo tối thiểu cho module này; giá trị thật là T04.

    Resource của grant mang ID *người*: `conversation.read` trên `conversation:<người>` nghĩa là
    "được đọc conversation của người này" (cùng quy ước với `task.read` trên `task:<assignee>`).
    OUTSIDER có grant trên resource của chính mình nên vẫn không chạm được dữ liệu của OWNER.
    """
    grants = [
        grant("g-owner-write", OWNER, "conversation.write", "conversation", OWNER),
        grant("g-owner-request-read", OWNER, "request.read", "request", OWNER),
        grant("g-owner-execute", OWNER, "agent.execute", "agent", AGENT),
        grant("g-owner-conversation-read", OWNER, "conversation.read", "conversation", OWNER),
        grant("g-owner-request-reply", OWNER, "request.reply", "request", OWNER),
        grant("g-outsider-conversation-read", OUTSIDER, "conversation.read", "conversation", OUTSIDER),
        grant("g-outsider-request-reply", OUTSIDER, "request.reply", "request", OUTSIDER),
    ]
    return {"org_id": ORG, "grants": grants, "approval_rules": []}


@pytest.fixture(scope="module")
def policies(tmp_path_factory):
    directory = tmp_path_factory.mktemp("policies-conversations")
    (directory / f"{ORG}.json").write_text(json.dumps(policy_document()), encoding="utf-8")
    return FilePolicyRepository(directory)


@pytest.fixture
def services(engine, policies):
    services = PlatformServices(engine, policies=policies)
    for principal_id, kind in ((OWNER, "user"), (OUTSIDER, "user"), (AGENT, "agent")):
        services.identities.ensure_principal(
            org_id=ORG, principal_id=principal_id, kind=kind, display_name=principal_id
        )
    return services


@pytest.fixture
def client(services):
    app = create_app()
    app.state.services = services
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def dev_identity(monkeypatch):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")


def as_user(user_id, **extra):
    return {"X-Dev-User": user_id, **extra}


def idempotent(user_id, key=None):
    return as_user(user_id, **{"Idempotency-Key": key or uuid.uuid4().hex})


def new_conversation(client, user_id=OWNER):
    response = client.post(
        "/api/v1/conversations", json={"target_agent_id": AGENT}, headers=idempotent(user_id)
    )
    assert response.status_code == 201, response.json()
    return response.json()["conversation_id"]


def post_message(client, conversation_id, text, user_id=OWNER):
    response = client.post(
        f"/api/v1/conversations/{conversation_id}/messages",
        json={"text": text, "target_agent_id": AGENT},
        headers=idempotent(user_id),
    )
    assert response.status_code == 202, response.json()
    return response.json()


def waiting_run(services, engine, conversation_id, *, wait_reason, wait_id, wait_revision):
    """Run đang chờ human với wait cụ thể; dựng thẳng trong DB, không chạy execution."""
    scope_ref = services.prepare_execution_scope(org_id=ORG, requester_id=OWNER, agent_id=AGENT)
    run_id = f"run_{uuid.uuid4().hex}"
    with engine.begin() as conn:
        conn.execute(
            insert(runs).values(
                run_id=run_id,
                org_id=ORG,
                conversation_id=conversation_id,
                initiator_id=OWNER,
                agent_id=AGENT,
                execution_scope_ref=scope_ref,
                objective="cần thêm thông tin từ người dùng",
                status="waiting_human",
                wait_reason=wait_reason,
                wait_id=wait_id,
                wait_revision=wait_revision,
            )
        )
    return run_id


def run_row(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(select(runs).where(runs.c.run_id == run_id)).one()


# --- GET /conversations ---


def test_list_conversations_only_returns_conversations_of_the_viewer(client, engine):
    first = new_conversation(client)
    second = new_conversation(client)

    page = client.get("/api/v1/conversations", headers=as_user(OWNER))
    assert page.status_code == 200
    items = page.json()["items"]
    # Mới nhất trước; conversation của người khác không xuất hiện.
    assert [item["conversation_id"] for item in items][:2] == [second, first]
    assert page.json()["next_cursor"] is None

    outsider = client.get("/api/v1/conversations", headers=as_user(OUTSIDER))
    assert outsider.status_code == 200
    assert [item["conversation_id"] for item in outsider.json()["items"]] == []

    # OUTSIDER cũng không đọc được nội dung khi biết ID.
    assert client.get(f"/api/v1/conversations/{second}/messages", headers=as_user(OUTSIDER)).status_code == 403


def insert_message(engine, conversation_id, sequence, author_ref, *, text=None, content_ref=None):
    """Tin nhắn dựng thẳng trong DB (agent trả lời, tin chỉ có content_ref) — không qua queue."""
    with engine.begin() as conn:
        conn.execute(
            insert(messages).values(
                message_id=f"msg_{uuid.uuid4().hex}",
                org_id=ORG,
                conversation_id=conversation_id,
                sequence=sequence,
                author_ref=author_ref,
                text=text,
                content_ref=content_ref,
            )
        )


def titles(client):
    items = client.get("/api/v1/conversations", headers=as_user(OWNER)).json()["items"]
    return {item["conversation_id"]: item["title"] for item in items}


def test_conversation_title_is_first_text_message_of_the_creator(client, engine):
    """Spec 020: bỏ qua tin của agent và tin chỉ có content_ref; tin sau không đổi tiêu đề."""
    conversation_id = new_conversation(client)
    insert_message(engine, conversation_id, 1, AGENT, text="lời chào của agent")
    insert_message(engine, conversation_id, 2, OWNER, content_ref="blob://tep-dinh-kem")
    insert_message(engine, conversation_id, 3, OWNER, text="  Tồn kho\n  kho-a   tuần này?  ")
    insert_message(engine, conversation_id, 4, OWNER, text="câu hỏi thứ hai")

    assert titles(client)[conversation_id] == "Tồn kho kho-a tuần này?"


def test_conversation_title_is_null_without_creator_text(client):
    conversation_id = new_conversation(client)

    created = client.get("/api/v1/conversations", headers=as_user(OWNER)).json()["items"][0]
    assert created["conversation_id"] == conversation_id
    assert created["title"] is None


def test_conversation_title_is_cut_at_40_characters(client):
    """Review UX 04/10 (#17): tối đa 40 ký tự, cắt theo từ."""
    conversation_id = new_conversation(client)
    post_message(client, conversation_id, "rà soát " * 30)

    title = titles(client)[conversation_id]
    assert len(title) <= 40
    assert title.endswith("…")
    assert title.startswith("rà soát rà soát")


def test_create_conversation_returns_null_title(client):
    response = client.post(
        "/api/v1/conversations", json={"target_agent_id": AGENT}, headers=idempotent(OWNER)
    )
    assert response.status_code == 201
    assert response.json()["title"] is None


def test_list_conversations_pages_with_cursor(client):
    first = new_conversation(client)
    second = new_conversation(client)

    page = client.get("/api/v1/conversations?limit=1", headers=as_user(OWNER)).json()
    assert [item["conversation_id"] for item in page["items"]] == [second]
    assert page["next_cursor"]

    following = client.get(
        f"/api/v1/conversations?limit=1&cursor={page['next_cursor']}", headers=as_user(OWNER)
    ).json()
    assert [item["conversation_id"] for item in following["items"]] == [first]


def test_newest_first_follows_insert_order_not_db_clock(client, engine):
    """Đồng hồ server DB có thể lùi giữa hai connection của pool (Postgres trong Docker/WSL2 đo được
    lùi tới ~1 s), nên `created_at` không phải khóa thứ tự. Mô phỏng: conversation tạo trước mang
    timestamp muộn hơn; list và cursor vẫn theo thứ tự tạo (`created_seq`, migration 0016)."""
    from sqlalchemy import text, update

    first = new_conversation(client)
    with engine.begin() as conn:
        conn.execute(update(conversations).where(conversations.c.conversation_id == first)
                     .values(created_at=text("now() + interval '1 hour'")))
    second = new_conversation(client)

    page = client.get("/api/v1/conversations?limit=1", headers=as_user(OWNER)).json()
    assert [item["conversation_id"] for item in page["items"]] == [second]
    following = client.get(f"/api/v1/conversations?limit=1&cursor={page['next_cursor']}", headers=as_user(OWNER)).json()
    assert [item["conversation_id"] for item in following["items"]] == [first]
    # Cursor dạng cũ (theo created_at) không còn hợp lệ: 422, không bị hiểu sai thành trang khác.
    from task_services.pagination import encode_cursor
    stale = encode_cursor("conversations", {"created_at": "2026-09-25T00:00:00+00:00", "conversation_id": first})
    assert client.get(f"/api/v1/conversations?cursor={stale}", headers=as_user(OWNER)).status_code == 422


def test_unknown_cursor_is_rejected_not_ignored(client):
    response = client.get("/api/v1/conversations?cursor=khong-phai-cursor", headers=as_user(OWNER))
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_cursor"


def test_conversation_list_requires_policy_grant_not_only_membership(client, services, policies):
    """Thành viên nhưng mất grant `conversation.read` thì không đọc được (hai tầng kiểm)."""
    from governance.auth.policy import load_policy

    conversation_id = new_conversation(client)
    without_read = {
        "org_id": ORG,
        "grants": [g for g in policy_document()["grants"] if g["action"] != "conversation.read"],
        "approval_rules": [],
    }
    original = policies._cache.get(ORG)
    policies._cache[ORG] = load_policy(without_read)
    try:
        assert client.get("/api/v1/conversations", headers=as_user(OWNER)).status_code == 403
        assert (
            client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=as_user(OWNER)).status_code
            == 403
        )
    finally:
        if original is None:
            policies._cache.pop(ORG, None)
        else:
            policies._cache[ORG] = original


# --- GET /conversations/{id}/messages ---


def test_messages_filter_by_after_sequence(client):
    conversation_id = new_conversation(client)
    post_message(client, conversation_id, "câu hỏi đầu tiên")
    post_message(client, conversation_id, "câu hỏi thứ hai")

    page = client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=as_user(OWNER)).json()
    assert [item["sequence"] for item in page["items"]] == [1, 2]
    assert [item["text"] for item in page["items"]] == ["câu hỏi đầu tiên", "câu hỏi thứ hai"]
    assert page["items"][0]["source_refs"] == []

    after = client.get(
        f"/api/v1/conversations/{conversation_id}/messages?after_sequence=1", headers=as_user(OWNER)
    ).json()
    assert [item["sequence"] for item in after["items"]] == [2]

    everything = client.get(
        f"/api/v1/conversations/{conversation_id}/messages?after_sequence=2", headers=as_user(OWNER)
    ).json()
    assert everything["items"] == []


def test_messages_page_with_cursor_continues_after_sequence(client):
    conversation_id = new_conversation(client)
    post_message(client, conversation_id, "một")
    post_message(client, conversation_id, "hai")

    page = client.get(
        f"/api/v1/conversations/{conversation_id}/messages?limit=1", headers=as_user(OWNER)
    ).json()
    assert [item["sequence"] for item in page["items"]] == [1] and page["next_cursor"]
    following = client.get(
        f"/api/v1/conversations/{conversation_id}/messages?limit=1&cursor={page['next_cursor']}",
        headers=as_user(OWNER),
    ).json()
    assert [item["sequence"] for item in following["items"]] == [2]
    assert following["next_cursor"] is None


def test_messages_of_unknown_conversation_is_404(client):
    response = client.get("/api/v1/conversations/conv-khong-ton-tai/messages", headers=as_user(OWNER))
    assert response.status_code == 404


# --- POST /runs/{id}/replies ---


def test_reply_is_stored_without_resuming_the_run(client, services, engine):
    conversation_id = new_conversation(client)
    post_message(client, conversation_id, "câu hỏi gốc")
    run_id = waiting_run(
        services, engine, conversation_id, wait_reason="input", wait_id="wait-1", wait_revision=1
    )

    response = client.post(
        f"/api/v1/runs/{run_id}/replies",
        json={"wait_id": "wait-1", "wait_revision": 1, "text": "GSM là Global System for Mobile"},
        headers=idempotent(OWNER),
    )
    assert response.status_code == 202, response.json()
    receipt = response.json()
    assert receipt["run_id"] == run_id and receipt["wait_id"] == "wait-1"
    assert receipt["wait_revision"] == 1 and receipt["message_id"] and receipt["correlation_id"]

    # Reply bền trước wakeup: run vẫn chờ, API không chạy execution.
    row = run_row(engine, run_id)
    assert row.status == "waiting_human" and row.wait_reason == "input"
    with engine.connect() as conn:
        stored = conn.execute(select(run_replies).where(run_replies.c.run_id == run_id)).one()
    assert stored.message_id == receipt["message_id"] and stored.actor_id == OWNER

    # Reply nằm trong history của conversation và trỏ về run.
    history = client.get(
        f"/api/v1/conversations/{conversation_id}/messages", headers=as_user(OWNER)
    ).json()["items"]
    assert history[-1]["message_id"] == receipt["message_id"]
    assert history[-1]["run_id"] == run_id and history[-1]["author_ref"] == OWNER


def test_reply_with_stale_wait_revision_is_409(client, services, engine):
    conversation_id = new_conversation(client)
    run_id = waiting_run(
        services, engine, conversation_id, wait_reason="input", wait_id="wait-2", wait_revision=2
    )

    stale = client.post(
        f"/api/v1/runs/{run_id}/replies",
        json={"wait_id": "wait-2", "wait_revision": 1, "text": "trả lời cho revision cũ"},
        headers=idempotent(OWNER),
    )
    assert stale.status_code == 409 and stale.json()["code"] == "conflict"

    other_wait = client.post(
        f"/api/v1/runs/{run_id}/replies",
        json={"wait_id": "wait-khac", "wait_revision": 2, "text": "trả lời sai wait"},
        headers=idempotent(OWNER),
    )
    assert other_wait.status_code == 409

    with engine.connect() as conn:
        assert conn.execute(select(run_replies).where(run_replies.c.run_id == run_id)).all() == []


def test_reply_is_refused_when_run_is_not_waiting_for_input(client, services, engine):
    """Approval có endpoint riêng: reply không được dùng để thay quyết định duyệt."""
    conversation_id = new_conversation(client)
    approval_run = waiting_run(
        services, engine, conversation_id, wait_reason="approval", wait_id="prop-1", wait_revision=1
    )

    response = client.post(
        f"/api/v1/runs/{approval_run}/replies",
        json={"wait_id": "prop-1", "wait_revision": 1, "text": "đồng ý nhé"},
        headers=idempotent(OWNER),
    )
    assert response.status_code == 409
    assert "wait_reason=approval" in response.json()["message"]

    # Không ghi reply, không tạo message, không resume.
    row = run_row(engine, approval_run)
    assert row.status == "waiting_human" and row.wait_reason == "approval"
    with engine.connect() as conn:
        assert conn.execute(select(run_replies).where(run_replies.c.run_id == approval_run)).all() == []
        assert conn.execute(
            select(messages).where(messages.c.run_id == approval_run)
        ).all() == []


def test_reply_only_from_the_initiator_of_the_run(client, services, engine):
    conversation_id = new_conversation(client)
    run_id = waiting_run(
        services, engine, conversation_id, wait_reason="input", wait_id="wait-3", wait_revision=1
    )

    response = client.post(
        f"/api/v1/runs/{run_id}/replies",
        json={"wait_id": "wait-3", "wait_revision": 1, "text": "tôi trả lời hộ"},
        headers=idempotent(OUTSIDER),
    )
    assert response.status_code == 403
    with engine.connect() as conn:
        assert conn.execute(select(run_replies).where(run_replies.c.run_id == run_id)).all() == []


def test_reply_is_idempotent_and_a_wait_accepts_one_answer(client, services, engine):
    conversation_id = new_conversation(client)
    run_id = waiting_run(
        services, engine, conversation_id, wait_reason="input", wait_id="wait-4", wait_revision=1
    )
    body = {"wait_id": "wait-4", "wait_revision": 1, "text": "cùng nội dung"}
    headers = idempotent(OWNER)

    first = client.post(f"/api/v1/runs/{run_id}/replies", json=body, headers=headers)
    replay = client.post(f"/api/v1/runs/{run_id}/replies", json=body, headers=headers)
    assert first.status_code == 202 and replay.status_code == 202
    assert first.json()["message_id"] == replay.json()["message_id"]

    changed = client.post(
        f"/api/v1/runs/{run_id}/replies", json={**body, "text": "nội dung khác"}, headers=headers
    )
    assert changed.status_code == 409  # cùng key, payload khác

    again = client.post(f"/api/v1/runs/{run_id}/replies", json=body, headers=idempotent(OWNER))
    assert again.status_code == 409  # wait đã có reply

    with engine.connect() as conn:
        assert len(conn.execute(select(run_replies).where(run_replies.c.run_id == run_id)).all()) == 1


def test_reply_to_unknown_run_is_404(client):
    response = client.post(
        "/api/v1/runs/run-khong-ton-tai/replies",
        json={"wait_id": "w", "wait_revision": 1, "text": "x"},
        headers=idempotent(OWNER),
    )
    assert response.status_code == 404


def test_conversations_of_other_org_are_never_listed(client, services, engine):
    """Org lấy từ record principal: conversation org khác không lọt vào danh sách."""
    with engine.begin() as conn:
        conn.execute(
            insert(conversations).values(
                conversation_id=f"conv_{uuid.uuid4().hex}",
                org_id="org-khac-conversations",
                created_by=OWNER,
                target_agent_id=AGENT,
            )
        )
    items = client.get("/api/v1/conversations", headers=as_user(OWNER)).json()["items"]
    assert all(item["conversation_id"].startswith("conv_") for item in items)
    with engine.connect() as conn:
        foreign = conn.execute(
            select(conversations.c.conversation_id).where(
                conversations.c.org_id == "org-khac-conversations"
            )
        ).scalars().all()
    assert set(foreign).isdisjoint({item["conversation_id"] for item in items})


def test_configured_default_and_cursor_in_sql_lists(client, monkeypatch):
    monkeypatch.setenv("CAI_PAGE_DEFAULT_LIMIT", "2")
    monkeypatch.setenv("CAI_PAGE_MAX_LIMIT", "3")
    created = [new_conversation(client) for _ in range(4)]
    first = client.get("/api/v1/conversations", headers=as_user(OWNER))
    assert first.status_code == 200
    assert len(first.json()["items"]) == 2
    second = client.get("/api/v1/conversations", params={"cursor": first.json()["next_cursor"]}, headers=as_user(OWNER))
    ids = [r["conversation_id"] for r in first.json()["items"] + second.json()["items"]]
    assert set(ids) == set(created)
    assert len(ids) == len(set(ids))
    assert client.get("/api/v1/conversations?limit=4", headers=as_user(OWNER)).status_code == 422


# --- DELETE /conversations/{id} (xóa mềm, migration 0066) ---


def delete_conversation(client, conversation_id, user_id=OWNER):
    return client.delete(f"/api/v1/conversations/{conversation_id}", headers=idempotent(user_id))


def listed_ids(client, user_id=OWNER):
    return {item["conversation_id"] for item in
            client.get("/api/v1/conversations", params={"limit": 100}, headers=as_user(user_id)).json()["items"]}


def deleted_audits(engine, conversation_id):
    with engine.connect() as conn:
        return conn.execute(select(audit_events).where(
            audit_events.c.event == "conversation.deleted", audit_events.c.resource_id == conversation_id,
        )).all()


def test_delete_conversation_hides_it_keeps_data_and_is_idempotent(client, engine):
    conversation_id = new_conversation(client)
    insert_message(engine, conversation_id, 1, OWNER, text="hội thoại sẽ xóa")
    kept = new_conversation(client)

    response = delete_conversation(client, conversation_id)
    assert response.status_code == 204, response.text

    assert conversation_id not in listed_ids(client)
    assert kept in listed_ids(client)
    # Mọi đường theo ID coi như không tồn tại, kể cả với người tạo.
    assert client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=as_user(OWNER)).status_code == 404
    assert client.get(f"/api/v1/conversations/{conversation_id}/requests", headers=as_user(OWNER)).status_code == 404
    sent = client.post(f"/api/v1/conversations/{conversation_id}/messages",
                       json={"text": "còn đó không?", "target_agent_id": AGENT}, headers=idempotent(OWNER))
    assert sent.status_code == 404

    # Dữ liệu giữ nguyên trong DB; gọi lại vẫn 204 và không ghi thêm audit.
    with engine.connect() as conn:
        row = conn.execute(select(conversations).where(conversations.c.conversation_id == conversation_id)).one()
        assert row.deleted_at is not None and row.deleted_by == OWNER
        assert conn.execute(select(messages.c.message_id).where(
            messages.c.conversation_id == conversation_id)).first() is not None
    assert delete_conversation(client, conversation_id).status_code == 204
    audits = deleted_audits(engine, conversation_id)
    assert [(audit.actor_id, audit.decision) for audit in audits] == [(OWNER, "allow")]


def test_only_the_creator_can_delete_a_conversation(client, engine):
    conversation_id = new_conversation(client)

    assert delete_conversation(client, conversation_id, user_id=OUTSIDER).status_code == 403
    assert conversation_id in listed_ids(client)
    assert deleted_audits(engine, conversation_id) == []


def test_delete_conversation_is_rejected_while_a_request_is_pending(client, engine):
    conversation_id = new_conversation(client)
    post_message(client, conversation_id, "việc còn trong hàng chờ")  # request `queued`, chưa có worker

    response = delete_conversation(client, conversation_id)
    assert response.status_code == 409
    assert response.json()["code"] == "conversation_busy"
    assert conversation_id in listed_ids(client)
    assert deleted_audits(engine, conversation_id) == []


def test_routine_conversation_cannot_be_deleted(client, engine):
    conversation_id = new_conversation(client)
    with engine.begin() as conn:
        conn.execute(insert(routines).values(
            routine_id=f"routine_{uuid.uuid4().hex}", org_id=ORG, creator_id=OWNER, agent_id=AGENT,
            task_content="tổng hợp hằng ngày", schedule="08:00", timezone="Asia/Ho_Chi_Minh",
            conversation_id=conversation_id,
        ))

    response = delete_conversation(client, conversation_id)
    assert response.status_code == 409
    assert response.json()["code"] == "conversation_not_deletable"
    assert conversation_id in listed_ids(client)


def test_delete_unknown_conversation_is_not_found(client):
    assert delete_conversation(client, f"conv_{uuid.uuid4().hex}").status_code == 404


# --- Spec 140 D18: đổi tên hội thoại; D4: tìm tin nhắn ---


def rename(client, conversation_id, title, *, version, user_id=OWNER):
    return client.patch(f"/api/v1/conversations/{conversation_id}", json={"title": title, "expected_version": version},
                        headers=idempotent(user_id))


def listed(client, conversation_id, user_id=OWNER):
    items = client.get("/api/v1/conversations", params={"limit": 100}, headers=as_user(user_id)).json()["items"]
    return next(item for item in items if item["conversation_id"] == conversation_id)


def renamed_audits(engine, conversation_id):
    with engine.connect() as conn:
        return conn.execute(select(audit_events.c.actor_id, audit_events.c.reason_code).where(
            audit_events.c.event == "conversation.renamed", audit_events.c.resource_id == conversation_id,
        ).order_by(audit_events.c.created_seq)).all()


def test_rename_conversation_overrides_the_automatic_title_and_can_reset(client, engine):
    conversation_id = new_conversation(client)
    insert_message(engine, conversation_id, 1, OWNER, text="Kiểm tra tồn kho tháng 9")
    before = listed(client, conversation_id)

    response = rename(client, conversation_id, "  Báo cáo   kho  ", version=before["version"])
    assert response.status_code == 200, response.text
    assert response.json()["title"] == "Báo cáo kho"
    assert response.json()["version"] == before["version"] + 1
    assert listed(client, conversation_id)["title"] == "Báo cáo kho"

    # Cùng tên: không ghi thêm. Tên rỗng: quay về tên tự động từ tin nhắn đầu.
    assert rename(client, conversation_id, "Báo cáo kho", version=before["version"]).status_code == 200
    reset = rename(client, conversation_id, "   ", version=before["version"] + 1)
    assert reset.status_code == 200 and reset.json()["title"] == before["title"]
    assert [(audit.actor_id, audit.reason_code) for audit in renamed_audits(engine, conversation_id)] == [
        (OWNER, "title_set"), (OWNER, "title_reset")]


def test_rename_conversation_checks_creator_version_and_length(client, engine):
    conversation_id = new_conversation(client)
    version = listed(client, conversation_id)["version"]

    assert rename(client, conversation_id, "Của người khác", version=version, user_id=OUTSIDER).status_code == 403
    stale = rename(client, conversation_id, "Tên mới", version=version + 5)
    assert stale.status_code == 409 and stale.json()["code"] == "version_conflict"
    assert rename(client, conversation_id, "x" * 81, version=version).status_code == 422
    assert renamed_audits(engine, conversation_id) == []
    delete_conversation(client, conversation_id)
    assert rename(client, conversation_id, "Đã xóa", version=version).status_code == 404


def search(client, query, user_id=OWNER, **params):
    response = client.get("/api/v1/search", params={"q": query, **params}, headers=as_user(user_id))
    assert response.status_code == 200, response.text
    return response.json()


def test_search_finds_own_messages_without_diacritics_newest_first(client, engine):
    marker = uuid.uuid4().hex[:8]
    first = new_conversation(client)
    second = new_conversation(client)
    insert_message(engine, first, 1, OWNER, text=f"Đơn hàng {marker} bị trễ ở kho Hà Nội")
    insert_message(engine, second, 1, OWNER, text=f"Tổng hợp đơn hàng {marker} tuần này")
    insert_message(engine, second, 2, AGENT, text=f"Không liên quan {marker}")
    rename(client, second, "Đơn tuần", version=listed(client, second)["version"])
    # OUTSIDER không có quyền tạo hội thoại trong policy của module: dựng thẳng trong DB.
    outsider_conversation = f"conv_{uuid.uuid4().hex}"
    with engine.begin() as conn:
        conn.execute(insert(conversations).values(conversation_id=outsider_conversation, org_id=ORG,
                                                  created_by=OUTSIDER, target_agent_id=AGENT))
    insert_message(engine, outsider_conversation, 1, OUTSIDER, text=f"don hang {marker} của người khác")

    result = search(client, f"DON HANG {marker}")
    hits = result["messages"]
    assert [hit["conversation"]["conversation_id"] for hit in hits] == [second, first]
    assert hits[0]["conversation"] == {"conversation_id": second, "kind": "direct", "room_id": None,
                                       "title": "Đơn tuần", "target_agent_id": AGENT}
    assert hits[1]["snippet"] == f"Đơn hàng {marker} bị trễ ở kho Hà Nội"
    assert hits[1]["conversation"]["title"]  # tên tự động từ tin đầu
    assert result["files"] == []
    # Mọi từ phải có mặt; hội thoại đã xóa không còn trong kết quả; người khác chỉ thấy của mình.
    assert search(client, f"{marker} tre")["messages"][0]["conversation"]["conversation_id"] == first
    delete_conversation(client, first)
    assert [hit["conversation"]["conversation_id"] for hit in search(client, f"don hang {marker}")["messages"]] == [second]
    assert [hit["conversation"]["conversation_id"] for hit in search(client, marker, user_id=OUTSIDER)["messages"]] == [
        outsider_conversation]


def test_search_snippet_is_cut_around_the_match_and_limit_applies(client, engine):
    marker = uuid.uuid4().hex[:8]
    conversation_id = new_conversation(client)
    insert_message(engine, conversation_id, 1, OWNER, text=("mở đầu " * 40) + f"điểm {marker} cần tìm" + (" đuôi" * 40))
    for sequence in range(2, 6):
        insert_message(engine, conversation_id, sequence, OWNER, text=f"lặp {marker} {sequence}")

    hit = search(client, f"diem {marker}", limit=1)["messages"]
    assert len(hit) == 1
    snippet = hit[0]["snippet"]
    assert snippet.startswith("…") and snippet.endswith("…") and f"điểm {marker}" in snippet
    assert len(snippet) <= 162
    assert len(search(client, marker, limit=3)["messages"]) == 3
    assert client.get("/api/v1/search", params={"q": ""}, headers=as_user(OWNER)).status_code == 422
