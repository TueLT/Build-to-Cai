"""Thử truy xuất corpus `indexed` từ dòng lệnh (debug, chỉ đọc): in passage đã xếp hạng kèm điểm từng bước.

Từ root: `npm run knowledge:search -- --org <org> --corpus <corpus_id> --q "<câu hỏi>" [--mode vector|fts|hybrid|rerank]`
(cần CAI_DATABASE_URL; OPENAI_API_KEY cho embed câu hỏi và rerank). `--corpus` lặp lại được.

- Mặc định `--mode` theo env của worker (`CAI_RETRIEVAL_MODE`, `CAI_RERANK_ENABLED`): cùng đường đi với
  `knowledge_search` (KnowledgeRouter), cùng `top_k`/`min_similarity` của corpus trong Template hiện hành.
- `vector`: chỉ vector; `hybrid`: vector + từ khóa gộp RRF; `rerank`: hybrid + rerank LLM; `fts`: chỉ từ khóa (không cần
  embed, bỏ qua `min_similarity`).
- Công cụ của operator có quyền đọc DB: không qua phân quyền của run (như `google:ingest`), coi corpus cần duyệt là đã
  duyệt. Không ghi gì vào DB, không gửi trace.
"""

import argparse
import json
import os
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

from harness.runtime.types import KnowledgeQuery
from knowledge.corpora import CorpusNotFound, current_corpus
from knowledge.embedding import EmbeddingError, OpenAIEmbedder, load_embedding_config
from knowledge.indexed import PgCorpusIndex
from knowledge.retrieval import RetrievalPipeline, openai_reranker, rrf_fuse
from knowledge.router import KnowledgeRouter
from runtime_config import ConfigurationError, RetrievalSettings, retrieval_settings
from persistence.tenancy import system_entry

MODES = ("vector", "fts", "hybrid", "rerank")
REPO_ROOT = Path(__file__).resolve().parents[2]
EXCERPT_PREVIEW_CHARS = 240


def mode_settings(base: RetrievalSettings, mode: str | None) -> RetrievalSettings:
    """Thông số theo `--mode`; None = như env của worker."""
    if mode is None or mode == "fts":
        return base
    return replace(base, mode="vector" if mode == "vector" else "hybrid", rerank_enabled=mode == "rerank")


def keyword_only(index: PgCorpusIndex, org_id: str, corpus_ids: list[str], query: str, *,
                 embedding_version: str, settings: RetrievalSettings, top_k: dict[str, int]) -> dict[str, Any]:
    """Chế độ `fts`: chỉ danh sách từ khóa (không embed câu hỏi), cùng thứ hạng như bước từ khóa của hybrid."""
    lexemes = index.query_lexemes(query)
    rows = []
    for corpus_id in corpus_ids:
        found = index.candidates(org_id, corpus_id, vector=None, lexemes=lexemes, embedding_version=embedding_version,
                                 limit=settings.candidates, min_similarity=0.0)
        if found.keyword_error:
            raise RuntimeError(f"Tìm từ khóa lỗi ({found.keyword_error}); DB đã migrate 0036 chưa?")
        for candidate in rrf_fuse(corpus_id, [[], found.keyword], settings.rrf_k)[:top_k[corpus_id]]:
            rows.append(candidate.trace() | {"excerpt": candidate.passage.content})
    return {"mode": "fts", "lexemes": lexemes, "passages": rows, "candidates": [], "limitations": []}


def run_search(engine, *, org_id: str, corpus_ids: list[str], query: str, mode: str | None,
               embedder_factory, reranker_factory, embedding_version: str,
               base: RetrievalSettings, top_k: int | None = None) -> dict[str, Any]:
    """Chạy truy xuất (chỉ đọc) và trả kết quả có điểm; `embedder_factory`/`reranker_factory` là phụ thuộc ngoài."""
    from template.repository import load_template

    corpora = []
    with engine.connect() as conn:
        for corpus_id in corpus_ids:
            config = current_corpus(conn, org_id, corpus_id)
            if config.strategy != "indexed":
                raise CorpusNotFound(f"Corpus {corpus_id} dùng chiến lược {config.strategy}, không tìm qua index")
            template = load_template(conn, org_id, config.template_version)
            corpus = next(item for item in template.corpora if item.corpus_id == corpus_id)
            corpora.append(corpus if top_k is None else corpus.model_copy(update={"top_k": top_k}))
    settings = mode_settings(base, mode)
    index = PgCorpusIndex(engine)
    if mode == "fts":
        return keyword_only(index, org_id, corpus_ids, query, embedding_version=embedding_version, settings=settings,
                            top_k={corpus.corpus_id: corpus.top_k or 1 for corpus in corpora})
    captured: dict[str, Any] = {}
    pipeline = RetrievalPipeline(settings, reranker=reranker_factory,
                                 trace=lambda name, inputs, outputs: captured.update(inputs=inputs, outputs=outputs))
    router = KnowledgeRouter(org_id=org_id, corpora=corpora, index=index, embedder=embedder_factory,
                             retrieval=pipeline)
    result = router.retrieve_evidence(KnowledgeQuery(query=query, corpus_refs=corpus_ids), scope_ref="cli",
                                      approved_corpora=frozenset(corpus_ids))
    outputs = captured.get("outputs") or {}
    by_id = {row["id"]: row for row in outputs.get("candidates", [])}
    passages = [by_id.get(item.evidence_id, {"id": item.evidence_id}) | {"excerpt": item.excerpt}
                for item in result.evidence]
    return {"mode": outputs.get("method", settings.mode), "status": result.status,
            "lexemes": (captured.get("inputs") or {}).get("lexemes", []), "passages": passages,
            "candidates": outputs.get("candidates", []), "rerank_usage": outputs.get("rerank_usage"),
            "limitations": result.limitations, "index_generation": result.index_generation}


def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "-"
    return f"{value:.{digits}f}" if isinstance(value, float) else str(value)


def print_report(report: dict[str, Any], *, show_all: bool) -> None:
    print(f"Chế độ: {report['mode']}  trạng thái: {report.get('status', 'ok')}  lexeme: {' '.join(report['lexemes'])}")
    if report.get("rerank_usage"):
        print(f"Rerank: {json.dumps(report['rerank_usage'], ensure_ascii=False)}")
    print()
    for position, row in enumerate(report["passages"], start=1):
        print(f"#{position} {row['id']}")
        print(f"   locator: {row.get('locator', '')}")
        print(f"   vector: hạng {_fmt(row.get('vector_rank'))}, sim {_fmt(row.get('similarity'))} | từ khóa: hạng "
              f"{_fmt(row.get('keyword_rank'))}, điểm {_fmt(row.get('keyword_score'), 4)} | RRF: hạng "
              f"{_fmt(row.get('rrf_rank'))}, điểm {_fmt(row.get('rrf_score'), 5)} | rerank: {_fmt(row.get('rerank_score'))}")
        excerpt = " ".join(str(row.get("excerpt", "")).split())
        print(f"   {excerpt[:EXCERPT_PREVIEW_CHARS]}{'…' if len(excerpt) > EXCERPT_PREVIEW_CHARS else ''}")
    if not report["passages"]:
        print("(không có passage)")
    kept = {row["id"] for row in report["passages"]}
    others = [row for row in report["candidates"] if row["id"] not in kept]
    if others:
        print(f"\n{len(others)} ứng viên khác không được giữ" + ("" if show_all else " (thêm --all để xem)"))
        if show_all:
            for row in others:
                print(f"   {row['id']}: vector {_fmt(row.get('vector_rank'))}/{_fmt(row.get('similarity'))}, từ khóa "
                      f"{_fmt(row.get('keyword_rank'))}, RRF {_fmt(row.get('rrf_rank'))}, rerank "
                      f"{_fmt(row.get('rerank_score'))} — {row.get('locator', '')}")
    for note in report["limitations"]:
        print(f"\nGhi chú: {note}")


@system_entry("cli: thử tìm kiếm corpus của một org")
def main(argv: list[str] | None = None) -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Thử truy xuất corpus indexed (chỉ đọc).")
    parser.add_argument("--org", required=True)
    parser.add_argument("--corpus", required=True, action="append", help="corpus_id indexed; lặp lại được")
    parser.add_argument("--q", required=True, help="câu hỏi")
    parser.add_argument("--mode", choices=MODES, default=None, help="mặc định: như env của worker")
    parser.add_argument("--top-k", type=int, default=None, help="ghi đè top_k của corpus (chỉ cho lần chạy này)")
    parser.add_argument("--all", action="store_true", help="in cả ứng viên không được giữ")
    parser.add_argument("--json", action="store_true", help="in JSON")
    args = parser.parse_args(argv)
    if args.top_k is not None and args.top_k < 1:
        parser.error("--top-k phải >= 1")

    from persistence.db import create_admin_engine_from_env

    try:
        base = retrieval_settings()
        config_dir = Path(os.environ.get("CAI_CONFIG_DIR", REPO_ROOT / "configs"))
        embedding = load_embedding_config(config_dir)
    except (ConfigurationError, EmbeddingError) as error:
        raise SystemExit(f"Cấu hình sai: {error}") from None
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    client = None
    if args.mode != "fts":
        if not api_key:
            raise SystemExit("Chưa đặt OPENAI_API_KEY (cần để embed câu hỏi); dùng --mode fts để chỉ tìm từ khóa")
        from openai import OpenAI

        client = OpenAI(api_key=api_key)
    embedder = None if client is None else OpenAIEmbedder(client, embedding)
    settings = mode_settings(base, args.mode)
    reranker = None if client is None else openai_reranker(client, settings)
    try:
        report = run_search(create_admin_engine_from_env(), org_id=args.org, corpus_ids=list(dict.fromkeys(args.corpus)),
                            query=args.q, mode=args.mode, embedder_factory=lambda: embedder,
                            reranker_factory=None if reranker is None else (lambda: reranker),
                            embedding_version=embedding.version, base=base, top_k=args.top_k)
    except (CorpusNotFound, RuntimeError) as error:
        raise SystemExit(f"Không tìm được: {error}") from None
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_report(report, show_all=args.all)


if __name__ == "__main__":
    main()
