"""`MeteredClient` (Spec 122 §1): mọi response có usage thành một `UsageEvent`, đúng phạm vi, không làm hỏng lời gọi."""

from types import SimpleNamespace

import pytest

from harness.runtime.metering import CODE_INTERPRETER_SESSION, MeteredClient, MeterScope, metering_scope
from harness.runtime.pricing import UsageCounts

pytestmark = pytest.mark.goal("C4")


class Recorder:
    def __init__(self, fail: bool = False) -> None:
        self.events = []
        self.fail = fail

    def record(self, event) -> None:
        if self.fail:
            raise RuntimeError("sổ hỏng")
        self.events.append(event)


def _response(model: str = "gpt-5.6-luna-2026-07-30", **usage):
    return SimpleNamespace(model=model, usage=SimpleNamespace(**usage) if usage else None)


class FakeStream:
    def __init__(self, final) -> None:
        self._final = final
        self.calls = 0

    def __iter__(self):
        return iter(["delta"])

    def get_final_response(self):
        self.calls += 1
        return self._final


class FakeStreamManager:
    def __init__(self, stream: FakeStream) -> None:
        self.stream = stream

    def __enter__(self):
        return self.stream

    def __exit__(self, *exc):
        return False


class FakeClient:
    def __init__(self, response=None, stream=None) -> None:
        self.response = response or _response(input_tokens=10, output_tokens=2)
        self._stream = stream
        self.options = {}
        self.responses = SimpleNamespace(create=lambda **_: self.response, parse=lambda **_: self.response,
                                         stream=lambda **_: FakeStreamManager(self._stream), retrieve=lambda: "raw")
        self.embeddings = SimpleNamespace(create=lambda **_: SimpleNamespace(usage={"prompt_tokens": 5}))
        self.containers = SimpleNamespace(create=lambda **_: SimpleNamespace(id="cntr_1"))
        self.files = "files"

    def with_options(self, **options):
        copy = FakeClient(self.response, self._stream)
        copy.options = options
        return copy


def test_create_records_usage_under_the_current_scope_with_the_request_model():
    meter = Recorder()
    client = MeteredClient(FakeClient(), meter, provider="openai")
    with metering_scope(org_id="org-a", run_id="run-1", agent_id="agent-x"):
        client.responses.create(model="gpt-5.6-luna", input="hi")
    [event] = meter.events
    assert (event.provider, event.model, event.billing) == ("openai", "gpt-5.6-luna", "platform")
    assert event.scope == MeterScope(org_id="org-a", run_id="run-1", agent_id="agent-x", purpose="agent")
    assert event.usage == UsageCounts(input_tokens=10, output_tokens=2)


def test_snapshot_name_is_trimmed_when_the_request_has_no_model():
    meter = Recorder()
    MeteredClient(FakeClient(), meter, provider="openai").responses.parse(input="hi")
    assert meter.events[0].model == "gpt-5.6-luna"


def test_client_org_and_purpose_fill_gaps_in_the_scope():
    meter = Recorder()
    client = MeteredClient(FakeClient(), meter, provider="anthropic", billing="byok", purpose="rerank").for_org("org-b")
    client.responses.create(model="claude-haiku-5-5")
    with metering_scope(org_id="org-c", purpose="approval"):
        client.responses.create(model="claude-haiku-5-5")
    first, second = meter.events
    assert (first.scope.org_id, first.scope.purpose, first.billing) == ("org-b", "rerank", "byok")
    # Mục đích của client đè mục đích của phạm vi (rerank trong lượt agent vẫn là rerank); org của phạm vi thắng.
    assert (second.scope.org_id, second.scope.purpose) == ("org-c", "rerank")


def test_nested_scope_keeps_unset_fields_and_resets_after_the_block():
    meter = Recorder()
    client = MeteredClient(FakeClient(), meter, provider="openai")
    with metering_scope(org_id="org-a", run_id="run-1"):
        with metering_scope(purpose="summary", run_id=None):
            client.responses.create(model="m")
        client.responses.create(model="m")
    client.responses.create(model="m")
    assert [(e.scope.org_id, e.scope.run_id, e.scope.purpose) for e in meter.events] == [
        ("org-a", "run-1", "summary"), ("org-a", "run-1", "agent"), (None, None, "agent")]


def test_stream_records_once_whether_or_not_the_caller_reads_the_final_response():
    final = _response(input_tokens=30, output_tokens=4)
    for read_final in (True, False):
        meter = Recorder()
        stream = FakeStream(final)
        client = MeteredClient(FakeClient(stream=stream), meter, provider="openai")
        with client.responses.stream(model="m") as live:
            assert list(live) == ["delta"]
            if read_final:
                assert live.get_final_response() is final
                assert live.get_final_response() is final
        assert len(meter.events) == 1 and meter.events[0].usage.input_tokens == 30
        assert stream.calls == 1


def test_stream_that_fails_midway_records_nothing():
    meter = Recorder()
    client = MeteredClient(FakeClient(stream=FakeStream(_response(input_tokens=1))), meter, provider="openai")
    with pytest.raises(ValueError):
        with client.responses.stream(model="m"):
            raise ValueError("ngắt giữa chừng")
    assert meter.events == []


def test_embeddings_containers_and_passthrough_attributes():
    meter = Recorder()
    client = MeteredClient(FakeClient(), meter, provider="openai").with_options(timeout=5)
    assert client._client.options == {"timeout": 5}
    client.embeddings.create(model="text-embedding-3-small", input=["a"])
    client.containers.create(name="x")
    assert client.files == "files" and client.responses.retrieve() == "raw"
    embedding, container = meter.events
    assert (embedding.model, embedding.scope.purpose, embedding.usage.input_tokens) == ("text-embedding-3-small",
                                                                                          "embedding", 5)
    assert (container.tool, container.scope.purpose) == (CODE_INTERPRETER_SESSION, "sandbox")


def test_responses_without_usage_are_not_recorded_and_meter_errors_never_break_the_call():
    meter = Recorder()
    client = MeteredClient(FakeClient(response=_response()), meter, provider="openai")
    assert client.responses.create(model="m").usage is None
    assert meter.events == []
    broken = MeteredClient(FakeClient(), Recorder(fail=True), provider="openai")
    assert broken.responses.create(model="m").usage.input_tokens == 10
