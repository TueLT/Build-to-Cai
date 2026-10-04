"""Nguồn cho người đọc (sửa đổi Spec 050, 04/10/2026): tiêu đề, loại, `derived_from`, báo cáo của agent con."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from domain.sources import (
    SOURCE_REF_FIELDS, evidence_refs, is_report_source, mcp_source_id, report_source_id, sandbox_locator,
)
from harness.runtime.source_views import (
    SourceCatalog, ToolDisplay, build_source_views, catalog_from_template, data_title, fill_view_defaults,
    format_moment, result_as_of,
)
from harness.runtime.types import ChildResult, Evidence, KnowledgeResult, SourceRef, ToolCallResult
from template.model import ToolBinding, ToolSourceDisplay

CALL = "0" * 31 + "1"
LOOKUP_CALL = "0" * 31 + "2"
NOW = datetime(2026, 9, 29, tzinfo=UTC)

STATUS = ToolDisplay(title="Tình trạng xe", name_arg="view", scope_args=("filters",),
                     value_titles={"vehicle_status_asof": "Trạng thái xe"})


def ref(source_id: str, provider: str = "mcp", locator: str = "x://y") -> SourceRef:
    return SourceRef(source_id=source_id, connection_ref="c", provider=provider, locator=locator, source_version="v1",
                     content_hash="h", citation_ref=source_id, synthetic=True, access_ref="a")


def tool(tool_id: str, source: SourceRef, args=None, excerpt: str = "") -> ToolCallResult:
    return ToolCallResult(tool_id=tool_id, call_id=source.source_id.rsplit(":", 1)[-1], status="ok", args=args,
                          evidence=[Evidence(evidence_id="e", source_ref=source, passage_locator="p", excerpt=excerpt,
                                             retrieved_at=NOW)])


# --- Tiêu đề ---


def test_data_title_uses_table_name_scope_values_and_result_as_of_without_ids():
    args = {"view": "vehicle_status_asof", "time_to": "2026-09-29 06:00", "filters": json.dumps({"khu_vuc": ["KV02"]})}
    excerpt = json.dumps({"file_id": "rf_123", "meta": {"data_as_of": "2026-09-29T06:00:00+07:00"}})
    assert data_title(STATUS, args, [excerpt]) == "Trạng thái xe · KV02 · 06:00 29/09/2026"
    # Tên bảng có tiền tố schema tra theo phần sau dấu chấm; bảng không có tên → tên tool.
    assert data_title(STATUS, {"view": "api.vehicle_status_asof"}) == "Trạng thái xe"
    assert data_title(STATUS, {"view": "other_view", "filters": {"diem_id": ["D05", "D06"]}}) == (
        "Tình trạng xe · D05 · D06")
    # Không có tên đọc được → None (không in tool_id).
    assert data_title(ToolDisplay(), {"view": "x"}) is None


def test_moments_and_as_of_metadata():
    assert format_moment("2026-09-29") == "29/09/2026"
    assert format_moment("2026-09-29T06:10:00+07:00") == "06:10 29/09/2026"
    assert format_moment("KV02") is None and format_moment("2026-13-40") is None
    assert result_as_of(['{"as_of": "2026-09-28"}']) == "28/09/2026"
    assert result_as_of(["không phải JSON", '{"meta": {"rows": 3}}']) is None


def test_title_is_capped():
    long = ToolDisplay(title="T" * 70, scope_args=("a",))
    title = data_title(long, {"a": ["x" * 60, "y" * 60]})
    assert len(title) <= 120 and title.endswith("…")


def test_catalog_reads_template_display_and_falls_back_to_description_or_connector_name():
    tools = (ToolBinding(tool_id="export_x", description="A02 — xuất bảng x dạng CSV", connector="mcp",
                         params={"server_ref": "directory:db"}, source=ToolSourceDisplay(title="Bảng X")),
             ToolBinding(tool_id="describe_x", description="", connector="mcp", params={"server_ref": "directory:db"},
                         source=ToolSourceDisplay(kind="lookup")),
             ToolBinding(tool_id="plain_y", description="Đọc số liệu y (tổng hợp)", connector="mcp"))
    corpus = SimpleNamespace(corpus_id="quy-dinh", description="Quy định chung (thư mục 01) — định nghĩa")
    agent = SimpleNamespace(member_id="a02", display_name="Tình trạng xe")
    catalog = catalog_from_template(SimpleNamespace(tools=tools, corpora=(corpus,), agents=(agent,)),
                                    connector_names={"db": "DB mock"})
    assert (catalog.tools["export_x"].title, catalog.tools["export_x"].kind) == ("Bảng X", "data")
    assert (catalog.tools["describe_x"].title, catalog.tools["describe_x"].kind) == ("DB mock", "lookup")
    assert catalog.tools["plain_y"].title == "Đọc số liệu y"
    assert catalog.corpora == {"quy-dinh": "Quy định chung"} and catalog.agents == {"a02": "Tình trạng xe"}


def test_template_source_display_is_not_serialized_when_absent_and_rejected_on_platform_tools():
    assert "source" not in ToolBinding(tool_id="x", connector="mcp").model_dump(mode="json")
    with pytest.raises(ValueError):
        ToolBinding(tool_id="code_sandbox", source=ToolSourceDisplay(title="Phép tính"))


# --- Cây nguồn ---


def tree():
    export = ref(mcp_source_id("export_x", CALL))
    lookup = ref(mcp_source_id("describe_x", LOOKUP_CALL))
    calc = ref("sandbox:ci_1", provider="sandbox", locator=sandbox_locator("ci_1", [export.source_id]))
    doc = ref("quy-dinh", provider="fixture")
    child = ChildResult(
        assignment_id="asg_1", delegation_key="k", child_run_id="run_child", agent_id="a02", status="succeeded",
        summary="Đã tính", citations=[calc.source_id, doc.source_id],
        knowledge_results=[KnowledgeResult(status="ok", query_id="q", evidence=[
            Evidence(evidence_id="d", source_ref=doc, passage_locator="Quy định chung > 2. Trạng thái xe",
                     excerpt="...", retrieved_at=NOW)])],
        tool_results=[tool("describe_x", lookup, {}),
                      tool("export_x", export, {"view": "vehicle_status_asof", "filters": {"khu_vuc": "KV02"}},
                           json.dumps({"meta": {"data_as_of": "2026-09-29T06:00:00+07:00"}})),
                      tool("code_sandbox", calc, {"code": "df.mean()"})])
    own_calc = ref("sandbox:ci_root", provider="sandbox", locator=sandbox_locator("ci_root", [export.source_id]))
    own = ChildResult(assignment_id="self", delegation_key="self", child_run_id="run_root", agent_id="a01",
                      status="succeeded", tool_results=[tool("code_sandbox", own_calc, {"code": "x"})])
    catalog = SourceCatalog(tools={"export_x": STATUS, "describe_x": ToolDisplay(kind="lookup", title="Danh mục x")},
                            corpora={"quy-dinh": "Quy định chung"}, agents={"a02": "Tình trạng xe"})
    return own, child, own_calc, calc, export, lookup, doc, catalog


def test_parent_answer_has_report_node_over_child_sources_and_calculations_over_inputs():
    own, child, own_calc, calc, export, lookup, doc, catalog = tree()
    # Cha cite phép tính của mình và lại cite nguồn của con: nguồn của con vẫn nằm dưới báo cáo, không ở cấp đầu.
    views = build_source_views(own=own, children=[child], top_refs=[own_calc, calc], catalog=catalog)
    by_id = {item["source_id"]: item for item in views}
    report = by_id[report_source_id("asg_1")]
    assert (report["source_kind"], report["provider"], report["title"]) == ("agent_report", "agent",
                                                                            "Báo cáo của Tình trạng xe")
    assert (report["agent_id"], report["assignment_id"], report["message_id"]) == ("a02", "asg_1",
                                                                                  "msg:run_child:final")
    # Cite trước (phép tính, tài liệu), rồi nguồn khác của con không nằm dưới phép tính (tra cứu); export dưới phép tính.
    assert report["derived_from"] == [calc.source_id, doc.source_id, lookup.source_id]
    assert by_id[calc.source_id]["derived_from"] == [export.source_id]
    assert by_id[own_calc.source_id]["derived_from"] == [export.source_id]
    nested = {item for view in views for item in view["derived_from"]}
    assert [item["source_id"] for item in views if item["source_id"] not in nested] == [
        own_calc.source_id, report["source_id"]]
    kinds = {item["source_id"]: item["source_kind"] for item in views}
    assert kinds == {own_calc.source_id: "calculation", report["source_id"]: "agent_report",
                     calc.source_id: "calculation", doc.source_id: "document", lookup.source_id: "lookup",
                     export.source_id: "data"}
    titles = {item["source_id"]: item["title"] for item in views}
    assert titles[export.source_id] == "Trạng thái xe · KV02 · 06:00 29/09/2026"
    assert titles[calc.source_id] == "Phép tính trên Trạng thái xe · KV02 · 06:00 29/09/2026"
    assert titles[doc.source_id] == "Quy định chung · 2. Trạng thái xe"
    assert titles[lookup.source_id] == "Danh mục x"
    for title in titles.values():
        assert not any(item in title for item in [*titles, CALL, "ci_", "asg_", "run_"])
    # SourceRef đủ 9 field trên mọi nút (kiểm quyền/audit dùng bản này).
    assert all(set(SOURCE_REF_FIELDS) <= item.keys() for item in views)


def test_failed_child_without_sources_gets_no_report_and_unknown_agent_name_is_generic():
    own, child, *_ , catalog = tree()
    failed = ChildResult(assignment_id="asg_2", delegation_key="k2", child_run_id="run_x", agent_id="a09",
                         status="failed")
    nameless = child.model_copy(update={"agent_id": "a09", "assignment_id": "asg_3"})
    views = build_source_views(own=own, children=[failed, nameless], top_refs=[], catalog=catalog)
    reports = [item for item in views if item["source_kind"] == "agent_report"]
    assert [(item["assignment_id"], item["title"]) for item in reports] == [("asg_3", "Báo cáo của agent")]


def test_evidence_refs_strip_presentation_and_drop_report_nodes():
    own, child, own_calc, calc, *_ , catalog = tree()
    views = build_source_views(own=own, children=[child], top_refs=[own_calc], catalog=catalog)
    plain = evidence_refs(views)
    assert len(plain) == len(views) - 1 and all(len(item) == 9 for item in plain)
    assert is_report_source(report_source_id("asg_1")) and not is_report_source(calc.source_id)
    assert is_report_source({"provider": "agent", "source_id": "x"})


def test_fill_view_defaults_for_messages_without_views():
    export = ref(mcp_source_id("export_x", CALL)).model_dump(mode="json")
    calc = ref("sandbox:ci_1", provider="sandbox",
               locator=sandbox_locator("ci_1", [export["source_id"], "file:cf_" + "0" * 32])).model_dump(mode="json")
    filled = {item["source_id"]: item for item in fill_view_defaults([export, calc])}
    assert (filled[export["source_id"]]["source_kind"], filled[export["source_id"]]["title"]) == ("data", None)
    assert filled[calc["source_id"]]["derived_from"] == [export["source_id"]]  # chỉ đầu vào có trong danh sách
