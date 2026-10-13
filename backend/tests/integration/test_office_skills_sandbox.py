"""Skill văn phòng của Template Green SM (Spec 063 §3) chạy thật trong image sandbox.

Mỗi skill (`creating-xlsx`, `creating-docx`, `creating-pptx`, `filling-document-templates`) có một driver Python chạy
trong `cai-sandbox-python:latest` với cùng cờ như backend docker của `sandbox_run` (không mạng, rootfs chỉ đọc, /tmp
tmpfs, uid 10001) và thư mục skill mount chỉ đọc ở `/work/skills/<skill_id>`. Driver dùng helper/hướng dẫn của skill
để tạo file trong `/work`, mở lại file bằng python-docx/openpyxl/python-pptx trong container và in tóm tắt JSON.

Không cần PostgreSQL. Skip khi thiếu docker CLI, daemon không chạy hoặc chưa có image (không pull/build).
Kiểm tra front matter/kích thước/LICENSE của SKILL.md chạy không cần docker.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import textwrap
from pathlib import Path

import pytest
import yaml

IMAGE = "cai-sandbox-python:latest"
SKILLS_DIR = Path(__file__).resolve().parents[3] / "templates" / "green_sm_fleet" / "skills"
OFFICE_SKILLS = ("creating-xlsx", "creating-docx", "creating-pptx", "filling-document-templates")
ADAPTED_FROM_OPENAI = {"creating-xlsx": "spreadsheet", "creating-docx": "doc"}
MAX_SKILL_MD_CHARS = 2400
SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+$")
ZIP_MAGIC = b"PK\x03\x04"
SUMMARY_PREFIX = "SUMMARY:"


# ---- kiểm tra tĩnh (không cần docker) ----------------------------------------------------------------------------

def _front_matter(text: str) -> tuple[dict, str]:
    match = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n(.*)$", text, re.DOTALL)
    assert match, "SKILL.md phải mở bằng front matter giữa hai dòng ---"
    return yaml.safe_load(match.group(1)), match.group(2)


@pytest.mark.parametrize("skill_id", OFFICE_SKILLS)
def test_skill_md_front_matter_and_size(skill_id):
    folder = SKILLS_DIR / skill_id
    text = (folder / "SKILL.md").read_text(encoding="utf-8")
    assert len(text) <= MAX_SKILL_MD_CHARS, f"{skill_id}/SKILL.md dài {len(text)} ký tự"
    meta, body = _front_matter(text)
    assert set(meta) == {"skill_id", "name", "description", "required_tools"}
    assert meta["skill_id"] == skill_id
    assert meta["name"].isascii() and meta["name"].strip()
    assert meta["description"].startswith("Dùng khi")
    assert meta["required_tools"] == ["sandbox_run", "files_save"]
    assert "files_save" in body and "rf_" in body and "/work/" in body
    # Không còn tên tool của PR #143 (không tồn tại).
    assert not re.search(r"create_(docx|xlsx|pptx)|code_sandbox|render_document|docgen", text)
    if skill_id in ADAPTED_FROM_OPENAI:
        upstream = ADAPTED_FROM_OPENAI[skill_id]
        assert f"Phỏng theo skill `{upstream}` của github.com/openai/skills (Apache-2.0), đã sửa đổi." in body


@pytest.mark.parametrize("skill_id", OFFICE_SKILLS)
def test_skill_folder_files(skill_id):
    folder = SKILLS_DIR / skill_id
    license_file = folder / "LICENSE.txt"
    if skill_id in ADAPTED_FROM_OPENAI:
        assert license_file.is_file(), f"{skill_id} phỏng theo openai/skills phải giữ LICENSE.txt gốc"
        assert license_file.read_text(encoding="utf-8").startswith("Apache License\nVersion 2.0, January 2004")
    else:
        assert not license_file.exists(), f"{skill_id} không chép text của openai/skills: không có LICENSE.txt"
    total = 0
    for path in folder.rglob("*"):
        rel = path.relative_to(folder)
        assert all(SAFE_NAME.match(part) and not part.startswith(".") for part in rel.parts), rel
        assert "__pycache__" not in rel.parts
        if path.is_file():
            size = path.stat().st_size
            assert size <= 1024 * 1024, rel
            total += size
            if rel.parts[0] == "references" or rel.name == "LICENSE.txt":
                path.read_text(encoding="utf-8")  # chỉ text UTF-8
    assert total <= 5 * 1024 * 1024


# ---- chạy thật trong sandbox ---------------------------------------------------------------------------------------

def _docker(*args: str, timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, timeout=timeout)  # noqa: S603, S607


def _sandbox_unavailable() -> str | None:
    try:
        if _docker("info").returncode != 0:
            return "Docker daemon không chạy"
        if _docker("image", "inspect", IMAGE).returncode != 0:
            return f"chưa có image {IMAGE} (npm run sandbox:build)"
    except FileNotFoundError:
        return "không có docker CLI"
    except subprocess.TimeoutExpired:
        return "docker không phản hồi"
    return None


@pytest.fixture(scope="module")
def sandbox():
    reason = _sandbox_unavailable()
    if reason:
        pytest.skip(reason)


def run_in_sandbox(tmp_path: Path, skill_id: str, driver: str) -> dict:
    """Chạy driver như `sandbox_run`: cùng cờ cô lập; skill mount chỉ đọc ở /work/skills/<skill_id>."""
    work = tmp_path / "work"
    work.mkdir()
    os.chmod(work, 0o777)
    (work / "driver.py").write_text(textwrap.dedent(driver), encoding="utf-8")
    skill_dir = (SKILLS_DIR / skill_id).resolve()
    proc = _docker(
        "run", "--rm", "--network", "none", "--read-only",
        "--tmpfs", f"/tmp:rw,size={64 * 1024 * 1024},noexec",
        "--memory", "512m", "--pids-limit", "128", "--user", "10001:10001",
        "-v", f"{work.resolve()}:/work:rw", "-v", f"{skill_dir}:/work/skills/{skill_id}:ro",
        "-w", "/work", IMAGE, "python3", "/work/driver.py",
        timeout=180,
    )
    stdout = proc.stdout.decode("utf-8", "replace")
    stderr = proc.stderr.decode("utf-8", "replace")
    assert proc.returncode == 0, f"driver lỗi (exit {proc.returncode}):\n{stdout}\n{stderr}"
    lines = [line for line in stdout.splitlines() if line.startswith(SUMMARY_PREFIX)]
    assert lines, f"driver không in tóm tắt:\n{stdout}\n{stderr}"
    return json.loads(lines[-1][len(SUMMARY_PREFIX):])


def assert_zip(tmp_path: Path, name: str) -> None:
    path = tmp_path / "work" / name
    assert path.is_file(), f"thiếu file {name} trên host"
    assert path.read_bytes()[:4] == ZIP_MAGIC


def python_blocks(markdown: Path) -> list[str]:
    return re.findall(r"```python\n(.*?)```", markdown.read_text(encoding="utf-8"), re.DOTALL)


def test_creating_xlsx_reference_code_runs(sandbox, tmp_path):
    """Chạy đúng các khối code 1–3 của references/openpyxl-examples.md (bảng có kiểu, nguồn và giả định, mở lại)."""
    blocks = python_blocks(SKILLS_DIR / "creating-xlsx" / "references" / "openpyxl-examples.md")
    driver = "\n".join(blocks[:3]) + textwrap.dedent('''
        import json as _json
        from openpyxl import load_workbook as _load
        _wb = _load(OUT)
        _res = _wb["Kết quả"]
        _summary = {
            "file": OUT.rsplit("/", 1)[-1],
            "sheets": _wb.sheetnames,
            "rows": {n: _wb[n].max_row for n in _wb.sheetnames},
            "header": [c.value for c in _res[HEADER_ROW]],
            "km_type": type(_res.cell(row=HEADER_ROW + 1, column=3).value).__name__,
            "date_is_date": _res.cell(row=HEADER_ROW + 1, column=2).is_date,
            "date_format": _res.cell(row=HEADER_ROW + 1, column=2).number_format,
            "pct_format": _res.cell(row=HEADER_ROW + 1, column=4).number_format,
            "total": _res.cell(row=total_row, column=3).value,
            "freeze": _res.freeze_panes,
            "filter": _res.auto_filter.ref,
            "status": _wb["Nguồn và giả định"]["B6"].value,
        }
        print("SUMMARY:" + _json.dumps(_summary))
    ''')
    summary = run_in_sandbox(tmp_path, "creating-xlsx", driver)
    assert summary["file"] == "Bao-cao_doi-xe_2026-09-01_2026-09-07.xlsx"
    assert summary["sheets"] == ["Kết quả", "Nguồn và giả định"]
    assert summary["rows"] == {"Kết quả": 7, "Nguồn và giả định": 6}
    assert summary["header"] == ["Mã xe", "Ngày", "Quãng đường (km)", "Tỉ lệ sẵn sàng"]
    assert summary["km_type"] == "float" and summary["date_is_date"] is True
    assert summary["date_format"] == "dd/mm/yyyy" and summary["pct_format"] == "0.0%"
    assert summary["total"] == "=SUM(C4:C6)"
    assert summary["freeze"] == "A4" and summary["filter"] == "A3:D6"
    assert summary["status"] == "Dự thảo"
    assert_zip(tmp_path, summary["file"])


DOCX_DRIVER = '''
import json, sys
sys.path.insert(0, "/work/skills/creating-docx/scripts")
from datetime import date
from docx_helpers import *

doc = new_document("Báo cáo tuần đội xe")
add_paragraph(doc, "Kết luận: tổng quãng đường tăng 8%; XE-002 cần kiểm tra pin.", bold=True)
add_heading(doc, "Số liệu chính", level=1)
add_table(doc, ["Mã xe", "Ngày", "Quãng đường (km)"],
          [["XE-001", date(2026, 9, 1), 1182.5], ["XE-002", date(2026, 9, 1), 97], ["XE-003", None, 150.25]])
add_heading(doc, "Việc cần làm", level=1)
add_bullets(doc, ["Kiểm tra pin XE-002", ("Đặt lịch xưởng", 1)])
add_bullets(doc, ["Bước một", "Bước hai"], numbered=True)
add_sources_section(doc, data_as_of="06:10 ngày 08/09/2026", sources=["Báo cáo vận hành tuần"],
                    assumptions=["Ngày thiếu dữ liệu không tính"], unverified=["Quãng đường XE-003"])
try:
    add_sources_section(doc, data_as_of="x", sources=["y"], unverified=["z"], status="Đã xác nhận")
    rejected_confirmed = False
except ValueError:
    rejected_confirmed = True
try:
    save(doc, "Báo cáo tuần.docx")
    rejected_name = False
except ValueError:
    rejected_name = True
name = file_name("Báo cáo", "Đội xe", "2026-09-01", "2026-09-07")
path = save(doc, name)

from docx import Document
reopened = Document(path)
table = reopened.tables[0]
summary = summarize(path)
summary.update({
    "cells": [[c.text for c in row.cells] for row in table.rows],
    "num_align": [int(table.rows[1].cells[i].paragraphs[0].alignment or 0) for i in range(3)],
    "styles": sorted({p.style.name for p in reopened.paragraphs if p.style.name.startswith("List")}),
    "rejected_confirmed": rejected_confirmed,
    "rejected_name": rejected_name,
})
print("SUMMARY:" + json.dumps(summary))
'''


def test_creating_docx_helpers(sandbox, tmp_path):
    summary = run_in_sandbox(tmp_path, "creating-docx", DOCX_DRIVER)
    assert summary["file"] == "Bao-cao_doi-xe_2026-09-01_2026-09-07.docx"
    assert summary["headings"] == ["Title: Báo cáo tuần đội xe", "Heading 1: Số liệu chính",
                                   "Heading 1: Việc cần làm", "Heading 1: Nguồn và giả định"]
    assert summary["has_sources_section"] is True and summary["leftover_placeholders"] == []
    assert summary["tables"] == [{"rows": 4, "cols": 3}]
    assert summary["cells"][1:] == [["XE-001", "01/09/2026", "1.182,5"], ["XE-002", "01/09/2026", "97"],
                                    ["XE-003", "", "150,25"]]
    assert summary["num_align"] == [0, 0, 2]  # chỉ cột số căn phải (WD_ALIGN_PARAGRAPH.RIGHT = 2)
    assert {"List Bullet", "List Bullet 2", "List Number"} <= set(summary["styles"])
    assert summary["rejected_confirmed"] is True and summary["rejected_name"] is True
    assert_zip(tmp_path, summary["file"])


PPTX_DRIVER_TAIL = '''
import json, sys
sys.path.insert(0, "/work/skills/creating-pptx/scripts")
from datetime import date
from deck import Deck, file_name, summarize

deck = Deck()
deck.title_slide("Tình hình đội xe tuần 36", "Dữ liệu đến 06:10 ngày 08/09/2026")
deck.bullets_slide("Tỉ lệ xe sẵn sàng giảm 4 điểm do chờ phụ tùng",
                   ["Ba xe chờ phụ tùng quá 5 ngày", ("XE-002 chờ pin", 1), "Quãng đường tăng 8%"],
                   notes="Giải thích chi tiết để trong notes.")
deck.table_slide("XE-002 chạy ít nhất tuần", ["Mã xe", "Ngày", "Quãng đường (km)"],
                 [["XE-001", date(2026, 9, 1), 1182.5], ["XE-002", date(2026, 9, 1), 97.0]])
deck.chart_slide("Quãng đường theo xe", "/work/quang-duong.png", caption="Nguồn: báo cáo vận hành tuần")
deck.sources_slide(data_as_of="06:10 ngày 08/09/2026", sources=["Báo cáo vận hành tuần"],
                   unverified=["Quãng đường XE-003"])
try:
    deck.bullets_slide("Quá nhiều dòng", [f"dòng {i}" for i in range(7)])
    rejected_bullets = False
except ValueError:
    rejected_bullets = True
path = deck.save(file_name("Trình bày", "Đội xe", "2026-09-01", "2026-09-07"))

from pptx import Presentation
prs = Presentation(path)
summary = summarize(path)
table = [s for s in prs.slides[2].shapes if s.has_table][0].table
summary.update({
    "warnings": deck.warnings,
    "rejected_bullets": rejected_bullets,
    "table_cells": [[table.cell(r, c).text for c in range(3)] for r in range(3)],
    "notes": prs.slides[1].notes_slide.notes_text_frame.text,
})
print("SUMMARY:" + json.dumps(summary))
'''


def test_creating_pptx_deck(sandbox, tmp_path):
    """Biểu đồ vẽ bằng đúng khối matplotlib của references/deck-api.md, rồi dựng deck bằng scripts/deck.py."""
    chart_block = python_blocks(SKILLS_DIR / "creating-pptx" / "references" / "deck-api.md")[0]
    summary = run_in_sandbox(tmp_path, "creating-pptx", chart_block + PPTX_DRIVER_TAIL)
    assert summary["file"] == "Trinh-bay_doi-xe_2026-09-01_2026-09-07.pptx"
    assert summary["aspect"] == pytest.approx(16 / 9, abs=0.01)
    assert summary["slide_count"] == 5
    assert [s["title"] for s in summary["slides"]] == [
        "Tình hình đội xe tuần 36", "Tỉ lệ xe sẵn sàng giảm 4 điểm do chờ phụ tùng", "XE-002 chạy ít nhất tuần",
        "Quãng đường theo xe", "Nguồn và giả định"]
    assert summary["slides"][1]["text_lines"] == 3
    assert summary["slides"][2]["kinds"] == ["table"] and summary["slides"][3]["kinds"] == ["picture"]
    assert summary["out_of_bounds"] == [] and summary["warnings"] == []
    assert summary["rejected_bullets"] is True
    assert summary["table_cells"][1] == ["XE-001", "01/09/2026", "1.182,5"]
    assert summary["notes"] == "Giải thích chi tiết để trong notes."
    assert_zip(tmp_path, summary["file"])
    assert (tmp_path / "work" / "quang-duong.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


FILL_DRIVER = '''
import json, shutil, sys
from datetime import date
sys.path.insert(0, "/work/skills/filling-document-templates/scripts")
from fill_template import fill_docx, fill_xlsx, list_placeholders

# --- mẫu Word giả lập: placeholder bị Word tách qua nhiều run, trong bảng và header ---
from docx import Document
doc = Document()
doc.sections[0].header.paragraphs[0].text = "Đơn vị: {{don_vi}}"
p = doc.add_paragraph()
p.add_run("Kỳ báo cáo: ")
bold = p.add_run("{{ky_")
bold.bold = True
p.add_run("bao_cao}} - lập bởi {{nguoi_lap}}")
table = doc.add_table(rows=2, cols=2)
table.cell(0, 0).text = "Tổng quãng đường (km)"
table.cell(0, 1).text = "{{tong_km}}"
table.cell(1, 0).text = "Ghi chú"
table.cell(1, 1).text = "{{ghi_chu}}"
doc.save("/work/Mau_bao-cao.docx")

# --- mẫu Excel giả lập: ô chỉ có placeholder, ô lẫn chữ, tên vùng ---
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.workbook.defined_name import DefinedName
wb = Workbook()
ws = wb.active
ws.title = "Kết quả"
ws["A1"] = "Báo cáo đội xe kỳ {{ky_bao_cao}}"
ws["A3"], ws["B3"] = "Tổng quãng đường (km)", "{{tong_km}}"
ws["B3"].number_format = "#,##0.0"
ws["B3"].font = Font(bold=True, color="1F4E79")
ws["A4"], ws["B4"] = "Ngày chốt", "{{ngay_chot}}"
ws["A5"] = "Người lập"
wb.defined_names["nguoi_lap"] = DefinedName("nguoi_lap", attr_text="'Kết quả'!$B$5")
wb.save("/work/Mau_bao-cao.xlsx")

before_docx = list_placeholders("/work/Mau_bao-cao.docx")["placeholders"]
values = {"ky_bao_cao": "01/09/2026 - 07/09/2026", "nguoi_lap": "Điều phối viên A", "don_vi": "Đội xe Miền Bắc",
          "tong_km": "1.429,75", "ghi_chu": "Dự thảo", "khong_co": "x"}
docx_report = fill_docx("/work/Mau_bao-cao.docx", "/work/Bao-cao_doi-xe_2026-09-01_2026-09-07.docx", values)
try:
    fill_docx("/work/Mau_bao-cao.docx", "/work/Mau_bao-cao.docx", values)
    refused_overwrite = False
except ValueError:
    refused_overwrite = True

xvalues = {"ky_bao_cao": "01/09/2026 - 07/09/2026", "tong_km": 1429.75, "ngay_chot": date(2026, 9, 7),
           "nguoi_lap": "Điều phối viên A"}
xlsx_report = fill_xlsx("/work/Mau_bao-cao.xlsx", "/work/Bao-cao_doi-xe_2026-09-01_2026-09-07.xlsx", xvalues,
                        cells={"Kết quả!C3": "đã đối chiếu"})

filled = Document(docx_report["output"])
para = filled.paragraphs[0]
xwb = load_workbook(xlsx_report["output"])
xws = xwb["Kết quả"]
summary = {
    "before_docx": before_docx,
    "docx_report": docx_report,
    "refused_overwrite": refused_overwrite,
    "template_docx_still": list_placeholders("/work/Mau_bao-cao.docx")["placeholders"],
    "paragraph": para.text,
    "bold_run": [r.text for r in para.runs if r.bold],
    "header": filled.sections[0].header.paragraphs[0].text,
    "cells": [[c.text for c in row.cells] for row in filled.tables[0].rows],
    "xlsx_report": {k: v for k, v in xlsx_report.items() if k != "output"},
    "template_xlsx_still": list_placeholders("/work/Mau_bao-cao.xlsx")["placeholders"],
    "a1": xws["A1"].value,
    "b3": [type(xws["B3"].value).__name__, xws["B3"].value, xws["B3"].number_format, xws["B3"].font.b],
    "b4": [xws["B4"].is_date, xws["B4"].number_format],
    "b5": xws["B5"].value,
    "c3": xws["C3"].value,
}
print("SUMMARY:" + json.dumps(summary, default=str))
'''


def test_filling_document_templates(sandbox, tmp_path):
    summary = run_in_sandbox(tmp_path, "filling-document-templates", FILL_DRIVER)
    assert summary["before_docx"] == ["don_vi", "ghi_chu", "ky_bao_cao", "nguoi_lap", "tong_km"]
    report = summary["docx_report"]
    assert report["missing"] == ["khong_co"] and report["leftover"] == []
    assert set(report["replaced"]) == {"don_vi", "ghi_chu", "ky_bao_cao", "nguoi_lap", "tong_km"}
    assert summary["refused_overwrite"] is True
    assert summary["template_docx_still"] == summary["before_docx"]  # mẫu không bị ghi đè
    assert summary["paragraph"] == "Kỳ báo cáo: 01/09/2026 - 07/09/2026 - lập bởi Điều phối viên A"
    assert summary["bold_run"] == ["01/09/2026 - 07/09/2026"]  # chữ thay thế giữ style run đầu của placeholder
    assert summary["header"] == "Đơn vị: Đội xe Miền Bắc"
    assert summary["cells"] == [["Tổng quãng đường (km)", "1.429,75"], ["Ghi chú", "Dự thảo"]]
    xreport = summary["xlsx_report"]
    assert xreport["missing"] == [] and xreport["leftover"] == [] and xreport["sheets_with_drawings"] == []
    assert summary["template_xlsx_still"] == ["ky_bao_cao", "ngay_chot", "tong_km"]
    assert summary["a1"] == "Báo cáo đội xe kỳ 01/09/2026 - 07/09/2026"
    assert summary["b3"] == ["float", 1429.75, "#,##0.0", True]  # ô số là số, giữ định dạng và style
    assert summary["b4"] == [True, "dd/mm/yyyy"]
    assert summary["b5"] == "Điều phối viên A" and summary["c3"] == "đã đối chiếu"
    for name in ("Bao-cao_doi-xe_2026-09-01_2026-09-07.docx", "Bao-cao_doi-xe_2026-09-01_2026-09-07.xlsx",
                 "Mau_bao-cao.docx", "Mau_bao-cao.xlsx"):
        assert_zip(tmp_path, name)


def test_skill_scripts_reach_sandbox_through_docker_backend_mount(sandbox, tmp_path):
    """Spec 063 §3 (C1): đường thật của `sandbox_run` backend docker — `DockerExecBackend` chép scripts/ của skill (theo
    digest) vào thư mục skill của cây run, mount chỉ đọc ở /work/skills; code import được, ghi kết quả vào /work, file skill
    không bị harvest thành file của run và không ghi đè được."""
    import hashlib
    import uuid

    from agents.snapshot import PinnedSkillFile
    from harness.runtime.sandbox.docker_backend import DockerExecBackend

    folder = SKILLS_DIR / "creating-pptx"
    files = []
    blobs = {}
    for path in sorted((folder / "scripts").rglob("*.py")):
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        blobs[digest] = content
        files.append(("creating-pptx", PinnedSkillFile(path=path.relative_to(folder).as_posix(), sha256=digest,
                                                       size=len(content))))
    backend = DockerExecBackend(image=IMAGE, workspace_root=str(tmp_path / "ws"), cpu=1.0, memory_mb=512,
                                exec_timeout_seconds=120, max_output_chars=4000, user="10001:10001")
    root = f"test-s063-{uuid.uuid4().hex[:12]}"
    try:
        container, _ = backend.prepare_container(root)
        assert backend.sync_skill_files(root, files, blobs.__getitem__) == [
            "/work/skills/creating-pptx/scripts/deck.py"]
        code = textwrap.dedent('''
            import sys
            sys.path.insert(0, "/work/skills/creating-pptx/scripts")
            from deck import Deck
            deck = Deck()
            deck.title_slide("Kiểm tra mount", "Spec 063")
            path = deck.save("Kiem-tra_mount_2026-10-01_2026-10-01.pptx")
            from pptx import Presentation
            print("SLIDES", len(Presentation(path).slides))
            try:
                open("/work/skills/creating-pptx/scripts/deck.py", "a").write("x")
                print("WRITABLE")
            except OSError:
                print("READONLY")
        ''')
        execution = backend.exec(root, "call-s063", code, container=container)
        output = execution.output_text()
        assert execution.ok, output
        assert "SLIDES 1" in output and "READONLY" in output
        produced = backend.harvest(root, skip_digests=set(), known=set(), max_bytes=10_000_000, limit=10)
        assert [item.name for item in produced] == ["Kiem-tra_mount_2026-10-01_2026-10-01.pptx"]
        assert produced[0].content[:4] == ZIP_MAGIC
    finally:
        backend.cleanup_containers([backend.container_name(root)])


DASHBOARD_DRIVER = '''
import json, sys
sys.path.insert(0, "/work/skills/building-dashboards/scripts")
import numpy as np
import pandas as pd
from build_dashboard import build

frame = pd.DataFrame({"tram": ["Trạm A", "Trạm B"], "cong_loi": [2, np.nan]})
spec = {
    "title": "Dashboard đội xe", "data_as_of": "2026-10-12T06:00:00+07:00",
    "kpis": [{"label": "Xe sẵn sàng", "value": np.int64(350), "note": "350/400 xe"}],
    "charts": [{"title": "Đáp ứng", "type": "line", "labels": ["Sáng", "Chiều"],
                "series": [{"name": "Đáp ứng", "values": [np.float64(96.1), np.float64("nan")]}]}],
    "tables": [{"title": "Trạm sạc", "columns": ["Trạm", {"label": "Cổng lỗi", "type": "number"}],
                "rows": frame.values.tolist()}],
    "sources": ["A03 — Chỉ số trạm sạc"],
}
path = build(spec)
try:
    build({**spec, "title": ""})
    rejected = False
except ValueError:
    rejected = True
html = open(path, encoding="utf-8").read()
start = html.index('id="cai-dashboard-data">') + len('id="cai-dashboard-data">')
data = json.loads(html[start:html.index("</script>", start)])
print("SUMMARY:" + json.dumps({"file": path.rsplit("/", 1)[-1], "kpi": data["kpis"][0]["value"],
                               "series": data["charts"][0]["series"][0]["values"], "rows": data["tables"][0]["rows"],
                               "rejected": rejected}, ensure_ascii=False))
'''


def test_building_dashboards_script(sandbox, tmp_path):
    """Spec 067 §2: skill building-dashboards — script chỉ thư viện chuẩn chạy trong image sandbox (python 3.12), đọc khung
    từ `assets/` mount chỉ đọc, nhận số kiểu numpy/pandas (NaN → null), ghi `/work/dashboard-doi-xe_<ngày>.html`."""
    summary = run_in_sandbox(tmp_path, "building-dashboards", DASHBOARD_DRIVER)
    assert summary == {"file": "dashboard-doi-xe_2026-10-12.html", "kpi": 350, "series": [96.1, None],
                       "rows": [["Trạm A", 2.0], ["Trạm B", None]], "rejected": True}
    html = (tmp_path / "work" / summary["file"]).read_text(encoding="utf-8")
    assert html.startswith("<!doctype html>") and html.count('id="cai-dashboard-data"') == 1


DASHBOARD_TAIL = '''
import glob as _glob
_files = sorted(_path.rsplit("/", 1)[-1] for _path in _glob.glob("/work/dashboard-doi-xe_*.html"))
_html = open("/work/" + _files[0], encoding="utf-8").read()
_start = _html.index('id="cai-dashboard-data">') + len('id="cai-dashboard-data">')
_data = json.loads(_html[_start:_html.index("</script>", _start)])
print("SUMMARY:" + json.dumps({"files": _files, "kpis": [_kpi["value"] for _kpi in _data["kpis"]],
                               "as_of": _data["data_as_of_text"]}, ensure_ascii=False))
'''


def test_building_dashboards_skill_code_reads_the_tool_file(sandbox, tmp_path):
    """Spec 067 §2 (sửa 13/10/2026): đúng khối code của SKILL.md (thay `<name>` bằng tên file kết quả `result: file` của
    fleet_get_dashboard) đọc nguyên văn spec của tool trong /work — không nhầm `.meta.json` đi kèm — và ghi dashboard
    theo ngày của snapshot."""
    from datetime import datetime, timedelta, timezone

    from tests.fleet_support import load_fleet_db_server

    server = load_fleet_db_server()
    vn = timezone(timedelta(hours=7))
    at = datetime(2026, 9, 29, 6, tzinfo=vn)
    values = {"so_xe_san_sang": 30, "so_xe_sua_chua": 6, "so_xe_cho_phu_tung": 2, "so_xe_bao_duong": 0,
              "so_xe_cho_sac": 3, "so_xe_khoa_phap_ly": 1, "ty_le_san_sang": 75.0, "ty_le_dap_ung_nhu_cau": 96.4}
    rows = [{"ts": moment, "pham_vi": level, "scope_id": scope, "kpi": kpi, "gia_tri": value}
            for moment in (at - timedelta(days=1), at) for level, scope in (("diem", "P1"), ("khu_vuc", "A"))
            for kpi, value in values.items()]
    spec, _, _ = server.dashboard_spec(server.snapshot_index(rows), at)
    name = "fleet-get-dashboard-1a2b3c4d.json"
    (block,) = python_blocks(SKILLS_DIR / "building-dashboards" / "SKILL.md")
    setup = (f"open('/work/{name}', 'w', encoding='utf-8').write({json.dumps(json.dumps(spec))})\n"
             f"open('/work/{name}.meta.json', 'w', encoding='utf-8').write('{{}}')\n")
    summary = run_in_sandbox(tmp_path, "building-dashboards", setup + block.replace("<name>", name) + DASHBOARD_TAIL)
    assert summary == {"files": ["dashboard-doi-xe_2026-09-29.html"], "kpis": [kpi["value"] for kpi in spec["kpis"]],
                       "as_of": "06:00 ngày 29/09/2026"}
