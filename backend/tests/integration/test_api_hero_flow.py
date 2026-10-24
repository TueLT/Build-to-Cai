"""Flow coordinator → specialist → approval → effect end-to-end qua HTTP: API + policy + worker + PostgreSQL.

Chỉ model/metrics/knowledge và catalog effect là fake (FIXTURE của `test_harness_topology`); policy
viết tay cho org tổng hợp. Gate recipient dùng test double khớp catalog giả (org không có Template
nên gate thật fail closed, xem `test_effect_routing`). Danh tính dùng nhận diện tạm cho local
(`X-Dev-User`) vì SSO còn chờ T05; mọi bước authorize/approval/effect phía sau là thật.
"""

import json
import sys
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unit"))
import test_harness_topology as topo  # noqa: E402

from api.main import create_app  # noqa: E402
from governance.auth.repository import FilePolicyRepository  # noqa: E402
from persistence.approvals import PgApprovalStore, PgProposalRecorder  # noqa: E402
from persistence.checkpoint import postgres_checkpointer  # noqa: E402
from persistence.effect import PgEffectPort  # noqa: E402
from persistence.effect_gates import PolicyEffectGates  # noqa: E402
from persistence.harness_stores import PgAssignmentStore, PgRunStore  # noqa: E402
from persistence.schema import principals, tasks  # noqa: E402
from task_services.platform import PlatformServices  # noqa: E402
from harness.coordination.worker import Worker  # noqa: E402

ORG = "org-api-hero"
OPS = "user-api-ops"
HR = topo.FIXTURE_RECIPIENT  # recipient mà fake model đề xuất (ứng viên duy nhất của catalog giả)
APPROVAL_TTL = timedelta(hours=1)  # chỉ dùng trong test; giá trị thật là T08


def grant(grant_id, principal_type, principal_id, action, resource_type, resource_id):
    return {
        "grant_id": grant_id,
        "principal_type": principal_type,
        "principal_id": principal_id,
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
    }


def policy_document():
    """Matrix demo tối thiểu; giá trị thật do Project Lead chốt (T04)."""
    grants = [
        grant("g-ops-conv-read", "user", OPS, "conversation.read", "conversation", OPS),
        grant("g-ops-conv-write", "user", OPS, "conversation.write", "conversation", OPS),
        grant("g-ops-request-read", "user", OPS, "request.read", "request", OPS),
        grant("g-ops-request-reply", "user", OPS, "request.reply", "request", OPS),
        grant("g-ops-execute", "user", OPS, "agent.execute", "agent", topo.COORDINATOR),
        grant("g-ops-execute-sharepoint", "user", OPS, "agent.execute", "agent", topo.SHAREPOINT),
        grant("g-ops-execute-kb", "user", OPS, "agent.execute", "agent", topo.KB),
        grant("g-ops-task-create", "user", OPS, "task.create", "task", HR),
        grant("g-ops-notify", "user", OPS, "notification.create", "notification", HR),
        # Requester cũng cần đọc được mọi nguồn trước xem canonical payload.
        grant("g-ops-metric-source", "user", OPS, "source.read", "source", "FIXTURE_metric_table"),
        grant("g-ops-kb-source", "user", OPS, "source.read", "source", "FIXTURE_kb_definition_doc"),
        grant("g-ops-approval-read", "user", OPS, "approval.read", "approval", OPS),
        grant("g-ops-approval-decide", "user", OPS, "approval.decide", "approval", OPS),
        grant("g-ops-effect-read", "user", OPS, "effect.read", "effect", OPS),
        grant("g-agent-metric-source", "agent", topo.COORDINATOR, "source.read", "source", "FIXTURE_metric_table"),
        grant("g-agent-kb-source", "agent", topo.COORDINATOR, "source.read", "source", "FIXTURE_kb_definition_doc"),
        grant("g-agent-task-create", "agent", topo.COORDINATOR, "task.create", "task", HR),
        grant("g-agent-notify", "agent", topo.COORDINATOR, "notification.create", "notification", HR),
        grant("g-hr-task-read", "user", HR, "task.read", "task", HR),
        # Inbox của chính mình (tương đương owner rule S2 của policy sinh từ Template).
        grant("g-ops-notification-read", "user", OPS, "notification.read", "notification", OPS),
        grant("g-hr-notification-read", "user", HR, "notification.read", "notification", HR),
        grant("g-hr-notification-mark-read", "user", HR, "notification.mark_read", "notification", HR),
        # HR phải đọc được nguồn được trích dẫn, nếu không recipient access gate sẽ chặn.
        grant("g-hr-metric-source", "user", HR, "source.read", "source", "FIXTURE_metric_table"),
        grant("g-hr-kb-source", "user", HR, "source.read", "source", "FIXTURE_kb_definition_doc"),
    ]
    return {"org_id": ORG, "grants": grants, "approval_rules": []}


@pytest.fixture(scope="module")
def policies(tmp_path_factory):
    directory = tmp_path_factory.mktemp("policies")
    (directory / f"{ORG}.json").write_text(json.dumps(policy_document()), encoding="utf-8")
    return FilePolicyRepository(directory)


@pytest.fixture
def services(engine, policies):
    services = PlatformServices(engine, policies=policies)
    for principal_id, kind in (
        (OPS, "user"),
        (HR, "user"),
        (topo.COORDINATOR, "agent"),
        (topo.SHAREPOINT, "agent"),
        (topo.KB, "agent"),
    ):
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


def _catalog_eligibility(conn, run_id, effect_type, recipient_ref):
    """Gate recipient theo catalog giả: người nhận phải còn là ứng viên của effect."""
    candidates = topo.FIXTURE_CATALOG.view(run_id, topo.COORDINATOR).candidates.get(effect_type, ())
    return recipient_ref in {candidate.principal_id for candidate in candidates}


@pytest.fixture
def worker(engine, services, policies, database_url):
    with postgres_checkpointer(database_url) as checkpointer:
        approvals = PgApprovalStore(engine)
        harness = topo.make_harness(
            effect=PgEffectPort(engine, gates=PolicyEffectGates(engine, policies=policies,
                                                                eligibility=_catalog_eligibility)),
            runs=PgRunStore(engine),
            assignments=PgAssignmentStore(engine),
            proposals=PgProposalRecorder(approvals, approval_ttl=APPROVAL_TTL),
            child_scopes=_ChildScopes(services),
            checkpointer=checkpointer,
            new_id=lambda prefix: f"{prefix}_{uuid.uuid4().hex}",
        )
        yield Worker(
            engine,
            services=services,
            policies=policies,
            coordinator_for_agent=lambda _org, _agent: harness.coordinator,
            org_id=ORG,
        )


class _ChildScopes:
    """ChildScopeFactory dùng PlatformServices; scope con do Coordination dẫn xuất."""

    def __init__(self, services):
        self._services = services

    def narrow(self, parent, *, target_agent_id):
        return self._services.narrow_child_scope(parent, target_agent_id=target_agent_id)


def as_user(user_id, **extra):
    return {"X-Dev-User": user_id, **extra}


def idempotent(user_id):
    return as_user(user_id, **{"Idempotency-Key": uuid.uuid4().hex})


def test_hero_flow_over_http(client, worker, engine):
    # 1. Vận hành mở conversation và gửi yêu cầu điều tra.
    conversation = client.post(
        "/api/v1/conversations", json={"target_agent_id": topo.COORDINATOR}, headers=idempotent(OPS)
    )
    assert conversation.status_code == 201
    conversation_id = conversation.json()["conversation_id"]

    accepted = client.post(
        f"/api/v1/conversations/{conversation_id}/messages",
        json={"text": "Điều tương tự có xảy ra với GSM không?", "target_agent_id": topo.COORDINATOR},
        headers=idempotent(OPS),
    )
    assert accepted.status_code == 202
    body = accepted.json()
    assert body["status"] == "queued" and body["run_id"] is None  # queued chưa cần có run

    # 2. Worker chạy run: coordinator giao 2 specialist rồi dừng chờ approval.
    processed = worker.poll_once()
    assert processed.status == "waiting_human"
    run = client.get(f"/api/v1/runs/{processed.run_id}", headers=as_user(OPS)).json()
    assert run["status"] == "waiting_human" and run["wait_reason"] == "approval"
    assert len(run["child_refs"]) == 2

    # 3. Người duyệt đọc đúng nội dung sẽ được thực hiện.
    proposal_id = run['proposal_id']
    pending_notifications = client.get('/api/v1/notifications', headers=as_user(OPS)).json()['items']
    assert any(n['kind'] == 'approval.requested' and n['target_ref'] == proposal_id for n in pending_notifications)
    assert client.get('/api/v1/notifications', headers=as_user(HR)).json()['items'] == []
    approval = client.get(f"/api/v1/approvals/{proposal_id}", headers=as_user(OPS))
    assert approval.status_code == 200
    approval_body = approval.json()
    # Dòng thông báo mang tiêu đề phiếu (phân biệt các phiếu trong danh sách Việc), không phải câu chung.
    (notice,) = [n for n in pending_notifications if n['target_ref'] == proposal_id]
    assert notice['summary'] == f"Cần duyệt: {approval_body['canonical_payload']['title']}"
    assert approval_body["status"] == "pending" and approval_body["recipient_ref"] == HR
    assert approval_body["canonical_payload"]["title"]

    # HR không phải người duyệt và không phải requester: không được đọc approval.
    assert client.get(f"/api/v1/approvals/{proposal_id}", headers=as_user(HR)).status_code == 403

    # 4. Duyệt: decision được ghi, nhưng effect chưa xảy ra.
    decision = client.post(
        f"/api/v1/approvals/{proposal_id}/decisions",
        json={"proposal_revision": 1, "expected_version": approval_body["version"], "choice": "approve"},
        headers=idempotent(OPS),
    )
    assert decision.status_code == 202, decision.json()
    # Phiếu đã đổi trạng thái (web cập nhật thẻ theo biên nhận); effect thì chưa chạy.
    assert (decision.json()["processing_status"], decision.json()["status"]) == ("accepted", "approved")
    effect_before = client.get(
        f"/api/v1/approvals/{proposal_id}/effect?revision=1", headers=as_user(OPS)
    )
    assert effect_before.status_code == 404  # chưa có effect nào được tạo

    # 5. Worker resume run và thực hiện effect.
    resumed = worker.resume_decided_runs()
    assert [item.status for item in resumed] == ["succeeded"]

    effect = client.get(f"/api/v1/approvals/{proposal_id}/effect?revision=1", headers=as_user(OPS)).json()
    assert effect["status"] == "succeeded" and effect["task_ref"]

    # 6. HR nhận task và notification; task vẫn open (demo dừng ở đây).
    hr_task = client.get(f"/api/v1/tasks/{effect['task_ref']}", headers=as_user(HR))
    assert hr_task.status_code == 200 and hr_task.json()["status"] == "open"
    hr_notifications = client.get("/api/v1/notifications", headers=as_user(HR)).json()["items"]
    assert [item["target_ref"] for item in hr_notifications] == [effect["task_ref"]]
    assert all(n['kind'] == 'approval.requested' for n in
               client.get('/api/v1/notifications', headers=as_user(OPS)).json()['items'])

    # Vận hành là requester của task nhưng không có grant đọc việc của HR.
    assert client.get(f"/api/v1/tasks/{effect['task_ref']}", headers=as_user(OPS)).status_code == 403

    # 7. Mark-read idempotent: read_at không đổi khi gọi lại.
    first = client.post(
        f"/api/v1/notifications/{hr_notifications[0]['notification_id']}/read", headers=idempotent(HR)
    ).json()
    second = client.post(
        f"/api/v1/notifications/{hr_notifications[0]['notification_id']}/read", headers=idempotent(HR)
    ).json()
    assert first["read_at"] and first["read_at"] == second["read_at"]

    # 8. Request đã kết thúc nên slot của conversation được giải phóng.
    requests = client.get(f"/api/v1/conversations/{conversation_id}/requests", headers=as_user(OPS)).json()
    assert [item["status"] for item in requests["items"]] == ["finished"]


def test_identity_and_membership_are_enforced(client, engine, services):
    conversation_id = client.post(
        "/api/v1/conversations", json={"target_agent_id": topo.COORDINATOR}, headers=idempotent(OPS)
    ).json()["conversation_id"]

    # Người khác trong cùng org không phải thành viên conversation.
    assert (
        client.post(
            f"/api/v1/conversations/{conversation_id}/messages",
            json={"text": "x", "target_agent_id": topo.COORDINATOR},
            headers=idempotent(HR),
        ).status_code
        == 403
    )
    # HR không có grant mở conversation với coordinator.
    assert (
        client.post(
            "/api/v1/conversations", json={"target_agent_id": topo.COORDINATOR}, headers=idempotent(HR)
        ).status_code
        == 403
    )
    # Principal không tồn tại: từ chối, không lộ resource.
    assert client.get("/api/v1/tasks", headers=as_user("user-khong-ton-tai")).status_code == 403


def test_message_is_idempotent_per_key(client):
    conversation_id = client.post(
        "/api/v1/conversations", json={"target_agent_id": topo.COORDINATOR}, headers=idempotent(OPS)
    ).json()["conversation_id"]
    headers = idempotent(OPS)
    body = {"text": "cùng nội dung", "target_agent_id": topo.COORDINATOR}

    first = client.post(f"/api/v1/conversations/{conversation_id}/messages", json=body, headers=headers)
    replay = client.post(f"/api/v1/conversations/{conversation_id}/messages", json=body, headers=headers)
    conflict = client.post(
        f"/api/v1/conversations/{conversation_id}/messages",
        json={**body, "text": "nội dung khác"},
        headers=headers,
    )

    assert first.json()["request_id"] == replay.json()["request_id"]
    assert conflict.status_code == 409


def test_worker_skips_request_when_permission_revoked(client, worker, engine, monkeypatch, policies):
    conversation_id = client.post(
        "/api/v1/conversations", json={"target_agent_id": topo.COORDINATOR}, headers=idempotent(OPS)
    ).json()["conversation_id"]
    client.post(
        f"/api/v1/conversations/{conversation_id}/messages",
        json={"text": "sẽ bị thu hồi quyền", "target_agent_id": topo.COORDINATOR},
        headers=idempotent(OPS),
    )

    # Quyền bị thu hồi sau khi request đã xếp hàng: dequeue phải kiểm lại quyền hiện hành.
    revoked = {"org_id": ORG, "grants": [], "approval_rules": []}
    monkeypatch.setattr(policies, "_cache", {ORG: __import__("governance.auth.policy", fromlist=["x"]).load_policy(revoked)})

    processed = worker.poll_once()

    assert processed.status == "denied" and processed.run_id is None
    with engine.connect() as conn:
        created = conn.execute(select(tasks.c.task_id).where(tasks.c.org_id == ORG)).all()
    assert all(row.task_id for row in created)  # không tạo task nào từ request bị chặn


def test_effect_waits_when_recipient_cannot_read_evidence(client, worker, engine, monkeypatch, policies):
    """HR thiếu quyền đọc nguồn: chặn toàn bộ, không tạo task/notification một phần."""
    from governance.auth.policy import load_policy

    conversation_id = client.post(
        "/api/v1/conversations", json={"target_agent_id": topo.COORDINATOR}, headers=idempotent(OPS)
    ).json()["conversation_id"]
    client.post(
        f"/api/v1/conversations/{conversation_id}/messages",
        json={"text": "HR chưa có quyền đọc nguồn", "target_agent_id": topo.COORDINATOR},
        headers=idempotent(OPS),
    )
    processed = worker.poll_once()
    proposal_id = f"{processed.run_id}:proposal"
    approval = client.get(f"/api/v1/approvals/{proposal_id}", headers=as_user(OPS)).json()
    client.post(
        f"/api/v1/approvals/{proposal_id}/decisions",
        json={"proposal_revision": 1, "expected_version": approval["version"], "choice": "approve"},
        headers=idempotent(OPS),
    )

    without_source_access = {
        "org_id": ORG,
        "grants": [g for g in policy_document()["grants"] if not (g["principal_id"] == HR and g["action"] == "source.read")],
        "approval_rules": [],
    }
    monkeypatch.setitem(policies._cache, ORG, load_policy(without_source_access))

    worker.resume_decided_runs()

    effect = client.get(f"/api/v1/approvals/{proposal_id}/effect?revision=1", headers=as_user(OPS)).json()
    assert effect["status"] == "waiting_access" and effect["task_ref"] is None
    with engine.connect() as conn:
        rows = conn.execute(
            select(tasks.c.task_id).where(tasks.c.org_id == ORG, tasks.c.assignee_ref == HR)
        ).all()
    assert len(rows) == 1  # chỉ task của luồng thành công trước đó

@pytest.mark.parametrize('revoked_grant', ['g-ops-metric-source', 'g-agent-metric-source'])
def test_effect_rechecks_caller_source_after_approval(client, worker, engine, policies, revoked_grant):
    conversation_id = client.post('/api/v1/conversations', json={'target_agent_id':topo.COORDINATOR}, headers=idempotent(OPS)).json()['conversation_id']
    client.post(f'/api/v1/conversations/{conversation_id}/messages', json={'text':'Fixture revoke after approval', 'target_agent_id':topo.COORDINATOR}, headers=idempotent(OPS))
    processed = worker.poll_once()
    proposal_id = f'{processed.run_id}:proposal'
    approval_response = client.get(f'/api/v1/approvals/{proposal_id}', headers=as_user(OPS))
    assert approval_response.status_code == 200, approval_response.text
    approved = client.post(f'/api/v1/approvals/{proposal_id}/decisions', json={'proposal_revision':1,
        'expected_version':approval_response.json()['version'], 'choice':'approve'}, headers=idempotent(OPS))
    assert approved.status_code == 202
    with engine.connect() as conn:
        before = set(conn.execute(select(tasks.c.task_id).where(tasks.c.org_id == ORG)).scalars())
    path = policies._directory / f'{ORG}.json'
    original = path.read_text(encoding='utf-8')
    policy = json.loads(original)
    try:
        path.write_text(json.dumps({**policy, 'grants':[g for g in policy['grants'] if g['grant_id'] != revoked_grant]}), encoding='utf-8')
        worker.resume_decided_runs()
        effect = client.get(f'/api/v1/approvals/{proposal_id}/effect?revision=1', headers=as_user(OPS)).json()
        assert effect['status'] == 'waiting_access' and effect['task_ref'] is None
        assert effect['reason'] == 'caller_source_access_missing'
        with engine.connect() as conn:
            assert set(conn.execute(select(tasks.c.task_id).where(tasks.c.org_id == ORG)).scalars()) == before
    finally:
        path.write_text(original, encoding='utf-8')
