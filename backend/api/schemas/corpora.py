"""View màn quản trị corpus (Spec 032 §1): trạng thái nạp corpus của org, kết quả làm mới."""

from typing import Literal

from api.schemas.common import ContractModel, OpaqueId, UtcDatetime, Version

# `pending`/`ready`: corpus Drive qua kết nối của org (`workspace_drive`); `static`: nội dung cố định (fixture của
# Template); `legacy`: Drive đọc bằng refresh token ingestion riêng (connector `google_drive` cũ, ADR 008).
CorpusStatus = Literal["pending", "ready", "static", "legacy"]


class CorpusErrorView(ContractModel):
    code: str
    message: str
    # Câu hướng dẫn cho admin (ví dụ kết nối Google ở trang Kết nối); None khi không có gợi ý.
    hint: str | None = None
    at: UtcDatetime | None = None


class CorpusSkippedView(ContractModel):
    """File trong thư mục không nạp được (`unsupported_file_type`, `too_many_files`, `listing_truncated`)."""

    file_id: str | None = None
    name: str | None = None
    mime_type: str | None = None
    reason: str


class CorpusView(ContractModel):
    corpus_id: OpaqueId
    description: str
    strategy: Literal["full_context", "indexed", "outline"]
    connector: str
    refreshable: bool
    status: CorpusStatus
    snapshot_id: str | None = None
    documents: int | None = None
    skipped: list[CorpusSkippedView] = []
    refreshed_at: UtcDatetime | None = None
    # Lỗi lần làm mới gần nhất (vẫn giữ snapshot cũ nếu có).
    last_error: CorpusErrorView | None = None


class CorpusListView(ContractModel):
    template_version: Version
    corpora: list[CorpusView]


class CorpusRefreshReceipt(ContractModel):
    """Kết quả làm mới: `ok: false` = nguồn chưa đọc được (mã + gợi ý), trạng thái corpus giữ nguyên."""

    corpus_id: OpaqueId
    ok: bool
    snapshot_id: str | None = None
    # Snapshot mới được tạo (false = nội dung không đổi so với snapshot đã có).
    created: bool = False
    documents: int | None = None
    error_code: str | None = None
    message: str | None = None
    hint: str | None = None
