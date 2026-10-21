"""SDK thật (anthropic, openai) trên mock transport với fixture SSE của `tests/fixtures/providers` (Spec 120 §8).

Mỗi `Script` là hàng đợi response theo thứ tự request; request đã gửi (method, path, header, body JSON) được ghi lại để
test kiểm đúng wire format. Không gọi mạng.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import httpx2

FIXTURES = Path(__file__).parent / "fixtures" / "providers"


def sse(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


@dataclass
class Reply:
    status: int = 200
    body: bytes | dict[str, Any] = b""
    headers: dict[str, str] = field(default_factory=dict)

    @classmethod
    def stream(cls, name: str, **headers: str) -> "Reply":
        return cls(200, sse(name), {"content-type": "text/event-stream", **headers})

    @classmethod
    def error(cls, status: int, kind: str, message: str, **headers: str) -> "Reply":
        return cls(status, {"type": "error", "error": {"type": kind, "message": message}}, headers)

    @classmethod
    def openai_error(cls, status: int, code: str, message: str, **headers: str) -> "Reply":
        return cls(status, {"error": {"message": message, "type": "invalid_request_error", "code": code}}, headers)


@dataclass
class Sent:
    method: str
    path: str
    headers: dict[str, str]
    body: dict[str, Any]


class Script:
    def __init__(self, *replies: Reply | Callable[[Sent], Reply]) -> None:
        self.replies = list(replies)
        self.sent: list[Sent] = []

    def _next(self, request: Any) -> tuple[int, dict[str, str], bytes]:
        raw = request.read()
        sent = Sent(method=request.method, path=request.url.path, headers=dict(request.headers),
                    body=json.loads(raw) if raw else {})
        self.sent.append(sent)
        assert self.replies, f"fixture không còn response cho request {sent.path}"
        reply = self.replies.pop(0)
        if callable(reply):
            reply = reply(sent)
        content = reply.body if isinstance(reply.body, bytes) else json.dumps(reply.body).encode()
        headers = {"content-type": "application/json", **reply.headers} if not isinstance(reply.body, bytes) else dict(
            reply.headers)
        return reply.status, headers, content

    def anthropic(self, *, hooks: list[Callable[[Any], None]] | None = None) -> Any:
        import anthropic

        def handler(request: httpx2.Request) -> httpx2.Response:
            status, headers, content = self._next(request)
            return httpx2.Response(status, headers=headers, content=content)

        http = httpx2.Client(transport=httpx2.MockTransport(handler), event_hooks={"response": hooks or []})
        return anthropic.Anthropic(api_key="test-only-not-sent", base_url="https://anthropic.fixture.test",
                                   max_retries=0, http_client=http)

    def openai(self, *, base_url: str = "https://endpoint.fixture.test/v1",
               hooks: list[Callable[[Any], None]] | None = None) -> Any:
        import openai

        def handler(request: httpx.Request) -> httpx.Response:
            status, headers, content = self._next(request)
            return httpx.Response(status, headers=headers, content=content)

        http = httpx.Client(transport=httpx.MockTransport(handler), event_hooks={"response": hooks or []})
        return openai.OpenAI(api_key="test-only-not-sent", base_url=base_url, max_retries=0, http_client=http)
