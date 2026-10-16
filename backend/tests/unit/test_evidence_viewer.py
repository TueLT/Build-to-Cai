"""Evidence viewer: đọc qua source registry của Template, đúng hash; lineage chỉ từ tool result.

Nguồn là file tổng hợp của Template `_sample`; không có viewer nào đọc file cố định ngoài binding.
"""
from datetime import date
from pathlib import Path

import pytest

from harness.runtime.types import EffectPayload, MetricQuery
from integrations.file_source import file_source_ref
from integrations.source_registry import SourceChanged, TemplateSources, UnknownSource
from knowledge.router import FullContextLoader
from task_services.evidence import resolve_payload_sources, source_refs_from_result
from tests.template_fixtures import load_template_dir
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
SAMPLE = load_template_dir(FIXTURE_TEMPLATES / '_sample')


def _source_ref(source_id, text='', *, version):
    return file_source_ref(source_id, text, version=version)


def payload(source_id):
    return EffectPayload(title='Fixture task', summary='Fixture summary', requested_followup='Fixture check', source_refs=[source_id])


def test_metrics_viewer_serves_exact_version_returned_by_the_tool():
    sources = TemplateSources(SAMPLE)
    result = sources.metrics_port().read_metrics(MetricQuery(
        metric_id='don-xuat-tre', window_start=date(2026, 9, 8), window_end=date(2026, 9, 10),
        dimensions={'kho': ['kho-a']}), scope_ref='scope')
    assert result.status == 'ok' and result.value == 24 and result.dimensions == {'kho': ['kho-a']}
    (ref,) = result.source_refs
    assert ref.source_id == 'metrics_query' and ref.synthetic and ref.locator == 'fixture://metrics_query'
    view = sources.read_source('metrics_query', ref.content_hash)
    assert view['kind'] == 'metrics' and view['source_ref'] == ref.model_dump(mode='json')
    assert len(view['rows']) == 40 and view['rows'][0]['dimensions'] == {'kho': 'kho-a'}
    with pytest.raises(SourceChanged):
        sources.read_source('metrics_query', 'old-hash')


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
    ref = _source_ref('source-a', version='v1')
    assert source_refs_from_result({'summary': {'source_ref': ref.model_dump()}}) == []
    from task_services.platform import Conflict
    with pytest.raises(Conflict):
        resolve_payload_sources(payload('source-a'), [])


def test_source_versions_must_be_unambiguous_and_only_claimed_sources_returned():
    from task_services.platform import Conflict
    a = _source_ref('source-a', version='v1')
    b = _source_ref('source-b', version='v1')
    assert resolve_payload_sources(payload('source-a'), [a, a, b]) == [a.model_dump(mode='json')]
    with pytest.raises(Conflict):
        resolve_payload_sources(payload('source-a'), [a, a.model_copy(update={'content_hash': 'different'})])
