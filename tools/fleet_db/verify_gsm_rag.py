"""Kiểm tra kho tri thức tổng hợp của GSM showcase mà không gọi model hay ghi database.

Chạy từ root bằng ``npm run gsm:rag:verify``. Truy vấn hybrid thật có thể kiểm tra riêng bằng
``npm run knowledge:search -- ... --mode hybrid`` vì bước đó gọi embedding provider và phát sinh usage.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from integrations.source_registry import TemplateSources
from knowledge import legacy
from knowledge.drive_corpus import WORKSPACE_DRIVE
from knowledge.embedding import load_embedding_config
from persistence.db import create_admin_engine_from_env
from persistence.tenancy import system_entry
from template.repository import load_template_registry


DEFAULT_ORG = "org-green-sm-ban-quan-ly-doi-xe"


def verify(org_id: str) -> dict[str, object]:
    if not legacy.WIRED:
        raise RuntimeError("Kho tri thức demo chưa bật; đặt CAI_LEGACY_KNOWLEDGE_ENABLED=true ở local/demo")

    engine = create_admin_engine_from_env()
    config_dir = Path(os.environ.get("CAI_CONFIG_DIR", REPO_ROOT / "configs"))
    embedding = load_embedding_config(config_dir)
    registry = load_template_registry(engine, org_id, models_file=config_dir / "models.json")
    template = registry.template

    drive_ids = {item.corpus_id for item in template.corpora if item.source.connector == WORKSPACE_DRIVE}
    indexed_ids = {item.corpus_id for item in template.corpora if item.strategy == "indexed"}
    missing_pins = sorted(drive_ids - set(registry.corpus_pins))

    with engine.connect() as conn:
        chunk_rows = conn.execute(text("""
            SELECT corpus_id, count(*) AS chunks, count(embedding) AS vectors,
                   min(vector_dims(embedding)) AS min_dims, max(vector_dims(embedding)) AS max_dims,
                   count(*) FILTER (WHERE source_ref_json->>'source_id' = corpus_id) AS normalized_sources
            FROM knowledge_chunks
            WHERE org_id = :org
            GROUP BY corpus_id
        """), {"org": org_id}).mappings().all()
        index_rows = conn.execute(text("""
            SELECT corpus_id, index_generation, embedding_config_version
            FROM knowledge_index_current
            WHERE org_id = :org
        """), {"org": org_id}).mappings().all()

    chunks = {row["corpus_id"]: dict(row) for row in chunk_rows}
    indexes = {row["corpus_id"]: dict(row) for row in index_rows}
    failures = []
    for corpus_id in sorted(indexed_ids):
        row = chunks.get(corpus_id)
        current = indexes.get(corpus_id)
        if row is None or not row["chunks"]:
            failures.append(f"{corpus_id}: không có chunk")
            continue
        if row["vectors"] != row["chunks"] or row["min_dims"] != embedding.dimension \
                or row["max_dims"] != embedding.dimension:
            failures.append(f"{corpus_id}: embedding thiếu hoặc sai dimension")
        if row["normalized_sources"] != row["chunks"]:
            failures.append(f"{corpus_id}: source_id chưa tương thích runtime hiện hành")
        if current is None or current["embedding_config_version"] != embedding.version:
            failures.append(f"{corpus_id}: index hiện hành thiếu hoặc lệch embedding_config_version")

    loader = TemplateSources(template, engine=engine, corpus_pins=registry.corpus_pins).context_loader()
    preloaded: dict[str, dict[str, object]] = {}
    for agent in template.agents:
        if not loader.has_context(agent.member_id):
            continue
        for result in loader.load(agent.member_id, "gsm-rag-verify"):
            for corpus_id in result.corpus_refs:
                preloaded[corpus_id] = {
                    "status": result.status,
                    "strategy": result.strategy,
                    "sections": len(result.outline or result.evidence),
                }
                if result.status != "ok":
                    failures.append(f"{corpus_id}: nạp context trả {result.status}")

    if missing_pins:
        failures.append("Thiếu snapshot pin: " + ", ".join(missing_pins))
    report: dict[str, object] = {
        "ok": not failures,
        "org_id": org_id,
        "template_version": registry.template_pin.version,
        "embedding": {"model": embedding.model, "dimension": embedding.dimension, "version": embedding.version},
        "snapshot_pins": dict(sorted(registry.corpus_pins.items())),
        "indexed": {key: {**chunks.get(key, {}), **indexes.get(key, {})} for key in sorted(indexed_ids)},
        "preloaded": dict(sorted(preloaded.items())),
        "failures": failures,
    }
    return report


@system_entry("cli: kiểm tra RAG tổng hợp của GSM showcase")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Kiểm tra snapshot, chunk và vector của GSM showcase")
    parser.add_argument("--org", default=DEFAULT_ORG)
    args = parser.parse_args(argv)
    try:
        report = verify(args.org)
    except Exception as error:  # operator CLI: in lỗi ngắn, không lộ secret
        print(json.dumps({"ok": False, "error": f"{type(error).__name__}: {error}"}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
