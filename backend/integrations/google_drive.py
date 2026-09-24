"""Đọc tài liệu Google Drive cho corpus của Template (ADR 008, ADR 010; Spec 009 §7).

Connector `google_drive` chỉ là **nguồn**: liệt kê Google Docs trong thư mục (`files.list`), export
markdown (fallback text/plain). Chiến lược phục vụ (full_context hay indexed) và chunk/embed/
retrieve nằm ở `knowledge.*`. Thư mục do Template khai (`folder_ref: env:NAME`); không còn corpus
mặc định toàn cục hay map tài liệu về corpus fixture.

Điểm yếu đã ghi trong ADR 008 §4 và ADR 010 §3: quyền Drive không được kiểm lại lúc query; quyền
đọc là theo corpus trong cAI.
"""

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from integrations.google_auth import GoogleCredentials
from knowledge.chunking import Document, document_title
from knowledge.documents import SourceUnavailable

_HTTP_TIMEOUT_SECONDS = 30
_DRIVE_LIST_URL = "https://www.googleapis.com/drive/v3/files"
_DRIVE_EXPORT_URL = "https://www.googleapis.com/drive/v3/files/{file_id}/export"
_DOC_MIME = "application/vnd.google-apps.document"
_MARKDOWN_EXPORT = "text/markdown"
_PLAIN_EXPORT = "text/plain"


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


def drive_documents(credentials: GoogleCredentials, folder_id: str) -> list[Document]:
    """Mọi Google Docs trong thư mục thành Document (document_id = Drive file ID); file khác bỏ qua."""
    documents = []
    for item in _list_folder_files(credentials, folder_id):
        if item.get("mimeType") != _DOC_MIME:
            continue
        text = _export_document(credentials, str(item["id"]))
        name = str(item.get("name", "")) or str(item["id"])
        documents.append(Document(document_id=str(item["id"]), title=document_title(text, name), text=text,
                                  version=str(item.get("modifiedTime", ""))))
    return documents


def drive_loader_from_env():
    """DriveLoader dùng credentials từ env; chỉ đọc env khi corpus Drive thật sự được dùng."""

    def load(folder_id: str) -> list[Document]:
        try:
            return drive_documents(GoogleCredentials.from_env(), folder_id)
        except Exception as error:  # thiếu env/lỗi mạng → lỗi có cấu trúc cho caller
            raise SourceUnavailable(f"Không đọc được Google Drive: {error}") from None

    return load
