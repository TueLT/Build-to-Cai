"""Spec 050: handle nguồn ngắn trong view model — render, chú giải, quy đổi citation, bỏ handle khỏi văn bản."""

import json
from datetime import datetime, timezone

from langgraph.checkpoint.memory import InMemorySaver

from harness.coordination.graphs import build_agent_graph, thread_config
from harness.runtime.context_window import condense_child
from harness.runtime.scripted_model import ModelScript, ScriptedModelPort
from harness.runtime.source_handles import (
    HandleMap, SourceHandleModel, SourceView, call_label, context_sources, handle_flag_capture,
    history_message_cost, resolve_outcome, source_key, source_label,
)
from harness.runtime.transcript import STABLE_KEYS, TRANSCRIPT_VERSION, begin_turn, stable_body
from harness.runtime.types import (
    AttachmentFile, ChildResult, Evidence, FinalOutcome, HistoryMessage, KnowledgeResult, MetricsResult, MetricWindow,
    ModelContext, SourceRef, ToolCallResult,
)

NOW = datetime(2026, 9, 29, 6, 10, tzinfo=timezone.utc)
FORBIDDEN = ("content_hash", "access_ref", "connection_ref", "retrieved_at", "source_version", "query_id",
             "index_generation", "evidence_id")


def ref(source_id: str, version: str = "v1", provider: str = "fixture") -> SourceRef:
    return SourceRef(source_id=source_id, connection_ref="c", provider=provider, locator=f"fixture://{source_id}",
                     source_version=version, content_hash="a" * 64, citation_ref=source_id, synthetic=True,
                     access_ref=source_id)


def evidence(source: SourceRef, text: str = "FIXTURE nội dung", locator: str = "p") -> Evidence:
    return Evidence(evidence_id=f"{source.source_id}:0", source_ref=source, passage_locator=locator, excerpt=text,
                    retrieved_at=NOW)


def tool(call: str, args: dict | None = None, tool_id: str = "export_fixture") -> ToolCallResult:
    return ToolCallResult(tool_id=tool_id, call_id=call, status="ok", args=args,
                          evidence=[evidence(ref(f"mcp:{tool_id}:{call}", "manifest:1", "mcp"))])


def corpus(corpus_id: str = "FIXTURE_corpus", version: str = "v1") -> KnowledgeResult:
    source = ref(corpus_id, version)
    return KnowledgeResult(corpus_refs=[corpus_id], strategy="full_context", status="ok", query_id=f"q-{corpus_id}",
                           index_generation=version,
                           evidence=[evidence(source, f"Section {n}", f"Doc > s{n}") for n in range(3)])


def context(**fields) -> ModelContext:
    return ModelContext(run_id="run-1", agent_id="a", phase="act", objective="FIXTURE", scope_ref="s", **fields)


def texts(transcript) -> str:
    return json.dumps([entry["i"] for entry in transcript["entries"]], ensure_ascii=False)


# --- View và chú giải ---


def test_view_replaces_source_refs_with_handles_and_drops_provenance_keys():
    ctx = context(knowledge_results=[corpus()],
                  tool_results=[tool("c1", {"view": "vehicle_status_asof", "time_to": "2026-09-29T06:00"})],
                  metrics_results=[MetricsResult(status="ok", metric_id="m", window=MetricWindow(start="2026-09-01",
                                                                                                 end="2026-09-02"),
                                                 unit="u", formula_ref="f", source_refs=[ref("src-metric")])],
                  history=[HistoryMessage(author_ref="u", text="FIXTURE", source_refs=[ref("src-old")])])
    transcript = begin_turn(ctx, protocol="native", model="m", step="s")
    sent = texts(transcript)
    assert not any(f'\\"{key}\\"' in sent for key in FORBIDDEN)
    stable = json.loads(transcript["entries"][0]["i"]["content"][0]["text"])
    # Corpus: một khối không nguồn theo section; chú giải nằm sau khối corpus.
    assert stable["knowledge_results"] == [{"corpus": "FIXTURE_corpus", "sections": [
        {"passage_locator": f"Doc > s{n}", "excerpt": f"Section {n}"} for n in range(3)]}]
    # Spec 046 §7: message context chỉ mang chú giải của nguồn nó dùng; mỗi tin history một message kèm chú giải nguồn mới.
    assert list(stable) == ["agent_id", "knowledge_results", "sources"]
    assert stable["sources"] == ["S1: FIXTURE_corpus (fixture)"]
    history = json.loads(transcript["entries"][1]["i"]["content"][0]["text"])
    assert history["history"][0]["source_refs"] == ["S2"] and history["sources"] == ["S2: src-old (fixture)"]
    assert stable_body(ctx, "native")["sources"] == ["S1: FIXTURE_corpus (fixture)", "S2: src-old (fixture)"]
    # Mỗi nguồn đúng một dòng chú giải trong transcript; nguồn tool có nhãn tool(args) theo alphabet.
    for handle in ("S1", "S2", "S3", "S4"):
        assert sent.count(f"{handle}: ") == 1
    assert "S4: export_fixture(time_to=2026-09-29T06:00, view=vehicle_status_asof)" in sent
    assert "run_id" not in STABLE_KEYS and "run_id" not in stable


def test_corpus_block_is_byte_identical_across_conversations():
    first = stable_body(context(knowledge_results=[corpus()], source_handles={source_key("FIXTURE_corpus", "v1"): "S3"}),
                        "native")
    second = stable_body(context(knowledge_results=[corpus()],
                                 source_handles={source_key("FIXTURE_corpus", "v1"): "S41"}), "native")
    assert json.dumps(first["knowledge_results"]) == json.dumps(second["knowledge_results"])
    assert first["sources"] == ["S3: FIXTURE_corpus (fixture)"] and second["sources"] == [
        "S41: FIXTURE_corpus (fixture)"]


def test_new_version_gets_new_handle_and_numbers_never_change():
    handles = HandleMap()
    handles.ensure({source_key("kb", "v1"): ref("kb", "v1").model_dump(mode="json")})
    handles.ensure({source_key("kb", "v2"): ref("kb", "v2").model_dump(mode="json"),
                    source_key("kb", "v1"): ref("kb", "v1").model_dump(mode="json")})
    assert handles.by_key == {"kb@v1": "S1", "kb@v2": "S2"}
    assert handles.handle_for_id("kb") == "S2"  # chuỗi source_id không version → handle mới nhất
    assert HandleMap.load(handles.dump()).by_key == handles.by_key


def test_tool_label_is_deterministic_sorted_and_bounded():
    args = {"z": "x" * 80, "a": 1, "nested": {"k": "v"}, "flag": True, "lst": [1, 2]}
    label = call_label("export_fixture", args)
    assert label == call_label("export_fixture", dict(reversed(list(args.items()))))
    assert label.startswith("export_fixture(a=1, flag=true, lst=…, nested=…, z=xxx")
    assert len(label) <= 120 and "x" * 40 not in label
    assert len(call_label("t", {f"k{n}": "v" * 40 for n in range(10)})) == 120
    assert source_label(ref("mcp:export_fixture:abc", provider="mcp").model_dump()) == "export_fixture(…)"
    assert source_label(ref("file:cf_1", provider="file").model_dump(), name="Báo cáo.xlsx") == "Báo cáo.xlsx"


def test_child_result_uncited_sources_are_a_handle_list():
    child = ChildResult(assignment_id="as-1", delegation_key="k", child_run_id="rc", agent_id="b", status="succeeded",
                        citations=["mcp:export_fixture:c2"],
                        tool_results=[tool("c1", {"view": "a"}), tool("c2", {"view": "b"})])
    ctx = context(child_results={"as-1": condense_child(child, 100)})
    transcript = begin_turn(ctx, protocol="native", model="m", step="s")
    item = next(json.loads(entry["i"]["content"][0]["text"]) for entry in transcript["entries"]
                if "child_results" in entry["i"].get("content", [{}])[0].get("text", ""))
    view = item["child_results"]["as-1"]
    # Thứ tự xuất hiện trong view: kết quả đã cite (tool_results) rồi uncited_sources.
    assert view["citations"] == ["S1"] and view["uncited_sources"] == ["S2"]
    assert [result["evidence"][0]["source"] for result in view["tool_results"]] == ["S1"]
    assert item["sources"] == ["S1: export_fixture(view=b)", "S2: export_fixture(…)"]


def test_attachment_source_id_rendered_as_handle_with_file_name():
    file_ref = ref("file:cf_1", provider="file")
    ctx = context(attachments=[AttachmentFile(file_id="cf_1", source_id="file:cf_1", name="Kế hoạch.csv", kind="table",
                                              mime_type="text/csv", size_bytes=10)],
                  tool_results=[ToolCallResult(tool_id="attachment", call_id="cf_1", status="ok",
                                               evidence=[evidence(file_ref)])])
    stable = stable_body(ctx, "native", SourceView.for_context(ctx))
    assert stable["attachments"][0]["source"] == "S1" and "source_id" not in stable["attachments"][0]


# --- Transcript ---


def test_older_transcript_version_is_rebuilt_once():
    ctx = context(tool_results=[tool("c1", {"view": "a"})])
    old = begin_turn(ctx, protocol="native", model="m", step="s")
    legacy = {**old, "v": 2}
    rebuilt = begin_turn(ctx.model_copy(update={"transcript": legacy}), protocol="native", model="m", step="s")
    assert TRANSCRIPT_VERSION == 3 and rebuilt["rebuilds"] == old["rebuilds"] + 1
    again = begin_turn(ctx.model_copy(update={"transcript": rebuilt}), protocol="native", model="m", step="s2")
    assert again["rebuilds"] == rebuilt["rebuilds"]
    assert [entry["i"] for entry in again["entries"][: len(rebuilt["entries"])]] == [
        entry["i"] for entry in rebuilt["entries"]]


def test_local_handles_stay_stable_across_turns_and_store_map_wins():
    first = begin_turn(context(tool_results=[tool("c1")]), protocol="native", model="m", step="s")
    following = context(tool_results=[tool("c1"), tool("c2")], transcript=first)
    second = begin_turn(following, protocol="native", model="m", step="s")
    assert second["handles"] == {"S1": ["mcp:export_fixture:c1", "manifest:1"],
                                 "S2": ["mcp:export_fixture:c2", "manifest:1"]}
    stored = context(tool_results=[tool("c1")], source_handles={source_key("mcp:export_fixture:c1", "manifest:1"): "S9"})
    assert begin_turn(stored, protocol="native", model="m", step="s")["handles"] == {
        "S9": ["mcp:export_fixture:c1", "manifest:1"]}


# --- Output: quy đổi và bỏ handle khỏi văn bản ---


def test_resolve_maps_handles_strips_bracket_citations_and_flags_bare_tokens():
    known = {"S7": "mcp:t:1", "S9": "kb"}
    outcome = {"outcome_kind": "final", "summary": "Có 116 xe [S7]. Theo quy định (S7; S9), trạm S9 ổn [S99].",
               "report": {"observations": [{"statement": "116 xe sẵn sàng (S7)", "claim_type": "metric",
                                            "source_refs": ["S7", "S99", "kb"]}],
                          "hypotheses": [], "limitations": ["Thiếu [S9]"], "recommended_action": None,
                          "source_refs": ["S9", "S9"]}}
    with handle_flag_capture() as captured:
        resolved, flags = resolve_outcome(outcome, known)
    assert resolved["summary"] == "Có 116 xe. Theo quy định, trạm S9 ổn [S99]."
    assert resolved["report"]["observations"][0]["statement"] == "116 xe sẵn sàng"
    assert resolved["report"]["observations"][0]["source_refs"] == ["mcp:t:1", "S99", "kb"]  # handle lạ giữ nguyên
    assert resolved["report"]["limitations"] == ["Thiếu"] and resolved["report"]["source_refs"] == ["kb"]
    assert flags.removed == 4 and flags.bare == 1 and captured == [flags]


def test_effect_fields_and_question_are_stripped_but_tool_args_are_not():
    known = {"S3": "src"}
    outcome = {"outcome_kind": "human_request", "wait_reason": "approval", "question": None, "proposal": {
        "action": "notify", "recipient_ref": "u", "payload": {"title": "T [S3]", "summary": "S", "observations": [],
                                                              "hypotheses": [], "limitations": [],
                                                              "requested_followup": "", "source_refs": ["S3"],
                                                              "fields": {"note": "Xem (S3)", "count": 3}}}}
    resolved, _ = resolve_outcome(outcome, known)
    payload = resolved["proposal"]["payload"]
    assert payload["title"] == "T" and payload["fields"] == {"note": "Xem", "count": 3}
    assert payload["source_refs"] == ["src"]
    call, _ = resolve_outcome({"outcome_kind": "tool_call", "tool_id": "x", "args": {"q": "[S3]"}}, known)
    assert call["args"] == {"q": "[S3]"}


class _Store:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def assign(self, run_id, sources):
        self.calls.append((run_id, list(sources)))
        if self.fail:
            raise RuntimeError("db down")
        return {key: f"S{index + 10}" for index, key in enumerate(sources)}


def test_source_handle_model_assigns_once_per_turn_and_traces_flags():
    seen = []
    traced = []

    class Inner:
        def decide(self, ctx):
            seen.append(ctx)
            resolve_outcome({"summary": "x [S10]"}, {"S10": "a"})
            return FinalOutcome(summary="ok")

    store = _Store()
    model = SourceHandleModel(Inner(), store, trace=lambda name, inputs, outputs: traced.append((name, outputs)))
    model.decide(context(tool_results=[tool("c1")]))
    assert len(store.calls) == 1 and seen[-1].source_handles == {"mcp:export_fixture:c1@manifest:1": "S10"}
    assert traced == [("source_handles.handle_in_text", {"handle_in_text": 1, "removed": 1, "bare": 0})]
    # Store lỗi: lượt vẫn chạy, port tự đánh số local.
    SourceHandleModel(Inner(), _Store(fail=True)).decide(context(tool_results=[tool("c1")]))
    assert seen[-1].source_handles is None


def test_context_sources_follow_view_order():
    ctx = context(knowledge_results=[corpus()], tool_results=[tool("c1")],
                  history=[HistoryMessage(author_ref="u", text="t", source_refs=[ref("h")])])
    assert list(context_sources(ctx)) == ["FIXTURE_corpus@v1", "h@v1", "mcp:export_fixture:c1@manifest:1"]


def test_history_cost_counts_text_handles_and_first_legend_line():
    handles = {"h@v1": "S4"}
    introduced: set[str] = set()
    first = history_message_cost("abc", [ref("h").model_dump(mode="json")], handles, introduced)
    again = history_message_cost("abc", [ref("h").model_dump(mode="json")], handles, introduced)
    assert first > again > 3 and again == 3 + len("S4") + 4
    history_message_cost("x", [ref("new").model_dump(mode="json")], handles, introduced)
    assert handles["new@v1"] == "S5"


# --- Graph: citation theo handle qua port scripted ---


class _Metrics:
    def read_metrics(self, query, *, scope_ref):
        return MetricsResult(status="ok", metric_id=query.metric_id, window=MetricWindow(start=query.window_start,
                                                                                          end=query.window_end),
                             value=3, unit="đơn", formula_ref="f", source_refs=[ref("src-metric")])


METRIC_ARGS = {"metric_id": "m", "window_start": "2026-09-08", "window_end": "2026-09-10", "dimensions": [],
               "baseline_ref": None}


def _final(refs):
    return {"agent": "a", "phase": ["act", "repair"], "when": ["metrics_results"], "outcome": {
        "outcome_kind": "final", "summary": "Có 3 đơn [S2].", "report": {
            "observations": [{"statement": "3 đơn trễ (S2)", "claim_type": "metric", "source_refs": refs,
                              "metric_id": "m"}], "source_refs": refs}}}


def run_scripted(rules):
    model = ScriptedModelPort(ModelScript.model_validate({"rules": rules}), registry=None, protocol="native")
    graph = build_agent_graph(model=model, checkpointer=InMemorySaver(), metrics=_Metrics())
    config = thread_config("run-h")
    graph.invoke({"run_id": "run-h", "agent_id": "a", "objective": "FIXTURE", "scope_ref": "s", "is_root": True,
                  "history": [{"author_ref": "u", "text": "lượt trước",
                               "source_refs": [ref("src-history").model_dump(mode="json")]}]}, config)
    return graph.get_state(config).values


def test_handle_citation_resolves_to_source_id_and_text_is_clean():
    values = run_scripted([{"agent": "a", "phase": "act", "unless": ["metrics_results"],
                            "calls": [{"name": "metrics_query", "arguments": METRIC_ARGS}]}, _final(["S2"])])
    assert values["status"] == "succeeded"
    report = values["result"]["report"]
    assert report["source_refs"] == ["src-metric"] and report["observations"][0]["source_refs"] == ["src-metric"]
    assert values["result"]["summary"] == "Có 3 đơn." and report["observations"][0]["statement"] == "3 đơn trễ"


def test_history_only_or_unknown_handle_is_an_invalid_citation():
    values = run_scripted([{"agent": "a", "phase": "act", "unless": ["metrics_results"],
                            "calls": [{"name": "metrics_query", "arguments": METRIC_ARGS}]},
                           {**_final(["S1", "S77"]), "phase": "act"},
                           {**_final(["S2"]), "phase": "repair"}])
    assert values["status"] == "succeeded" and values["result"]["report"]["source_refs"] == ["src-metric"]
    # Lượt sửa liệt kê nguồn cite được bằng handle (view đổi source_id trong feedback).
    repair_input = texts(values["model_transcript"])
    assert "src-history" in repair_input and "S77" in repair_input
    feedback = [entry for entry in values["model_transcript"]["entries"]
                if "feedback" in entry["i"].get("content", [{}])[0].get("text", "")
                if entry["i"].get("role") == "user"][-1]
    text = json.loads(feedback["i"]["content"][0]["text"])["feedback"]
    assert "S2" in text.split("Nguồn cite được", 1)[1] and "src-metric" not in text
