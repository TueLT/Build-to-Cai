"""Client tương tác với Microsoft Graph API cho SharePoint (F22).

Lưu ý:
- Scaffold chuẩn bị cho integration; T05 (SharePoint tenant/site/library/auth) chưa chốt.
- Hỗ trợ app credential (client_credentials) và delegated token khi T05 được duyệt.
- Chỉ đọc dữ liệu số liệu phục vụ MetricsPort; không dùng cho thay thế KB.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx


@dataclass(frozen=True)
class ItemMetadata:
    item_id: str
    name: str
    size: int
    etag: str
    web_url: str
    last_modified_at: datetime


@dataclass(frozen=True)
class DriveItemContent:
    metadata: ItemMetadata
    content: bytes
    sha256: str
    version: str


class SharePointClient:
    """HTTP client giao tiếp SharePoint qua Microsoft Graph API v1.0."""

    GRAPH_BASE_URL = "https://graph.microsoft.com/v1.0"

    def __init__(
        self,
        tenant_id: str,
        client_id: str,
        client_secret: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.tenant_id = tenant_id
        self.client_id = client_id
        self._client_secret = client_secret
        self._timeout = timeout

    def _get_token(self) -> str:
        """Lấy access token qua client_credentials (hoặc mock/delegated token khi dev)."""
        # T05 còn mở: scaffold trả token hoặc raise NotImplementedError khi thiếu secret
        if not self._client_secret:
            raise NotImplementedError("T05: SharePoint auth (client_secret/certificate) chưa được cấu hình.")
        # ADR 008 chuyển demo sang Google; scaffold này chưa có token exchange.
        raise NotImplementedError("SharePoint token exchange chưa triển khai; không gửi token giả tới Graph.")

    def fetch_drive_item(
        self,
        site_id: str,
        drive_id: str,
        item_id: str,
    ) -> DriveItemContent:
        """Tải nội dung file và metadata từ SharePoint Drive."""
        headers = {"Authorization": f"Bearer {self._get_token()}"}
        url = f"{self.GRAPH_BASE_URL}/sites/{site_id}/drives/{drive_id}/items/{item_id}"

        with httpx.Client(timeout=self._timeout) as client:
            meta_res = client.get(url, headers=headers)
            meta_res.raise_for_status()
            meta_json = meta_res.json()

            content_res = client.get(f"{url}/content", headers=headers)
            content_res.raise_for_status()
            raw_bytes = content_res.content

        content_hash = hashlib.sha256(raw_bytes).hexdigest()
        metadata = ItemMetadata(
            item_id=meta_json.get("id", item_id),
            name=meta_json.get("name", "unknown"),
            size=meta_json.get("size", len(raw_bytes)),
            etag=meta_json.get("eTag", ""),
            web_url=meta_json.get("webUrl", ""),
            last_modified_at=datetime.now(timezone.utc),
        )
        return DriveItemContent(
            metadata=metadata,
            content=raw_bytes,
            sha256=content_hash,
            version=meta_json.get("eTag", content_hash[:12]),
        )

    def list_items(
        self,
        site_id: str,
        drive_id: str,
        folder_path: str = "root",
    ) -> list[ItemMetadata]:
        """Liệt kê các files trong một thư mục SharePoint."""
        headers = {"Authorization": f"Bearer {self._get_token()}"}
        if folder_path == "root":
            url = f"{self.GRAPH_BASE_URL}/sites/{site_id}/drives/{drive_id}/root/children"
        else:
            url = f"{self.GRAPH_BASE_URL}/sites/{site_id}/drives/{drive_id}/root:/{folder_path}:/children"

        with httpx.Client(timeout=self._timeout) as client:
            res = client.get(url, headers=headers)
            res.raise_for_status()
            data = res.json().get("value", [])

        results: list[ItemMetadata] = []
        for item in data:
            results.append(
                ItemMetadata(
                    item_id=item["id"],
                    name=item["name"],
                    size=item.get("size", 0),
                    etag=item.get("eTag", ""),
                    web_url=item.get("webUrl", ""),
                    last_modified_at=datetime.now(timezone.utc),
                )
            )
        return results
