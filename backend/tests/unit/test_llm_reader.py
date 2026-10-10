"""Gom lời gọi model và điểm phản hồi từ span LangSmith giả (Spec 062): thuần, không gọi mạng."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from observability.llm_reader import aggregate_feedback, aggregate_llm, model_of

SINCE = datetime(2026, 10, 1, tzinfo=timezone.utc)


def llm(minutes, model="gpt-x", ms=1000, error=None, prompt=100, completion=50, cost=0.01):
    start = SINCE + timedelta(minutes=minutes)
    return SimpleNamespace(start_time=start, end_time=start + timedelta(milliseconds=ms), error=error, prompt_tokens=prompt,
                           completion_tokens=completion, total_cost=cost, extra={"metadata": {"ls_model_name": model}, "inputs": "BÍ MẬT"})


def test_aggregate_llm_buckets_tokens_cost_latency_and_errors():
    runs = [llm(5), llm(10, ms=3000, error="Timeout: x"), llm(70, model="gpt-y", cost=0.5)]
    [series] = aggregate_llm(runs, SINCE, 1, 3, "none")
    assert series["key"] == "all"
    assert series["calls"] == [2, 1, 0] and series["errors"] == [1, 0, 0]
    assert series["prompt_tokens"] == [200, 100, 0] and series["completion_tokens"] == [100, 50, 0]
    assert series["cost_usd"] == [0.02, 0.5, 0.0]
    assert series["p50_ms"][0] == 1000 and series["p99_ms"][0] == 3000 and series["p50_ms"][2] is None


def test_aggregate_llm_group_by_model_orders_by_calls_and_drops_out_of_range():
    runs = [llm(5, model="a"), llm(6, model="a"), llm(7, model="b"), llm(60 * 5, model="c")]
    series = aggregate_llm(runs, SINCE, 1, 3, "model")
    assert [item["key"] for item in series] == ["a", "b"]  # c nằm ngoài khoảng


def test_model_of_reads_only_the_model_name():
    assert model_of(llm(0, model="gpt-z")) == "gpt-z"
    assert model_of(SimpleNamespace(extra={"invocation_params": {"model": "m1"}})) == "m1"
    assert model_of(SimpleNamespace(extra=None)) == "—"


def test_aggregate_feedback_weighted_average_per_key():
    runs = [SimpleNamespace(start_time=SINCE + timedelta(minutes=5), feedback_stats={"correct": {"n": 2, "avg": 1.0}, "tone": {"n": 1, "avg": 0.0}}),
            SimpleNamespace(start_time=SINCE + timedelta(minutes=8), feedback_stats={"correct": {"n": 2, "avg": 0.0}}),
            SimpleNamespace(start_time=SINCE + timedelta(minutes=9), feedback_stats=None)]
    series = {item["key"]: item for item in aggregate_feedback(runs, SINCE, 1, 2)}
    assert series["correct"]["count"] == [4, 0] and series["correct"]["avg"] == [0.5, None]
    assert series["tone"]["count"] == [1, 0]


def test_fetch_root_traces_splits_range_into_parallel_windows_and_dedupes(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace
    from observability import llm_reader

    calls = []
    since = datetime(2026, 10, 1, tzinfo=timezone.utc)
    until = since + timedelta(hours=80)

    class FakeClient:
        def read_project(self, project_name):
            return SimpleNamespace(id="proj-1")

        def list_runs(self, **query):
            calls.append(query)
            low = query["start_time"]
            # Mỗi đoạn trả 1 trace thuộc đoạn đó, đoạn đầu trả thêm trace trùng id của đoạn thứ hai (biên) để kiểm khử trùng.
            runs = [SimpleNamespace(id=f"t-{low.isoformat()}", start_time=low + timedelta(minutes=1))]
            if low == since:
                runs.append(SimpleNamespace(id=f"t-{(since + (until - since) / 8).isoformat()}", start_time=since + timedelta(hours=9)))
            return runs

    monkeypatch.setattr(llm_reader, "_client", lambda settings: FakeClient())
    result = llm_reader.fetch_root_traces(SimpleNamespace(project="p"), since, until)
    assert len(calls) == llm_reader.TRACE_WINDOWS
    assert all(call["is_root"] and call["project_id"] == "proj-1" and "limit" not in call and call["end_time"] > call["start_time"] for call in calls)
    assert all("inputs" not in call["select"] and "outputs" not in call["select"] for call in calls)
    assert len(result.runs) == llm_reader.TRACE_WINDOWS and not result.truncated
    starts = [run.start_time for run in result.runs]
    assert starts == sorted(starts, reverse=True)


def test_fetch_root_traces_flags_truncated_and_falls_back_when_end_time_rejected(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace
    from observability import llm_reader

    since = datetime(2026, 10, 1, tzinfo=timezone.utc)
    until = since + timedelta(hours=8)

    class Many:
        def read_project(self, project_name):
            return SimpleNamespace(id="p")

        def list_runs(self, **query):
            return (SimpleNamespace(id=f"{query['start_time']}-{n}", start_time=query["start_time"]) for n in range(llm_reader.TRACE_WINDOW_MAX + 5))
    monkeypatch.setattr(llm_reader, "_client", lambda settings: Many())
    assert llm_reader.fetch_root_traces(SimpleNamespace(project="p"), since, until).truncated

    class Rejects:
        def read_project(self, project_name):
            return SimpleNamespace(id="p")

        def list_runs(self, **query):
            if "end_time" in query:
                raise ValueError("unknown field end_time")
            return [SimpleNamespace(id="a", start_time=since + timedelta(hours=1))]
    monkeypatch.setattr(llm_reader, "_client", lambda settings: Rejects())
    result = llm_reader.fetch_root_traces(SimpleNamespace(project="p"), since, until)
    assert [run.id for run in result.runs] == ["a"] and not result.truncated


def test_llm_and_feedback_readers_use_the_same_parallel_windows(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace
    from observability import llm_reader

    calls = []
    since = datetime(2026, 10, 1, tzinfo=timezone.utc)

    class FakeClient:
        def read_project(self, project_name):
            return SimpleNamespace(id="p")

        def list_runs(self, **query):
            calls.append(query)
            return []
    monkeypatch.setattr(llm_reader, "_client", lambda settings: FakeClient())
    llm_reader.fetch_llm_runs(SimpleNamespace(project="p"), since, since + timedelta(hours=24))
    llm_reader.fetch_feedback_runs(SimpleNamespace(project="p"), since, since + timedelta(hours=24))
    assert len(calls) == 2 * llm_reader.TRACE_WINDOWS
    assert sum(call.get("run_type") == "llm" for call in calls) == llm_reader.TRACE_WINDOWS
    assert sum(bool(call.get("is_root")) for call in calls) == llm_reader.TRACE_WINDOWS
    assert all("limit" not in call and "project_name" not in call for call in calls)
