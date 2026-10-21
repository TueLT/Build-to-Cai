"""Rút chữ PDF/DOCX tải lên trong một process con có trần (Spec 169).

Parser PDF chạy trên byte người dùng gửi nên không chạy trong process API: mỗi file một process con
(`python -m task_services.document_text_worker <đuôi>`, byte qua stdin, JSON qua stdout) với trần bộ nhớ
(`document_text_worker.MEMORY_BYTES`), trần CPU và thời gian (`CAI_DOCUMENT_TEXT_TIMEOUT_SECONDS`), env tối thiểu (không
mang secret của API). Số process cùng lúc trong một process API có trần (`CAI_DOCUMENT_TEXT_CONCURRENCY`); hết chỗ quá
lâu → 503 `document_text_busy`.

Lỗi trả mã rõ: `file_content_mismatch` (hỏng), `file_encrypted` (có mật khẩu mở), `file_unreadable` (quá lâu, quá nặng,
process con chết). Không log nội dung.
"""

import json
import logging
import os
import subprocess
import sys
import threading
from pathlib import Path

from api.errors import ApiError
from domain.documents import DocumentText
from domain.uploads import UploadRejected
from runtime_config import document_text_concurrency, document_text_timeout_seconds
from task_services.document_text_worker import UNREADABLE

logger = logging.getLogger("cai.files")

_BACKEND = Path(__file__).resolve().parents[1]
_SLOTS: threading.BoundedSemaphore | None = None
_SLOTS_LOCK = threading.Lock()


def _slots() -> threading.BoundedSemaphore:
    global _SLOTS
    with _SLOTS_LOCK:
        if _SLOTS is None:
            _SLOTS = threading.BoundedSemaphore(document_text_concurrency())
        return _SLOTS


def _child_env() -> dict[str, str]:
    env = {"PYTHONPATH": str(_BACKEND), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8",
           "LANG": "C.UTF-8"}
    if os.environ.get("PATH"):
        env["PATH"] = os.environ["PATH"]
    return env


def extract(extension: str, content: bytes) -> DocumentText:
    """Chữ của tài liệu (process con); lỗi → `UploadRejected`, hết chỗ chạy → `ApiError` 503."""
    timeout = document_text_timeout_seconds()
    slots = _slots()
    if not slots.acquire(timeout=timeout):
        raise ApiError(503, "document_text_busy", "Đang đọc nhiều tài liệu cùng lúc; thử tải lên lại sau ít phút.")
    try:
        try:
            done = subprocess.run(
                [sys.executable, "-m", "task_services.document_text_worker", extension, str(timeout)], input=content,
                capture_output=True, timeout=timeout + 5, cwd=_BACKEND, env=_child_env(), check=False)
        except subprocess.TimeoutExpired:
            logger.warning("rút chữ %s quá %ss", extension, timeout)
            raise UploadRejected("file_unreadable", UNREADABLE) from None
    finally:
        slots.release()
    try:
        payload = json.loads(done.stdout.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        logger.warning("rút chữ %s lỗi (exit %s)", extension, done.returncode)
        raise UploadRejected("file_unreadable", UNREADABLE) from None
    if not payload.get("ok"):
        raise UploadRejected(str(payload.get("code") or "file_unreadable"), str(payload.get("message") or UNREADABLE))
    return DocumentText(text=str(payload["text"]), pages=payload.get("pages"), truncated=bool(payload.get("truncated")))
