"""Đọc tài liệu của corpus từ nguồn đã bind trong Template (ADR 010 §2: nguồn và chiến lược độc lập).

Manifest corpus là chính khai báo trong Template (`corpora.yaml`): `fixture_file` đọc file trong
`files` của Template version, `google_drive` (cách cũ, ADR 008: refresh token ingestion riêng) đọc thư mục Drive
khai qua `env:`. `workspace_drive` (Spec 032, Drive qua kết nối Google của org) không đọc ở đây mà từ snapshot đã nạp
(`knowledge.drive_corpus`). Không còn map tài liệu về một corpus mặc định toàn cục.

SourceRef của corpus ở mức corpus (`source_id = corpus_id`), khớp resource policy `corpus:<id>`
(template/policy.py); vị trí trong tài liệu nằm ở `passage_locator` của từng evidence. Hash nội
dung tính trên toàn bộ tài liệu của corpus nên full_context, indexed và source viewer ra cùng
SourceRef khi nội dung không đổi.
"""

import hashlib
import os
from collections.abc import Callable, Mapping
from pathlib import PurePosixPath
from typing import Any

from harness.runtime.types import SourceRef
from knowledge.chunking import Document, corpus_content_hash, document_title

# (folder_id) → tài liệu của thư mục; adapter Drive thật nằm ở integrations.google_drive.
DriveLoader = Callable[[str], list[Document]]


class SourceUnavailable(RuntimeError):
    """Nguồn chưa đọc được (thiếu env, lỗi mạng, file không có); caller trả lỗi có cấu trúc."""


def resolve_param(value: Any) -> Any:
    """Tham số `env:NAME` lấy giá trị lúc chạy; thiếu là lỗi, không đoán giá trị mặc định."""
    if isinstance(value, str) and value.startswith("env:"):
        name = value[len("env:"):]
        resolved = os.environ.get(name)
        if not resolved:
            raise SourceUnavailable(f"Chưa đặt biến môi trường {name} cho nguồn của Template")
        return resolved
    return value


def file_document(path: str, text: str) -> Document:
    stem = PurePosixPath(path).stem
    return Document(
        document_id=stem,
        title=document_title(text, stem),
        text=text,
        version=hashlib.sha256(text.encode("utf-8")).hexdigest()[:16],
    )


def load_documents(
    source: Mapping[str, Any],
    files: Mapping[str, str],
    *,
    drive_loader: DriveLoader | None = None,
) -> list[Document]:
    """Tài liệu của một corpus theo binding `{connector, params}`."""
    connector = source.get("connector")
    params = source.get("params") or {}
    if connector == "fixture_file":
        path = str(params.get("path", ""))
        if path not in files:
            raise SourceUnavailable(f"File '{path}' không có trong Template")
        return [file_document(path, files[path])]
    if connector == "google_drive":
        if drive_loader is None:
            raise SourceUnavailable("Chưa cấu hình Google Drive cho worker/API")
        documents = drive_loader(str(resolve_param(params.get("folder_ref"))))
        if not documents:
            raise SourceUnavailable("Thư mục Drive của corpus không có tài liệu nào")
        return documents
    raise SourceUnavailable(f"connector '{connector}' không dùng được cho corpus")


def corpus_source_ref(corpus_id: str, connector: str, documents: list[Document]) -> SourceRef:
    """SourceRef cấp corpus; cùng nội dung → cùng version/hash dù phục vụ theo chiến lược nào."""
    content_hash = corpus_content_hash(documents)
    fixture = connector == "fixture_file"
    return SourceRef(
        source_id=corpus_id,
        connection_ref=connector,
        provider="fixture" if fixture else "google",
        # `fixture://<source_id>` để FE mở source viewer như nguồn fixture hiện có.
        locator=f"fixture://{corpus_id}" if fixture else f"google-drive://{corpus_id}",
        source_version=f"sha256:{content_hash[:16]}",
        content_hash=content_hash,
        citation_ref=corpus_id,
        # Nguồn demo/test là dữ liệu tổng hợp (ADR 008); connector thật chưa có cờ riêng.
        synthetic=True,
        access_ref=corpus_id,
    )
