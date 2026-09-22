"""GoogleDriveKnowledgePort — KB demo từ Google Drive với ingest/embed/retrieve thật
(ADR 008 giai đoạn 1, Spec 006 §4).

Ingestion (operator chạy `npm run google:ingest`): `files.list` thư mục demo →
`files.export` Google Docs ra markdown (fallback text/plain) → chunk theo heading
(gộp đến ~800 token theo heuristic 4 ký tự/token, phần Section vượt ngưỡng tách theo
đoạn và giữ overlap ~100 token) → embed bằng OpenAI (model/dimension pin trong
`configs/models.json` theo ADR 005) → ghi chunk + vector vào PostgreSQL (pgvector)
trong **một transaction**; ingest lỗi thì generation cũ giữ nguyên (Spec 006 §4).

Retrieval: embed câu hỏi → cosine top-k trong generation hiện hành → evidence kèm
SourceRef `provider="google"`, `synthetic=True` vì dữ liệu demo tổng hợp. Quyền kiểm
ở mức corpus và từng source bằng `AccessCheck`, trước khi nội dung vào context.

Điểm yếu đã ghi trong ADR 008 §4 và phải nói thành limitations: access mapping trong
cAI là bản sao quyền Drive tại thời điểm ingest; retrieval **không** kiểm lại quyền
Drive ở thời điểm đọc (cơ chế sync/TTL/kiểm-lúc-đọc chưa được Project Lead chốt).
"""

import hashlib
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text as sql_text
from sqlalchemy.engine import Engine

from harness.runtime.types import (
    Evidence,
    KnowledgeQuery,
    KnowledgeResult,
    SourceRef,
)
from integrations.google_auth import GoogleCredentials

_HTTP_TIMEOUT_SECONDS = 30
_DRIVE_LIST_URL = "https://www.googleapis.com/drive/v3/files"
_DRIVE_EXPORT_URL = "https://www.googleapis.com/drive/v3/files/{file_id}/export"
_DOC_MIME = "application/vnd.google-apps.document"
_MARKDOWN_EXPORT = "text/markdown"
_PLAIN_EXPORT = "text/plain"

# Corpus demo đang được policy và prompt ghim identifier này (dataset-todo.md);
# đổi tên phải sửa kèm configs/policies/org-cai-demo.json.
DEFAULT_CORPUS_REF = "fixture-corpus-nghiep-vu"

# Heuristic T06 (đề xuất, ADR 008 §6): ~800 token/chunk, ~100 token overlap, 4 ký tự/token.
_CHUNK_MAX_CHARS = 3200
_CHUNK_OVERLAP_CHARS = 400
_RETRIEVE_TOP_K = 4

_HEADING_RE = re.compile(r"^#{1,6}\s+(.*)$")

AccessCheck = Callable[[str, str, str, str], bool]


class GoogleSourceError(RuntimeError):
    pass


def _drive_get(url: str, token: str) -> Any:
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(request, timeout=_HTTP_TIMEOUT_SECONDS) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        raise GoogleSourceError(f"Google Drive API trả HTTP {error.code} cho {url.split('?')[0]}") from None
    except urllib.error.URLError as error:
        raise GoogleSourceError(f"Không gọi được Google Drive API: {error.reason}") from None
    return raw


def _list_folder_files(credentials: GoogleCredentials, folder_id: str) -> list[dict[str, Any]]:
    files: list[dict[str, Any]] = []
    page_token: str | None = None
    while True:
        query = urllib.parse.quote(f"'{folder_id}' in parents and trashed = false", safe="")
        url = (
            f"{_DRIVE_LIST_URL}?q={query}"
            "&fields=nextPageToken,files(id,name,mimeType,modifiedTime)&pageSize=200"
        )
        if page_token:
            url += "&pageToken=" + urllib.parse.quote(page_token, safe="")
        payload = json.loads(_drive_get(url, credentials.access_token()).decode("utf-8"))
        files.extend(payload.get("files", []))
        page_token = payload.get("nextPageToken")
        if not page_token:
            return files


def _export_document(credentials: GoogleCredentials, file_id: str) -> str:
    for mime in (_MARKDOWN_EXPORT, _PLAIN_EXPORT):
        url = _DRIVE_EXPORT_URL.format(file_id=file_id) + "?mimeType=" + urllib.parse.quote(mime)
        try:
            return _drive_get(url, credentials.access_token()).decode("utf-8")
        except GoogleSourceError:
            continue
    raise GoogleSourceError(f"Không export được file {file_id} ra markdown/text/plain")


def _split_sections(markdown: str) -> list[tuple[str, str]]:
    """Tách markdown theo heading ATX; mỗi mục (heading_slug, nội dung kể cả heading)."""
    sections: list[tuple[str, str]] = []
    heading = ""
    lines: list[str] = []
    for line in markdown.splitlines():
        match = _HEADING_RE.match(line)
        if match:
            if lines:
                sections.append((heading, "\n".join(lines).strip()))
            heading = match.group(1).strip()
            lines = [line]
        else:
            lines.append(line)
    if lines:
        sections.append((heading, "\n".join(lines).strip()))
    return [(slug or "toàn văn", body) for slug, body in sections if body]


def _split_long_body(body: str) -> list[str]:
    paragraphs = [part.strip() for part in body.split("\n\n") if part.strip()]
    chunks: list[str] = []
    buffer = ""
    for paragraph in paragraphs:
        if buffer and len(buffer) + len(paragraph) > _CHUNK_MAX_CHARS:
            chunks.append(buffer)
            buffer = buffer[-_CHUNK_OVERLAP_CHARS:] + "\n\n" + paragraph
        else:
            buffer = (buffer + "\n\n" + paragraph) if buffer else paragraph
    if buffer:
        chunks.append(buffer)
    return chunks


def chunk_markdown(markdown: str) -> list[tuple[str, str]]:
    """Gộp các mục heading liên tiếp đến ngưỡng; mục vượt ngưỡng tách theo đoạn có overlap."""
    results: list[tuple[str, str]] = []
    buffer_heading = ""
    buffer: list[str] = []
    for heading, body in _split_sections(markdown):
        body_chunks = _split_long_body(body) if len(body) > _CHUNK_MAX_CHARS else [body]
        for part_index, part in enumerate(body_chunks):
            part_text = f"# {heading}\n\n{part}" if heading != "toàn văn" else part
            if buffer and len("\n\n".join(buffer)) + len(part_text) > _CHUNK_MAX_CHARS:
                results.append((buffer_heading, "\n\n".join(buffer)))
                buffer = []
            if not buffer:
                buffer_heading = heading if part_index == 0 else f"{heading} (tiếp)"
            buffer.append(part_text)
    if buffer:
        results.append((buffer_heading, "\n\n".join(buffer)))
    return results


def _embed_texts(embed_client: Any, embed_config: dict[str, Any], texts: list[str]) -> list[list[float]]:
    response = embed_client.embeddings.create(
        model=embed_config["model"], input=texts, dimensions=int(embed_config["dimension"])
    )
    vectors = [item.embedding for item in response.data]
    if len(vectors) != len(texts) or any(
        len(vector) != int(embed_config["dimension"]) or not all(math.isfinite(v) for v in vector)
        for vector in vectors
    ):
        raise GoogleSourceError("Embedding response sai số lượng/dimension hoặc chứa giá trị không hợp lệ")
    return vectors


def _load_embed_config(config_dir: Any) -> dict[str, Any]:
    models = json.loads((config_dir / "models.json").read_text(encoding="utf-8"))
    embed = models.get("embeddings") or {}
    missing = [key for key in ("model", "dimension", "embedding_config_version") if not embed.get(key)]
    if missing:
        raise GoogleSourceError(
            "configs/models.json thiếu pin embeddings: " + ", ".join(missing)
            + " (đề xuất T06 trong ADR 008 §6 — chờ Project Lead chốt trước khi ingest)"
        )
    return embed


def _canonical_document_map(config_dir: Any) -> dict[str, dict[str, Any]]:
    """Nạp corpus fixture để map file Drive về document_id canonical.

    Policy và prompt ghim identifier (`fixture-dinh-nghia-...`); Drive file ID không có
    grant nào, nên source_id phải là document_id canonical để access mapping khớp.
    Match bằng nội dung: text fixture phải xuất hiện nguyên vẹn trong nội dung export.
    """
    try:
        fixture = json.loads(
            (config_dir / "fixtures" / "knowledge.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return {}
    return {doc["document_id"]: doc for doc in fixture.get("documents", [])}


def _match_document_id(content: str, title: str, canon: dict[str, dict[str, Any]]) -> str | None:
    normalized = " ".join(content.split()).lower()
    # 1) khớp text nguyên vẹn
    for document_id, doc in canon.items():
        if " ".join(doc["text"].split()).lower() in normalized:
            return document_id
    # 2) fallback: tiêu đề file trùng chính xác title fixture
    for document_id, doc in canon.items():
        if title == doc.get("title"):
            return document_id
    return ""


def ingest_drive_corpus(
    *,
    credentials: GoogleCredentials,
    folder_id: str,
    corpus_ref: str,
    engine: Engine,
    embed_client: Any,
    embed_config: dict[str, Any],
    connection_ref: str = "google-drive-ingestion",
    config_dir: Any | None = None,
) -> dict[str, Any]:
    """Ingest toàn bộ Google Docs trong thư mục thành generation mới; lỗi giữ generation cũ."""
    files = _list_folder_files(credentials, folder_id)
    documents = [item for item in files if item.get("mimeType") == _DOC_MIME]
    skipped = [item["name"] for item in files if item.get("mimeType") != _DOC_MIME]
    if not documents:
        raise GoogleSourceError(
            f"Thư mục {folder_id} không có Google Docs nào để ingest (đã bỏ qua: {skipped})"
        )

    chunks: list[dict[str, Any]] = []
    canon = _canonical_document_map(config_dir)
    unmapped: list[str] = []
    for item in documents:
        content = _export_document(credentials, str(item["id"]))
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        title = str(item.get("name", ""))
        document_id = _match_document_id(content, title, canon)
        mapped = bool(document_id)
        if not mapped:
            unmapped.append(title)
            source_id = str(item["id"])
        else:
            source_id = document_id
        for locator, chunk_text in chunk_markdown(content):
            chunks.append(
                {
                    "document_id": source_id,
                    "source_id": source_id,
                    "mapped": mapped,
                    "name": title,
                    "source_version": str(item.get("modifiedTime", "")),
                    "passage_locator": locator,
                    "content": chunk_text,
                    "content_hash": hashlib.sha256(chunk_text.encode("utf-8")).hexdigest(),
                    "file_hash": digest,
                }
            )
    if not chunks:
        raise GoogleSourceError("Corpus Drive rỗng sau khi chunk")
    if unmapped:
        # File không khớp corpus fixture thì bỏ qua: source_id lạ không có grant nào,
        # cứ đưa vào retrieval là evidence bị deny khi kiểm quyền ở model call sau.
        chunks = [chunk for chunk in chunks if chunk["mapped"]]
        if not chunks:
            raise GoogleSourceError(
                "Không file Drive nào khớp corpus fixture theo nội dung: " + ", ".join(unmapped)
            )

    vectors = _embed_texts(embed_client, embed_config, [chunk["content"] for chunk in chunks])
    generation = "g" + hashlib.sha256(
        (
            embed_config["embedding_config_version"]
            + corpus_ref
            + "".join(chunk["content_hash"] for chunk in chunks)
        ).encode("utf-8")
    ).hexdigest()[:12]

    # Một transaction: ingest lỗi → rollback → generation cũ vẫn nguyên hiện hành (Spec 006 §4).
    with engine.begin() as conn:
        conn.execute(sql_text("DELETE FROM knowledge_chunks WHERE corpus_ref = :corpus"), {"corpus": corpus_ref})
        for chunk, vector in zip(chunks, vectors):
            source_ref = SourceRef(
                source_id=chunk["source_id"],
                connection_ref=connection_ref,
                provider="google",
                # Contract API view chỉ nhận locator string/SharePoint; giữ opaque string.
                locator=f"google-drive://{folder_id}/{chunk['document_id']}",
                source_version=chunk["source_version"],
                content_hash=chunk["file_hash"],
                citation_ref=chunk["document_id"],
                synthetic=True,
                access_ref=corpus_ref,
            )
            conn.execute(
                sql_text(
                    """
                    INSERT INTO knowledge_chunks (
                        chunk_id, corpus_ref, document_id, source_version, passage_locator,
                        content, content_hash, source_ref_json, access_ref, embedding,
                        embedding_config_version, index_generation, ingested_at
                    ) VALUES (
                        :chunk_id, :corpus, :document_id, :source_version, :passage_locator,
                        :content, :content_hash, :source_ref_json, :access_ref,
                        cast(:embedding as vector), :embed_version, :generation, now()
                    )
                    """
                ),
                {
                    "chunk_id": f"{chunk['document_id']}#{chunk['passage_locator']}",
                    "corpus": corpus_ref,
                    "document_id": chunk["document_id"],
                    "source_version": chunk["source_version"],
                    "passage_locator": chunk["passage_locator"],
                    "content": chunk["content"],
                    "content_hash": chunk["content_hash"],
                    "source_ref_json": source_ref.model_dump_json(),
                    "access_ref": corpus_ref,
                    "embedding": json.dumps([float(x) for x in vector]),
                    "embed_version": str(embed_config["embedding_config_version"]),
                    "generation": generation,
                },
            )
        conn.execute(
            sql_text(
                """
                INSERT INTO knowledge_index_current (
                    corpus_ref, index_generation, embedding_config_version, dimension, updated_at
                ) VALUES (:corpus, :generation, :embed_version, :dimension, now())
                ON CONFLICT (corpus_ref) DO UPDATE SET
                    index_generation = EXCLUDED.index_generation,
                    embedding_config_version = EXCLUDED.embedding_config_version,
                    dimension = EXCLUDED.dimension,
                    updated_at = now()
                """
            ),
            {
                "corpus": corpus_ref,
                "generation": generation,
                "embed_version": str(embed_config["embedding_config_version"]),
                "dimension": int(embed_config["dimension"]),
            },
        )
    return {
        "corpus_ref": corpus_ref,
        "files_ingested": len(documents),
        "chunks": len(chunks),
        "skipped": skipped,
        "index_generation": generation,
        "embedding_config_version": str(embed_config["embedding_config_version"]),
    }


class GoogleDriveKnowledgePort:
    """Semantic retrieval trên chunk đã ingest từ Google Drive (pgvector cosine)."""

    def __init__(
        self,
        credentials: GoogleCredentials,
        *,
        folder_id: str,
        engine: Engine,
        embed_client: Any,
        config_dir: Any,
        corpus_ref: str = DEFAULT_CORPUS_REF,
        access_check: AccessCheck | None = None,
        top_k: int = _RETRIEVE_TOP_K,
        min_similarity: float,
    ) -> None:
        self._credentials = credentials
        self._folder_id = folder_id
        self._engine = engine
        self._embed_client = embed_client
        self._config_dir = config_dir
        self._corpus_ref = corpus_ref
        self._access_check = access_check
        self._top_k = top_k
        if not math.isfinite(min_similarity) or not -1 <= min_similarity <= 1:
            raise ValueError("RAG min_similarity phải trong [-1, 1]")
        self._min_similarity = min_similarity

    def retrieve_evidence(self, query: KnowledgeQuery, *, scope_ref: str) -> KnowledgeResult:
        query_id = hashlib.sha256(query.query.encode("utf-8")).hexdigest()[:16]
        if not query.corpus_refs or (self._access_check is not None and not all(
            self._access_check(scope_ref, "knowledge.retrieve", "knowledge", corpus_ref)
            for corpus_ref in query.corpus_refs
        )):
            return KnowledgeResult(
                status="denied", query_id=query_id,
                limitations=["Execution scope không cho phép truy xuất corpus này"],
            )
        if self._corpus_ref not in query.corpus_refs:
            return KnowledgeResult(
                status="no_evidence", query_id=query_id,
                limitations=["Không có corpus được yêu cầu trong adapter này"],
            )
        try:
            embed_config = _load_embed_config(self._config_dir)
            with self._engine.connect() as conn:
                current = conn.execute(
                    sql_text(
                        "SELECT index_generation, embedding_config_version, dimension"
                        " FROM knowledge_index_current WHERE corpus_ref = :corpus"
                    ),
                    {"corpus": self._corpus_ref},
                ).first()
            if current is None:
                return KnowledgeResult(
                    status="error", query_id=query_id,
                    limitations=[
                        "Corpus chưa được ingest từ Google Drive; chạy `npm run google:ingest` trước."
                    ],
                )
            if current.embedding_config_version != str(embed_config["embedding_config_version"]):
                return KnowledgeResult(
                    status="error", query_id=query_id,
                    limitations=[
                        "Cấu hình embedding đã đổi so với index hiện hành; phải reindex toàn bộ corpus."
                    ],
                )
            vector = _embed_texts(self._embed_client, embed_config, [query.query])[0]
            with self._engine.connect() as conn:
                rows = conn.execute(
                    sql_text(
                        """
                        SELECT chunk_id, content, passage_locator, source_ref_json
                        FROM knowledge_chunks
                        WHERE corpus_ref = :corpus AND index_generation = :generation
                          AND 1 - (embedding <=> cast(:query_vector as vector)) >= :min_similarity
                        ORDER BY embedding <=> cast(:query_vector as vector)
                        LIMIT :limit
                        """
                    ),
                    {
                        "corpus": self._corpus_ref,
                        "generation": current.index_generation,
                        "query_vector": json.dumps([float(x) for x in vector]),
                        "limit": self._top_k,
                        "min_similarity": self._min_similarity,
                    },
                ).mappings().all()
        except Exception as error:  # port trả lỗi có cấu trúc cho graph, không làm chết run
            return KnowledgeResult(
                status="error", query_id=query_id,
                limitations=[f"Truy xuất corpus Google lỗi: {error}"],
            )
        if not rows:
            return KnowledgeResult(
                status="no_evidence", query_id=query_id,
                corpus_refs=[self._corpus_ref],
                index_generation=current.index_generation,
                limitations=["Không tìm thấy passage nào đủ gần câu hỏi trong corpus đã ingest"],
            )
        now = datetime.now(UTC)
        evidence = []
        denied_count = 0
        for row in rows:
            # psycopg trả JSONB về dict sẵn; chấp nhận cả string (tùy driver/serializer).
            raw_ref = row["source_ref_json"]
            source_ref = (
                SourceRef.model_validate_json(raw_ref)
                if isinstance(raw_ref, (str, bytes, bytearray))
                else SourceRef.model_validate(raw_ref)
            )
            if self._access_check is not None and not self._access_check(
                scope_ref, "source.read", "source", source_ref.source_id
            ):
                denied_count += 1
                continue
            evidence.append(
                Evidence(
                    evidence_id=row["chunk_id"],
                    source_ref=source_ref,
                    passage_locator=row["passage_locator"],
                    excerpt=row["content"],
                    retrieved_at=now,
                )
            )
        if not evidence:
            return KnowledgeResult(status="denied" if denied_count else "no_evidence", query_id=query_id,
                                   limitations=["Không có passage được phép sử dụng."])
        return KnowledgeResult(
            status="ok",
            query_id=query_id,
            index_generation=current.index_generation,
            corpus_refs=[self._corpus_ref],
            evidence=evidence,
            limitations=[
                "Nội dung tổng hợp cho demo; ingest/embed/retrieval thật nhưng tài liệu nguồn là fixture trên Drive.",
                "Quyền Drive không được xác minh lại tại thời điểm đọc; access mapping là bản sao tại thời điểm ingest (ADR 008 §4, chưa chốt cơ chế).",
            ],
        )
