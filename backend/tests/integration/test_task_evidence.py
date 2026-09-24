"""PostgreSQL/API: nội dung đã duyệt và quyền evidence hiện hành.

Chỉ seed test (org tổng hợp, policy viết tay); flow approval/effect và source viewer theo binding của
Template được kiểm trong `test_template_platform`. Source ref dựng bằng `file_source_ref`, không
đọc file fixture nào của repo.
"""
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select, update

from api.main import create_app
from domain.canonical import content_digest, proposal_content_digest
from governance.auth.policy import load_policy
from governance.auth.repository import FilePolicyRepository
from harness.runtime.types import EffectPayload, Observation
from integrations.file_source import file_source_ref
from persistence.schema import assignments, effects, notifications, proposals, receipts, runs, tasks
from task_services.platform import PlatformServices



def _source_ref(source_id, content, *, version):
    return file_source_ref(source_id, json.dumps(content, sort_keys=True, ensure_ascii=False), version=version)


@pytest.fixture
def evidence_case(engine, tmp_path, monkeypatch):
    monkeypatch.setenv('CAI_DEV_IDENTITY', '1')
    monkeypatch.setenv('CAI_ENV', 'test')
    org, ops, hr, other, agent = [f'{prefix}_{uuid4().hex}' for prefix in ('org', 'ops', 'hr', 'other', 'agent')]
    refs = [_source_ref('fixture-metric-table', [{'row_id': 'r1', 'value': 1}], version='v1'),
            _source_ref('fixture-document', {'title': 'Tài liệu tổng hợp'}, version='v1')]
    grants = [{'grant_id': 'task', 'principal_type': 'user', 'principal_id': hr,
               'action': 'task.read', 'resource_type': 'task', 'resource_id': hr},
              {'grant_id': 'inbox', 'principal_type': 'user', 'principal_id': hr,
               'action': 'notification.read', 'resource_type': 'notification', 'resource_id': hr}]
    grants += [{'grant_id': f'source-{i}', 'principal_type': 'user', 'principal_id': hr,
                'action': 'source.read', 'resource_type': 'source', 'resource_id': ref.source_id}
               for i, ref in enumerate(refs)]
    policy_doc = {'org_id': org, 'grants': grants, 'approval_rules': []}
    (tmp_path / f'{org}.json').write_text(json.dumps(policy_doc), encoding='utf-8')
    policies = FilePolicyRepository(tmp_path)
    services = PlatformServices(engine, policies=policies)
    for principal, kind in [(ops,'user'), (hr,'user'), (other,'user'), (agent,'agent')]:
        services.identities.ensure_principal(org_id=org, principal_id=principal, kind=kind, display_name=principal)
    scope = services.identities.create_scope(org_id=org, initiator_user_id=ops, agent_id=agent, entries=[])
    run, proposal, effect, task, notification = [f'{prefix}_{uuid4().hex}' for prefix in ('run', 'proposal', 'effect', 'task', 'ntf')]
    payload = EffectPayload(title='Fixture approved task', summary='Fixture approved summary',
        observations=[Observation(statement='Fixture observation', source_refs=[refs[0].source_id])],
        requested_followup='Fixture approved follow-up',
        source_refs=[ref.source_id for ref in refs]).model_dump(mode='json')
    with engine.begin() as conn:
        conn.execute(insert(runs).values(run_id=run, org_id=org, initiator_id=ops, agent_id=agent,
            objective='Fixture', execution_scope_ref=scope, status='succeeded'))
        conn.execute(insert(proposals).values(proposal_id=proposal, revision=1, org_id=org, run_id=run,
            action='assign_task', recipient_ref=hr, approver_ref=ops, payload_ref=f'payload-{proposal}',
            payload=payload, status='approved', expires_at=datetime.now(UTC)+timedelta(hours=1),
            content_digest=proposal_content_digest(action='assign_task', recipient_ref=hr, canonical_payload=payload)))
        conn.execute(insert(effects).values(effect_key=effect, org_id=org, proposal_id=proposal,
            proposal_revision=1, requester_id=ops, run_id=run, payload_digest=content_digest(payload), status='succeeded'))
        conn.execute(insert(tasks).values(task_id=task, org_id=org, requester_id=ops, assignee_ref=hr,
            objective=payload['title'], result_payload={'effect_payload':payload}, status='open'))
        conn.execute(insert(notifications).values(notification_id=notification, org_id=org, recipient_id=hr,
            sequence=1, kind='task.assigned', target_ref=task, summary=payload['title'], source_effect_key=effect))
        conn.execute(insert(receipts).values(effect_key=effect, org_id=org, proposal_id=proposal,
            proposal_revision=1, task_id=task, notification_id=notification))
        conn.execute(insert(assignments).values(assignment_id=f'asg-{run}', org_id=org, parent_run_id=run,
            child_run_id=f'child-{run}', delegation_key='fixture', target_agent_id=agent,
            objective='Fixture source', input_refs=[], allowed_scope_ref=scope, status='completed', result={
                'metrics_results':[{'source_refs':[refs[0].model_dump(mode='json')]}],
                'knowledge_results':[{'evidence':[{'source_ref':refs[1].model_dump(mode='json')}]}]}))
    app = create_app(); app.state.services = services
    with TestClient(app) as client:
        yield {'client':client, 'hr':hr, 'other':other, 'task':task, 'payload':payload,
               'refs':refs, 'policies':policies, 'policy_doc':policy_doc, 'org':org, 'policy_path':tmp_path / f'{org}.json'}


def test_task_detail_returns_exact_approved_payload_and_trusted_sources(evidence_case):
    c = evidence_case
    response = c['client'].get(f"/api/v1/tasks/{c['task']}/detail", headers={'X-Dev-User':c['hr']})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body['canonical_payload'] == c['payload']
    assert body['task']['status'] == 'open'
    assert {ref['content_hash'] for ref in body['source_refs']} == {ref.content_hash for ref in c['refs']}
    assert body['proposal_revision'] == 1
    assert c['client'].get(f"/api/v1/tasks/{c['task']}/detail", headers={'X-Dev-User':c['other']}).status_code == 403


def test_revoked_source_blocks_entire_detail_and_direct_source(evidence_case, monkeypatch):
    c = evidence_case
    policy = {**c['policy_doc'], 'grants':[g for g in c['policy_doc']['grants'] if g['grant_id'] != 'source-0']}
    c['policy_path'].write_text(json.dumps(policy), encoding='utf-8')
    response = c['client'].get(f"/api/v1/tasks/{c['task']}/detail", headers={'X-Dev-User':c['hr']})
    assert response.status_code == 403
    assert 'Fixture approved summary' not in response.text
    assert c['client'].get(f"/api/v1/tasks/{c['task']}", headers={'X-Dev-User':c['hr']}).status_code == 403
    listing = c['client'].get('/api/v1/tasks', headers={'X-Dev-User':c['hr']})
    assert 'Fixture approved task' not in listing.text
    notices = c['client'].get('/api/v1/notifications', headers={'X-Dev-User':c['hr']})
    assert notices.status_code == 200 and 'Fixture approved task' not in notices.text
    source = c['refs'][0]
    assert c['client'].get(f'/api/v1/sources/{source.source_id}', params={'expected_hash':source.content_hash},
                          headers={'X-Dev-User':c['hr']}).status_code == 403


def test_source_endpoint_has_no_file_fallback_without_template(evidence_case):
    """Org không có Template: source viewer không đọc file cố định nào; quyền vẫn kiểm trước."""
    c = evidence_case
    for source in c['refs']:
        response = c['client'].get(f'/api/v1/sources/{source.source_id}', params={'expected_hash':source.content_hash}, headers={'X-Dev-User':c['hr']})
        assert response.status_code == 409, response.text
        assert response.json()['code'] == 'template_not_configured'
        denied = c['client'].get(f'/api/v1/sources/{source.source_id}', params={'expected_hash':source.content_hash}, headers={'X-Dev-User':c['other']})
        assert denied.status_code == 403


def test_mutated_task_copy_is_not_presented_as_approved(evidence_case, engine):
    c = evidence_case
    with engine.begin() as conn:
        conn.execute(update(tasks).where(tasks.c.task_id == c['task']).values(result_payload={'effect_payload':{**c['payload'],'summary':'unapproved'}}))
    response = c['client'].get(f"/api/v1/tasks/{c['task']}/detail", headers={'X-Dev-User':c['hr']})
    assert response.status_code == 409
    assert 'unapproved' not in response.text

from test_basic_chat import chat
from persistence.schema import messages


def test_history_redacts_revoked_content_but_keeps_access_prompt(chat):
    ref = _source_ref('fixture-restricted', [], version='v1')
    policy_path = chat.tmp_path / f'{chat.org}.json'
    document = json.loads(policy_path.read_text())
    grant = dict(grant_id='source-access', principal_type='user', principal_id=chat.owner,
                 action='source.read', resource_type='source', resource_id=ref.source_id)
    policy_path.write_text(json.dumps({**document, 'grants':[*document['grants'], grant]}), encoding='utf-8')
    with chat.engine.begin() as conn:
        conn.execute(insert(messages).values(message_id=f'sensitive-{chat.org}', org_id=chat.org,
            conversation_id=chat.conv, sequence=1, author_ref=chat.agent,
            text='RESTRICTED_ROW_SUMMARY', content_ref='restricted-output', source_refs=[ref.model_dump(mode='json')]))
        conn.execute(insert(messages).values(message_id=f'generic-{chat.org}', org_id=chat.org,
            conversation_id=chat.conv, sequence=2, author_ref=chat.agent, text='Hãy xử lý quyền truy cập', source_refs=[]))
    assert chat.history()[0]['text'] == 'RESTRICTED_ROW_SUMMARY'
    policy_path.write_text(json.dumps(document), encoding='utf-8')
    history = chat.history()
    assert history[0]['sequence'] == 1 and history[1]['text'] == 'Hãy xử lý quyền truy cập'
    assert history[0]['source_refs'] == [] and history[0]['content_ref'] is None
    assert 'RESTRICTED_ROW_SUMMARY' not in str(history)
    assert 'fixture-restricted' not in str(history)


def test_approval_read_checks_sources_inside_observations(evidence_case, engine):
    c = evidence_case
    with engine.connect() as conn:
        row = conn.execute(select(proposals).where(proposals.c.org_id == c['org'])).mappings().one()
    ops = row['approver_ref']
    grants = [*c['policy_doc']['grants'], dict(grant_id='approval-read', principal_type='user', principal_id=ops,
        action='approval.read', resource_type='approval', resource_id=ops)]
    grants += [dict(grant_id=f'ops-source-{i}', principal_type='user', principal_id=ops,
        action='source.read', resource_type='source', resource_id=ref.source_id) for i, ref in enumerate(c['refs'])]
    c['policy_path'].write_text(json.dumps({**c['policy_doc'], 'grants':grants}), encoding='utf-8')
    # Nội dung có citation lồng trong observation, không cần lặp ở top level.
    with engine.begin() as conn:
        conn.execute(update(proposals).where(proposals.c.org_id == c['org']).values(payload={**row['payload'], 'source_refs':[]}))
    url = f"/api/v1/approvals/{row['proposal_id']}"
    assert c['client'].get(url, headers={'X-Dev-User':ops}).status_code == 200
    c['policy_path'].write_text(json.dumps({**c['policy_doc'], 'grants':[g for g in grants if g['grant_id'] != 'ops-source-0']}), encoding='utf-8')
    response = c['client'].get(url, headers={'X-Dev-User':ops})
    assert response.status_code == 403
    assert c['payload']['summary'] not in response.text
    # Status endpoint không trả output/report/payload riêng sau revoke.
    with engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.run_id == row['run_id']).values(output={'summary':'RESTRICTED_SUMMARY', 'report':c['payload']}))
    run = c['client'].get(f"/api/v1/runs/{row['run_id']}", headers={'X-Dev-User':ops})
    assert run.status_code == 200
    assert 'RESTRICTED_SUMMARY' not in run.text and c['payload']['summary'] not in run.text
