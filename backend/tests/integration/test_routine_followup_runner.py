"""Runner thật + PostgreSQL + HTTP; model scripted, nguồn fixture rõ nhãn."""
import json
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from api.main import create_app
from governance.auth.repository import FilePolicyRepository
from harness.coordination import runner
from harness.runtime.types import (DelegateOutcome, DelegationRequest, FinalOutcome, HumanRequestOutcome,
    ToolRequestOutcome, MetricQuery, KnowledgeQuery, Report, Observation, ProposalDraft, HandoffPayload)
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import runs, messages
from task_services.platform import PlatformServices

CONFIG = Path(__file__).resolve().parents[3] / 'configs'
OPS, HR = 'user-van-hanh', 'user-nhan-luc'
HEADLINE, COORD = 'agent-headline', 'agent-coordinator'
METRICS, KB = 'agent-sharepoint-specialist', 'agent-kb-specialist'

class FlowModel:
    def __init__(self):
        self.contexts = []

    def decide(self, c):
        self.contexts.append(c)
        def delegate(aid, key):
            return DelegationRequest(delegation_key=key, target_agent_id=aid,
                objective='FIXTURE kiểm thử flow; không chốt metric nghiệp vụ', allowed_scope_ref='ignored')
        if c.agent_id == HEADLINE:
            return DelegateOutcome(assignments=[delegate(COORD, 'investigation')])
        if c.agent_id == COORD and c.phase == 'plan':
            return DelegateOutcome(assignments=[delegate(METRICS, 'metrics'), delegate(KB, 'knowledge')])
        if c.agent_id == METRICS:
            if c.metrics_results:
                return FinalOutcome(summary='Đã đọc fixture số liệu')
            return ToolRequestOutcome(tool='read_metrics', metric_query=MetricQuery(
                metric_id='tai_xe_khong_hoat_dong', window_start='2026-09-14', window_end='2026-09-18', region_ids=['khu-vuc-a']))
        if c.agent_id == KB:
            if c.knowledge_results:
                return FinalOutcome(summary='Đã đọc fixture hướng dẫn')
            return ToolRequestOutcome(tool='retrieve_evidence', knowledge_query=KnowledgeQuery(
                query='trạng thái tài xế', corpus_refs=['fixture-corpus-nghiep-vu']))
        source_ids = []
        for child in c.child_results.values():
            for metric in child.metrics_results:
                source_ids += [s.source_id for s in metric.source_refs]
            for knowledge in child.knowledge_results:
                source_ids += [e.source_ref.source_id for e in knowledge.evidence]
        observation = Observation(statement='Báo cáo kiểm thử từ fixture, chưa phải kết luận nghiệp vụ.', source_refs=source_ids)
        report = Report(observations=[observation], source_refs=source_ids, limitations=['Dữ liệu mô phỏng.'])
        return HumanRequestOutcome(wait_reason='approval', report=report, proposal=ProposalDraft(
            action='create_hr_handoff', recipient_ref=HR, payload=HandoffPayload(
                title='[Mô phỏng] Yêu cầu kiểm tra', summary='Kiểm thử handoff', observations=[observation],
                requested_followup='Kiểm tra fixture', source_refs=source_ids, assignee_user_id=HR)))


def test_routine_followup_through_actual_runner_and_child_approval(engine, database_url, monkeypatch):
    monkeypatch.setenv('CAI_DEV_IDENTITY', '1')
    monkeypatch.setenv('CAI_ENV', 'test')
    monkeypatch.setenv('OPENAI_API_KEY', 'test-only-not-sent')
    monkeypatch.setenv('CAI_CONFIG_DIR', str(CONFIG))
    policies = FilePolicyRepository(CONFIG / 'policies')
    services = PlatformServices(engine, policies=policies)
    for pid, kind in [(OPS,'user'),(HR,'user'),('user-khong-quyen','user'),(HEADLINE,'agent'),(COORD,'agent'),(METRICS,'agent'),(KB,'agent')]:
        services.identities.ensure_principal(org_id='org-cai-demo', principal_id=pid, kind=kind, display_name=pid)
    model = FlowModel()
    monkeypatch.setattr(runner, 'OpenAIModelPort', lambda *args, **kwargs: model)
    settings = runner.RunnerSettings(CONFIG, CONFIG/'policies', 'org-cai-demo', .1, 10, 1000, timedelta(hours=1), 100)
    app = create_app(); app.state.services = services
    def headers(user=OPS):
        return {'X-Dev-User': user, 'Idempotency-Key': uuid.uuid4().hex}
    with postgres_checkpointer(database_url) as cp, TestClient(app) as client:
        worker = runner.build_worker(engine, cp, settings)
        response = client.post('/api/v1/routines', headers=headers(), json={
            'agent_id': HEADLINE, 'task_content':'Đọc headline mô phỏng', 'schedule':'09:00',
            'timezone':'Asia/Ho_Chi_Minh', 'enabled':True})
        assert response.status_code == 201, response.text
        routine = response.json(); cid = routine['conversation_id']
        triggered = client.post(f"/api/v1/routines/{routine['routine_id']}/trigger", headers=headers())
        assert triggered.status_code == 202, triggered.text
        alert = worker.poll_once()
        assert alert.status == 'succeeded'
        assert client.get(f"/api/v1/routines/{routine['routine_id']}", headers=headers()).json()['last_occurrence_status']=='succeeded'
        alerts = client.get('/api/v1/notifications',headers=headers()).json()['items']
        assert any(n['kind']=='routine.alert' and n['target_ref']==cid for n in alerts)
        history = client.get(f'/api/v1/conversations/{cid}/messages',headers=headers()).json()['items']
        assert any(m['source_refs'] and m['source_refs'][0]['synthetic'] for m in history)
        assert not model.contexts, 'Routine fixture phải không giả model phân tích tin thật'
        posted = client.post(f'/api/v1/conversations/{cid}/messages', headers=headers(),
            json={'target_agent_id':HEADLINE,'text':'Kiểm tra nội bộ với nguồn fixture và đề xuất chuyển HR.'})
        assert posted.status_code == 202, posted.text
        processed = worker.poll_once()
        assert processed.status == 'waiting_children', processed
        root = client.get(f'/api/v1/runs/{processed.run_id}',headers=headers()).json()
        child_id = root['child_refs'][0]
        child = client.get(f'/api/v1/runs/{child_id}',headers=headers()).json()
        assert child['status']=='waiting_human' and len(child['child_refs'])==2, child
        assert child['proposal_id'] and root['proposal_id'] is None
        assert any('Mô phỏng' in h.text for h in model.contexts[0].history)
        assert next(c for c in model.contexts if c.agent_id==COORD).history == []
        with engine.connect() as conn:
            report_message = conn.execute(select(messages).where(messages.c.run_id==child_id)).one()
            assert report_message.request_id==posted.json()['request_id'] and report_message.source_refs
        proposal = client.get(f"/api/v1/approvals/{child['proposal_id']}",headers=headers()).json()
        decided = client.post(f"/api/v1/approvals/{child['proposal_id']}/decisions",headers=headers(),json={
            'proposal_revision':proposal['revision'], 'expected_version':proposal['version'],'choice':'approve'})
        assert decided.status_code==202, decided.text
        assert worker.resume_decided_runs()[0].status=='succeeded'
        assert client.get(f'/api/v1/runs/{processed.run_id}',headers=headers()).json()['status']=='succeeded'
        hr = client.get('/api/v1/notifications',headers=headers(HR)).json()['items']
        assert any(n['kind']!='approval.requested' for n in hr)
        assert worker.resume_decided_runs()==[]
        # Sau handoff, lượt tiếp theo còn report từ child (root relay không tự xuất message trùng).
        new_turn = client.post(f'/api/v1/conversations/{cid}/messages',headers=headers(),
            json={'target_agent_id':HEADLINE,'text':'Nhắc lại kết quả'}).json()
        context = services.history_for_request(OPS,request_id=new_turn['request_id'])
        assert any('Báo cáo kiểm thử' in h['text'] for h in context)
        with engine.connect() as conn:
            assert conn.execute(select(messages).where(messages.c.run_id==processed.run_id)).first() is None
        # Kết thúc request cuối mà không gọi model, tránh làm bẩn queue test khác.
        services.queue.cancel(org_id='org-cai-demo', request_id=new_turn['request_id'], expected_version=next(r['version'] for r in services.list_requests(OPS, conversation_id=cid) if r['request_id']==new_turn['request_id']))
