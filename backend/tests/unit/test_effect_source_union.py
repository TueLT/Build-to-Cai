"""Gate bàn giao phải xét citation lồng trong observation/hypothesis."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from domain.canonical import proposal_content_digest
from governance.approvals.records import ProposalRecord
from governance.auth.actions import Action
from governance.auth.context import ExecutionContext
from harness.runtime.types import EffectPayload, EffectRequest, Observation, Hypothesis
from persistence.effect import EffectContext
from persistence.effect_gates import PolicyEffectGates


@pytest.mark.parametrize('denied_principal', ['ops', 'hr'])
@pytest.mark.parametrize('kind', ['observation', 'hypothesis'])
def test_nested_citation_current_source_access_stops_effect(monkeypatch, kind, denied_principal):
    payload = EffectPayload(title='Fixture', summary='Fixture', requested_followup='Fixture',
        observations=[Observation(statement='Fixture', source_refs=['nested-source'])] if kind == 'observation' else [],
        hypotheses=[Hypothesis(statement='Fixture', basis='Fixture', needs_verification='Fixture', source_refs=['nested-source'])] if kind == 'hypothesis' else [],
        source_refs=[])
    proposal = ProposalRecord(org_id='org', proposal_id='p', revision=1, status='approved', action='assign_task',
        recipient_ref='hr', approver_ref='ops', payload_ref='payload', expires_at=datetime.now(UTC)+timedelta(hours=1), version=0,
        content_digest=proposal_content_digest(action='assign_task', recipient_ref='hr', canonical_payload=payload.model_dump(mode='json')))
    caller = ExecutionContext(context_id='c', org_id='org', initiator_user_id='ops', actor_agent_id='agent',
        actor_chain=('agent',), run_id='run', execution_scope_ref='scope')
    hr = ExecutionContext(context_id='hr', org_id='org', initiator_user_id='hr')
    resolver = SimpleNamespace(resolve_run_context=lambda *args: caller, resolve_viewer_context=lambda *args: hr)
    checked = []
    def authorize(context, action, resource, payload_digest=None):
        checked.append((context.initiator_user_id, action, resource.resource_id))
        return SimpleNamespace(allowed=not (action == Action.SOURCE_READ and context.initiator_user_id == denied_principal))
    monkeypatch.setattr('persistence.effect_gates.AuditedAuthorizer', lambda *args: SimpleNamespace(authorize=authorize))
    monkeypatch.setattr('persistence.effect_gates.PolicyEvaluator', lambda *args: None)
    gate = PolicyEffectGates(None, resolver=resolver, policies=SimpleNamespace(current_policy=lambda _: None),
        approvals=SimpleNamespace(get_proposal=lambda *args: proposal,
                                  approved_content=lambda *args: (payload.model_dump(mode='json'), proposal.content_digest)),
        effect_definition=lambda *args: None)  # effect task (không pin Template trong test thuần)
    request = EffectRequest(effect_key='effect', effect_type='assign_task', proposal_id='p', proposal_revision=1, run_id='run', recipient_ref='hr', source_task_id=None, payload=payload)
    verdict = gate(None, EffectContext('org', 'ops', request))
    assert not verdict.passed and verdict.status == 'waiting_access'
    assert (denied_principal, Action.SOURCE_READ, 'nested-source') in checked
