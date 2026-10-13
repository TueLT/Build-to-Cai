"""Skill `building-dashboards` của Template Green SM (Spec 067 §2): script `build_dashboard.py` và khung
`assets/dashboard.html`, chạy trên host (script chỉ dùng thư viện chuẩn; bản chạy trong image sandbox ở
`tests/integration/test_office_skills_sandbox.py`, cả số kiểu numpy/pandas).

- Script kiểm schema spec và báo lỗi nêu đúng trường để agent sửa; ghi `<thư mục>/<tên>.html`.
- Dữ liệu chỉ vào trang qua khối `<script type="application/json" id="cai-dashboard-data">`; `<` escape thành `\\u003c`
  nên chuỗi `</script><script>…` trong dữ liệu không thoát được khối JSON.
- Khung không dùng `innerHTML`/`document.write`/`eval`; Chart.js cố định phiên bản + SRI.

Dữ liệu tổng hợp.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest
import yaml

from template.secret_scan import scan_text

SKILL = Path(__file__).resolve().parents[3] / "templates" / "green_sm_fleet" / "skills" / "building-dashboards"
ASSET = SKILL / "assets" / "dashboard.html"
DATA_OPEN = '<script type="application/json" id="cai-dashboard-data">'
ATTACK = "</script><script>alert(1)</script><!--"
CHART_SRC = "https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"
# sha384 của đúng file CHART_SRC (tải 12/10/2026, `openssl dgst -sha384 -binary | openssl base64 -A`).
CHART_SRI = "sha384-9nhczxUqK87bcKHh20fSQcTGD4qq5GhayNYSYWqwBkINBhOfQLg/P5HG5lF1urn4"


def _load():
    spec = importlib.util.spec_from_file_location("build_dashboard", SKILL / "scripts" / "build_dashboard.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bd = _load()


def spec(**overrides) -> dict:
    base = {
        "title": "Dashboard đội xe",
        "subtitle": "Toàn đội",
        "data_as_of": "2026-10-12T06:00:00+07:00",
        "kpis": [{"label": "Tỷ lệ sẵn sàng", "value": 87.5, "unit": "%", "decimals": 1,
                  "compare": {"value": 89.0, "label": "cùng giờ hôm qua"},
                  "thresholds": {"good": 90, "warn": 85}, "note": "350/400 xe"},
                 {"label": "Cổng sạc lỗi", "value": 3, "thresholds": {"good": 0, "warn": 2, "higher_is_better": False}}],
        "charts": [{"title": "Tỷ lệ đáp ứng theo ca", "type": "bar", "labels": ["Sáng", "Chiều", "Tối"],
                    "series": [{"name": "Đáp ứng", "values": [96.1, 92.4, float("nan")]}], "unit": "%"}],
        "tables": [{"title": "Trạm sạc", "columns": ["Trạm", {"label": "Cổng lỗi", "type": "number",
                                                             "thresholds": {"good": 0, "warn": 1,
                                                                            "higher_is_better": False}},
                                                    {"label": "Lấp đầy", "type": "percent", "decimals": 1}],
                    "rows": [["Trạm A", 2, 71.25], ["Trạm B", 0, None]]}],
        "sources": ["A02 — Tỷ lệ sẵn sàng xe", "A03 — Chỉ số trạm sạc"],
    }
    return base | overrides


def data_block(html: str) -> str:
    start = html.index(DATA_OPEN) + len(DATA_OPEN)
    return html[start:html.index("</script>", start)]


def test_build_writes_default_named_file_with_spec_in_json_block(tmp_path, capsys):
    path = bd.build(spec(), directory=str(tmp_path))
    assert path == (tmp_path / "dashboard-doi-xe_2026-10-12.html").as_posix()
    html = Path(path).read_text(encoding="utf-8")
    assert html.count(DATA_OPEN) == 1
    data = json.loads(data_block(html))
    assert data["title"] == "Dashboard đội xe" and data["data_as_of_text"] == "06:00 ngày 12/10/2026"
    assert data["kpis"][0]["thresholds"] == {"good": 90, "warn": 85, "higher_is_better": True}
    assert data["kpis"][1]["value"] == 3 and isinstance(data["kpis"][1]["value"], int)
    # Chiều tốt của ▲▼: theo thresholds nếu có, không thì higher_is_better của ô (mặc định true).
    assert [kpi["higher_is_better"] for kpi in data["kpis"]] == [True, False]
    assert data["charts"][0]["series"][0]["values"] == [96.1, 92.4, None]  # NaN → điểm thiếu
    assert data["tables"][0]["columns"][0] == {"label": "Trạm", "type": "text", "decimals": None, "unit": None,
                                               "thresholds": None}
    assert data["tables"][0]["rows"] == [["Trạm A", 2, 71.25], ["Trạm B", 0, None]]
    out = capsys.readouterr().out
    assert "1 biểu đồ" in out and "2 KPI" in out and "1 bảng (2 dòng)" in out and "06:00 ngày 12/10/2026" in out
    # Phần còn lại của file là đúng khung trong repo (agent không chèn HTML).
    template = ASSET.read_text(encoding="utf-8")
    assert html.replace(data_block(html), "") == template


def test_name_and_date_only_as_of(tmp_path):
    path = bd.build(spec(data_as_of="2026-10-13"), "dashboard-doi-xe_2026-10-13_sang.html", directory=str(tmp_path))
    assert path.endswith("/dashboard-doi-xe_2026-10-13_sang.html")
    assert json.loads(data_block(Path(path).read_text(encoding="utf-8")))["data_as_of_text"] == "ngày 13/10/2026"
    with pytest.raises(ValueError, match="chỉ chữ ASCII"):
        bd.build(spec(), "../dashboard đội xe", directory=str(tmp_path))


def test_data_cannot_break_out_of_json_block(tmp_path):
    hostile = spec(title=ATTACK, subtitle="<img src=x onerror=alert(1)>",
                   tables=[{"title": ATTACK, "columns": ["Ghi chú"], "rows": [[ATTACK]]}], sources=[ATTACK])
    html = Path(bd.build(hostile, "tan-cong", directory=str(tmp_path))).read_text(encoding="utf-8")
    template = ASSET.read_text(encoding="utf-8")
    # Không thêm thẻ nào: số `<script`/`</script>`/`<img`/`<!--` giữ như khung.
    for marker in ("<script", "</script>", "<img", "<!--"):
        assert html.count(marker) == template.count(marker), marker
    block = data_block(html)
    assert "<" not in block and "\\u003c/script>\\u003cscript>alert(1)" in block
    data = json.loads(block)
    assert data["title"] == ATTACK and data["tables"][0]["rows"] == [[ATTACK]] and data["sources"] == [ATTACK]


@pytest.mark.parametrize(("change", "message"), [
    ({"title": ""}, r"spec\.title: phải là chuỗi không rỗng"),
    ({"data_as_of": "12/10/2026"}, r"spec\.data_as_of: phải là ngày/giờ ISO"),
    ({"theme": "dark"}, r"trường không có trong schema: theme"),
    ({"sources": []}, r"spec\.sources: không được rỗng"),
    ({"kpis": [], "charts": [], "tables": []}, r"cần ít nhất một trong kpis, charts, tables"),
    ({"kpis": [{"label": "Tỷ lệ", "value": "87%"}]}, r"spec\.kpis\[0\]\.value: phải là số"),
    ({"kpis": [{"label": "Tỷ lệ", "value": float("nan")}]}, r"spec\.kpis\[0\]\.value: NaN/vô cực"),
    ({"kpis": [{"label": "Tỷ lệ", "value": 1, "thresholds": {"good": 80, "warn": 90}}]},
     r"spec\.kpis\[0\]\.thresholds: higher_is_better=true cần good ≥ warn"),
    ({"kpis": [{"label": "Tỷ lệ", "value": 1, "decimals": 7}]}, r"decimals phải là số nguyên 0–4"),
    ({"kpis": [{"label": "Xe chờ", "value": 1, "higher_is_better": "no"}]},
     r"spec\.kpis\[0\]\.higher_is_better: phải là true/false"),
    ({"kpis": [{"label": "Xe chờ", "value": 1, "higher_is_better": True,
                "thresholds": {"good": 0, "warn": 1, "higher_is_better": False}}]},
     r"spec\.kpis\[0\]\.higher_is_better: khác thresholds\.higher_is_better"),
    ({"charts": [{"title": "X", "type": "pie", "labels": ["a"], "series": [{"name": "s", "values": [1]}]}]},
     r"spec\.charts\[0\]\.type: chỉ nhận line hoặc bar"),
    ({"charts": [{"title": "X", "type": "line", "labels": ["a", "b"], "series": [{"name": "s", "values": [1]}]}]},
     r"spec\.charts\[0\]\.series\[0\]\.values: có 1 giá trị, cần đúng 2"),
    ({"tables": [{"title": "T", "columns": ["A", "B"], "rows": [["x"]]}]},
     r"spec\.tables\[0\]\.rows\[0\]: phải là danh sách đúng 2 ô"),
    ({"tables": [{"title": "T", "columns": [{"label": "A", "type": "number"}], "rows": [["nhiều"]]}]},
     r"spec\.tables\[0\]\.rows\[0\]\[0\]: phải là số"),
    ({"tables": [{"title": "T", "columns": [{"label": "A", "thresholds": {"good": 1, "warn": 0}}], "rows": []}]},
     r"chỉ cột number/percent mới tô màu theo ngưỡng"),
])
def test_schema_errors_name_the_field(tmp_path, change, message):
    with pytest.raises(ValueError, match=message):
        bd.build(spec(**change), directory=str(tmp_path))
    assert not list(tmp_path.iterdir())  # lỗi spec → không ghi file


def test_dashboard_over_preview_limit_is_rejected(tmp_path):
    rows = [[f"{'x' * 150}{i}"] * 8 for i in range(2000)]
    with pytest.raises(ValueError, match="vượt 2097152 byte"):
        bd.build(spec(tables=[{"title": "Lớn", "columns": [f"C{i}" for i in range(8)], "rows": rows}]),
                 directory=str(tmp_path))


def test_layout_uses_dom_text_only_and_pinned_chart_js_with_sri():
    html = ASSET.read_text(encoding="utf-8")
    assert html.count(DATA_OPEN + "</script>") == 1
    script = html[html.index(DATA_OPEN):]
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                   "setTimeout('", 'setTimeout("'):
        assert banned not in script, banned
    assert "JSON.parse(" in script and "textContent" in script
    assert "kpi.higher_is_better !== false" in script  # ô không ngưỡng vẫn tô ▲▼ đúng chiều tốt
    # Một phiên bản Chart.js, SRI ghép từ các khúc (để bộ quét secret không nhầm là token) đúng hash đã đo.
    assert re.findall(r"https://cdn\.jsdelivr\.net/npm/chart\.js@[^'\"]+", html) == [CHART_SRC]
    chunks = re.search(r"CHART_SRI = \[([^\]]+)\]\.join\(''\)", html).group(1)
    assert "".join(re.findall(r"'([^']*)'", chunks)) == CHART_SRI
    assert "loader.crossOrigin = 'anonymous'" in script and "loader.onerror = chartsFailed" in script
    assert "Không tải được biểu đồ" in script


def test_skill_files_pass_template_secret_scan_and_front_matter():
    for path in (ASSET, SKILL / "scripts" / "build_dashboard.py", SKILL / "SKILL.md"):
        assert scan_text(path.read_text(encoding="utf-8")) is None, path.name
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    meta = yaml.safe_load(re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL).group(1))
    assert meta["skill_id"] == "building-dashboards"
    assert meta["required_tools"] == ["fleet_get_dashboard", "sandbox_run", "files_save"]
    assert meta["description"].startswith("Dùng khi") and "không giao việc" in meta["description"]
    body = " ".join(text.split())
    # Spec 067 §2 (sửa 13/10/2026): một tool dựng sẵn spec → một sandbox_run → files_save; không kế hoạch, không giao
    # việc, không gõ lại số, tool lỗi thì báo chứ không quay về giao việc.
    for rule in ("`fleet_get_dashboard` → `sandbox_run` → `files_save`", "**Không** gọi `plan_update`",
                 "**không** giao việc", "Không tự viết HTML/JS/CSS, không tự dựng hay sửa spec", "không gõ lại số",
                 "không chuyển sang giao việc", "/work/skills/building-dashboards/scripts", 'glob.glob("/work/*<name>")',
                 "dashboard-doi-xe_<YYYY-MM-DD>.html", "data_as_of", "3–5 dòng"):
        assert rule in body, rule
    for gone in ("fleet_get_readiness", "fleet_get_station_metrics", "fleet_get_demand_fulfillment", "fleet_export_"):
        assert gone not in body, gone
