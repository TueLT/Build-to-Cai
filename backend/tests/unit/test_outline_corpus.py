"""Corpus `outline` (Spec 053): validate Template, thẻ mục lục nạp đầu run, đọc section qua `knowledge_read` (Spec 063),
vị trí của thẻ trong input model (message ổn định, Spec 046) và chỉ dẫn model.

Template `_sample`/`_sample_b` (tổng hợp); corpus thuật ngữ của `_sample_b` được đổi sang `outline` trong bộ nhớ. Index,
embedder là fake; không gọi DB/OpenAI.
"""

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from langgraph.checkpoint.memory import InMemorySaver

from harness.coordination.graphs import build_agent_graph, thread_config
from harness.runtime.context_window import condense_child
from harness.runtime.native_protocol import BUILTIN_FUNCTIONS, native_rules
from harness.runtime.transcript import _results, begin_turn, stable_body
from harness.runtime.types import (
    ChildResult, FinalOutcome, KnowledgeQuery, KnowledgeResult, ModelContext, ToolRequestOutcome,
)
from integrations.source_registry import TemplateSources
from knowledge.retrieval import RetrievalPipeline
from knowledge.router import FullContextLoader, KnowledgeRouter, bound_corpora
from runtime_config import ConfigurationError, RetrievalSettings, retrieval_settings
from template.errors import TemplateError
from tests.template_fixtures import load_template_dir
from template.model import Corpus
from tests.template_fixtures import FIXTURE_TEMPLATES

TEMPLATES = FIXTURE_TEMPLATES
SAMPLE_B = load_template_dir(TEMPLATES / "_sample_b")
KB, ORCH = "kb-researcher", "desk-orchestrator"
HANDBOOK, GLOSSARY = "service-handbook", "service-glossary"
TITLE = "Thuật ngữ bàn dịch vụ (tổng hợp)"
OUTLINED = SAMPLE_B.model_copy(update={"corpora": tuple(
    c.model_copy(update={"strategy": "outline"}) if c.corpus_id == GLOSSARY else c for c in SAMPLE_B.corpora)})


def access(allowed: set[str]):
    return lambda scope, action, resource_type, resource_id: resource_id in allowed


def loader(template=OUTLINED, allowed=frozenset({HANDBOOK, GLOSSARY}), platform_max=50_000) -> FullContextLoader:
    return FullContextLoader(template, documents_for=TemplateSources(template).documents_for,
                             platform_max_tokens=platform_max, access_check=access(set(allowed)))


class NoIndex:
    def query_lexemes(self, query):
        raise AssertionError("đọc section không tìm từ khóa")

    def candidates(self, *args, **kwargs):
        raise AssertionError("đọc section không tìm trong index")


def no_embedder():
    raise AssertionError("đọc section không embed")


def router(allowed=frozenset({HANDBOOK, GLOSSARY}), agent=KB, template=OUTLINED, documents_for=None,
           settings: RetrievalSettings | None = None) -> KnowledgeRouter:
    return KnowledgeRouter(
        org_id=template.org_id, corpora=bound_corpora(template, agent, "indexed"), index=NoIndex(),
        embedder=no_embedder, access_check=access(set(allowed)),
        full_context_ids=[c.corpus_id for c in bound_corpora(template, agent, "full_context")],
        retrieval=RetrievalPipeline(settings=settings or RetrievalSettings()),
        outline_corpora=bound_corpora(template, agent, "outline"),
        documents_for=documents_for or TemplateSources(template).documents_for, platform_max_tokens=50_000)


def card() -> KnowledgeResult:
    (result,) = loader().load(KB, "scope")
    return result


# --- Template ---


def _copy(tmp_path: Path) -> Path:
    target = tmp_path / "_sample"
    shutil.copytree(TEMPLATES / "_sample", target)
    return target


def _edit(path: Path, change) -> None:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _outline_sample(tmp_path: Path, corpus_change=lambda corpus: None, *, bind_tool: bool = True) -> Path:
    """`_sample` với corpus quy định kho là `outline`; policy-reader bind knowledge_read (trừ khi `bind_tool=False`)."""
    directory = _copy(tmp_path)

    def corpora(data):
        data["corpora"][0]["strategy"] = "outline"
        corpus_change(data["corpora"][0])
    _edit(directory / "corpora.yaml", corpora)
    if bind_tool:
        _edit(directory / "tools.yaml", lambda data: data["tools"].append(
            {"tool_id": "knowledge_read", "description": "Đọc section quy định kho theo mục lục"}))
        _edit(directory / "agents" / "policy-reader.yaml", lambda data: data.update(tools=["knowledge_read"]))
    return directory


def _errors(directory: Path) -> str:
    with pytest.raises(TemplateError) as exc:
        load_template_dir(directory)
    return str(exc.value)


def test_outline_template_loads_with_max_tokens(tmp_path):
    template = load_template_dir(_outline_sample(tmp_path))
    (corpus,) = template.corpora
    assert (corpus.strategy, corpus.max_tokens, corpus.top_k) == ("outline", 4000, None)


@pytest.mark.parametrize("change,expected", [
    (lambda c: c.pop("max_tokens"), "outline cần max_tokens"),
    (lambda c: c.update(top_k=5), "top_k/min_similarity chỉ dùng cho indexed"),
    (lambda c: c.update(min_similarity=0.3), "top_k/min_similarity chỉ dùng cho indexed"),
    (lambda c: c.update(requires_approval=True),
     "corpora.yaml: corpora[0].requires_approval: requires_approval chỉ hỗ trợ corpus indexed"),
])
def test_outline_validation_rules(tmp_path, change, expected):
    assert expected in _errors(_outline_sample(tmp_path, change))


def test_outline_needs_knowledge_read_and_platform_cap(tmp_path, monkeypatch):
    assert ("agents/policy-reader.yaml: corpora[0]: corpus outline 'stock-policy' cần tool knowledge_read"
            in _errors(_outline_sample(tmp_path, bind_tool=False)))
    monkeypatch.setenv("CAI_TEMPLATE_FULL_CONTEXT_MAX_TOKENS", "1000")
    assert ("corpora.yaml: corpora[0].max_tokens: max_tokens 4000 vượt mức tối đa của platform 1000"
            in _errors(_outline_sample(tmp_path / "cap")))


def test_corpus_model_outline_fields():
    base = {"corpus_id": "c", "description": "d", "source": {"connector": "fixture_file"}, "strategy": "outline"}
    assert Corpus.model_validate({**base, "max_tokens": 10}).strategy == "outline"
    with pytest.raises(ValueError, match="outline cần max_tokens"):
        Corpus.model_validate(base)


# --- Thẻ mục lục ---


def test_card_lists_sections_without_content_or_per_run_values():
    result = card()
    assert (result.status, result.strategy, result.corpus_refs) == ("ok", "outline", [GLOSSARY])
    assert result.evidence == [] and result.query_id == f"outline:{GLOSSARY}"
    assert [(e.section_ref, e.document, e.path) for e in result.outline] == [
        (f"{GLOSSARY}#1", TITLE, "Trạng thái phiếu"), (f"{GLOSSARY}#2", TITLE, "Mức ưu tiên")]
    assert all(entry.chars > 0 for entry in result.outline)
    assert result.source_ref.source_id == GLOSSARY and result.index_generation == result.source_ref.source_version
    dumped = result.model_dump_json()
    assert "retrieved_at" not in dumped and "excerpt" not in dumped and "Chờ hiện trường" not in dumped


def test_card_is_byte_identical_across_runs_with_same_document_version():
    first = json.dumps(card().model_dump(mode="json"), ensure_ascii=False)
    second = json.dumps(card().model_dump(mode="json"), ensure_ascii=False)
    assert first == second
    # Trong message ổn định của hai run khác nhau, phần thẻ giống từng byte.
    stable = [json.dumps(stable_body(ModelContext(run_id=run, agent_id=KB, phase="act", objective="o", scope_ref="s",
                                                  knowledge_results=[card()]), "native")["knowledge_results"],
                         ensure_ascii=False) for run in ("run-1", "run-2")]
    assert stable[0] == stable[1]
    # Spec 050: thẻ trong view không mang handle nguồn hay giá trị theo run (nguồn ở chú giải `sources`).
    card_view = json.loads(stable[0])[0]
    assert card_view["outline"] == card().model_dump(mode="json")["outline"]
    assert not {"source", "source_ref", "query_id", "index_generation", "retrieved_at"} & set(card_view)


def test_card_not_permitted_is_not_loaded_and_other_corpora_keep_binding_order():
    assert loader(allowed={HANDBOOK}).load(KB, "scope") == []
    # Corpus full_context và thẻ outline cùng loader, theo thứ tự binding của agent.
    mixed = SAMPLE_B.model_copy(update={"corpora": (*SAMPLE_B.corpora, SAMPLE_B.corpora[1].model_copy(
        update={"corpus_id": "outline-x", "strategy": "outline"}))})
    agents = tuple(a.model_copy(update={"corpora": ("outline-x", GLOSSARY)}) if a.member_id == ORCH else a
                   for a in mixed.agents)
    mixed = mixed.model_copy(update={"agents": agents})
    loaded = loader(mixed, allowed={GLOSSARY, "outline-x"}).load(ORCH, "scope")
    assert [(r.strategy, r.corpus_refs) for r in loaded] == [("outline", ["outline-x"]), ("full_context", [GLOSSARY])]


@pytest.mark.parametrize("corpus_cap,platform_cap", [(5, 50_000), (2000, 5)])
def test_card_cap_is_enforced_without_truncation(corpus_cap, platform_cap):
    corpora = tuple(c.model_copy(update={"max_tokens": corpus_cap}) if c.corpus_id == GLOSSARY else c
                    for c in OUTLINED.corpora)
    (result,) = loader(OUTLINED.model_copy(update={"corpora": corpora}), platform_max=platform_cap).load(KB, "scope")
    assert result.status == "error" and result.outline == [] and result.preloaded
    assert any("vượt cap outline" in item for item in result.limitations)


# --- Đọc section ---


def test_section_refs_return_exact_sections_without_search():
    result = router().retrieve_evidence(KnowledgeQuery(query="", section_refs=[f"{GLOSSARY}#2"]), scope_ref="s",
                                        outlines=[card()])
    assert (result.status, result.strategy, result.corpus_refs) == ("ok", "outline", [GLOSSARY])
    (evidence,) = result.evidence
    # Cùng định dạng evidence như full_context (citation trỏ tới section).
    (full,) = FullContextLoader(SAMPLE_B, documents_for=TemplateSources(SAMPLE_B).documents_for,
                                platform_max_tokens=50_000).load(KB, "scope")
    same = next(item for item in full.evidence if item.passage_locator.endswith("Mức ưu tiên"))
    assert (evidence.evidence_id, evidence.passage_locator, evidence.excerpt, evidence.source_ref) == (
        same.evidence_id, same.passage_locator, same.excerpt, same.source_ref)
    assert evidence.excerpt.startswith(f"{TITLE}\nMức ưu tiên\n\n") and "Chờ hiện trường" not in evidence.excerpt
    assert result.index_generation == card().index_generation and not result.preloaded


def test_unknown_ref_is_an_error_and_nothing_is_guessed():
    for ref in (f"{GLOSSARY}#9", f"{GLOSSARY}#x", "khac#1", HANDBOOK + "#1", "Trạng thái phiếu"):
        result = router().retrieve_evidence(KnowledgeQuery(query="", section_refs=[f"{GLOSSARY}#1", ref]),
                                            scope_ref="s", outlines=[card()])
        assert result.status == "error" and result.evidence == [], ref
        assert any(ref in item for item in result.limitations), ref


def test_section_read_not_permitted_is_denied_without_section_names():
    result = router(allowed={HANDBOOK}).retrieve_evidence(
        KnowledgeQuery(query="", section_refs=[f"{GLOSSARY}#1"]), scope_ref="s")
    assert result.status == "denied" and result.evidence == []
    dumped = result.model_dump_json()
    assert "Trạng thái phiếu" not in dumped and "Mức ưu tiên" not in dumped


def test_sections_per_call_cap_from_settings_and_env(monkeypatch):
    refs = [f"{GLOSSARY}#1", f"{GLOSSARY}#2"]
    capped = router(settings=RetrievalSettings(outline_max_sections=1)).retrieve_evidence(
        KnowledgeQuery(query="", section_refs=refs), scope_ref="s")
    assert capped.status == "error" and capped.evidence == []
    assert any("tối đa 1 section" in item for item in capped.limitations)
    assert retrieval_settings().outline_max_sections == 6
    monkeypatch.setenv("CAI_OUTLINE_MAX_SECTIONS_PER_CALL", "3")
    assert retrieval_settings().outline_max_sections == 3
    for bad in ("0", "21", "x"):
        monkeypatch.setenv("CAI_OUTLINE_MAX_SECTIONS_PER_CALL", bad)
        with pytest.raises(ConfigurationError):
            retrieval_settings()


def test_changed_document_returns_section_by_locator_or_errors_when_gone():
    old = card()
    sources = TemplateSources(OUTLINED)

    def changed(corpus):
        (document,) = sources.documents_for(corpus)
        # Thêm một section ở đầu: vị trí đổi, locator "Mức ưu tiên" vẫn còn.
        text = document.text.replace("## Trạng thái phiếu", "## Mới thêm\n\nNội dung mới.\n\n## Trạng thái phiếu")
        return [document.__class__(document.document_id, document.title, text, "v2")]

    moved = router(documents_for=changed).retrieve_evidence(
        KnowledgeQuery(query="", section_refs=[f"{GLOSSARY}#2"]), scope_ref="s", outlines=[old])
    assert moved.status == "ok" and moved.evidence[0].passage_locator.endswith("Mức ưu tiên")
    assert moved.index_generation != old.index_generation
    assert any("đã đổi so với mục lục đầu run" in item for item in moved.limitations)

    def removed(corpus):
        (document,) = sources.documents_for(corpus)
        text = document.text.split("## Mức ưu tiên")[0]
        return [document.__class__(document.document_id, document.title, text, "v3")]

    gone = router(documents_for=removed).retrieve_evidence(
        KnowledgeQuery(query="", section_refs=[f"{GLOSSARY}#2"]), scope_ref="s", outlines=[old])
    assert gone.status == "error" and gone.evidence == []


def test_query_on_outline_corpus_points_to_section_refs():
    # Agent có cả corpus indexed: hỏi tường minh corpus outline bằng query.
    explicit = router().retrieve_evidence(KnowledgeQuery(query="mức ưu tiên", corpus_refs=[GLOSSARY]), scope_ref="s")
    assert explicit.status == "no_evidence" and any("section_refs" in item for item in explicit.limitations)
    # Agent chỉ có corpus outline: query không có corpus indexed nào để tìm.
    only = OUTLINED.model_copy(update={"agents": tuple(
        a.model_copy(update={"corpora": (GLOSSARY,)}) if a.member_id == KB else a for a in OUTLINED.agents)})
    bare = router(template=only).retrieve_evidence(KnowledgeQuery(query="mức ưu tiên"), scope_ref="s")
    assert bare.status == "no_evidence" and any("section_refs" in item for item in bare.limitations)
    assert router().approval_targets(KnowledgeQuery(query="", section_refs=[f"{GLOSSARY}#1"]), scope_ref="s") == []


def test_agent_graph_reads_section_against_preloaded_card():
    seen = []

    class Model:
        def decide(self, context):
            seen.append(context)
            if len(seen) == 1:
                return ToolRequestOutcome(tool="knowledge_read", knowledge_query=KnowledgeQuery(
                    query="", section_refs=[context.knowledge_results[0].outline[0].section_ref]))
            return FinalOutcome(summary="đã đọc section")

    graph = build_agent_graph(model=Model(), checkpointer=InMemorySaver(), context_loader=loader(), knowledge=router())
    graph.invoke({"run_id": "run-1", "agent_id": KB, "objective": "o", "scope_ref": "scope"}, thread_config("run-1"))
    first, second = seen
    assert [(r.strategy, r.preloaded) for r in first.knowledge_results] == [("outline", True)]
    assert [(r.strategy, r.preloaded) for r in second.knowledge_results] == [("outline", True), ("outline", False)]
    assert second.knowledge_results[1].evidence[0].passage_locator == f"{TITLE} > Trạng thái phiếu"


# --- Input model ---


def _context(**update) -> ModelContext:
    section = router().retrieve_evidence(KnowledgeQuery(query="", section_refs=[f"{GLOSSARY}#1"]), scope_ref="s")
    return ModelContext(run_id="r", agent_id=KB, phase="act", objective="o", scope_ref="s",
                        knowledge_results=[card(), section], **update)


def test_transcript_keeps_card_in_stable_message_and_section_as_result():
    context = _context()
    stable = stable_body(context, "native")
    assert [item["strategy"] for item in stable["knowledge_results"]] == ["outline"]
    assert "outline" in stable["knowledge_results"][0]
    results = _results(context)
    assert [(item[0], item[1]) for item in results] == [("knowledge_results:1", "retrieved_knowledge")]
    assert "outline" not in results[0][2]  # kết quả đọc section không mang thẻ
    entries = begin_turn(context, protocol="decision", model="m", step="s")["entries"]
    assert TITLE in json.dumps(entries[0], ensure_ascii=False)


def test_decision_payload_puts_card_with_preloaded_knowledge():
    from harness.runtime.openai_model import _payload_body

    body = _payload_body(_context())
    assert [item["strategy"] for item in body["knowledge_results"]] == ["outline"]
    assert [item["strategy"] for item in body["retrieved_knowledge"]] == ["outline"]
    assert "outline" not in body["retrieved_knowledge"][0]


def test_child_card_is_not_forwarded_to_parent_but_sections_are():
    context = _context()
    child = ChildResult(assignment_id="a", delegation_key="k", child_run_id="c", agent_id=KB, status="succeeded",
                        summary="s", citations=[GLOSSARY], knowledge_results=context.knowledge_results)
    (kept,) = condense_child(child, 100).knowledge_results
    assert kept.outline is None and kept.evidence[0].source_ref.source_id == GLOSSARY


def test_native_schema_and_rules_include_section_refs_only_with_outline():
    # Spec 063 §2: đọc section là tool riêng (`knowledge_read`); `knowledge_search` không nhận section_refs.
    function = BUILTIN_FUNCTIONS["knowledge_read"]()
    assert function.parameters["required"] == ["section_refs"] and function.strict
    assert "section_refs" not in BUILTIN_FUNCTIONS["knowledge_search"]().parameters["properties"]
    outcome = function.outcome(json.dumps({"section_refs": [f"{GLOSSARY}#1"]}))
    assert outcome["tool"] == "knowledge_read"
    assert outcome["knowledge_query"] == {"query": "", "section_refs": [f"{GLOSSARY}#1"]}
    with_card = native_rules(_context())
    without = native_rules(ModelContext(run_id="r", agent_id=KB, phase="act", objective="o", scope_ref="s"))
    assert "strategy=outline là MỤC LỤC" in with_card and "strategy=outline" not in without
    # Điều kiện ổn định trong run: thẻ có từ lượt đầu nên instructions không đổi khi thêm kết quả section.
    assert with_card == native_rules(_context().model_copy(update={"knowledge_results": [card()]}))


def test_decision_instructions_include_outline_rule_only_with_card():
    from harness.runtime.openai_model import OpenAIModelPort

    registry = SimpleNamespace(
        get=lambda agent_id: SimpleNamespace(instructions="FIXTURE agent", role="r", model_ref="m", tool_ids=(),
                                             skill_ids=[], delegate_agent_ids=[]),
        model_binding=lambda ref: SimpleNamespace(model="fixture-model"))
    port = OpenAIModelPort(SimpleNamespace(), registry, max_output_tokens=10, request_timeout_seconds=1)
    base = ModelContext(run_id="r", agent_id=KB, phase="act", objective="o", scope_ref="s")
    assert "knowledge_query.section_refs" in port._instructions("FIXTURE", _context())
    assert "strategy=outline" not in port._instructions("FIXTURE", base)


def test_empty_section_refs_keep_old_query_serialization():
    assert KnowledgeQuery(query="q").model_dump(mode="json") == {"query": "q", "corpus_refs": [], "filter_refs": []}
    assert "outline" not in KnowledgeResult(status="ok", query_id="q", strategy="indexed").model_dump(mode="json")


def test_lineage_of_proposing_agent_includes_outline_corpus():
    """Agent đề xuất cite section outline nó tự đọc: SourceRef cấp corpus tái lập được từ Template đã pin."""
    refs = TemplateSources(OUTLINED).context_refs(KB)
    assert [ref.source_id for ref in refs] == [GLOSSARY] and refs[0] == card().source_ref
