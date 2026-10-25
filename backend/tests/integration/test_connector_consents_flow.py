"""Đồng ý cho agent dùng tài khoản riêng (Spec 164) trên PostgreSQL + HTTP + runner thật + MCP server Google chế độ fake.

Route `/connectors/my/consents` (§7): chỉ chính người đó cho phép / thu hồi, có audit và Idempotency-Key. Gateway (§2):
agent gọi tool cá nhân khi người hỏi chưa cho phép → không gọi server, `user_consent_required`, dòng hoạt động có
`connection_needed.reason = consent`. "Chỉ lần này" (§1) dùng cho đúng lượt nhắn tới của chính người đó trong hội thoại;
lượt sau hỏi lại. Quy tắc nhận đồng ý một lần (lượt không người, người khác, trước khi cho phép, hết hạn) kiểm trực tiếp ở
`persistence.connector_consents`. Model scripted (`PersonalModel`), dữ liệu tổng hợp; không gọi Google.
"""

from datetime import timedelta

import pytest
from sqlalchemy import delete, select, update

from integrations import mcp_gateway
from persistence import connector_consents as consents
from persistence.schema import connector_consents
from test_connectors import child_of, run
from test_connectors_personal import (  # noqa: F401  (fixture `personal`, `google_server`, autouse `_legacy_plan_first`)
    NO_ROLE_B, PERSONAL, PersonalModel, _enable_personal_search_and_attach, _legacy_plan_first, audits,
    connect_my_account, google_server, personal,
)
from test_effect_routing import DESK_DEPUTY, DESK_HEAD, KB_RESEARCHER, ORG_B, TRIAGE, api  # noqa: F401  (fixture `api`)

CONSENTS = "/api/v1/connectors/my/consents"


@pytest.fixture(autouse=True)
def _no_consents(engine):
    """DB test dùng chung trong phiên: không để đồng ý của test này lọt sang test khác."""
    yield
    with engine.begin() as conn:
        conn.execute(delete(connector_consents).where(connector_consents.c.org_id == ORG_B))


def grant(client, headers, user, body, key, connector_id=PERSONAL):
    return client.post(f"/api/v1/connectors/my/{connector_id}/consents", json=body,
                       headers={**headers(user), "Idempotency-Key": key})


def listing(client, headers, user, conversation_id=None):
    response = client.get(CONSENTS, headers=headers(user), params={"conversation_id": conversation_id}
                          if conversation_id else None)
    assert response.status_code == 200, response.text
    return response.json()


def open_conversation(client, headers, user=DESK_HEAD) -> str:
    created = client.post("/api/v1/conversations", json={"target_agent_id": TRIAGE}, headers=headers(user))
    assert created.status_code == 201, created.text
    return created.json()["conversation_id"]


def send(client, headers, conversation_id, user=DESK_HEAD):
    posted = client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(user),
                         json={"target_agent_id": TRIAGE, "text": "Tìm quy trình xử lý máy in trên Drive của mình."})
    assert posted.status_code == 202, posted.text


def child_tool_audit(engine, child_id):
    (row,) = [r for r in audits(engine, "tool_call") if r["run_id"] == child_id]
    return row["decision"], row["reason_code"], row["subject_id"]


# --- Route (§7): tự phục vụ, audit, idempotency ---


def test_grant_list_revoke_are_self_service_and_audited(personal, engine):
    client, headers, _ = personal
    first = grant(client, headers, NO_ROLE_B, {"agent_id": KB_RESEARCHER, "scope": "always"}, "consent-1")
    assert first.status_code == 201, first.text
    body = first.json()
    assert (body["scope"], body["agent_id"], body["connector_id"], body["used"]) == (
        "always", KB_RESEARCHER, PERSONAL, False)
    assert body["agent_name"] and body["connector_name"] and body["consent_id"].startswith("ccon_")
    # Gửi lại cùng Idempotency-Key → cùng đồng ý; cùng khóa khác nội dung → 409; trùng `always` với khóa mới → dòng có sẵn.
    replay = grant(client, headers, NO_ROLE_B, {"agent_id": KB_RESEARCHER, "scope": "always"}, "consent-1")
    assert (replay.status_code, replay.json()["consent_id"]) == (201, body["consent_id"])
    clash = grant(client, headers, NO_ROLE_B, {"agent_id": None, "scope": "always"}, "consent-1")
    assert clash.status_code == 409, clash.text
    duplicate = grant(client, headers, NO_ROLE_B, {"agent_id": KB_RESEARCHER, "scope": "always"}, "consent-2")
    assert duplicate.json()["consent_id"] == body["consent_id"]
    every = grant(client, headers, NO_ROLE_B, {"agent_id": None, "scope": "always"}, "consent-3")
    assert every.status_code == 201 and every.json()["agent_id"] is None

    mine = listing(client, headers, NO_ROLE_B)
    assert {item["consent_id"] for item in mine["items"]} == {body["consent_id"], every.json()["consent_id"]}
    assert mine["once"] == []
    # Người khác không thấy, không thu hồi hộ được (owner rule S2: route luôn trên principal của caller).
    assert listing(client, headers, DESK_HEAD)["items"] == []
    assert client.delete(f"{CONSENTS}/{body['consent_id']}", headers=headers(DESK_HEAD)).status_code == 404

    assert client.delete(f"{CONSENTS}/{body['consent_id']}", headers=headers(NO_ROLE_B)).status_code == 204
    assert [item["agent_id"] for item in listing(client, headers, NO_ROLE_B)["items"]] == [None]
    assert client.delete(f"{CONSENTS}/{body['consent_id']}", headers=headers(NO_ROLE_B)).status_code == 404
    revoked_all = client.delete(CONSENTS, headers=headers(NO_ROLE_B))
    assert (revoked_all.status_code, revoked_all.json()) == (200, {"revoked": 1})
    assert listing(client, headers, NO_ROLE_B)["items"] == []

    granted = [(r["actor_id"], r["subject_id"], r["reason_code"]) for r in audits(engine, "connector.consent_granted")]
    assert granted[-2:] == [(NO_ROLE_B, NO_ROLE_B, "always_agent"), (NO_ROLE_B, NO_ROLE_B, "always_all")]
    revoked = [r["reason_code"] for r in audits(engine, "connector.consent_revoked")]
    assert revoked[-2:] == ["always_agent", "always_all"]


def test_grant_checks_agent_conversation_and_connector(personal):
    client, headers, _ = personal
    unknown = grant(client, headers, DESK_HEAD, {"agent_id": "khong-co-agent", "scope": "always"}, "bad-1")
    assert (unknown.status_code, unknown.json()["code"]) == (422, "consent_agent_unknown")
    loose = grant(client, headers, DESK_HEAD, {"agent_id": KB_RESEARCHER, "scope": "once"}, "bad-2")
    assert (loose.status_code, loose.json()["code"]) == (422, "consent_once_needs_conversation")
    everyone_once = grant(client, headers, DESK_HEAD, {"agent_id": None, "scope": "once",
                                                       "conversation_id": open_conversation(client, headers)}, "bad-3")
    assert everyone_once.status_code == 422
    # Hội thoại của người khác: không thấy được → 404 (không lộ là có).
    theirs = open_conversation(client, headers, DESK_DEPUTY)
    foreign = grant(client, headers, DESK_HEAD, {"agent_id": KB_RESEARCHER, "scope": "once", "conversation_id": theirs},
                    "bad-4")
    assert foreign.status_code == 404, foreign.text
    assert client.get(CONSENTS, headers=headers(DESK_HEAD), params={"conversation_id": theirs}).status_code == 404
    # Chỉ connector tài khoản cá nhân (`user_oauth`).
    org = grant(client, headers, DESK_HEAD, {"agent_id": KB_RESEARCHER, "scope": "always"}, "bad-5",
                connector_id="google-workspace")
    assert (org.status_code, org.json()["code"]) == (422, "connector_oauth_unsupported")


# --- Gateway (§2) và "Chỉ lần này" (§1) trên run thật ---


def test_agent_asks_before_using_the_persons_own_account(personal, engine):
    client, headers, worker = personal
    _enable_personal_search_and_attach(client, headers)
    assert connect_my_account(client, headers, DESK_HEAD).status_code == 303  # đã kết nối nhưng chưa cho phép
    send(client, headers, open_conversation(client, headers))
    processed = run(client, headers, worker)
    assert processed.status == "succeeded", processed  # run không chết
    child_id = child_of(client, headers, processed.run_id)
    assert child_tool_audit(engine, child_id) == ("deny", "user_consent_required", DESK_HEAD)
    context = [c for c in PersonalModel.contexts if c.agent_id == KB_RESEARCHER][-1]
    (failed,) = [result for result in context.tool_results if result.error]
    assert failed.error.code == "user_consent_required" and failed.limitations == [mcp_gateway.CONSENT_NOTE]
    items = client.get(f"/api/v1/runs/{processed.run_id}/activity", headers=headers(DESK_HEAD)).json()["items"]
    (step,) = [item for item in items if item["kind"] == "tool_call" and item["run_id"] == child_id]
    needed = step["connection_needed"]
    assert (needed["reason"], needed["account"], needed["connector_id"], needed["agent_id"]) == (
        "consent", "user", PERSONAL, KB_RESEARCHER)
    assert needed["agent_name"]


def test_allow_once_covers_the_next_message_only(personal, engine):
    client, headers, worker = personal
    _enable_personal_search_and_attach(client, headers)
    assert connect_my_account(client, headers, DESK_HEAD).status_code == 303
    conversation_id = open_conversation(client, headers)
    once = grant(client, headers, DESK_HEAD, {"agent_id": KB_RESEARCHER, "scope": "once",
                                              "conversation_id": conversation_id}, "once-1")
    assert once.status_code == 201, once.text
    assert once.json()["expires_at"] and once.json()["used"] is False
    assert [item["consent_id"] for item in listing(client, headers, DESK_HEAD, conversation_id)["once"]] == [
        once.json()["consent_id"]]
    assert listing(client, headers, DESK_HEAD)["items"] == []  # "một lần" không hiện ở Cài đặt

    send(client, headers, conversation_id)
    first = run(client, headers, worker)
    assert child_tool_audit(engine, child_of(client, headers, first.run_id)) == ("allow", "ok", DESK_HEAD)
    (used,) = listing(client, headers, DESK_HEAD, conversation_id)["once"]
    assert used["used"] is True

    # Lượt nhắn sau trong cùng hội thoại: đồng ý đã dùng → hỏi lại.
    send(client, headers, conversation_id)
    second = run(client, headers, worker)
    assert child_tool_audit(engine, child_of(client, headers, second.run_id)) == (
        "deny", "user_consent_required", DESK_HEAD)


def test_once_is_claimed_only_by_the_persons_own_attended_later_turn(personal, engine):
    with engine.begin() as conn:
        row, created = consents.grant(conn, org_id=ORG_B, principal_id=DESK_HEAD, connector_id=PERSONAL,
                                      agent_id=KB_RESEARCHER, scope="once", conversation_id="conv-s164")
    assert created
    after = row["created_at"] + timedelta(seconds=1)

    def turn(**changes) -> consents.Turn:
        values = {"request_id": "req-s164-a", "conversation_id": "conv-s164", "requester_id": DESK_HEAD,
                  "created_at": after, "unattended": False} | changes
        return consents.Turn(**values)

    def allowed(conn, agent_id=KB_RESEARCHER, **changes) -> bool:
        return consents.allowed(conn, org_id=ORG_B, principal_id=DESK_HEAD, connector_id=PERSONAL, agent_id=agent_id,
                                turn=turn(**changes))

    with engine.begin() as conn:
        assert not allowed(conn, unattended=True)  # lượt của routine (§6)
        assert not allowed(conn, requester_id=NO_ROLE_B)  # người khác hỏi trong hội thoại
        assert not allowed(conn, created_at=row["created_at"] - timedelta(seconds=1))  # lượt trước khi cho phép
        assert not allowed(conn, conversation_id="conv-khac")
        assert not allowed(conn, agent_id="agent-khac")
        assert not consents.allowed(conn, org_id=ORG_B, principal_id=DESK_HEAD, connector_id=PERSONAL,
                                    agent_id=KB_RESEARCHER, turn=None)
        assert allowed(conn)  # gắn vào lượt
        assert allowed(conn)  # cả cây run của lượt ấy dùng tiếp
        assert not allowed(conn, request_id="req-s164-b")  # lượt khác: đã dùng
    with engine.begin() as conn:
        fresh, _ = consents.grant(conn, org_id=ORG_B, principal_id=DESK_HEAD, connector_id=PERSONAL,
                                  agent_id=KB_RESEARCHER, scope="once", conversation_id="conv-s164")
        conn.execute(update(connector_consents).where(connector_consents.c.consent_id == fresh["consent_id"])
                     .values(expires_at=fresh["created_at"] - timedelta(seconds=1)))
        assert not allowed(conn, request_id="req-s164-c", created_at=fresh["created_at"] + timedelta(seconds=1))
        claimed = conn.execute(select(connector_consents.c.request_id).where(
            connector_consents.c.consent_id == row["consent_id"])).scalar_one()
    assert claimed == "req-s164-a"
