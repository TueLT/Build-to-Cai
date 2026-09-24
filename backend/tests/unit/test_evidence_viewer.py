"""Evidence viewer: đọc qua source registry của Template, đúng hash; lineage chỉ từ tool result.

Nguồn là file tổng hợp của Template `_sample`; org legacy giữ viewer trên file fixture cố định.
"""
from datetime import date
from pathlib import Path

import pytest

from harness.runtime.types import EffectPayload, MetricQuery
from integrations.fixtures import _source_ref
from integrations.legacy_sources import MAX_FIXTURE_BYTES, LegacySourceError, read_legacy_source
from integrations.source_registry import SourceChanged, TemplateSources, UnknownSource
from knowledge.router import FullContextLoader
from task_services.evidence import resolve_payload_sources, source_refs_from_result
from template.loader import load_template_dir

REPO = Path(__file__).resolve().parents[3]
SAMPLE = load_template_dir(REPO / 'templates' / '_sample')
LEGACY_FIXTURES = REPO / 'configs' / 'fixtures'


def payload(source_id):
    return EffectPayload(title='Fixture task', summary='Fixture summary', requested_followup='Fixture check', source_refs=[source_id])


def test_metrics_viewer_serves_exact_version_returned_by_the_tool():
    sources = TemplateSources(SAMPLE)
    result = sources.metrics_port().read_metrics(MetricQuery(
        metric_id='don-xuat-tre', window_start=date(2026, 9, 8), window_end=date(2026, 9, 10),
        dimensions={'kho': ['kho-a']}), scope_ref='scope')
    assert result.status == 'ok' and result.value == 24 and result.dimensions == {'kho': ['kho-a']}
    (ref,) = result.source_refs
    assert ref.source_id == 'read_metrics' and ref.synthetic and ref.locator == 'fixture://read_metrics'
    view = sources.read_source('read_metrics', ref.content_hash)
    assert view['kind'] == 'metrics' and view['source_ref'] == ref.model_dump(mode='json')
    assert len(view['rows']) == 40 and view['rows'][0]['dimensions'] == {'kho': 'kho-a'}
    with pytest.raises(SourceChanged):
        sources.read_source('read_metrics', 'old-hash')


def test_corpus_viewer_matches_full_context_citation():
    sources = TemplateSources(SAMPLE)
    loader = FullContextLoader(SAMPLE, documents_for=sources.documents_for, platform_max_tokens=50_000)
    (result,) = loader.load('policy-reader', 'scope')
    ref = result.evidence[0].source_ref
    view = sources.read_source('stock-policy', ref.content_hash)
    assert view['kind'] == 'knowledge' and view['source_ref'] == ref.model_dump(mode='json')
    assert view['body'] == SAMPLE.files['fixtures/stock-policy.md']
    # Lineage của corpus full_context mà agent tự nạp tái lập được từ Template đã pin.
    assert sources.context_refs('policy-reader') == [ref] and sources.context_refs('stock-analyst') == []


@pytest.mark.parametrize('source_id', ['../../.env', 'fixtures/stock-policy.md', 'sample-stock-metrics', 'unknown'])
def test_arbitrary_source_id_cannot_become_a_file_path(source_id):
    with pytest.raises(UnknownSource):
        TemplateSources(SAMPLE).read_source(source_id, 'hash')


def test_model_only_reference_does_not_count_as_tool_lineage():
    ref = _source_ref('source-a', [], version='v1')
    assert source_refs_from_result({'summary': {'source_ref': ref.model_dump()}}) == []
    from task_services.platform import Conflict
    with pytest.raises(Conflict):
        resolve_payload_sources(payload('source-a'), [])


def test_source_versions_must_be_unambiguous_and_only_claimed_sources_returned():
    from task_services.platform import Conflict
    a = _source_ref('source-a', [], version='v1')
    b = _source_ref('source-b', [], version='v1')
    assert resolve_payload_sources(payload('source-a'), [a, a, b]) == [a.model_dump(mode='json')]
    with pytest.raises(Conflict):
        resolve_payload_sources(payload('source-a'), [a, a.model_copy(update={'content_hash': 'different'})])


def test_legacy_viewer_keeps_fixed_files_and_bounds():
    import json
    metrics = json.loads((LEGACY_FIXTURES / 'metrics.json').read_text(encoding='utf-8'))
    ref = _source_ref(metrics['source_id'], metrics['rows'], version=metrics['version'])
    assert read_legacy_source(LEGACY_FIXTURES, ref.source_id, ref.content_hash)['rows'] == metrics['rows']
    with pytest.raises(LegacySourceError) as changed:
        read_legacy_source(LEGACY_FIXTURES, ref.source_id, 'old-hash')
    assert changed.value.kind == 'changed'
    with pytest.raises(LegacySourceError) as missing:
        read_legacy_source(LEGACY_FIXTURES, '../../.env', 'hash')
    assert missing.value.kind == 'not_found'


def test_legacy_fixture_read_is_bounded(tmp_path):
    (tmp_path / 'metrics.json').write_bytes(b' ' * (MAX_FIXTURE_BYTES + 1))
    with pytest.raises(LegacySourceError) as error:
        read_legacy_source(tmp_path, 'source-a', 'hash')
    assert error.value.kind == 'too_large'
