"""Evidence viewer: đọc đúng hash và chỉ resolve lineage của tool, không đọc file theo locator."""
from pathlib import Path

import pytest

from harness.runtime.types import HandoffPayload
from integrations.fixtures import _source_ref
from task_services.evidence import read_fixture_source, resolve_payload_sources, source_refs_from_result
from task_services.platform import Conflict, NotFound

FIXTURES = Path(__file__).resolve().parents[3] / 'configs' / 'fixtures'


def payload(source_id):
    return HandoffPayload(title='Fixture task', summary='Fixture summary', requested_followup='Fixture check',
                          assignee_user_id='fixture-hr', source_refs=[source_id])


def test_fixture_content_hash_matches_tool_port_sources():
    import json
    metrics = json.loads((FIXTURES / 'metrics.json').read_text(encoding='utf-8'))
    ref = _source_ref(metrics['source_id'], metrics['rows'], version=metrics['version'])
    result = read_fixture_source(FIXTURES, ref.source_id, ref.content_hash)
    assert result['rows'] == metrics['rows']
    assert result['source_ref'] == ref.model_dump(mode='json')
    assert result['source_ref']['synthetic'] is True
    assert 'definitions' not in result  # hash cũ chỉ bao phủ rows, không gắn nhãn definitions mới như nguồn cũ.


def test_knowledge_passage_uses_exact_document_hash():
    import json
    data = json.loads((FIXTURES / 'knowledge.json').read_text(encoding='utf-8'))
    document = data['documents'][0]
    ref = _source_ref(document['document_id'], document, version=data['version'])
    result = read_fixture_source(FIXTURES, ref.source_id, ref.content_hash)
    assert result['body'] == document['text']
    assert result['passage_locator'] == document['locator']
    with pytest.raises(Conflict):
        read_fixture_source(FIXTURES, ref.source_id, 'old-hash')


def test_arbitrary_source_id_cannot_become_a_file_path():
    with pytest.raises(NotFound):
        read_fixture_source(FIXTURES, '../../.env', 'hash')


def test_model_only_reference_does_not_count_as_tool_lineage():
    ref = _source_ref('source-a', [], version='v1')
    assert source_refs_from_result({'summary': {'source_ref': ref.model_dump()}}) == []
    with pytest.raises(Conflict):
        resolve_payload_sources(payload('source-a'), [])


def test_source_versions_must_be_unambiguous_and_only_claimed_sources_returned():
    a = _source_ref('source-a', [], version='v1')
    b = _source_ref('source-b', [], version='v1')
    assert resolve_payload_sources(payload('source-a'), [a, a, b]) == [a.model_dump(mode='json')]
    with pytest.raises(Conflict):
        resolve_payload_sources(payload('source-a'), [a, a.model_copy(update={'content_hash':'different'})])


def test_fixture_read_is_bounded(tmp_path):
    from task_services.evidence import MAX_FIXTURE_BYTES
    (tmp_path / 'metrics.json').write_bytes(b' ' * (MAX_FIXTURE_BYTES + 1))
    with pytest.raises(Conflict):
        read_fixture_source(tmp_path, 'source-a', 'hash')
