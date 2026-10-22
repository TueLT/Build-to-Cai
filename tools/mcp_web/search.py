"""Nhà cung cấp tìm kiếm web cho `web_search` (Spec 124 §1): giao diện chung, Brave Search API và bản giả.

Owner chọn Brave Search API ngày 22/10/2026 (index riêng, trả tiêu đề, URL, đoạn trích, tuổi trang). Nhà cung cấp khác
chỉ cần lớp mới có `search(...)` cùng chữ ký; server không đổi.

- `BraveSearch`: `GET https://api.search.brave.com/res/v1/web/search`, header `X-Subscription-Token`; `count` 1–20,
  `freshness` `pd`/`pw`/`pm`/`py`, `country` (mã 2 chữ hoặc `ALL`), `search_lang`. Lỗi khóa → `provider_auth`, hết
  quota/giới hạn tốc độ → `rate_limited` (kèm số giây nên chờ nếu Brave báo), lỗi phía Brave → `provider_unavailable`.
- `FakeSearch`: kết quả tổng hợp tất định từ `fixtures/web.json` (test, E2E, dev không có khóa); không gọi mạng.
- `UnconfiguredSearch`: deployment chưa có khóa → mọi lần tìm trả `provider_auth` nói rõ thiếu khóa; `web_fetch` vẫn chạy.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx

BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"
MAX_RESULTS = 10
MAX_QUERY_CHARS = 400
FRESHNESS = {"": None, "day": "pd", "week": "pw", "month": "pm", "year": "py"}
COUNTRY_RE = re.compile(r"^([A-Z]{2}|ALL)$")
LANGUAGE_RE = re.compile(r"^[a-z]{2}(-[a-z]{2,4})?$")
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "web.json"


class SearchError(Exception):
    def __init__(self, code: str, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.retry_after = retry_after


@dataclass(frozen=True)
class SearchHit:
    title: str
    url: str
    snippet: str
    published: str | None = None


class SearchProvider(Protocol):
    name: str

    def search(self, query: str, *, count: int, freshness: str, country: str, language: str) -> list[SearchHit]: ...


def check_query(query: str, count: int, freshness: str, country: str, language: str) -> tuple[str, str, str]:
    text = " ".join(query.split())
    if not text:
        raise SearchError("invalid_query", "câu tìm kiếm trống")
    if len(text) > MAX_QUERY_CHARS:
        raise SearchError("invalid_query", f"câu tìm kiếm dài quá {MAX_QUERY_CHARS} ký tự")
    if not 1 <= count <= MAX_RESULTS:
        raise SearchError("invalid_query", f"số kết quả phải từ 1 tới {MAX_RESULTS}")
    if freshness not in FRESHNESS:
        raise SearchError("invalid_query", "freshness chỉ nhận day, week, month, year hoặc để trống")
    country = country.strip().upper() or "ALL"
    if not COUNTRY_RE.match(country):
        raise SearchError("invalid_query", "country là mã quốc gia 2 chữ (ví dụ VN) hoặc ALL")
    language = language.strip().lower()
    if language and not LANGUAGE_RE.match(language):
        raise SearchError("invalid_query", "language là mã ngôn ngữ (ví dụ vi, en)")
    return text, country, language


def _text(value: Any) -> str:
    return re.sub(r"<[^>]+>", "", str(value or "")).strip()  # Brave đánh dấu từ khớp bằng <strong>


class BraveSearch:
    name = "Brave Search"

    def __init__(self, api_key: str, *, client: httpx.Client | None = None, timeout: float = 10.0) -> None:
        if not api_key:
            raise ValueError("thiếu khóa Brave Search API")
        self._key = api_key
        self._client = client or httpx.Client(timeout=timeout)

    def search(self, query: str, *, count: int, freshness: str, country: str, language: str) -> list[SearchHit]:
        params: dict[str, Any] = {"q": query, "count": count, "country": country, "safesearch": "moderate",
                                  "extra_snippets": "true", "result_filter": "web"}
        if FRESHNESS[freshness]:
            params["freshness"] = FRESHNESS[freshness]
        if language:
            params["search_lang"] = language
        try:
            response = self._client.get(BRAVE_URL, params=params, headers={
                "X-Subscription-Token": self._key, "Accept": "application/json", "Accept-Encoding": "gzip"})
        except httpx.TimeoutException as exc:
            raise SearchError("provider_unavailable", "Brave Search không trả lời kịp") from exc
        except httpx.HTTPError as exc:
            raise SearchError("provider_unavailable", "không kết nối được Brave Search") from exc
        if response.status_code in {401, 403}:
            raise SearchError("provider_auth", "Brave Search từ chối khóa API (sai, hết hạn hoặc chưa bật gói)")
        if response.status_code == 429:
            retry = response.headers.get("retry-after", "")
            raise SearchError("rate_limited", "Brave Search báo vượt giới hạn tốc độ hoặc hết quota",
                              float(retry) if retry.replace(".", "", 1).isdigit() else None)
        if response.status_code == 422:
            raise SearchError("invalid_query", "Brave Search không nhận câu tìm kiếm này")
        if response.status_code >= 400:
            raise SearchError("provider_unavailable", f"Brave Search lỗi HTTP {response.status_code}")
        try:
            results = ((response.json().get("web") or {}).get("results")) or []
        except ValueError as exc:
            raise SearchError("provider_unavailable", "Brave Search trả dữ liệu không đọc được") from exc
        hits = []
        for item in results[:count]:
            url = str(item.get("url") or "")
            if not url.startswith(("http://", "https://")):
                continue
            extra = [_text(part) for part in item.get("extra_snippets") or [] if _text(part)]
            snippet = " … ".join([_text(item.get("description")), *extra[:2]]).strip(" …")
            hits.append(SearchHit(title=_text(item.get("title")) or url, url=url, snippet=snippet,
                                  published=str(item.get("page_age") or item.get("age") or "") or None))
        return hits


class FakeSearch:
    """Kết quả tổng hợp: mục đầu tiên có mọi từ khóa `match` nằm trong câu tìm kiếm; không khớp → danh sách rỗng."""

    name = "tìm kiếm giả (dữ liệu tổng hợp)"

    def __init__(self, fixtures: dict[str, Any] | None = None) -> None:
        data = fixtures if fixtures is not None else json.loads(FIXTURES.read_text(encoding="utf-8"))
        self._entries = data.get("search") or []
        self.queries: list[str] = []

    def search(self, query: str, *, count: int, freshness: str, country: str, language: str) -> list[SearchHit]:
        self.queries.append(query)
        folded = query.casefold()
        for entry in self._entries:
            if all(word.casefold() in folded for word in entry["match"]):
                return [SearchHit(**hit) for hit in entry["results"][:count]]
        return []


class UnconfiguredSearch:
    """Chưa có khóa Brave: server vẫn lên (đọc URL được), lần tìm báo lỗi có cấu trúc thay vì task chết lúc khởi động."""

    name = "chưa cấu hình"

    def __init__(self, env_name: str) -> None:
        self._env_name = env_name

    def search(self, query: str, *, count: int, freshness: str, country: str, language: str) -> list[SearchHit]:
        raise SearchError("provider_auth", f"deployment chưa cấu hình khóa tìm kiếm web ({self._env_name}); "
                                           "web_fetch vẫn đọc được URL cụ thể")
