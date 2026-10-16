"""Router knowledge_search và nạp full_context theo corpus của Template (ADR 010 §1, §8, §12).

Index và embedder là fake trong bộ nhớ; không gọi DB/OpenAI. Template là `_sample_b` (tổng hợp).
"""

from pathlib import Path

import httpx
import openai
import pytest
from langgraph.checkpoint.memory import InMemorySaver

from harness.coordination.graphs import build_agent_graph, thread_config
from harness.runtime.types import FinalOutcome, KnowledgeQuery, SourceRef
from integrations.source_registry import TemplateSources
from knowledge.embedding import EmbeddingConfig
from knowledge.indexed import CandidateLists, IndexNotReady, Passage
from knowledge.router import FullContextLoader, KnowledgeRouter, bound_corpora
from tests.template_fixtures import load_template_dir
from tests.template_fixtures import FIXTURE_TEMPLATES

TEMPLATES = FIXTURE_TEMPLATES
SAMPLE_B = load_template_dir(TEMPLATES / "_sample_b")
KB, ORCH, TRIAGE = "kb-researcher", "desk-orchestrator", "triage-lead"
HANDBOOK, GLOSSARY = "service-handbook", "service-glossary"


class FakeEmbedder:
    config = EmbeddingConfig(model="fake", dimension=3, version="v-test")

    def embed(self, texts):
        return [[1.0, 0.0, 0.0] for _ in texts]


def _ref(source_id: str) -> SourceRef:
    return SourceRef(source_id=source_id, connection_ref="fixture_file", provider="fixture",
                     locator=f"fixture://{source_id}", source_version="sha256:x", content_hash="x",
                     citation_ref=source_id, synthetic=True, access_ref=source_id)


class FakeIndex:
    def __init__(self, source_id: str = HANDBOOK, not_ready: bool = False):
        self.calls = []
        self.source_id = source_id
        self.not_ready = not_ready

    def query_lexemes(self, query):
        return query.lower().split()

    def candidates(self, org_id, corpus_id, *, vector, lexemes, embedding_version, limit, min_similarity):
        self.calls.append((org_id, corpus_id, limit, min_similarity, embedding_version))
        if self.not_ready:
            raise IndexNotReady(f"Corpus {corpus_id} chưa được ingest")
        passage = Passage(chunk_id="service-handbook#1. Máy in", passage_locator="Sổ tay > 1. Máy in",
                          content="Nội dung passage RIÊNG TƯ", similarity=0.9, source_ref=_ref(self.source_id))
        return CandidateLists("g-test", [passage], [passage] if lexemes else [])


def access(allowed: set[str]):
    return lambda scope, action, resource_type, resource_id: resource_id in allowed


def router(allowed: set[str], index: FakeIndex | None = None, agent: str = KB) -> KnowledgeRouter:
    return KnowledgeRouter(
        org_id=SAMPLE_B.org_id, corpora=bound_corpora(SAMPLE_B, agent, "indexed"), index=index or FakeIndex(),
        embedder=FakeEmbedder, access_check=access(allowed),
        full_context_ids=[c.corpus_id for c in bound_corpora(SAMPLE_B, agent, "full_context")])


def test_tool_definition_lists_only_bound_and_permitted_indexed_corpora():
    sources = TemplateSources(SAMPLE_B, access_check=access({HANDBOOK, GLOSSARY}))
    options = sources.corpus_options(KB, "scope")
    assert [(o.corpus_id, o.description) for o in options] == [
        (HANDBOOK, next(c.description for c in SAMPLE_B.corpora if c.corpus_id == HANDBOOK))]
    # Corpus bị từ chối không bao giờ được liệt kê; agent không có knowledge_search không có tool definition.
    assert TemplateSources(SAMPLE_B, access_check=access({GLOSSARY})).corpus_options(KB, "scope") == []
    assert sources.corpus_options(ORCH, "scope") == [] and sources.corpus_options(TRIAGE, "scope") == []


def test_omitted_corpus_refs_searches_all_permitted_bound_corpora():
    index = FakeIndex()
    # Sổ tay là corpus cần duyệt (_sample_b): truy xuất chỉ chạy khi đã được duyệt trong run.
    result = router({HANDBOOK}, index).retrieve_evidence(KnowledgeQuery(query="máy in mất kết nối"), scope_ref="scope",
                                                         approved_corpora=frozenset({HANDBOOK}))
    assert result.status == "ok" and result.strategy == "indexed" and result.corpus_refs == [HANDBOOK]
    # Ứng viên mỗi danh sách = CAI_RETRIEVAL_CANDIDATES (mặc định 20), min_similarity của corpus; top_k cắt sau RRF.
    assert index.calls == [(SAMPLE_B.org_id, HANDBOOK, 20, 0.3, "v-test")]
    (evidence,) = result.evidence
    assert evidence.source_ref.source_id == HANDBOOK and evidence.evidence_id.startswith(f"{HANDBOOK}/")


def test_omitted_corpus_refs_with_nothing_permitted_is_denied_without_search():
    index = FakeIndex()
    result = router(set(), index).retrieve_evidence(KnowledgeQuery(query="q"), scope_ref="scope")
    assert result.status == "denied" and not result.evidence and index.calls == []


def test_explicit_denied_corpus_fails_closed_and_never_leaks_excerpt():
    index = FakeIndex()
    result = router({GLOSSARY}, index).retrieve_evidence(
        KnowledgeQuery(query="q", corpus_refs=[HANDBOOK]), scope_ref="scope")
    assert result.status == "denied" and index.calls == []
    assert "RIÊNG TƯ" not in result.model_dump_json()


def test_unbound_or_full_context_corpus_is_not_searched():
    index = FakeIndex()
    unbound = router({HANDBOOK, GLOSSARY, "khac"}, index).retrieve_evidence(
        KnowledgeQuery(query="q", corpus_refs=["khac"]), scope_ref="scope")
    assert unbound.status == "no_evidence" and index.calls == []
    in_context = router({HANDBOOK, GLOSSARY}, index).retrieve_evidence(
        KnowledgeQuery(query="q", corpus_refs=[GLOSSARY]), scope_ref="scope")
    assert in_context.status == "no_evidence" and any("full_context" in item for item in in_context.limitations)


def test_passage_from_another_source_is_dropped_and_index_errors_are_structured():
    approved = frozenset({HANDBOOK})
    mismatched = router({HANDBOOK}, FakeIndex(source_id="corpus-khac")).retrieve_evidence(
        KnowledgeQuery(query="q"), scope_ref="scope", approved_corpora=approved)
    assert mismatched.status == "denied" and "RIÊNG TƯ" not in mismatched.model_dump_json()
    missing = router({HANDBOOK}, FakeIndex(not_ready=True)).retrieve_evidence(KnowledgeQuery(query="q"), scope_ref="scope",
                                                                              approved_corpora=approved)
    assert missing.status == "error" and any("chưa được ingest" in item for item in missing.limitations)


def test_empty_query_is_a_tool_error_and_never_reaches_the_embedder():
    """Query rỗng không có section_refs: lỗi tool để model sửa (provider từ chối embed chuỗi rỗng), không sập run."""
    index = FakeIndex()
    calls = []

    class RecordingEmbedder(FakeEmbedder):
        def embed(self, texts):
            calls.append(texts)
            return super().embed(texts)

    kb = KnowledgeRouter(org_id=SAMPLE_B.org_id, corpora=bound_corpora(SAMPLE_B, KB, "indexed"), index=index,
                         embedder=RecordingEmbedder, access_check=access({HANDBOOK}))
    for text in ("", "   "):
        result = kb.retrieve_evidence(KnowledgeQuery(query=text, corpus_refs=[HANDBOOK]), scope_ref="scope",
                                      approved_corpora=frozenset({HANDBOOK}))
        assert result.status == "error" and "query rỗng" in result.limitations[0]
    assert calls == [] and index.calls == []


def test_provider_error_while_embedding_is_a_tool_error():
    class FailingEmbedder(FakeEmbedder):
        def embed(self, texts):
            request = httpx.Request("POST", "https://api.openai.com/v1/embeddings")
            raise openai.BadRequestError("bad", response=httpx.Response(400, request=request), body=None)

    kb = KnowledgeRouter(org_id=SAMPLE_B.org_id, corpora=bound_corpora(SAMPLE_B, KB, "indexed"), index=FakeIndex(),
                         embedder=FailingEmbedder, access_check=access({HANDBOOK}))
    result = kb.retrieve_evidence(KnowledgeQuery(query="q", corpus_refs=[HANDBOOK]), scope_ref="scope",
                                  approved_corpora=frozenset({HANDBOOK}))
    assert result.status == "error" and result.limitations == ["Không embed được câu hỏi: BadRequestError"]


def _loader(template=SAMPLE_B, allowed=frozenset({HANDBOOK, GLOSSARY}), platform_max=50_000) -> FullContextLoader:
    sources = TemplateSources(template)
    return FullContextLoader(template, documents_for=sources.documents_for, platform_max_tokens=platform_max,
                             access_check=access(set(allowed)))


def test_full_context_is_split_into_heading_sections_for_citation():
    (result,) = _loader().load(KB, "scope")
    assert (result.status, result.strategy, result.corpus_refs) == ("ok", "full_context", [GLOSSARY])
    locators = [item.passage_locator for item in result.evidence]
    assert locators == ["Thuật ngữ bàn dịch vụ (tổng hợp) > Trạng thái phiếu",
                        "Thuật ngữ bàn dịch vụ (tổng hợp) > Mức ưu tiên"]
    assert len({item.evidence_id for item in result.evidence}) == 2
    assert {item.source_ref.source_id for item in result.evidence} == {GLOSSARY}
    assert "Chờ hiện trường" in result.evidence[0].excerpt
    # Orchestrator cũng được bind glossary; triage-lead không có corpus.
    assert [r.corpus_refs for r in _loader().load(ORCH, "scope")] == [[GLOSSARY]]
    assert _loader().load(TRIAGE, "scope") == []


def test_full_context_not_permitted_is_not_loaded():
    assert _loader(allowed={HANDBOOK}).load(KB, "scope") == []


@pytest.mark.parametrize("corpus_cap,platform_cap", [(5, 50_000), (2000, 5)])
def test_full_context_cap_is_enforced_at_load(corpus_cap, platform_cap):
    corpora = tuple(c.model_copy(update={"max_tokens": corpus_cap}) if c.corpus_id == GLOSSARY else c
                    for c in SAMPLE_B.corpora)
    template = SAMPLE_B.model_copy(update={"corpora": corpora})
    (result,) = _loader(template, platform_max=platform_cap).load(KB, "scope")
    assert result.status == "error" and result.evidence == []
    assert any("vượt cap full_context" in item for item in result.limitations)


def test_specialist_receives_full_context_before_first_act():
    seen = []

    class Model:
        def decide(self, context):
            seen.append(context)
            return FinalOutcome(summary="đã đọc thuật ngữ")

    graph = build_agent_graph(model=Model(), checkpointer=InMemorySaver(), context_loader=_loader())
    graph.invoke({"run_id": "run-1", "agent_id": KB, "objective": "o", "scope_ref": "scope"}, thread_config("run-1"))
    (context,) = seen
    assert [r.strategy for r in context.knowledge_results] == ["full_context"]
    state = graph.get_state(thread_config("run-1")).values
    assert state["status"] == "succeeded" and state["knowledge_results"][0]["corpus_refs"] == [GLOSSARY]
