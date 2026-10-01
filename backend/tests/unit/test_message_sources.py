"""Spec 040: tách nguồn agent tự dẫn khỏi nguồn do agent con thu thập (dữ liệu tổng hợp)."""

from task_services.message_sources import cited_source_ids, source_ref_dicts


def _ref(source_id: str) -> dict:
    return {"source_id": source_id, "provider": "fixture", "connection_ref": "fixture", "access_ref": source_id,
            "locator": f"fixture://{source_id}"}


def test_source_ref_dicts_finds_nested_refs_first_seen_wins():
    result = {"tool_results": [{"evidence": [_ref("a"), _ref("b")]}],
              "knowledge_results": [{"source_refs": [_ref("a"), _ref("c")]}], "citations": ["a"]}
    assert list(source_ref_dicts(result)) == ["a", "b", "c"]
    assert source_ref_dicts(None) == {}


def test_cited_source_ids_reads_report_citations_and_source_refs():
    output = {"summary": "x", "source_refs": [_ref("own")],
              "report": {"observations": [{"statement": "s", "source_refs": ["obs"]}],
                         "hypotheses": [{"statement": "h", "source_refs": ["hyp"]}], "source_refs": ["rep"]},
              "citations": ["cit"]}
    assert cited_source_ids(output) == {"own", "obs", "hyp", "rep", "cit"}
    assert cited_source_ids({"summary": "không dẫn nguồn"}) == set()
