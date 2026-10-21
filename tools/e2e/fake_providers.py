"""Provider model giả cho diễn tập dự phòng E2E (Spec 120 §6, C2). Chỉ dùng cho test, chỉ nghe loopback.

- Đường OpenAI (`/v1/responses`, `/v1/embeddings`, …): mặc định trả 401 `invalid_api_key` (khóa không dùng được →
  port chuyển ngay sang model dự phòng); `--openai down` trả 503 (lỗi tạm thời → hết retry rồi mới chuyển).
- `/v1/messages` (Anthropic Messages): stream SSE gọi `final_answer` với summary nhắc lại mã `FAILOVER-E2E-<số>` có trong tin nhắn
  của người dùng.
- `GET /__requests`: request đã nhận (đường dẫn, model) để test kiểm request nào đi đâu.

uv run --directory backend python ../tools/e2e/fake_providers.py --port 8767
"""
import argparse
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

MARKER = re.compile(r"FAILOVER-E2E-\d+")
_requests: list[dict[str, Any]] = []
_lock = threading.Lock()


def _marker(body: dict[str, Any]) -> str:
    """Mã `FAILOVER-E2E-<số>` mới nhất mà test đặt trong tin nhắn của người dùng (lịch sử đứng trước tin mới)."""
    found = MARKER.findall(json.dumps(body, ensure_ascii=False))
    return found[-1] if found else "không có mã"


def _sse(events: list[dict[str, Any]]) -> bytes:
    return "".join(f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
                   for event in events).encode()


def messages_stream(body: dict[str, Any]) -> bytes:
    model = body.get("model", "claude-fake")
    tools = {tool.get("name") for tool in body.get("tools") or []}
    summary = f"Claude dự phòng đã trả lời yêu cầu {_marker(body)}."
    events: list[dict[str, Any]] = [
        {"type": "message_start", "message": {
            "id": "msg_fake", "type": "message", "role": "assistant", "model": model, "content": [],
            "stop_reason": None, "stop_sequence": None,
            "usage": {"input_tokens": 1200, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0,
                      "output_tokens": 1}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Trả lời bằng model dự phòng."}},
        {"type": "content_block_stop", "index": 0}]
    if "final_answer" in tools:
        arguments = json.dumps({"summary": summary, "report": None}, ensure_ascii=False)
        events += [
            {"type": "content_block_start", "index": 1, "content_block": {
                "type": "tool_use", "id": "toolu_fake_final", "name": "final_answer", "input": {}}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": arguments}},
            {"type": "content_block_stop", "index": 1}]
    events += [
        {"type": "message_delta", "delta": {"stop_reason": "tool_use" if "final_answer" in tools else "end_turn",
                                            "stop_sequence": None}, "usage": {"output_tokens": 60}},
        {"type": "message_stop"}]
    return _sse(events)


class Handler(BaseHTTPRequestHandler):
    openai_mode = "unusable"

    def log_message(self, *args: Any) -> None:  # noqa: D401 - im lặng trong log E2E
        return

    def _send(self, status: int, payload: bytes, content_type: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("content-type", content_type)
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/__requests":
            with _lock:
                self._send(200, json.dumps(_requests).encode())
            return
        self._send(404, b'{"error": "not found"}')

    def do_DELETE(self) -> None:  # noqa: N802
        if self.path == "/__requests":
            with _lock:
                _requests.clear()
            self._send(204, b"")
            return
        self._send(404, b'{"error": "not found"}')

    def do_POST(self) -> None:  # noqa: N802
        raw = self.rfile.read(int(self.headers.get("content-length") or 0))
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        path = self.path.split("?")[0]
        with _lock:
            _requests.append({"path": path, "model": body.get("model")})
        if path.endswith("/v1/messages"):
            self._send(200, messages_stream(body), "text/event-stream")
        elif self.openai_mode == "down":
            self._send(503, json.dumps({"error": {"message": "FIXTURE: fake OpenAI is down", "type": "server_error",
                                                  "code": "server_error"}}).encode())
        else:
            self._send(401, json.dumps({"error": {"message": "FIXTURE: fake OpenAI rejects every key",
                                                  "type": "invalid_request_error",
                                                  "code": "invalid_api_key"}}).encode())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--openai", choices=("unusable", "down"), default="unusable")
    args = parser.parse_args()
    Handler.openai_mode = args.openai
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
