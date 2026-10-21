"""Ghi lại fixture SSE của provider từ API thật (Spec 120 §8).

Gửi các request chuẩn (một tool call, hai tool call song song, structured output) qua đúng adapter của model port, chép
nguyên byte response vào `tests/fixtures/providers/recorded/` để test hợp đồng (`test_provider_recorded.py`) chạy lại
offline. Prompt và dữ liệu là FIXTURE tổng hợp; không ghi khóa, header request hay request id. Có usage thật (vài
nghìn token mỗi lần chạy với model mặc định).

uv run --env-file ../.env --directory backend python -m scripts.record_provider_fixtures --provider anthropic
uv run --env-file ../.env --directory backend python -m scripts.record_provider_fixtures --provider chat \
    --chat-base-url http://localhost:8000/v1 --chat-model qwen3-fixture
"""
import argparse
import json
import os
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from harness.runtime.providers.anthropic_messages import AnthropicMessagesClient
from harness.runtime.providers.openai_chat import OpenAIChatClient

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "backend" / "tests" / "fixtures" / "providers" / "recorded"
DROPPED_HEADERS = {"content-encoding", "content-length", "transfer-encoding"}

FINAL_ANSWER = {"type": "function", "name": "final_answer", "description": "Trả kết quả cuối của lượt.",
                "strict": True, "parameters": {
                    "type": "object", "properties": {"summary": {"type": "string"},
                                                     "report": {"type": ["string", "null"]}},
                    "required": ["summary", "report"], "additionalProperties": False}}
METRICS_QUERY = {"type": "function", "name": "metrics_query", "description": "Đọc một chỉ số tổng hợp theo tên.",
                 "strict": True, "parameters": {
                     "type": "object", "properties": {"metric": {"type": "string"}},
                     "required": ["metric"], "additionalProperties": False}}


class Summary(BaseModel):
    lines: list[str]


def user(text: str) -> dict[str, Any]:
    return {"role": "user", "content": [{"type": "input_text", "text": text}]}


CASES: dict[str, dict[str, Any]] = {
    "tool_use": dict(
        instructions="Bạn là agent kiểm thử FIXTURE. Luôn trả kết quả bằng function final_answer.",
        input=[user("FIXTURE: báo cáo xong việc kiểm thử bằng final_answer, summary là 'FIXTURE xong'.")],
        tools=[FINAL_ANSWER]),
    "two_calls": dict(
        instructions="Bạn là agent kiểm thử FIXTURE. Gọi các function độc lập song song trong cùng một lượt.",
        input=[user("FIXTURE: đọc cùng lúc hai chỉ số 'fixture_a' và 'fixture_b' bằng metrics_query, "
                    "chưa trả lời gì khác.")],
        tools=[METRICS_QUERY, FINAL_ANSWER], parallel_tool_calls=True),
    "structured": dict(
        instructions="Bạn là agent kiểm thử FIXTURE.",
        input=[user("FIXTURE: liệt kê đúng hai dòng 'FIXTURE một' và 'FIXTURE hai'.")],
        text_format=Summary),
}


def tee_transport(module: Any, inner: Any, sink: list[tuple[int, bytes]]) -> Any:
    """Transport bọc transport thật của SDK (`httpx` cho openai, `httpx2` cho anthropic): đọc hết response, giữ byte
    (đã giải nén) để ghi fixture, trả lại cho SDK nguyên trạng."""

    class Tee(module.BaseTransport):
        def handle_request(self, request: Any) -> Any:
            response = inner.handle_request(request)
            body = response.read()
            sink.append((response.status_code, body))
            headers = [(key, value) for key, value in response.headers.items() if key.lower() not in DROPPED_HEADERS]
            return module.Response(response.status_code, headers=headers, content=body)

        def close(self) -> None:
            inner.close()

    return Tee()


def anthropic_facade(sink: list[tuple[int, bytes]], api_key: str) -> AnthropicMessagesClient:
    import anthropic
    import httpx2

    http = httpx2.Client(transport=tee_transport(httpx2, httpx2.HTTPTransport(), sink), timeout=120)
    return AnthropicMessagesClient(anthropic.Anthropic(api_key=api_key, max_retries=0, http_client=http))


def chat_facade(sink: list[tuple[int, bytes]], api_key: str | None, base_url: str) -> OpenAIChatClient:
    import httpx
    import openai

    http = httpx.Client(transport=tee_transport(httpx, httpx.HTTPTransport(), sink), timeout=120)
    return OpenAIChatClient(openai.OpenAI(api_key=api_key or "not-needed", base_url=base_url, max_retries=0,
                                          http_client=http))


def record(prefix: str, model: str, facade: Callable[[list[tuple[int, bytes]]], Any], out: Path) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for case, request in CASES.items():
        sink: list[tuple[int, bytes]] = []
        client = facade(sink)
        method = client.responses.parse if "text_format" in request else client.responses.create
        try:
            response = method(model=model, max_output_tokens=2000, reasoning={"effort": "low"}, timeout=120, **request)
            outcome = {"output": [getattr(item, "type", None) for item in response.output],
                       "stop_reason": response.stop_reason,
                       "usage": response.usage.model_dump() if response.usage else None}
        except Exception as exc:  # noqa: BLE001 - ghi lại để owner xem, các ca khác vẫn chạy
            outcome = {"error": type(exc).__name__, "message": str(exc)[:300]}
        if sink:
            status, body = sink[-1]  # request cuối (sau khi adapter tự tắt tham số server không nhận)
            name = f"{prefix}_{case}.sse"
            (out / name).write_bytes(body)
            outcome |= {"file": name, "status": status, "attempts": len(sink)}
        results[case] = outcome
        print(f"{prefix}/{case}: {json.dumps(outcome, ensure_ascii=False)}")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--provider", choices=("anthropic", "chat", "all"), default="anthropic")
    parser.add_argument("--anthropic-model", default="claude-haiku-5-5")
    parser.add_argument("--chat-base-url", default=os.environ.get("CAI_FIXTURE_CHAT_BASE_URL"))
    parser.add_argument("--chat-model", default=os.environ.get("CAI_FIXTURE_CHAT_MODEL"))
    parser.add_argument("--chat-key-env", default="CAI_FIXTURE_CHAT_API_KEY")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    manifest_path = args.out / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    recorded_at = datetime.now(UTC).isoformat(timespec="seconds")

    if args.provider in ("anthropic", "all"):
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            print("Thiếu ANTHROPIC_API_KEY (xem owner-actions step 4).", file=sys.stderr)
            return 2
        cases = record("anthropic", args.anthropic_model, lambda sink: anthropic_facade(sink, key), args.out)
        manifest["anthropic"] = {"model": args.anthropic_model, "recorded_at": recorded_at, "cases": cases}
    if args.provider in ("chat", "all"):
        if not (args.chat_base_url and args.chat_model):
            print("Thiếu --chat-base-url/--chat-model cho endpoint tương thích OpenAI.", file=sys.stderr)
            return 2
        key = os.environ.get(args.chat_key_env)
        cases = record("chat", args.chat_model, lambda sink: chat_facade(sink, key, args.chat_base_url), args.out)
        manifest["chat"] = {"model": args.chat_model, "recorded_at": recorded_at, "cases": cases}

    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
