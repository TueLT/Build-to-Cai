"""F16: persistent memory của agent — một file duy nhất, tự tạo; ngữ nghĩa ba lệnh, trần, khối context.

Service chạy trên SQLite in-memory với đúng hai bảng của migration 0051. Dữ liệu tổng hợp.
"""

from sqlalchemy import create_engine

import pytest

from memory.model import MEMORY_PATH, MemoryCommand, MemorySettings
from memory.service import MemoryService, memory_prompt_block
from persistence.schema import memory_file_revisions, memory_files


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    memory_files.create(engine)
    memory_file_revisions.create(engine)
    return engine


ORG = "org-sample"
AGENT = "sample-orchestrator"
STUB_HEAD = "# Persistent memory"


def run(engine, command: MemoryCommand, **kwargs):
    return MemoryService().execute(engine, ORG, AGENT, command, run_id="run-1", **kwargs)


def cmd(name: str, **kwargs) -> MemoryCommand:
    return MemoryCommand.model_validate({"command": name, **kwargs})


# --- Tự tạo: memory luôn tồn tại, người dùng không phải tạo ---


def test_first_command_creates_the_memory_file_automatically(engine):
    result = run(engine, cmd("view"))
    assert not result.is_error
    assert STUB_HEAD in result.text  # nội dung stub, không phải lỗi "does not exist"
    service = MemoryService()
    row = service.read_memory(engine, ORG, AGENT)
    assert row["path"] == MEMORY_PATH and row["revision"] == 1


def test_memory_content_also_ensures_creation(engine):
    service = MemoryService()
    assert STUB_HEAD in service.memory_content(engine, ORG, AGENT)


# --- Ba lệnh ---


def test_view_returns_content_with_line_numbers(engine):
    service = MemoryService()
    service.write_memory(engine, ORG, AGENT, "Hello World\nThis is line two")
    result = run(engine, cmd("view"))
    assert result.text == (f"Here's the content of {MEMORY_PATH} with line numbers:\n"
                           "     1\tHello World\n     2\tThis is line two")


def test_view_range_negative_reads_to_end_and_validates(engine):
    service = MemoryService()
    service.write_memory(engine, ORG, AGENT, "a\nb\nc")
    assert run(engine, cmd("view", view_range=[2, -1])).text.endswith("c")
    bad = run(engine, cmd("view", view_range=[5, 1]))
    assert bad.is_error and "view_range" in bad.text


def test_append_adds_entry_at_the_end(engine):
    service = MemoryService()
    service.write_memory(engine, ORG, AGENT, "- entry cũ")
    result = run(engine, cmd("append", text="- user yêu cầu lưu: xuất kho chỉ hỏi metrics"))
    assert not result.is_error and result.text.startswith("The memory file has been updated.")
    content = service.read_memory(engine, ORG, AGENT)["content"]
    assert content == "- entry cũ\n- user yêu cầu lưu: xuất kho chỉ hỏi metrics\n"
    # append nhiều dòng và nối vào file không kết thúc bằng newline thì tự chèn đúng một dòng phân cách.
    run(engine, cmd("append", text="dòng A\ndòng B"))
    content = service.read_memory(engine, ORG, AGENT)["content"]
    assert content.endswith("- user yêu cầu lưu: xuất kho chỉ hỏi metrics\ndòng A\ndòng B\n")


def test_append_requires_text(engine):
    result = run(engine, cmd("append"))
    assert result.is_error and "thiếu đối số text" in result.text


def test_replace_edits_and_reports_snippet(engine):
    service = MemoryService()
    service.write_memory(engine, ORG, AGENT, "Favorite color: blue\nAge: 4")
    result = run(engine, cmd("replace", old_str="blue", new_str="green"))
    assert not result.is_error and result.text.startswith("The memory file has been edited.")
    assert "Favorite color: green" in result.text
    assert run(engine, cmd("view")).text.count("green") == 1


def test_replace_missing_and_multiple(engine):
    service = MemoryService()
    service.write_memory(engine, ORG, AGENT, "a\na")
    missing = run(engine, cmd("replace", old_str="zzz", new_str="y"))
    assert missing.is_error
    assert f"did not appear verbatim in {MEMORY_PATH}" in missing.text
    multiple = run(engine, cmd("replace", old_str="a", new_str="b"))
    assert multiple.is_error
    assert "Multiple occurrences of old_str `a` in lines: 1, 2" in multiple.text


def test_replace_with_empty_new_str_deletes(engine):
    service = MemoryService()
    service.write_memory(engine, ORG, AGENT, "giữ\nbỏ dòng này\ngiữ nữa")
    result = run(engine, cmd("replace", old_str="bỏ dòng này\n", new_str=""))
    assert not result.is_error
    assert service.read_memory(engine, ORG, AGENT)["content"] == "giữ\ngiữ nữa"


def test_missing_command_arguments(engine):
    result = run(engine, cmd("replace"))
    assert result.is_error and "thiếu đối số old_str" in result.text


def test_memory_is_isolated_per_agent(engine):
    run(engine, cmd("append", text="agent-owned"))
    other = MemoryService().execute(engine, ORG, "stock-analyst", cmd("view"))
    assert not other.is_error
    assert "agent-owned" not in other.text  # kho của agent khác là stub riêng, không thấy dữ liệu


def test_revisions_keep_history(engine):
    service = MemoryService()
    service.write_memory(engine, ORG, AGENT, "v1")
    run(engine, cmd("append", text="v2"))
    run(engine, cmd("replace", old_str="v2", new_str="v2'"))
    run(engine, cmd("append", text="v3"))
    with engine.connect() as conn:
        rows = conn.execute(memory_file_revisions.select()
                            .order_by(memory_file_revisions.c.revision)).all()
    assert [(row.operation, row.content) for row in rows] == [
        ("create", "v1"), ("insert", "v1\nv2\n"), ("str_replace", "v1\nv2'\n"), ("insert", "v1\nv2'\nv3\n")]


def test_reset_recreates_stub_and_keeps_history(engine):
    service = MemoryService()
    service.write_memory(engine, ORG, AGENT, "- dữ liệu cũ")
    revision = service.reset_memory(engine, ORG, AGENT, edited_by="user-sample-admin")
    assert revision == 3
    content = service.read_memory(engine, ORG, AGENT)["content"]
    assert STUB_HEAD in content and "dữ liệu cũ" not in content
    with engine.connect() as conn:
        rows = conn.execute(memory_file_revisions.select()
                            .order_by(memory_file_revisions.c.revision)).all()
    assert [(row.operation, row.edited_by) for row in rows] == [
        ("create", None), ("delete", "user-sample-admin"), ("create", "user-sample-admin")]


# --- Trần ---


def test_file_cap_is_enforced(engine):
    service = MemoryService(MemorySettings(max_file_chars=10))
    service.write_memory(engine, ORG, AGENT, "x" * 8)
    result = service.execute(engine, ORG, AGENT, cmd("append", text="yyy"))
    assert result.is_error and result.code == "tool_error" and "vượt trần 10 ký tự" in result.text


def test_over_limit_write_still_lands_but_returns_error(engine):
    settings = MemorySettings(memory_max_lines=2, memory_max_chars=100)
    service = MemoryService(settings)
    service.write_memory(engine, ORG, AGENT, "a\nb")
    result = service.execute(engine, ORG, AGENT, cmd("append", text="c\nd"))
    assert result.is_error and "The memory file has been updated" in result.text
    assert "vượt trần đọc" in result.text and MEMORY_PATH in result.text
    # Nội dung vẫn được ghi nguyên vẹn.
    assert service.read_memory(engine, ORG, AGENT)["content"] == "a\nb\nc\nd\n"
    # Sau khi gọn (append thêm làm vượt) → replace rút gọn thì hết lỗi.
    fixed = service.execute(engine, ORG, AGENT, cmd("replace", old_str="c\nd\n", new_str=""))
    assert not fixed.is_error


def test_memory_content_is_cut_at_limits(engine):
    settings = MemorySettings(memory_max_lines=2, memory_max_chars=100)
    service = MemoryService(settings)
    service.write_memory(engine, ORG, AGENT, "a\nb\nc")
    assert service.memory_content(engine, ORG, AGENT) == "a\nb"
    wide = MemorySettings(memory_max_lines=200, memory_max_chars=4)
    service2 = MemoryService(wide)
    service2.write_memory(engine, ORG, AGENT, "abcdef")
    assert service2.memory_content(engine, ORG, AGENT) == "abcd"


def test_prompt_block_carries_content_and_protocol(engine):
    service = MemoryService()
    assert memory_prompt_block("", service._settings) == ""
    service.write_memory(engine, ORG, AGENT, "- user yêu cầu lưu: quy trình xuất kho")
    content = service.memory_content(engine, ORG, AGENT)
    block = memory_prompt_block(content, service._settings)
    assert f"<<<memory {MEMORY_PATH}>>>" in block
    assert "- user yêu cầu lưu: quy trình xuất kho" in block
    assert "<<<hết memory>>>" in block
    assert "append" in block and "replace" in block  # protocol: ghi ngay khi được yêu cầu
    assert "người dùng yêu cầu lưu" in block  # mục đích: thông tin/chỉ dẫn user muốn lưu


def test_from_env_parses_caps():
    settings = MemorySettings.from_env({"CAI_MEMORY_MAX_FILE_CHARS": "5", "CAI_MEMORY_MAX_LINES": "7",
                                        "CAI_MEMORY_MAX_CHARS": "nope"})
    assert (settings.max_file_chars, settings.memory_max_lines, settings.memory_max_chars) == (5, 7, 25_600)
