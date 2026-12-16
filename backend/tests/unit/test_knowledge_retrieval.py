"""Truy xuất hybrid + rerank LLM (ADR 010, sửa đổi 01/10/2026): RRF, truy vấn từ khóa, rerank và fallback, cấu hình env.

Không gọi DB/OpenAI: index, embedder, client model đều giả trong bộ nhớ. Truy vấn từ khóa trên Postgres thật (không dấu,
mã) nằm ở `tests/integration/test_knowledge_hybrid.py`.
"""

from types import SimpleNamespace

import httpx
import pytest
from openai import BadRequestError

from harness.runtime.budget import usage_capture
from harness.runtime.types import KnowledgeQuery, SourceRef
from knowledge.indexed import MAX_QUERY_LEXEMES, CandidateLists, Passage, tsquery_literal
from knowledge.retrieval import (
    OpenAIReranker, RerankError, RerankResult, RetrievalPipeline, _RerankOutput, _Score, openai_reranker, parse_scores,
    rank, rerank_input, rerank_pool, rrf_fuse,
)
from knowledge.router import KnowledgeRouter
from runtime_config import ConfigurationError, RetrievalSettings, retrieval_settings
from template.model import Corpus

ORG = "org-test"
RETRIEVAL_ENVS = ("CAI_RETRIEVAL_MODE", "CAI_RETRIEVAL_CANDIDATES", "CAI_RETRIEVAL_RRF_K", "CAI_RERANK_ENABLED",
                  "CAI_RERANK_MODEL", "CAI_RERANK_CANDIDATES", "CAI_RERANK_TIMEOUT_SECONDS", "CAI_RERANK_MIN_SCORE")


def _ref(corpus_id: str) -> SourceRef:
    return SourceRef(source_id=corpus_id, connection_ref="fixture_file", provider="fixture",
                     locator=f"fixture://{corpus_id}", source_version="sha256:x", content_hash="x",
                     citation_ref=corpus_id, synthetic=True, access_ref=corpus_id)


def _p(chunk_id: str, corpus_id: str = "kb", similarity: float | None = 0.5, keyword: float | None = None) -> Passage:
    return Passage(chunk_id=chunk_id, passage_locator=f"Tài liệu > {chunk_id}", content=f"Nội dung {chunk_id}",
                   similarity=similarity, source_ref=_ref(corpus_id), keyword_score=keyword)


# --- RRF ---


def test_rrf_sums_reciprocal_ranks_and_keeps_both_ranks():
    vector = [_p("a", similarity=0.9), _p("b", similarity=0.8), _p("c", similarity=0.7)]
    keyword = [_p("c", similarity=0.7, keyword=0.4), _p("d", similarity=0.1, keyword=0.2)]
    fused = rrf_fuse("kb", [vector, keyword], k=60)
    by_id = {candidate.passage.chunk_id: candidate for candidate in fused}
    # c ở hạng 3 (vector) và hạng 1 (từ khóa) → vượt a (chỉ hạng 1 vector).
    assert [candidate.passage.chunk_id for candidate in fused] == ["c", "a", "b", "d"]
    assert by_id["c"].rrf_score == pytest.approx(1 / 63 + 1 / 61)
    assert (by_id["c"].vector_rank, by_id["c"].keyword_rank, by_id["c"].rrf_rank) == (3, 1, 1)
    assert by_id["c"].passage.keyword_score == 0.4 and by_id["c"].passage.similarity == 0.7
    assert (by_id["d"].vector_rank, by_id["d"].keyword_rank) == (None, 2)
    assert by_id["a"].trace()["id"] == "kb/a"


def test_rrf_ties_break_by_similarity_then_chunk_id_and_rejects_bad_k():
    fused = rrf_fuse("kb", [[_p("x", similarity=0.2)], [_p("y", similarity=0.6, keyword=0.1)]], k=60)
    assert [candidate.passage.chunk_id for candidate in fused] == ["y", "x"]
    keyword_only = rrf_fuse("kb", [[], [_p("z", similarity=None, keyword=0.3)]], k=60)
    assert keyword_only[0].passage.similarity is None and keyword_only[0].keyword_rank == 1
    with pytest.raises(ValueError):
        rrf_fuse("kb", [[]], k=0)


# --- Truy vấn từ khóa ---


def test_tsquery_literal_ors_quoted_lexemes_and_escapes():
    # Lexeme đã chuẩn hóa ở Postgres (không dấu, chữ thường): mã như mp007 / st05 giữ nguyên một lexeme.
    assert tsquery_literal(["khoa", "phap", "ly", "mp007", "khoa"]) == "'khoa' | 'phap' | 'ly' | 'mp007'"
    assert tsquery_literal(["o'brien", "a\\b", "-007", "a/b"]) == "'o''brien' | 'a\\\\b' | '-007' | 'a/b'"
    assert tsquery_literal([]) is None and tsquery_literal(["", "  "]) is None
    many = [f"t{i}" for i in range(MAX_QUERY_LEXEMES + 10)]
    assert tsquery_literal(many).count("|") == MAX_QUERY_LEXEMES - 1


# --- Rerank ---


def test_rerank_pool_round_robins_across_corpora():
    fused = {"a": rrf_fuse("a", [[_p("a1", "a"), _p("a2", "a"), _p("a3", "a")]], 60),
             "b": rrf_fuse("b", [[_p("b1", "b")]], 60)}
    assert [c.key for c in rerank_pool(fused, 3)] == ["a/a1", "b/b1", "a/a2"]
    assert [c.key for c in rerank_pool(fused, 10)] == ["a/a1", "b/b1", "a/a2", "a/a3"]


class FakeReranker:
    def __init__(self, scores=None, error: str | None = None):
        self.scores = scores or {}
        self.error = error
        self.seen = []

    def rerank(self, query, passages):
        self.seen.append((query, [passage.chunk_id for passage in passages]))
        if self.error:
            raise RerankError(self.error)
        return RerankResult(scores={i: self.scores.get(p.chunk_id, 0) for i, p in enumerate(passages)}, model="fake",
                            input_tokens=10, output_tokens=2)


def _fused():
    return {"kb": rrf_fuse("kb", [[_p("a"), _p("b"), _p("c"), _p("d")]], 60)}


def test_rank_orders_by_rerank_drops_below_min_score_and_caps_top_k():
    reranker = FakeReranker({"a": 0, "b": 3, "c": 1, "d": 2})
    ranking = rank("q", _fused(), top_k={"kb": 2}, settings=RetrievalSettings(rerank_min_score=1), reranker=reranker)
    assert ranking.method == "rerank" and [c.key for c in ranking.kept] == ["kb/b", "kb/d"]
    assert reranker.seen == [("q", ["a", "b", "c", "d"])] and not ranking.limitations
    everything = rank("q", _fused(), top_k={"kb": 10}, settings=RetrievalSettings(rerank_min_score=1),
                      reranker=FakeReranker({"a": 0, "b": 3, "c": 1, "d": 2}))
    assert [c.key for c in everything.kept] == ["kb/b", "kb/d", "kb/c"]  # a (0 điểm) bị bỏ


def test_rank_falls_back_to_rrf_when_rerank_fails_or_is_off():
    failed = rank("q", _fused(), top_k={"kb": 3}, settings=RetrievalSettings(), reranker=FakeReranker(error="Timeout"))
    assert failed.method == "rrf" and [c.key for c in failed.kept] == ["kb/a", "kb/b", "kb/c"]
    assert failed.limitations and "Timeout" in failed.limitations[0]
    off = rank("q", _fused(), top_k={"kb": 1}, settings=RetrievalSettings(), reranker=None)
    assert off.method == "rrf" and [c.key for c in off.kept] == ["kb/a"] and not off.limitations


def test_parse_scores_clamps_and_ignores_unknown_ids():
    output = _RerankOutput(scores=[_Score(id=0, score=9), _Score(id=1, score=-2), _Score(id=7, score=3),
                                   _Score(id=0, score=1)])
    assert parse_scores(output, 2) == {0: 3, 1: 0}
    with pytest.raises(RerankError):
        parse_scores(None, 2)
    with pytest.raises(RerankError):
        parse_scores(_RerankOutput(scores=[_Score(id=5, score=1)]), 2)


class FakeResponses:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.requests = []

    def parse(self, **request):
        self.requests.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _response(scores):
    usage = SimpleNamespace(input_tokens=120, output_tokens=30, input_tokens_details=SimpleNamespace(cached_tokens=20))
    return SimpleNamespace(output_parsed=_RerankOutput(scores=[_Score(id=i, score=s) for i, s in enumerate(scores)]),
                           usage=usage)


def _bad_request(message: str) -> BadRequestError:
    request = httpx.Request("POST", "https://api.openai.invalid/v1/responses")
    return BadRequestError(message, response=httpx.Response(400, request=request), body=None)


def test_openai_reranker_request_usage_and_reasoning_fallback():
    responses = FakeResponses([_bad_request("Unsupported parameter: reasoning"), _response([2, 0])])
    reranker = OpenAIReranker(SimpleNamespace(responses=responses), model="model-x", timeout_seconds=7)
    with usage_capture() as usage:
        result = reranker.rerank("câu hỏi", [_p("a"), _p("b")])
    assert result.scores == {0: 2, 1: 0} and (result.input_tokens, result.output_tokens) == (120, 30)
    assert (usage.input_tokens, usage.output_tokens, usage.cached_input_tokens) == (120, 30, 20)
    first, second = responses.requests
    assert first["model"] == "model-x" and first["timeout"] == 7 and first["reasoning"] == {"effort": "low"}
    assert first["text_format"] is _RerankOutput and "reasoning" not in second
    assert '"locator": "Tài liệu > a"' in first["input"] and "câu hỏi" in first["input"]
    # Model đã từ chối `reasoning`: lần sau không gửi nữa.
    responses.outcomes.append(_response([1, 1]))
    reranker.rerank("q", [_p("a"), _p("b")])
    assert "reasoning" not in responses.requests[-1]


def test_openai_reranker_wraps_provider_errors():
    reranker = OpenAIReranker(SimpleNamespace(responses=FakeResponses([TimeoutError("chậm")])), model="m",
                              timeout_seconds=1)
    with pytest.raises(RerankError, match="TimeoutError"):
        reranker.rerank("q", [_p("a")])


def test_rerank_input_truncates_long_excerpts():
    long = Passage(chunk_id="x", passage_locator="L", content="x" * 5000, similarity=0.1, source_ref=_ref("kb"))
    assert len(rerank_input("q", [long])) < 2000


def test_openai_reranker_factory_disables_sdk_retries_before_wrapping():
    seen = {}

    class Client:
        def with_options(self, **options):
            seen.update(options)
            return SimpleNamespace(responses=FakeResponses([]))

    wrapped = []
    reranker = openai_reranker(Client(), RetrievalSettings(rerank_model="m2", rerank_timeout_seconds=5),
                               wrap=lambda client: wrapped.append(client) or client)
    assert seen == {"max_retries": 0} and len(wrapped) == 1 and isinstance(reranker, OpenAIReranker)


# --- Cấu hình env ---


@pytest.fixture
def clean_env(monkeypatch):
    for name in RETRIEVAL_ENVS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_retrieval_settings_defaults_and_rerank_off_in_test_env(clean_env):
    clean_env.setenv("CAI_ENV", "local")
    settings = retrieval_settings()
    assert settings == RetrievalSettings(rerank_enabled=True)
    assert (settings.mode, settings.candidates, settings.rrf_k, settings.rerank_model) == ("hybrid", 20, 60,
                                                                                         "gpt-5.6-luna")
    clean_env.setenv("CAI_ENV", "test")
    assert retrieval_settings().rerank_enabled is False  # test/E2E không gọi OpenAI
    clean_env.setenv("CAI_RERANK_ENABLED", "true")
    assert retrieval_settings().rerank_enabled is True
    clean_env.setenv("CAI_RERANK_MODEL", "openai/gpt-5.6-luna")
    assert retrieval_settings().rerank_model == "openai/gpt-5.6-luna"


@pytest.mark.parametrize("name, raw", [
    ("CAI_RETRIEVAL_MODE", "bm25"), ("CAI_RETRIEVAL_CANDIDATES", "0"), ("CAI_RETRIEVAL_CANDIDATES", "101"),
    ("CAI_RETRIEVAL_RRF_K", "abc"), ("CAI_RERANK_ENABLED", "yes"), ("CAI_RERANK_MODEL", "gpt 5; rm"),
    ("CAI_RERANK_CANDIDATES", "51"), ("CAI_RERANK_TIMEOUT_SECONDS", "121"), ("CAI_RERANK_MIN_SCORE", "4"),
    ("CAI_RERANK_MIN_SCORE", "-1"),
])
def test_retrieval_settings_reject_invalid_values(clean_env, name, raw):
    clean_env.setenv("CAI_ENV", "local")
    clean_env.setenv(name, raw)
    with pytest.raises(ConfigurationError, match=name):
        retrieval_settings()


# --- Router: pipeline đầy đủ với index/reranker giả ---


class HybridIndex:
    def __init__(self, keyword_error: str | None = None, lexeme_error: bool = False):
        self.keyword_error = keyword_error
        self.lexeme_error = lexeme_error
        self.calls = []

    def query_lexemes(self, query):
        if self.lexeme_error:
            raise RuntimeError("function cai_search_text does not exist")
        return query.lower().split()

    def candidates(self, org_id, corpus_id, *, vector, lexemes, embedding_version, limit, min_similarity):
        self.calls.append({"lexemes": list(lexemes), "limit": limit, "min_similarity": min_similarity})
        vector_list = [_p("a", corpus_id, 0.9), _p("b", corpus_id, 0.8)]
        keyword_list = [] if not lexemes or self.keyword_error else [_p("MP007", corpus_id, 0.2, 0.5), _p("b", corpus_id, 0.8, 0.1)]
        return CandidateLists("g1", vector_list, keyword_list, self.keyword_error)


class Embedder:
    config = SimpleNamespace(version="v1")

    def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


def _router(index, pipeline: RetrievalPipeline) -> KnowledgeRouter:
    corpus = Corpus(corpus_id="kb", description="Kho tài liệu tổng hợp", strategy="indexed", top_k=2,
                    min_similarity=0.3, source={"connector": "fixture_file", "params": {"path": "kb.md"}})
    return KnowledgeRouter(org_id=ORG, corpora=[corpus], index=index, embedder=Embedder, retrieval=pipeline)


def test_router_hybrid_rerank_traces_scores_per_passage():
    traced = []
    reranker = FakeReranker({"MP007": 3, "a": 1, "b": 0})
    pipeline = RetrievalPipeline(RetrievalSettings(rerank_enabled=True), reranker=lambda: reranker,
                                 trace=lambda name, inputs, outputs: traced.append((name, inputs, outputs)))
    index = HybridIndex()
    result = _router(index, pipeline).retrieve_evidence(KnowledgeQuery(query="Xe MP007 hỏng"), scope_ref="s")
    assert result.status == "ok" and [e.evidence_id for e in result.evidence] == ["kb/MP007", "kb/a"]
    assert index.calls == [{"lexemes": ["xe", "mp007", "hỏng"], "limit": 20, "min_similarity": 0.3}]
    assert "rerank LLM" in result.limitations[-1]
    ((name, inputs, outputs),) = traced
    assert name == "retrieval.rank" and inputs["lexemes"] == ["xe", "mp007", "hỏng"] and outputs["method"] == "rerank"
    rows = {row["id"]: row for row in outputs["candidates"]}
    assert rows["kb/MP007"]["keyword_rank"] == 1 and rows["kb/MP007"]["vector_rank"] is None
    assert rows["kb/MP007"]["rerank_score"] == 3 and rows["kb/b"]["vector_rank"] == 2
    assert outputs["kept"] == ["kb/MP007", "kb/a"] and outputs["rerank_usage"]["input_tokens"] == 10


def test_router_survives_rerank_failure_and_missing_keyword_index():
    failing = RetrievalPipeline(RetrievalSettings(rerank_enabled=True), reranker=lambda: FakeReranker(error="APIError"))
    result = _router(HybridIndex(), failing).retrieve_evidence(KnowledgeQuery(query="mp007"), scope_ref="s")
    assert result.status == "ok" and len(result.evidence) == 2
    assert any("Không rerank được (APIError)" in item for item in result.limitations)
    assert "gộp RRF (baseline" in result.limitations[-1]

    no_keyword = _router(HybridIndex(lexeme_error=True), RetrievalPipeline()).retrieve_evidence(
        KnowledgeQuery(query="mp007"), scope_ref="s")
    assert no_keyword.status == "ok" and [e.evidence_id for e in no_keyword.evidence] == ["kb/a", "kb/b"]
    assert any("chỉ từ tìm vector" in item for item in no_keyword.limitations)

    keyword_error = _router(HybridIndex(keyword_error="UndefinedColumn"), RetrievalPipeline()).retrieve_evidence(
        KnowledgeQuery(query="mp007"), scope_ref="s")
    assert keyword_error.status == "ok" and any("chỉ từ tìm vector" in item for item in keyword_error.limitations)

    broken_factory = RetrievalPipeline(RetrievalSettings(rerank_enabled=True),
                                       reranker=lambda: (_ for _ in ()).throw(RuntimeError("no client")))
    built = _router(HybridIndex(), broken_factory).retrieve_evidence(KnowledgeQuery(query="q"), scope_ref="s")
    assert built.status == "ok" and any("reranker chưa sẵn sàng" in item for item in built.limitations)


def test_router_vector_mode_skips_keyword_search_and_disabled_rerank_is_not_called():
    reranker = FakeReranker({"a": 3})
    index = HybridIndex()
    pipeline = RetrievalPipeline(RetrievalSettings(mode="vector", rerank_enabled=False), reranker=lambda: reranker)
    result = _router(index, pipeline).retrieve_evidence(KnowledgeQuery(query="mp007"), scope_ref="s")
    assert index.calls[0]["lexemes"] == [] and reranker.seen == []
    assert [e.evidence_id for e in result.evidence] == ["kb/a", "kb/b"]
    assert result.limitations[-1].startswith("Truy xuất vector (CAI_RETRIEVAL_MODE=vector)")
