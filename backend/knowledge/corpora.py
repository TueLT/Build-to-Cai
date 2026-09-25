"""Registry corpus trong DB (Spec 009 §7, bảng `corpora`).

Mỗi version Template có bộ corpus riêng; seed và config editor ghi cùng transaction tạo version.
Ingest đọc cấu hình corpus từ đây (version hiện hành của org), không đọc file Template.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, insert, select

from persistence.schema import corpora, template_current
from template.model import Template


class CorpusNotFound(LookupError):
    pass


@dataclass(frozen=True)
class CorpusConfig:
    org_id: str
    template_version: int
    corpus_id: str
    source: dict[str, Any]
    strategy: str
    description: str
    max_tokens: int | None
    top_k: int | None
    min_similarity: float | None


def write_corpora(conn: Connection, template: Template, version: int) -> None:
    rows = [
        {
            "org_id": template.org_id, "template_version": version, "corpus_id": corpus.corpus_id,
            "source": corpus.source.model_dump(mode="json"), "strategy": corpus.strategy,
            "description": corpus.description, "max_tokens": corpus.max_tokens,
            "top_k": corpus.top_k, "min_similarity": corpus.min_similarity,
        }
        for corpus in template.corpora
    ]
    if rows:
        conn.execute(insert(corpora), rows)


def current_corpus(conn: Connection, org_id: str, corpus_id: str) -> CorpusConfig:
    """Cấu hình corpus theo version Template hiện hành của org."""
    row = conn.execute(
        select(corpora).join(template_current, (template_current.c.org_id == corpora.c.org_id)
                             & (template_current.c.version == corpora.c.template_version))
        .where(corpora.c.org_id == org_id, corpora.c.corpus_id == corpus_id)
    ).mappings().one_or_none()
    if row is None:
        raise CorpusNotFound(f"Org {org_id} không có corpus '{corpus_id}' trong Template hiện hành")
    return CorpusConfig(**{key: row[key] for key in CorpusConfig.__dataclass_fields__})
