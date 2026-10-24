"""Adapter Anthropic Messages (Spec 120 §4): quy đổi input Responses → Messages, wire format gửi đi, stream và response
cuối qua SDK `anthropic` thật trên mock transport (fixture SSE), tính năng bị từ chối tắt theo model, từ chối của model,
phân loại lỗi và header rate limit. Dữ liệu FIXTURE tổng hợp; không gọi mạng."""

import json

import anthropic
import pytest
from pydantic import BaseModel

from harness.runtime.provider_errors import capture_rate_headers, classify, rate_headers, record_rate_headers
from harness.runtime.providers.anthropic_messages import (
    REFUSAL_FALLBACK_BETA, STEP_REMINDER, THINKING_BINDING_BETA, AnthropicMessagesClient, AnthropicOptions, build_request,
    register_tool_mapper, to_messages,
)
from harness.runtime.providers.shapes import ModelRefused, ProviderCapabilityError
from harness.runtime.transcript import BREAKPOINT
from tests.provider_support import Reply, Script

TOOL = {"type": "function", "name": "final_answer", "description": "Trả kết quả", "strict": True,
        "parameters": {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"],
                       "additionalProperties": False}}


def user(text, **extra):
    return {"role": "user", "content": [{"type": "input_text", "text": text, **extra}]}


def step(text="FIXTURE bước"):
    return {"role": "developer", "content": [{"type": "input_text", "text": text}]}


def request(**changes):
    base = dict(model="claude-sonnet-5-5", instructions="FIXTURE system", input=[user("FIXTURE hỏi"), step()],
                max_output_tokens=1000, timeout=30, tools=[TOOL], tool_choice="required", parallel_tool_calls=True)
    return {**base, **changes}


# --- Quy đổi input ---


def test_developer_step_becomes_a_mid_conversation_system_message_only_where_the_api_allows_it():
    messages = to_messages([user("a"), step("cuối")])
    assert messages[-1] == {"role": "system", "content": [{"type": "text", "text": "cuối"}]}
    # Bước của lượt trước, sau đó là assistant (output lượt trước): vẫn là system.
    earlier = to_messages([user("a"), step("trước"), {"role": "assistant", "content": "ok"}, user("b"), step("sau")])
    assert [message["role"] for message in earlier] == ["user", "system", "assistant", "user", "system"]
    # Bước theo sau là user (output lượt trước rỗng): API không nhận system ở đó → text trong lượt user.
    orphan = to_messages([user("a"), step("trước"), user("b"), step("sau")])
    assert orphan[0] == {"role": "user", "content": [
        {"type": "text", "text": "a"}, {"type": "text", "text": STEP_REMINDER.format(text="trước")},
        {"type": "text", "text": "b"}]}
    assert orphan[1]["role"] == "system"
    # Model không nhận role system: mọi bước là text.
    plain = to_messages([user("a"), step("cuối")], system_role=False)
    assert [message["role"] for message in plain] == ["user"]


def test_function_calls_and_outputs_become_paired_tool_use_and_tool_result():
    items = [user("a"),
             {"type": "function_call", "call_id": "call:1", "name": "metrics_query", "arguments": '{"x": 1}'},
             {"type": "function_call", "call_id": "call_2", "name": "metrics_query", "arguments": "không phải json"},
             user("kết quả file"),
             {"type": "function_call_output", "call_id": "call:1", "output": '{"ok": 1}'},
             {"type": "function_call_output", "call_id": "call_2", "output": '{"ok": 2}'},
             {"type": "function_call_output", "call_id": "mồ côi", "output": "{}"}, step()]
    messages = to_messages(items)
    assistant = messages[1]
    assert assistant["role"] == "assistant"
    assert assistant["content"] == [
        {"type": "tool_use", "id": "call_1", "name": "metrics_query", "input": {"x": 1}},
        {"type": "tool_use", "id": "call_2", "name": "metrics_query",
         "input": {"_invalid_arguments": "không phải json"}}]
    results = messages[2]["content"]
    # tool_result đứng đầu message user kế tiếp; kết quả không có tool_use tương ứng thành chữ.
    assert [block["type"] for block in results] == ["tool_result", "tool_result", "text", "text"]
    assert results[0] == {"type": "tool_result", "tool_use_id": "call_1", "content": '{"ok": 1}'}
    assert results[3]["text"].startswith("Kết quả lời gọi m")


def test_replayed_anthropic_blocks_go_back_verbatim_and_openai_only_items_are_dropped():
    thinking = {"type": "thinking", "thinking": "FIXTURE", "signature": "sig"}
    tool_use = {"type": "tool_use", "id": "toolu_1", "name": "final_answer", "input": {"summary": "x"}}
    items = [user("a"), {"type": "reasoning", "provider": "anthropic", "block": thinking},
             {"role": "assistant", "content": [{"type": "output_text", "text": "chữ"}],
              "native": {"provider": "anthropic", "block": {"type": "text", "text": "chữ"}}},
             {"type": "function_call", "call_id": "toolu_1", "name": "final_answer", "arguments": "{}",
              "native": {"provider": "anthropic", "block": tool_use}},
             {"type": "reasoning", "id": "rs_openai", "summary": []}, {"type": "item_reference", "id": "msg_x"},
             {"type": "function_call_output", "call_id": "toolu_1", "output": "{}"}, step()]
    messages = to_messages(items)
    assert messages[1] == {"role": "assistant", "content": [thinking, {"type": "text", "text": "chữ"}, tool_use]}
    assert messages[2]["content"][0]["tool_use_id"] == "toolu_1"


def test_images_breakpoints_and_system_prompt_cache():
    image = {"type": "input_image", "detail": "auto", "image_url": "data:image/png;base64,QUJD"}
    heic = {"type": "input_image", "detail": "auto", "image_url": "data:image/heic;base64,QUJD"}
    items = [{"role": "user", "content": [{"type": "input_text", "text": "ctx", "prompt_cache_breakpoint": BREAKPOINT}]},
             user("h1", prompt_cache_breakpoint=BREAKPOINT), user("h2", prompt_cache_breakpoint=BREAKPOINT),
             {"role": "user", "content": [{"type": "input_text", "text": "ảnh"}, image, heic]}, step()]
    kwargs = build_request(request(input=items))
    blocks = kwargs["messages"][0]["content"]
    # Tối đa 2 breakpoint trong messages (system + 2 + cache tự động = trần 4): giữ 2 cái cuối.
    assert ["cache_control" in block for block in blocks[:3]] == [False, True, True]
    assert blocks[4] == {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "QUJD"}}
    assert blocks[5]["type"] == "text" and "không gửi được" in blocks[5]["text"]
    assert kwargs["system"] == [{"type": "text", "text": "FIXTURE system", "cache_control": {"type": "ephemeral"}}]
    assert kwargs["cache_control"] == {"type": "ephemeral"}
    no_images = build_request(request(input=items), options=AnthropicOptions(image_input=False))
    assert all(block["type"] != "image" for block in no_images["messages"][0]["content"])


def test_request_maps_tools_effort_thinking_and_betas():
    kwargs = build_request(request(reasoning={"effort": "minimal", "summary": "auto"}))
    assert kwargs["tools"] == [{"name": "final_answer", "description": "Trả kết quả",
                                "input_schema": TOOL["parameters"], "strict": True, "eager_input_streaming": True}]
    # Model Claude hiện hành không cho ép tool: luôn auto (ràng buộc ở chỉ dẫn bước của port).
    assert kwargs["tool_choice"] == {"type": "auto"}
    assert kwargs["output_config"] == {"effort": "low"}
    assert kwargs["thinking"] == {"type": "adaptive", "display": "summarized",
                                  "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
    assert kwargs["fallbacks"] == "default"
    assert kwargs["betas"] == [THINKING_BINDING_BETA, REFUSAL_FALLBACK_BETA]
    assert kwargs["max_tokens"] == 1000 and kwargs["timeout"] == 30
    reduced = build_request(request(), disabled=frozenset({"binding", "fallbacks", "strict", "eager_streaming"}))
    assert "betas" not in reduced and "fallbacks" not in reduced
    assert reduced["thinking"] == {"type": "adaptive", "display": "omitted"}
    assert reduced["tools"][0].keys() == {"name", "description", "input_schema"}


def test_hosted_tools_need_a_registered_mapper():
    with pytest.raises(ProviderCapabilityError):
        build_request(request(tools=[TOOL, {"type": "code_interpreter", "container": "c"}]))
    register_tool_mapper("fixture_hosted", lambda tool: {"type": "fixture_20260101", "name": "fixture"})
    kwargs = build_request(request(tools=[{"type": "fixture_hosted"}]))
    assert kwargs["tools"] == [{"type": "fixture_20260101", "name": "fixture"}]


# --- SDK thật trên fixture ---


def test_stream_events_final_response_usage_and_replay_from_the_recorded_fixture():
    script = Script(Reply.stream("anthropic_tool_use.sse"))
    client = AnthropicMessagesClient(script.anthropic())
    with client.responses.stream(**request(reasoning={"effort": "medium", "summary": "auto"})) as stream:
        events = [(event.type, getattr(event, "delta", None), getattr(event, "output_index", None)) for event in stream]
        response = stream.get_final_response()
    assert events == [
        ("response.reasoning_summary_text.delta", "FIXTURE cần trả kết quả", None),
        ("response.output_text.delta", "FIXTURE đang tổng hợp.", 1),
        ("response.output_item.added", None, 2),
        ("response.function_call_arguments.delta", '{"summary": "FIXTURE ', 2),
        ("response.function_call_arguments.delta", 'xong", "report": null}', 2)]
    assert [item.type for item in response.output] == ["reasoning", "message", "function_call"]
    call = response.output[2]
    assert (call.call_id, call.name, json.loads(call.arguments)) == (
        "toolu_fixture_01", "final_answer", {"summary": "FIXTURE xong", "report": None})
    assert call.id is None  # không id: transcript nối `cai_replay`, không dùng item_reference
    # Token vào gồm phần ghi và đọc cache (như Responses API).
    assert response.usage.model_dump() == {
        "input_tokens": 7120, "output_tokens": 350, "total_tokens": 7470,
        "input_tokens_details": {"cached_tokens": 5000, "cache_write_tokens": 2000},
        "output_tokens_details": {"reasoning_tokens": 200}}
    assert response.output_text == "FIXTURE đang tổng hợp."
    assert [item.get("type") or item["role"] for item in response.cai_replay] == ["reasoning", "assistant",
                                                                                 "function_call"]
    assert response.cai_replay[0]["block"]["signature"] == "FIXTURE-signature-AAA"
    (sent,) = script.sent
    assert sent.path == "/v1/messages" and sent.body["stream"] is True
    assert sent.headers["anthropic-beta"] == f"{THINKING_BINDING_BETA},{REFUSAL_FALLBACK_BETA}"
    assert sent.body["messages"][-1]["role"] == "system"


def test_create_drains_the_stream_and_parallel_calls_keep_their_ids():
    script = Script(Reply.stream("anthropic_two_calls.sse"))
    response = AnthropicMessagesClient(script.anthropic()).responses.create(**request())
    assert [(item.call_id, item.name) for item in response.output if item.type == "function_call"] == [
        ("toolu_fixture_a", "metrics_query"), ("toolu_fixture_b", "metrics_query")]
    assert response.usage.input_tokens_details.cached_tokens == 6800


def test_rejected_feature_is_switched_off_for_that_model_and_the_request_resent():
    script = Script(Reply.error(400, "invalid_request_error", "thinking.block_binding: Extra inputs are not permitted"),
                    Reply.error(400, "invalid_request_error",
                                "Unexpected value(s) `server-side-fallback-2026-07-01` for the `anthropic-beta` header"),
                    Reply.stream("anthropic_tool_use.sse"), Reply.stream("anthropic_tool_use.sse"))
    client = AnthropicMessagesClient(script.anthropic())
    client.responses.create(**request())
    first, second, third = script.sent
    assert "block_binding" in first.body["thinking"] and "block_binding" not in second.body["thinking"]
    assert "fallbacks" in second.body and "fallbacks" not in third.body and "anthropic-beta" not in third.headers
    assert client.disabled("claude-sonnet-5-5") == {"binding", "fallbacks"}
    client.responses.create(**request())  # nhớ theo model: không thử lại tính năng đã bị từ chối
    assert len(script.sent) == 4 and "fallbacks" not in script.sent[3].body


def test_other_bad_requests_are_raised_unchanged():
    script = Script(Reply.error(400, "invalid_request_error", "messages: roles must alternate"))
    with pytest.raises(anthropic.BadRequestError):
        AnthropicMessagesClient(script.anthropic()).responses.create(**request())
    assert len(script.sent) == 1


def test_invalid_thinking_signature_is_recovered_once_without_old_thinking_blocks():
    thinking = {"type": "thinking", "thinking": "FIXTURE", "signature": "hỏng"}
    items = [user("a"), {"type": "reasoning", "provider": "anthropic", "block": thinking},
             {"type": "function_call", "call_id": "toolu_1", "name": "final_answer", "arguments": "{}",
              "native": {"provider": "anthropic",
                         "block": {"type": "tool_use", "id": "toolu_1", "name": "final_answer", "input": {}}}},
             {"type": "function_call_output", "call_id": "toolu_1", "output": "{}"}, step()]
    script = Script(Reply.error(400, "invalid_request_error", "Invalid signature in thinking block"),
                    Reply.stream("anthropic_tool_use.sse"))
    AnthropicMessagesClient(script.anthropic()).responses.create(**request(input=items))
    first, second = script.sent
    assert first.body["messages"][1]["content"][0]["type"] == "thinking"
    assert [block["type"] for block in second.body["messages"][1]["content"]] == ["tool_use"]


def test_refusal_raises_model_refused_with_its_category():
    script = Script(Reply.stream("anthropic_refusal.sse"))
    with pytest.raises(ModelRefused) as refused:
        AnthropicMessagesClient(script.anthropic()).responses.create(**request())
    assert refused.value.category == "cyber"


def test_overloaded_error_mid_stream_is_transient():
    script = Script(Reply.stream("anthropic_overloaded.sse"))
    with pytest.raises(anthropic.APIStatusError) as failed:
        AnthropicMessagesClient(script.anthropic()).responses.create(**request())
    error = classify(failed.value)
    assert error.transient and error.code == "overloaded_error" and not error.unusable


class Verdict(BaseModel):
    decision: str
    reason: str


def test_parse_sends_the_json_schema_and_returns_the_parsed_model():
    script = Script(Reply.stream("anthropic_structured.sse"))
    client = AnthropicMessagesClient(script.anthropic())
    response = client.responses.parse(model="claude-opus-5-5", instructions="FIXTURE",
                                      input=[{"role": "user", "content": "FIXTURE"}], text_format=Verdict,
                                      max_output_tokens=500, timeout=30, reasoning={"effort": "high"})
    assert response.output_parsed == Verdict(decision="approve", reason="FIXTURE an toàn")
    (sent,) = script.sent
    assert sent.body["output_config"]["effort"] == "high"
    assert sent.body["output_config"]["format"]["type"] == "json_schema"
    assert set(sent.body["output_config"]["format"]["schema"]["properties"]) == {"decision", "reason"}
    assert sent.body["messages"] == [{"role": "user", "content": [{"type": "text", "text": "FIXTURE"}]}]


def test_parse_falls_back_to_schema_in_the_prompt_when_structured_output_is_rejected():
    script = Script(Reply.error(400, "invalid_request_error", "output_config.format: not supported for this model"),
                    Reply.stream("anthropic_structured.sse"))
    response = AnthropicMessagesClient(script.anthropic()).responses.parse(
        model="claude-haiku-4-5", input="FIXTURE", text_format=Verdict, max_output_tokens=200)
    assert response.output_parsed.decision == "approve"
    assert "format" not in (script.sent[1].body.get("output_config") or {})
    assert "schema" in script.sent[1].body["system"][-1]["text"]


# --- Phân loại lỗi, header rate limit ---


def status_error(cls, status, kind, headers=None):
    import httpx2

    response = httpx2.Response(status, headers=headers or {},
                               request=httpx2.Request("POST", "https://anthropic.fixture.test/v1/messages"))
    return cls(f"{status}", response=response, body={"type": "error", "error": {"type": kind, "message": "FIXTURE"}})


@pytest.mark.parametrize(("cls", "status", "kind", "transient", "unusable"), [
    (anthropic.RateLimitError, 429, "rate_limit_error", True, False),
    (anthropic.OverloadedError, 529, "overloaded_error", True, False),
    (anthropic.InternalServerError, 500, "api_error", True, False),
    (anthropic.AuthenticationError, 401, "authentication_error", False, True),
    (anthropic.PermissionDeniedError, 403, "permission_error", False, True),
    (anthropic.APIStatusError, 402, "billing_error", False, True),
    (anthropic.NotFoundError, 404, "not_found_error", False, True),
    (anthropic.BadRequestError, 400, "invalid_request_error", False, False),
])
def test_anthropic_errors_are_classified(cls, status, kind, transient, unusable):
    error = classify(status_error(cls, status, kind, {"retry-after": "7"}))
    assert (error.transient, error.unusable, error.status, error.code) == (transient, unusable, status, kind)
    assert error.retry_after == (7.0 if transient else None)


def test_connection_errors_are_transient():
    import httpx2

    error = classify(anthropic.APIConnectionError(request=httpx2.Request("POST", "https://anthropic.fixture.test")))
    assert error.transient and not error.unusable


def test_anthropic_rate_limit_headers_feed_the_shared_bucket():
    headers = {"anthropic-ratelimit-tokens-limit": "400000", "anthropic-ratelimit-tokens-remaining": "390000",
               "anthropic-ratelimit-tokens-reset": "2999-01-01T00:00:00Z"}
    parsed = rate_headers(headers)
    assert (parsed.limit_tokens, parsed.remaining_tokens) == (400000, 390000) and parsed.reset_tokens_seconds > 0
    script = Script(Reply.stream("anthropic_two_calls.sse", **headers))
    client = AnthropicMessagesClient(script.anthropic(hooks=[record_rate_headers]))
    with capture_rate_headers() as seen:
        client.responses.create(**request())
    assert [(item.limit_tokens, item.remaining_tokens) for item in seen] == [(400000, 390000)]


def test_computer_tool_output_with_screenshot_becomes_text_and_image_blocks():
    # Spec 170 §7: kết quả tool máy tính là danh sách chữ + ảnh → block text/image trong tool_result.
    shot = {"type": "input_image", "detail": "auto", "image_url": "data:image/jpeg;base64,QUJD"}
    items = [user("a"), {"type": "function_call", "call_id": "call_1", "name": "browser_screenshot", "arguments": "{}"},
             {"type": "function_call_output", "call_id": "call_1",
              "output": [{"type": "input_text", "text": '{"status": "ok"}'}, shot]}, step()]
    (result,) = [block for block in to_messages(items)[2]["content"] if block["type"] == "tool_result"]
    assert result["content"] == [
        {"type": "text", "text": '{"status": "ok"}'},
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "QUJD"}}]
    blind = to_messages(items, image_input=False)[2]["content"][0]["content"]
    assert [block["type"] for block in blind] == ["text", "text"]
