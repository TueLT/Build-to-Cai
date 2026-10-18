"""Script của skill văn phòng Template Green SM: `creating-docx`, `creating-pptx`, `filling-document-templates`.

Nạp thẳng từ thư mục Template bằng importlib (không cần docker): khổ giấy và lề mặc định, tên file có/không ngày, nhãn
trạng thái tùy ý, định dạng số/ngày theo locale. Skip khi backend venv thiếu python-docx / python-pptx / openpyxl (các
thư viện này nằm trong image sandbox; chạy thật trong sandbox xem `tests/integration/test_office_skills_sandbox.py`).
"""

from __future__ import annotations

import importlib.util
from datetime import date, datetime
from pathlib import Path

import pytest

SKILLS_DIR = Path(__file__).resolve().parents[3] / "templates" / "green_sm_fleet" / "skills"


def _load(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, SKILLS_DIR / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def docx_helpers():
    pytest.importorskip("docx")
    return _load("office_docx_helpers", "creating-docx/scripts/docx_helpers.py")


@pytest.fixture(scope="module")
def deck_module():
    pytest.importorskip("pptx")
    return _load("office_deck", "creating-pptx/scripts/deck.py")


@pytest.fixture(scope="module")
def fill_template():
    pytest.importorskip("docx")
    pytest.importorskip("openpyxl")
    return _load("office_fill_template", "filling-document-templates/scripts/fill_template.py")


# ---- creating-docx ------------------------------------------------------------------------------------------------

def test_new_document_is_a4_portrait_with_2cm_margins(docx_helpers):
    section = docx_helpers.new_document("Báo cáo tuần").sections[0]
    assert section.page_width.cm == pytest.approx(21.0, abs=0.01)
    assert section.page_height.cm == pytest.approx(29.7, abs=0.01)
    for margin in (section.left_margin, section.right_margin, section.top_margin, section.bottom_margin):
        assert margin.cm == pytest.approx(2.0, abs=0.01)


def test_new_document_paper_and_margin_are_parameters(docx_helpers):
    section = docx_helpers.new_document(paper="Letter", margin_cm=1.5).sections[0]
    assert section.page_width.cm == pytest.approx(21.59, abs=0.01)
    assert section.page_height.cm == pytest.approx(27.94, abs=0.01)
    assert section.left_margin.cm == pytest.approx(1.5, abs=0.01)
    with pytest.raises(ValueError):
        docx_helpers.new_document(paper="B7")


def test_docx_file_name_with_and_without_dates(docx_helpers):
    assert docx_helpers.file_name("Báo cáo", "Khu vực 1", "2026-01-05", "2026-01-11") == (
        "Bao-cao_khu-vuc-1_2026-01-05_2026-01-11.docx")
    assert docx_helpers.file_name("Báo cáo", "Khu vực 1") == "Bao-cao_khu-vuc-1.docx"
    assert docx_helpers.file_name("Báo cáo", "Khu vực 1", ext="xlsx") == "Bao-cao_khu-vuc-1.xlsx"
    with pytest.raises(ValueError):
        docx_helpers.file_name("Báo cáo", "Khu vực 1", "2026-01-05")  # chỉ một đầu ngày
    with pytest.raises(ValueError):
        docx_helpers.file_name("Báo cáo", "Khu vực 1", "05/01/2026", "11/01/2026")


def _status_text(doc) -> str:
    return next(p.text for p in reversed(doc.paragraphs) if p.text.startswith("Trạng thái"))


def test_sources_section_accepts_any_non_empty_status(docx_helpers):
    doc = docx_helpers.new_document()
    docx_helpers.add_sources_section(doc, data_as_of="x", sources=["y"], unverified=["z"], status="Chờ duyệt")
    assert _status_text(doc) == "Trạng thái: Chờ duyệt"
    default = docx_helpers.new_document()
    docx_helpers.add_sources_section(default, data_as_of="x", sources=["y"])
    assert _status_text(default) == "Trạng thái: Dự thảo"
    assert [p.text for p in default.paragraphs if p.style.name == "Heading 1"] == ["Nguồn và giả định"]
    titled = docx_helpers.new_document()
    docx_helpers.add_sources_section(titled, data_as_of="x", sources=["y"], title="Sources")
    assert [p.text for p in titled.paragraphs if p.style.name == "Heading 1"] == ["Sources"]


def test_sources_section_still_guards_empty_status_confirmed_with_unverified_and_no_sources(docx_helpers):
    doc = docx_helpers.new_document()
    with pytest.raises(ValueError):
        docx_helpers.add_sources_section(doc, data_as_of="x", sources=["y"], status="  ")
    with pytest.raises(ValueError):
        docx_helpers.add_sources_section(doc, data_as_of="x", sources=["y"], unverified=["z"], status="Đã xác nhận")
    with pytest.raises(ValueError):
        docx_helpers.add_sources_section(doc, data_as_of="x", sources=[])


def test_format_number_default_and_locale(docx_helpers):
    assert docx_helpers.format_number(1234.5) == "1.234,5"  # mặc định giữ kiểu Việt Nam
    assert docx_helpers.format_number(1234567) == "1.234.567"
    assert docx_helpers.format_number(1234.5, locale="en") == "1,234.5"
    assert docx_helpers.format_number(1234.5, 2, locale={"thousands": " ", "decimal": ","}) == "1 234,50"
    assert docx_helpers.format_number(1234.5, thousands="'", decimal=".") == "1'234.5"  # tham số cũ vẫn dùng được
    with pytest.raises(ValueError):
        docx_helpers.format_number(1, locale="xx")


def test_format_date_locale(docx_helpers):
    assert docx_helpers.format_date(date(2026, 1, 5)) == "05/01/2026"
    assert docx_helpers.format_date(datetime(2026, 1, 5, 6, 10)) == "06:10 05/01/2026"
    assert docx_helpers.format_date(date(2026, 1, 5), "en") == "01/05/2026"


def test_add_table_passes_locale_to_cells(docx_helpers):
    rows = [["A-01", date(2026, 1, 5), 1182.5]]
    vi = docx_helpers.add_table(docx_helpers.new_document(), ["Mã", "Ngày", "Số lượng"], rows)
    en = docx_helpers.add_table(docx_helpers.new_document(), ["Code", "Date", "Qty"], rows, locale="en")
    assert [c.text for c in vi.rows[1].cells] == ["A-01", "05/01/2026", "1.182,5"]
    assert [c.text for c in en.rows[1].cells] == ["A-01", "01/05/2026", "1,182.5"]


# ---- creating-pptx ------------------------------------------------------------------------------------------------

def test_deck_file_name_with_and_without_dates(deck_module):
    assert deck_module.file_name("Trình bày", "Khu vực 1", "2026-01-05", "2026-01-11") == (
        "Trinh-bay_khu-vuc-1_2026-01-05_2026-01-11.pptx")
    assert deck_module.file_name("Trình bày", "Khu vực 1") == "Trinh-bay_khu-vuc-1.pptx"
    with pytest.raises(ValueError):
        deck_module.file_name("Trình bày", "Khu vực 1", end="2026-01-11")


def test_deck_sources_slide_accepts_any_status_and_title(deck_module):
    deck = deck_module.Deck()
    slide = deck.sources_slide(data_as_of="x", sources=["y"], unverified=["z"], status="Chờ duyệt", title="Sources")
    assert slide.shapes.title.text == "Sources"
    assert "Trạng thái: Chờ duyệt" in slide.shapes[1].text_frame.text
    default = deck.sources_slide(data_as_of="x", sources=["y"])
    assert default.shapes.title.text == "Nguồn và giả định"
    assert "Trạng thái: Dự thảo" in default.shapes[1].text_frame.text
    with pytest.raises(ValueError):
        deck.sources_slide(data_as_of="x", sources=["y"], status="")
    with pytest.raises(ValueError):
        deck.sources_slide(data_as_of="x", sources=["y"], unverified=["z"], status="Đã xác nhận")


def test_deck_table_uses_locale(deck_module):
    rows = [["A-01", date(2026, 1, 5), 1182.5]]
    header = ["Mã", "Ngày", "Số lượng"]
    vi = deck_module.Deck().table_slide("T", header, rows)
    en = deck_module.Deck(locale="en").table_slide("T", header, rows)

    def cells(slide):
        table = next(s for s in slide.shapes if s.has_table).table
        return [table.cell(1, c).text for c in range(3)]

    assert cells(vi) == ["A-01", "05/01/2026", "1.182,5"]
    assert cells(en) == ["A-01", "01/05/2026", "1,182.5"]


def test_deck_font_and_accent_stay_parameters(deck_module):
    deck = deck_module.Deck(font="Arial", accent="C00000")
    assert deck.font == "Arial" and str(deck.accent) == "C00000"


# ---- filling-document-templates -----------------------------------------------------------------------------------

def test_fill_docx_formats_dates_by_locale(fill_template, tmp_path):
    from docx import Document

    template = tmp_path / "mau.docx"
    doc = Document()
    doc.add_paragraph("Ngày: {{ngay}} lúc {{gio}}")
    doc.save(template)
    values = {"ngay": date(2026, 1, 5), "gio": datetime(2026, 1, 5, 6, 10)}
    fill_template.fill_docx(str(template), str(tmp_path / "vi.docx"), values)
    fill_template.fill_docx(str(template), str(tmp_path / "en.docx"), values, locale="en")
    assert Document(tmp_path / "vi.docx").paragraphs[0].text == "Ngày: 05/01/2026 lúc 06:10 05/01/2026"
    assert Document(tmp_path / "en.docx").paragraphs[0].text == "Ngày: 01/05/2026 lúc 01/05/2026 06:10"


def test_fill_xlsx_date_cell_format_follows_locale(fill_template, tmp_path):
    from openpyxl import Workbook, load_workbook

    template = tmp_path / "mau.xlsx"
    wb = Workbook()
    wb.active["A1"] = "{{ngay}}"
    wb.save(template)
    fill_template.fill_xlsx(str(template), str(tmp_path / "vi.xlsx"), {"ngay": date(2026, 1, 5)})
    fill_template.fill_xlsx(str(template), str(tmp_path / "en.xlsx"), {"ngay": date(2026, 1, 5)}, locale="en")
    assert load_workbook(tmp_path / "vi.xlsx").active["A1"].number_format == "dd/mm/yyyy"
    assert load_workbook(tmp_path / "en.xlsx").active["A1"].number_format == "mm/dd/yyyy"
