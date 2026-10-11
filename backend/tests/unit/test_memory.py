"""F16: persistent memory của agent — ngữ nghĩa sáu lệnh, quy tắc path, trần, chỉ mục.

Service chạy trên SQLite in-memory với đúng hai bảng của migration 0051. Chuỗi kỳ vọng bám tham chiếu
"Memory tool" của Anthropic (view/create/str_replace/insert/delete/rename). Dữ liệu tổng hợp.
"""

from sqlalchemy import create_engine

import pytest

from memory.model import (
    INDEX_PATH, MEMORY_ROOT, USER_INDEX_PATH, MemoryCommand, MemorySettings, normalize_memory_path,
)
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


def run(engine, command: MemoryCommand, **kwargs):
    return MemoryService().execute(engine, ORG, AGENT, command, run_id="run-1", **kwargs)


def cmd(name: str, **kwargs) -> MemoryCommand:
    return MemoryCommand.model_validate({"command": name, **kwargs})


# --- Path ---


@pytest.mark.parametrize("raw", [
    "/memories", "/memories/MEMORY.md", "/memories/feedback/testing.md", "/memories/a_b/c-d.md",
])
def test_normalize_accepts_paths_inside_root(raw):
    assert normalize_memory_path(raw) == raw


@pytest.mark.parametrize("raw", [
    "", "/memories/../secrets.env", "/memories/a/../../b", "/etc/passwd", "memories/notes.md",
    "/memories//x", "/memories/x/", "/memories/.hidden", "/memories/%2e%2e/x", "/memories/a\\b",
    "/memories/x@1", "/memories/" + "a" * 600,
])
def test_normalize_rejects_bad_paths(raw):
    with pytest.raises(ValueError):
        normalize_memory_path(raw)


# --- Sáu lệnh, chuỗi trả về tham chiếu ---


def test_view_empty_root_lists_the_root_itself(engine):
    result = run(engine, cmd("view", path=MEMORY_ROOT))
    assert not result.is_error
    assert result.text.startswith("Here're the files and directories up to 2 levels deep in /memories")
    assert "\t/memories" in result.text


def test_create_then_view_file_with_line_numbers(engine):
    assert run(engine, cmd("create", path="/memories/shared/notes.md", file_text="Hello World\nThis is line two")
               ).text == "File created successfully at: /memories/shared/notes.md"
    result = run(engine, cmd("view", path="/memories/shared/notes.md"))
    assert result.text == ("Here's the content of /memories/shared/notes.md with line numbers:\n"
                           "     1\tHello World\n     2\tThis is line two")


def test_create_existing_file_is_an_error(engine):
    run(engine, cmd("create", path="/memories/shared/notes.md", file_text="x"))
    result = run(engine, cmd("create", path="/memories/shared/notes.md", file_text="y"))
    assert result.is_error and result.text == "Error: File /memories/shared/notes.md already exists"


def test_str_replace_edits_and_reports_snippet(engine):
    run(engine, cmd("create", path="/memories/shared/prefs.md", file_text="Favorite color: blue\nAge: 4"))
    result = run(engine, cmd("str_replace", path="/memories/shared/prefs.md", old_str="blue", new_str="green"))
    assert not result.is_error and result.text.startswith("The memory file has been edited.")
    assert "Favorite color: green" in result.text
    assert run(engine, cmd("view", path="/memories/shared/prefs.md")).text.count("green") == 1


def test_str_replace_missing_and_multiple(engine):
    run(engine, cmd("create", path="/memories/shared/prefs.md", file_text="a\na"))
    missing = run(engine, cmd("str_replace", path="/memories/shared/prefs.md", old_str="zzz", new_str="y"))
    assert missing.is_error
    assert "did not appear verbatim in /memories/shared/prefs.md" in missing.text
    multiple = run(engine, cmd("str_replace", path="/memories/shared/prefs.md", old_str="a", new_str="b"))
    assert multiple.is_error
    assert "Multiple occurrences of old_str `a` in lines: 1, 2" in multiple.text


def test_insert_inserts_after_line_and_validates_range(engine):
    run(engine, cmd("create", path="/memories/shared/todo.md", file_text="one\ntwo"))
    assert run(engine, cmd("insert", path="/memories/shared/todo.md", insert_line=1, insert_text="one-and-half")
               ).text == "The file /memories/shared/todo.md has been edited."
    assert run(engine, cmd("view", path="/memories/shared/todo.md", view_range=[2, 2])).text.endswith("one-and-half")
    bad = run(engine, cmd("insert", path="/memories/shared/todo.md", insert_line=99, insert_text="x"))
    assert bad.is_error and "It should be within the range of lines of the file: [0, 3]" in bad.text


def test_view_range_negative_reads_to_end_and_validates(engine):
    run(engine, cmd("create", path="/memories/shared/todo.md", file_text="a\nb\nc"))
    assert run(engine, cmd("view", path="/memories/shared/todo.md", view_range=[2, -1])).text.endswith("c")
    bad = run(engine, cmd("view", path="/memories/shared/todo.md", view_range=[5, 1]))
    assert bad.is_error and "view_range" in bad.text


def test_delete_file_and_directory(engine):
    run(engine, cmd("create", path="/memories/shared/topics/a.md", file_text="a"))
    run(engine, cmd("create", path="/memories/shared/topics/b.md", file_text="b"))
    assert run(engine, cmd("delete", path="/memories/shared/topics")).text == "Successfully deleted /memories/shared/topics"
    assert run(engine, cmd("view", path="/memories/shared/topics/a.md")).is_error
    assert run(engine, cmd("delete", path="/memories/shared/topics/a.md")).is_error


def test_delete_root_is_rejected(engine):
    result = run(engine, cmd("delete", path=MEMORY_ROOT))
    assert result.is_error and "thư mục gốc" in result.text


def test_rename_file_and_directory_and_destination_exists(engine):
    run(engine, cmd("create", path="/memories/shared/draft.md", file_text="x"))
    assert run(engine, cmd("rename", old_path="/memories/shared/draft.md", new_path="/memories/shared/final.md")
               ).text == "Successfully renamed /memories/shared/draft.md to /memories/shared/final.md"
    assert run(engine, cmd("view", path="/memories/shared/draft.md")).is_error
    clash = run(engine, cmd("rename", old_path="/memories/shared/final.md", new_path="/memories/shared/final.md"))
    assert clash.is_error and "already exists" in clash.text
    run(engine, cmd("create", path="/memories/shared/dir/one.md", file_text="1"))
    moved = run(engine, cmd("rename", old_path="/memories/shared/dir", new_path="/memories/shared/dir2"))
    assert not moved.is_error
    assert not run(engine, cmd("view", path="/memories/shared/dir2/one.md")).is_error
    root = run(engine, cmd("rename", old_path=MEMORY_ROOT, new_path="/memories/shared/other"))
    assert root.is_error and "thư mục gốc" in root.text


def test_view_directory_lists_two_levels_with_sizes(engine):
    run(engine, cmd("create", path="/memories/shared/MEMORY.md", file_text="- index"))
    run(engine, cmd("create", path="/memories/shared/topics/a.md", file_text="aaa"))
    run(engine, cmd("create", path="/memories/shared/topics/deep/long.md", file_text="l" * 2048))
    result = run(engine, cmd("view", path=MEMORY_ROOT))
    assert "7B\t/memories/shared/MEMORY.md" in result.text
    assert "2.0K\t/memories/shared/topics" in result.text  # nhánh sâu hơn 2 tầng gộp vào thư mục tầng 1
    assert "/memories/shared/topics/a.md" in result.text
    assert "/memories/shared/topics/deep/long.md" not in result.text  # sâu hơn 2 tầng chỉ hiện qua thư mục


def test_missing_path_messages(engine):
    missing = run(engine, cmd("view", path="/memories/shared/nope.md"))
    assert missing.is_error
    assert missing.text == "The path /memories/shared/nope.md does not exist. Please provide a valid path."
    insert = run(engine, cmd("insert", path="/memories/shared/nope.md", insert_line=0, insert_text="x"))
    assert insert.text == "Error: The path /memories/shared/nope.md does not exist"
    replace = run(engine, cmd("str_replace", path="/memories/shared/nope.md", old_str="a", new_str="b"))
    assert replace.text == "Error: The path /memories/shared/nope.md does not exist. Please provide a valid path."
    rename = run(engine, cmd("rename", old_path="/memories/shared/nope.md", new_path="/memories/shared/x.md"))
    assert rename.text == "Error: The path /memories/shared/nope.md does not exist"


def test_missing_command_arguments(engine):
    result = run(engine, cmd("create", path="/memories/shared/x.md"))
    assert result.is_error and "thiếu đối số file_text" in result.text


def test_memory_is_isolated_per_agent(engine):
    run(engine, cmd("create", path="/memories/shared/notes.md", file_text="agent-owned"))
    other = MemoryService().execute(engine, ORG, "stock-analyst", cmd("view", path="/memories/shared/notes.md"))
    assert other.is_error  # kho của agent khác không nhìn thấy


def test_revisions_keep_history(engine):
    run(engine, cmd("create", path="/memories/shared/notes.md", file_text="v1"))
    run(engine, cmd("str_replace", path="/memories/shared/notes.md", old_str="v1", new_str="v2"))
    run(engine, cmd("delete", path="/memories/shared/notes.md"))
    with engine.connect() as conn:
        rows = conn.execute(memory_file_revisions.select()
                            .order_by(memory_file_revisions.c.revision)).all()
    assert [(row.operation, row.content) for row in rows] == [("create", "v1"), ("str_replace", "v2"),
                                                              ("delete", None)]


# --- Trần ---


def test_file_cap_is_enforced(engine):
    service = MemoryService(MemorySettings(max_file_chars=10, max_total_chars=100))
    result = service.execute(engine, ORG, AGENT, cmd("create", path="/memories/shared/big.md", file_text="x" * 11))
    assert result.is_error and result.code == "tool_error" and "vượt trần 10 ký tự" in result.text


def test_total_cap_is_enforced(engine):
    service = MemoryService(MemorySettings(max_file_chars=10, max_total_chars=15))
    assert not service.execute(engine, ORG, AGENT, cmd("create", path="/memories/shared/a.md", file_text="x" * 10)).is_error
    result = service.execute(engine, ORG, AGENT, cmd("create", path="/memories/shared/b.md", file_text="x" * 10))
    assert result.is_error and "vượt trần 15 ký tự" in result.text


def test_index_over_limit_write_still_lands_but_returns_error(engine):
    settings = MemorySettings(index_max_lines=2, index_max_chars=100)
    service = MemoryService(settings)
    result = service.execute(engine, ORG, AGENT, cmd("create", path=INDEX_PATH, file_text="a\nb\nc\nd"))
    assert result.is_error and "File created successfully" in result.text
    assert "Viết lại chỉ mục" in result.text and "MEMORY.md" in result.text
    # Nội dung vẫn được ghi nguyên vẹn.
    assert service.read_file(engine, ORG, AGENT, INDEX_PATH)["content"] == "a\nb\nc\nd"
    # Sửa cho gọn thì hết lỗi: còn đúng 2 dòng.
    fixed = service.execute(engine, ORG, AGENT, cmd("str_replace", path=INDEX_PATH, old_str="b\nc\nd", new_str="b"))
    assert not fixed.is_error


def test_index_content_is_cut_at_limits(engine):
    settings = MemorySettings(index_max_lines=2, index_max_chars=100)
    service = MemoryService(settings)
    service.execute(engine, ORG, AGENT, cmd("create", path=INDEX_PATH, file_text="a\nb\nc"))
    assert service.index_content(engine, ORG, AGENT) == "a\nb"
    service.execute(engine, ORG, AGENT, cmd("delete", path=INDEX_PATH))
    wide = MemorySettings(index_max_lines=200, index_max_chars=4)
    service2 = MemoryService(wide)
    service2.execute(engine, ORG, AGENT, cmd("create", path=INDEX_PATH, file_text="abcdef"))
    assert service2.index_content(engine, ORG, AGENT) == "abcd"


def test_prompt_block_carries_both_indexes_and_a_neutral_line(engine):
    """Spec 063 §3 (C6): khối memory chỉ còn dòng trung tính + chỉ mục hai kho + trần; khi nào ghi nằm ở skill Template."""
    service = MemoryService()
    empty = memory_prompt_block("", service._settings)
    assert "/memories/shared/" in empty and "/memories/user/" in empty and "(trống)" in empty
    service.execute(engine, ORG, AGENT, cmd("create", path=INDEX_PATH, file_text="- đã học: quy trình xuất kho"))
    service.execute(engine, ORG, AGENT, cmd("create", path=USER_INDEX_PATH, file_text="- thích bảng"),
                    principal_id="user-a")
    index = service.index_content(engine, ORG, AGENT)
    user_index = service.index_content(engine, ORG, AGENT, "user-a")
    block = memory_prompt_block(index, service._settings, user_index)
    assert "<<<memory index /memories/shared/MEMORY.md>>>" in block
    assert "- đã học: quy trình xuất kho" in block and "- thích bảng" in block
    assert "<<<hết memory index>>>" in block
    assert "remembering" in block
    # Không còn quy tắc "ghi tiến độ… cái không ghi là mất" trong core.
    assert "tiến độ" not in block and "bị reset" not in block


# --- Spec 063 §3 (C6): kho riêng của requester ---


def test_user_store_is_isolated_per_principal(engine):
    service = MemoryService()
    path = "/memories/user/so-thich.md"
    assert not service.execute(engine, ORG, AGENT, cmd("create", path=path, file_text="luôn gửi dạng bảng"),
                               principal_id="user-a").is_error
    # Người khác cùng agent: không thấy, không sửa được file của A (kho riêng của B là kho khác).
    other = service.execute(engine, ORG, AGENT, cmd("view", path=path), principal_id="user-b")
    assert other.is_error and "does not exist" in other.text
    assert service.execute(engine, ORG, AGENT, cmd("str_replace", path=path, old_str="bảng", new_str="chữ"),
                           principal_id="user-b").is_error
    root_b = service.execute(engine, ORG, AGENT, cmd("view", path=MEMORY_ROOT), principal_id="user-b")
    assert "so-thich.md" not in root_b.text
    root_a = service.execute(engine, ORG, AGENT, cmd("view", path=MEMORY_ROOT), principal_id="user-a")
    assert "/memories/user/so-thich.md" in root_a.text
    # Không có requester (vd đọc kho chung từ API không principal): kho riêng không dùng được.
    assert service.execute(engine, ORG, AGENT, cmd("view", path=path)).is_error
    assert service.read_file(engine, ORG, AGENT, path, principal_id="user-b") is None
    assert service.read_file(engine, ORG, AGENT, path, principal_id="user-a")["content"] == "luôn gửi dạng bảng"
    assert service.list_files(engine, ORG, AGENT) == []  # kho chung không lẫn file riêng


def test_paths_outside_the_two_stores_and_cross_store_rename_are_rejected(engine):
    service = MemoryService()
    bad = service.execute(engine, ORG, AGENT, cmd("create", path="/memories/notes.md", file_text="x"))
    assert bad.is_error and "/memories/shared/" in bad.text
    service.execute(engine, ORG, AGENT, cmd("create", path="/memories/shared/a.md", file_text="x"), principal_id="u")
    moved = service.execute(engine, ORG, AGENT, cmd("rename", old_path="/memories/shared/a.md",
                                                    new_path="/memories/user/a.md"), principal_id="u")
    assert moved.is_error and "không chuyển file" in moved.text
    for root in ("/memories/shared", "/memories/user"):
        assert service.execute(engine, ORG, AGENT, cmd("delete", path=root), principal_id="u").is_error


def test_from_env_parses_caps():
    settings = MemorySettings.from_env({"CAI_MEMORY_MAX_FILE_CHARS": "5", "CAI_MEMORY_INDEX_MAX_LINES": "7",
                                        "CAI_MEMORY_INDEX_MAX_CHARS": "nope"})
    assert (settings.max_file_chars, settings.index_max_lines, settings.index_max_chars) == (5, 7, 25_600)
