"""Contract test bằng response ghi sẵn (Spec 130 §5): phát lại cassette và kiểm request connector gửi đi.

Cassette là JSON:

```json
{"source": "hình dạng theo <URL tài liệu chính thức>; giá trị tổng hợp",
 "interactions": [
   {"request": {"method": "GET", "url": "https://graph.facebook.com/v26.0/me/accounts",
                "query": {"fields": "id,name"}, "json": {...}, "form": {...}},
    "response": {"status": 200, "headers": {"x-app-usage": "..."}, "json": {...}},
    "repeat": false}
 ]}
```

`CassetteTransport` khớp request theo method + URL (không query) + **tập con** query/JSON/form khai trong cassette (request
thật có thể thêm tham số như `access_token`, `appsecret_proof`; giá trị `<redacted>` chỉ đòi khóa có mặt, nên cassette
ghi từ API thật phát lại được); mỗi interaction dùng một lần trừ khi `repeat: true`.
Không khớp → `CassetteMismatch` (test fail, message đã lọc secret). `assert_exhausted()` kiểm mọi interaction bắt buộc
đã được dùng.

`RecordingTransport` (round 2, có credential thật): bọc transport thật, ghi lại interaction với secret đã lọc
(`SCRUB_KEYS` trong query/form/JSON, header xác thực bị bỏ) để thay cassette tổng hợp bằng response thật.
"""

import json
import threading
import urllib.parse
from pathlib import Path
from typing import Any

from connector_kit.http import HttpRequest, HttpResponse, Transport

# `token`: form của lời gọi thu hồi (Google `/revoke`, RFC 7009) mang refresh token; `input_token`: token được kiểm ở
# `debug_token` của Meta.
SCRUB_KEYS = frozenset({"access_token", "refresh_token", "client_secret", "secret", "appsecret_proof", "code",
                        "auth_code", "fb_exchange_token", "id_token", "code_verifier", "password", "client_key",
                        "token", "input_token"})
SCRUB_HEADERS = frozenset({"authorization", "access-token", "developer-token", "cookie", "set-cookie"})
# Header của response giữ khi ghi (ngoài `x-*`): URL phiên upload resumable (YouTube), byte đã nhận, chờ bao lâu,
# request id của Google Ads.
RECORD_HEADERS = frozenset({"location", "range", "retry-after", "request-id"})
REDACTED = "<redacted>"


class CassetteMismatch(AssertionError):
    pass


def _split(url: str) -> tuple[str, dict[str, str]]:
    parts = urllib.parse.urlsplit(url)
    return (urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", "")),
            dict(urllib.parse.parse_qsl(parts.query, keep_blank_values=True)))


def _body(request: HttpRequest) -> tuple[Any, dict[str, str] | None]:
    if not request.body:
        return None, None
    kind = request.headers.get("Content-Type", "").lower()
    text = request.body.decode("utf-8", errors="replace")
    if "json" in kind:
        try:
            return json.loads(text), None
        except ValueError:
            return None, None
    if "x-www-form-urlencoded" in kind:
        return None, dict(urllib.parse.parse_qsl(text, keep_blank_values=True))
    return None, None


def subset(expected: Any, actual: Any) -> bool:
    """`expected` ⊆ `actual`: dict theo khóa (đệ quy), còn lại so bằng (list so từng phần tử theo thứ tự). Giá trị
    `<redacted>` (secret đã lọc khi ghi cassette) khớp mọi giá trị: chỉ cần khóa có mặt."""
    if expected == REDACTED:
        return actual is not None
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(key in actual and subset(value, actual[key])
                                                for key, value in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(expected) == len(actual) and all(
            subset(left, right) for left, right in zip(expected, actual, strict=True))
    return expected == actual


def scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: REDACTED if key in SCRUB_KEYS else scrub(item) for key, item in value.items()}
    if isinstance(value, list):
        return [scrub(item) for item in value]
    return value


def describe(request: HttpRequest) -> str:
    base, query = _split(request.url)
    data, form = _body(request)
    return json.dumps({"method": request.method, "url": base, "query": scrub(query), "json": scrub(data),
                       "form": scrub(form)}, ensure_ascii=False)


class CassetteTransport:
    """Transport phát lại cassette; `calls` giữ request đã nhận (đã lọc secret) để test kiểm thêm."""

    def __init__(self, cassette: dict[str, Any] | Path | str) -> None:
        if isinstance(cassette, (Path, str)):
            cassette = json.loads(Path(cassette).read_text(encoding="utf-8"))
        self.interactions: list[dict[str, Any]] = list(cassette.get("interactions") or [])
        self._used = [False] * len(self.interactions)
        self._lock = threading.Lock()
        self.calls: list[dict[str, Any]] = []

    def _matches(self, spec: dict[str, Any], request: HttpRequest) -> bool:
        base, query = _split(request.url)
        data, form = _body(request)
        return (spec.get("method", "GET").upper() == request.method.upper() and spec.get("url") == base
                and subset(spec.get("query") or {}, query)
                and ("json" not in spec or subset(spec["json"], data))
                and ("form" not in spec or subset(spec["form"], form)))

    def __call__(self, request: HttpRequest, timeout: float) -> HttpResponse:
        with self._lock:
            self.calls.append(json.loads(describe(request)))
            for index, interaction in enumerate(self.interactions):
                if (interaction.get("repeat") or not self._used[index]) and \
                        self._matches(interaction.get("request") or {}, request):
                    self._used[index] = True
                    response = interaction.get("response") or {}
                    body = response.get("body")
                    raw = body.encode("utf-8") if isinstance(body, str) else json.dumps(
                        response.get("json", {}), ensure_ascii=False).encode("utf-8")
                    headers = {key.lower(): str(value) for key, value in (response.get("headers") or {}).items()}
                    return HttpResponse(int(response.get("status", 200)), headers, raw)
        raise CassetteMismatch(f"request không có trong cassette: {describe(request)}")

    def assert_exhausted(self) -> None:
        missing = [interaction.get("request") for index, interaction in enumerate(self.interactions)
                   if not self._used[index] and not interaction.get("optional")]
        if missing:
            raise CassetteMismatch(f"interaction chưa được dùng: {json.dumps(missing, ensure_ascii=False)}")


class RecordingTransport:
    """Bọc transport thật, ghi interaction đã lọc secret; `save(path)` ghi cassette."""

    def __init__(self, inner: Transport, *, source: str) -> None:
        self._inner = inner
        self._source = source
        self.interactions: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def __call__(self, request: HttpRequest, timeout: float) -> HttpResponse:
        response = self._inner(request, timeout)
        base, query = _split(request.url)
        data, form = _body(request)
        spec: dict[str, Any] = {"method": request.method, "url": base, "query": scrub(query)}
        if data is not None:
            spec["json"] = scrub(data)
        if form is not None:
            spec["form"] = scrub(form)
        recorded: dict[str, Any] = {"status": response.status,
                                    "headers": {key: value for key, value in response.headers.items()
                                                if key not in SCRUB_HEADERS and (key.startswith("x-")
                                                                                 or key in RECORD_HEADERS)}}
        parsed = response.json()
        if parsed is not None:
            recorded["json"] = scrub(parsed)
        else:
            recorded["body"] = response.body.decode("utf-8", errors="replace")[:20000]
        with self._lock:
            self.interactions.append({"request": spec, "response": recorded})
        return response

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"source": self._source, "interactions": self.interactions}, ensure_ascii=False,
                                   indent=2) + "\n", encoding="utf-8")
