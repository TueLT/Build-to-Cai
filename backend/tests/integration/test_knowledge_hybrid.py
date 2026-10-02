"""Truy xuất hybrid trên PostgreSQL thật (ADR 010, sửa đổi 01/10/2026; migration 0036): full-text `simple` + `unaccent`
khớp câu hỏi gõ không dấu và mã (`MP007`, `KHOA_PHAP_LY`), gộp RRF với vector, rerank giả, CLI `knowledge:search`.

Embedder giả bag-of-words tất định (không gọi OpenAI): từ không dấu khác từ có dấu nên vector không tìm ra câu hỏi gõ
không dấu — đúng chỗ tìm từ khóa bù vào. Tài liệu là văn bản tổng hợp.
"""

from sqlalchemy import text

from harness.runtime.types import KnowledgeQuery
from knowledge.chunking import Document
from knowledge.indexed import PgCorpusIndex
from knowledge.ingest import ingest_documents, ingest_corpus
from knowledge.retrieval import RerankResult, RetrievalPipeline
from knowledge.router import KnowledgeRouter
from knowledge.search_cli import run_search
from runtime_config import RetrievalSettings
from template.model import Corpus
from test_routine_followup_runner import FakeEmbedder, seed  # pytest thêm integration directory vào import path

ORG, CORPUS = "org-hybrid-test", "hybrid-kb"
ORG_B, HANDBOOK = "org-sample-b", "service-handbook"

QUY_DINH = """# Quy định phương tiện (tổng hợp)

## Khóa pháp lý

Xe bị khóa pháp lý (mã trạng thái KHOA_PHAP_LY) khi đăng kiểm quá hạn; không được điều động.

## Bảo dưỡng định kỳ

Lịch bảo dưỡng theo số km; xe đạt ngưỡng phải vào xưởng trong tuần.

## Trạm sạc

Trạm ST05 ưu tiên xe taxi điện; xe MP007 đăng ký sạc đêm.
"""


def _ingest(engine):
    document = Document(document_id="quy-dinh", title="Quy định phương tiện (tổng hợp)", text=QUY_DINH, version="v1")
    return ingest_documents(engine, org_id=ORG, corpus_id=CORPUS, connector="fixture_file", documents=[document],
                            embedder=FakeEmbedder())


def _corpus(top_k: int = 3, min_similarity: float = 0.3) -> Corpus:
    return Corpus(corpus_id=CORPUS, description="Quy định tổng hợp", strategy="indexed", top_k=top_k,
                  min_similarity=min_similarity, source={"connector": "fixture_file", "params": {"path": "x.md"}})


def _router(engine, settings: RetrievalSettings, reranker=None, trace=None) -> KnowledgeRouter:
    return KnowledgeRouter(org_id=ORG, corpora=[_corpus()], index=PgCorpusIndex(engine), embedder=FakeEmbedder,
                           retrieval=RetrievalPipeline(settings, reranker=reranker, trace=trace))


def _keyword_ids(index: PgCorpusIndex, query: str) -> list[str]:
    found = index.candidates(ORG, CORPUS, vector=None, lexemes=index.query_lexemes(query), embedding_version="test-bow-1",
                             limit=10, min_similarity=0.0)
    assert found.keyword_error is None
    return [passage.passage_locator.split(" > ")[-1] for passage in found.keyword]


def test_keyword_index_matches_unaccented_questions_and_codes(engine):
    _ingest(engine)
    index = PgCorpusIndex(engine)
    assert index.query_lexemes("Khóa pháp lý MP007, đăng kiểm?") == ["khoa", "phap", "ly", "mp007", "dang", "kiem"]
    assert index.query_lexemes("KHOA_PHAP_LY") == ["khoa", "phap", "ly"]
    # Gõ không dấu khớp tài liệu có dấu; mã khớp nguyên lexeme; heading (trọng số A) giúp mục đúng đứng đầu.
    assert _keyword_ids(index, "khoa phap ly")[0] == "Khóa pháp lý"
    assert _keyword_ids(index, "KHOA_PHAP_LY")[0] == "Khóa pháp lý"
    assert _keyword_ids(index, "mp007") == ["Trạm sạc"]
    assert _keyword_ids(index, "tram st05") == ["Trạm sạc"]
    assert _keyword_ids(index, "dang kiem qua han")[0] == "Khóa pháp lý"
    assert _keyword_ids(index, "abc xyz qwe") == []
    with engine.connect() as conn:
        missing = conn.execute(text("SELECT count(*) FROM knowledge_chunks WHERE org_id = :org AND search_vector IS NULL"),
                               {"org": ORG}).scalar_one()
    assert missing == 0  # cột generated: ingest không phải ghi


def test_hybrid_finds_what_vector_misses_and_rerank_reorders(engine):
    _ingest(engine)
    query = KnowledgeQuery(query="xe bi khoa phap ly khi nao")
    vector_only = _router(engine, RetrievalSettings(mode="vector")).retrieve_evidence(query, scope_ref="s")
    assert vector_only.status == "no_evidence"  # câu hỏi không dấu: vector (bag-of-words giả) không đủ gần

    traced = []
    hybrid = _router(engine, RetrievalSettings(), trace=lambda *step: traced.append(step)).retrieve_evidence(
        query, scope_ref="s")
    assert hybrid.status == "ok" and hybrid.evidence[0].passage_locator.endswith("Khóa pháp lý")
    assert hybrid.evidence[0].evidence_id == f"{CORPUS}/quy-dinh#Khóa pháp lý"
    row = next(item for item in traced[0][2]["candidates"] if item["id"] == hybrid.evidence[0].evidence_id)
    assert row["keyword_rank"] == 1 and row["vector_rank"] is None and row["rrf_rank"] == 1

    class PreferCharging:
        def rerank(self, question, passages):
            return RerankResult(scores={i: 3 if "Trạm sạc" in p.passage_locator else 1 for i, p in enumerate(passages)},
                                model="fake")

    reranked = _router(engine, RetrievalSettings(rerank_enabled=True), reranker=PreferCharging).retrieve_evidence(
        KnowledgeQuery(query="xe khoa phap ly va tram sac"), scope_ref="s")
    assert reranked.evidence[0].passage_locator.endswith("Trạm sạc") and "rerank LLM" in reranked.limitations[-1]


def test_search_cli_reports_scores_per_mode(engine):
    seed(engine, "_sample_b")
    embedder = FakeEmbedder()
    ingest_corpus(engine, org_id=ORG_B, corpus_id=HANDBOOK, embedder=embedder)

    class Reranker:
        def rerank(self, question, passages):
            return RerankResult(scores={i: 2 for i in range(len(passages))}, model="fake", input_tokens=5)

    def search(mode, question="may in mat ket noi"):
        return run_search(engine, org_id=ORG_B, corpus_ids=[HANDBOOK], query=question, mode=mode,
                          embedder_factory=lambda: embedder, reranker_factory=lambda: Reranker(),
                          embedding_version="test-bow-1", base=RetrievalSettings())

    fts = search("fts")
    assert fts["mode"] == "fts" and fts["lexemes"][:2] == ["may", "in"]
    assert fts["passages"][0]["locator"].endswith("1. Máy in mạng mất kết nối lặp lại")
    assert fts["passages"][0]["keyword_rank"] == 1 and fts["passages"][0]["similarity"] is None
    hybrid = search("hybrid")
    assert hybrid["mode"] == "rrf" and hybrid["passages"][0]["locator"].endswith("1. Máy in mạng mất kết nối lặp lại")
    assert hybrid["passages"][0]["excerpt"].startswith("Sổ tay xử lý sự cố thiết bị (tổng hợp)")
    reranked = search("rerank")
    assert reranked["mode"] == "rerank" and reranked["rerank_usage"]["input_tokens"] == 5
    assert all(row["rerank_score"] == 2 for row in reranked["passages"])
    assert search("vector")["status"] == "no_evidence"  # không dấu, vector giả không đủ gần (min_similarity 0.3)
