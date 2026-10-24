"""Adapter Chat Completions cho endpoint tương thích OpenAI (Spec 120 §5): quy đổi input, wire format, stream và response
cuối qua SDK `openai` thật trên mock transport (fixture SSE), tham số server không nhận được tắt theo model. Dữ liệu
FIXTURE tổng hợp; không gọi mạng."""

import pytest
from pydantic import BaseModel

from harness.runtime.providers.anthropic_messages import STEP_REMINDER
from harness.runtime.providers.openai_chat import ChatOptions, OpenAIChatClient, build_request, to_messages
from harness.runtime.providers.shapes import ProviderCapabilityError
from tests.provider_support import Reply, Script

TOOL = {"type": "function", "name": "final_answer", "description": "Trả kết quả", "strict": True,
        "parameters": {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"],
                       "additionalProperties": False}}


def user(text):
    return {"role": "user", "content": [{"type": "input_text", "text": text}]}


def request(**changes):
    base = dict(model="qwen3-fixture", instructions="FIXTURE system",
                input=[user("FIXTURE hỏi"), {"role": "developer", "content": [{"type": "input_text", "text": "bước"}]}],
                max_output_tokens=800, timeout=30, tools=[TOOL], tool_choice="required", parallel_tool_calls=True)
    return {**base, **changes}


def test_input_becomes_chat_messages_with_tool_calls_and_merged_user_turns():
    items = [user("a"), {"type": "reasoning", "summary": []}, {"type": "item_reference", "id": "x"},
             {"role": "assistant", "content": [{"type": "output_text", "text": "đang tra"}]},
             {"type": "function_call", "call_id": "c1", "name": "metrics_query", "arguments": '{"x": 1}'},
             {"type": "function_call", "call_id": "c2", "name": "metrics_query", "arguments": '{"x": 2}'},
             {"type": "function_call_output", "call_id": "c1", "output": "{}"},
             {"type": "function_call_output", "call_id": "c2", "output": "{}"},
             user("lượt"), {"role": "developer", "content": [{"type": "input_text", "text": "bước"}]}]
    messages = to_messages("SYS", items)
    assert [message["role"] for message in messages] == ["system", "user", "assistant", "tool", "tool", "user"]
    assert messages[2] == {"role": "assistant", "content": "đang tra", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "metrics_query", "arguments": '{"x": 1}'}},
        {"id": "c2", "type": "function", "function": {"name": "metrics_query", "arguments": '{"x": 2}'}}]}
    # Bước (developer) là chữ trong lượt user: chat template của model mở chỉ nhận system ở đầu.
    assert messages[-1]["content"] == "lượt\n\n" + STEP_REMINDER.format(text="bước")


def test_images_are_image_url_parts_unless_the_model_has_no_vision():
    image = {"type": "input_image", "detail": "auto", "image_url": "data:image/png;base64,QUJD"}
    items = [{"role": "user", "content": [{"type": "input_text", "text": "ảnh"}, image]}]
    assert to_messages(None, items)[0]["content"] == [{"type": "text", "text": "ảnh"},
                                                      {"type": "image_url", "image_url": {"url": image["image_url"]}}]
    plain = build_request(request(input=items), options=ChatOptions(image_input=False))
    assert isinstance(plain["messages"][1]["content"], str) and "không gửi được" in plain["messages"][1]["content"]


def test_tool_choice_mapping_and_hosted_tools():
    assert build_request(request())["tool_choice"] == "required"
    named = build_request(request(tool_choice={"type": "function", "name": "final_answer"}))
    assert named["tool_choice"] == {"type": "function", "function": {"name": "final_answer"}}
    subset = build_request(request(tool_choice={"type": "allowed_tools", "mode": "required", "tools": []}))
    assert subset["tool_choice"] == "required"  # tập con không ép được: port ghi ràng buộc vào chỉ dẫn bước
    with pytest.raises(ProviderCapabilityError):
        build_request(request(tools=[{"type": "code_interpreter"}]))


def test_stream_through_the_sdk_maps_events_usage_and_replay():
    script = Script(Reply.stream("chat_tool_call.sse"))
    client = OpenAIChatClient(script.openai())
    with client.responses.stream(**request(reasoning={"effort": "low"})) as stream:
        events = [(event.type, getattr(event, "delta", None), getattr(event, "output_index", None)) for event in stream]
        response = stream.get_final_response()
    assert events == [("response.reasoning_summary_text.delta", "FIXTURE nghĩ", None),
                      ("response.output_text.delta", "FIXTURE tra cứu.", 0),
                      ("response.output_item.added", None, 1),
                      ("response.function_call_arguments.delta", '{"summary": "FIXTURE ', 1),
                      ("response.function_call_arguments.delta", 'xong", "report": null}', 1)]
    assert [item.type for item in response.output] == ["reasoning", "message", "function_call"]
    assert response.output[2].call_id == "call_fixture_1"
    assert response.usage.model_dump()["input_tokens_details"] == {"cached_tokens": 512, "cache_write_tokens": 0}
    assert response.cai_replay == [
        {"role": "assistant", "content": "FIXTURE tra cứu."},
        {"type": "function_call", "call_id": "call_fixture_1", "name": "final_answer",
         "arguments": '{"summary": "FIXTURE xong", "report": null}'}]
    (sent,) = script.sent
    assert sent.path == "/v1/chat/completions"
    assert sent.body["stream"] is True and sent.body["stream_options"] == {"include_usage": True}
    assert sent.body["max_tokens"] == 800 and sent.body["reasoning_effort"] == "low"
    assert sent.body["tools"][0]["function"]["strict"] is True


def test_unsupported_parameter_is_switched_off_per_model():
    script = Script(Reply.openai_error(400, "invalid", "Unrecognized request argument supplied: stream_options"),
                    Reply.stream("chat_tool_call.sse"), Reply.stream("chat_tool_call.sse"))
    client = OpenAIChatClient(script.openai())
    client.responses.create(**request())
    client.responses.create(**request())
    assert ["stream_options" in sent.body for sent in script.sent] == [True, False, False]
    assert client.disabled("qwen3-fixture") == {"stream_options"}


def test_truncated_tool_call_is_dropped():
    script = Script(Reply.stream("chat_truncated.sse"))
    response = OpenAIChatClient(script.openai()).responses.create(**request())
    assert response.output == [] and response.stop_reason == "length" and response.usage is None


class Summary(BaseModel):
    lines: list[str]


def test_parse_uses_response_format_json_schema():
    chunk = ('data: {"id":"c","object":"chat.completion.chunk","created":1,"model":"m","choices":[{"index":0,'
             '"delta":{"content":"{\\"lines\\": [\\"FIXTURE\\"]}"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')
    script = Script(Reply(200, chunk.encode(), {"content-type": "text/event-stream"}))
    response = OpenAIChatClient(script.openai()).responses.parse(model="m", input="FIXTURE", text_format=Summary)
    assert response.output_parsed == Summary(lines=["FIXTURE"])
    assert script.sent[0].body["response_format"]["type"] == "json_schema"
    assert script.sent[0].body["response_format"]["json_schema"]["name"] == "Summary"


def test_computer_screenshots_follow_the_tool_messages_as_one_user_message():
    # Spec 170 §7: message `tool` chỉ mang chữ; ảnh của lô đi trong message user ngay sau dãy message `tool`.
    shot = {"type": "input_image", "detail": "auto", "image_url": "data:image/jpeg;base64,QUJD"}
    items = [user("a"),
             {"type": "function_call", "call_id": "c1", "name": "browser_screenshot", "arguments": "{}"},
             {"type": "function_call", "call_id": "c2", "name": "browser_read_page", "arguments": "{}"},
             {"type": "function_call_output", "call_id": "c1",
              "output": [{"type": "input_text", "text": '{"status": "ok"}'}, shot]},
             {"type": "function_call_output", "call_id": "c2", "output": '{"status": "ok"}'}]
    messages = to_messages(None, items)
    assert [message["role"] for message in messages] == ["user", "assistant", "tool", "tool", "user"]
    assert messages[2]["content"] == '{"status": "ok"}'
    assert messages[4]["content"] == [{"type": "text", "text": "Ảnh của kết quả c1:"},
                                      {"type": "image_url", "image_url": {"url": shot["image_url"]}}]
