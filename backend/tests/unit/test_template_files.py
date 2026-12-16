"""Template dạng cây file của trợ lý quản trị (Spec 090 §1, §3, §4): cây = đúng file `template:export` + `people.yaml`,
edit thay đoạn / tạo / xóa trên text, dựng lại bằng model từng file của loader. Không cần DB."""

from pathlib import Path

import pytest

from task_services.template_files import (
    PEOPLE_FILE, FileEditError, apply_edits, file_tree, is_editable, people_text, rebuild,
)
from template.loader import TemplateDefinition, export_definition_dir, load_definition_dir
from tests.template_fixtures import FIXTURE_TEMPLATES

SAMPLE = FIXTURE_TEMPLATES / "_sample"
ANALYST = "agents/stock-analyst.yaml"
SKILL = "skills/stock-review/SKILL.md"
ORG = "org-sample"
PEOPLE = {"people": [{"principal_id": "user-a", "display_name": "A", "org_id": ORG, "role_ids": ["ops-manager"],
                      "reports_to": None, "availability": "available"}],
          "supervisors": [{"org_id": ORG, "agent": "stock-analyst", "principal_id": "user-a"}]}


@pytest.fixture(scope="module")
def definition():
    return load_definition_dir(SAMPLE)


@pytest.fixture()
def tree(definition):
    return file_tree(definition, PEOPLE)


def _code(edits, tree) -> str:
    with pytest.raises(FileEditError) as exc:
        apply_edits(tree, edits)
    return exc.value.code


def test_tree_is_exactly_the_export_plus_people(definition, tree, tmp_path: Path):
    export_definition_dir(definition, tmp_path)
    exported = {path.relative_to(tmp_path).as_posix(): path.read_text(encoding="utf-8")
                for path in tmp_path.rglob("*") if path.is_file()}
    texts = {path: item.text for path, item in tree.items() if path != PEOPLE_FILE}
    assert texts == exported
    assert tree[PEOPLE_FILE].text == people_text(PEOPLE) and tree[PEOPLE_FILE].editable
    assert "reports_to" not in tree[PEOPLE_FILE].text  # trường null bỏ đi cho gọn
    assert tree[ANALYST].editable and tree[ANALYST].hint == "Phân tích số liệu kho"
    assert all(not item.editable for path, item in tree.items() if path.startswith("fixtures/"))
    assert "org:self" in tree["roles.yaml"].text and "org:org-sample" not in tree["roles.yaml"].text
    assert not is_editable("skills/stock-review/scripts/run.py") and not is_editable("eval/cases.yaml")


def test_str_replace_create_and_delete_apply_in_order(tree):
    files, changed = apply_edits(tree, [
        {"path": ANALYST, "old_str": "không tự tính nhẩm hay đoán.", "new_str": "không tự tính nhẩm hay đoán. Câu mới."},
        {"path": ANALYST, "old_str": "Câu mới.", "new_str": "Câu mới, sửa lại."},  # thấy edit trước của cùng lời gọi
        {"path": "skills/kho-moi/SKILL.md", "create": "---\nskill_id: kho-moi\nname: Kho mới\ndescription: x\n---\nThân\n"},
        {"path": SKILL, "delete": True},
    ])
    assert "Câu mới, sửa lại." in files[ANALYST]
    assert SKILL not in files and "skills/kho-moi/SKILL.md" in files
    assert changed == [ANALYST, "skills/kho-moi/SKILL.md", SKILL]
    # Edit không đổi gì thì không có file đổi.
    assert apply_edits(tree, [{"path": ANALYST, "old_str": "model_ref: model-specialist",
                               "new_str": "model_ref: model-specialist"}])[1] == []


@pytest.mark.parametrize("edits,code", [
    ([{"path": ANALYST, "old_str": "không có đoạn này", "new_str": "x"}], "old_str_not_found"),
    ([{"path": ANALYST, "old_str": "metrics_query", "new_str": "x"}], "old_str_not_unique"),
    ([{"path": "agents/khong-co.yaml", "old_str": "a", "new_str": "b"}], "path_not_found"),
    ([{"path": ANALYST, "create": "member_id: stock-analyst\n"}], "path_exists"),
    ([{"path": "fixtures/stock-policy.md", "old_str": "a", "new_str": "b"}], "path_not_editable"),
    ([{"path": "../secrets.yaml", "create": "x"}], "path_not_editable"),
    ([{"path": "notes/x.md", "create": "x"}], "path_not_editable"),
    ([{"path": ANALYST, "delete": True}], "agent_delete_blocked"),
    ([{"path": "roles.yaml", "delete": True}], "file_delete_blocked"),
    ([{"path": ANALYST, "old_str": "a", "new_str": "b", "delete": True}], "invalid_edit"),
    ([{"path": ANALYST, "old_str": "", "new_str": "b"}], "invalid_edit"),
    ([{"path": ANALYST, "old_str": "model_ref: model-specialist"}], "invalid_edit"),
])
def test_edit_errors_have_codes(tree, edits, code):
    assert _code(edits, tree) == code


def _rebuild(definition, tree, edits):
    files, changed = apply_edits(tree, edits)
    return rebuild(definition, files, changed, ORG, {})


def test_rebuild_renders_for_the_org_with_new_agent_and_without_deleted_skill(definition, tree):
    template, people = _rebuild(definition, tree, [
        {"path": ANALYST, "old_str": "Chỉ báo con số", "new_str": "Luôn báo con số"},
        {"path": "agents/kho-bot.yaml", "create": (
            "member_id: kho-bot\ndisplay_name: Trợ lý kho\nposition: Trợ lý\nsupervisor_role: ops-manager\n"
            "reports_to: sample-orchestrator\ninstructions: Trả lời về kho.\n")},
        {"path": SKILL, "delete": True},
        {"path": ANALYST, "old_str": "skills:\n- stock-review\n", "new_str": "skills: []\n"},
    ])
    agents = {agent.member_id: agent for agent in template.agents}
    assert template.org_id == ORG and "Luôn báo con số" in agents["stock-analyst"].instructions
    assert list(agents)[-1] == "kho-bot" and agents["kho-bot"].display_name == "Trợ lý kho"
    assert "stock-review" not in {skill.skill_id for skill in template.skills}
    assert people is None  # people.yaml không đổi
    assert "org:org-sample" in {p.resource for role in template.roles for p in role.permissions}


def test_rebuild_returns_people_and_reports_file_errors(definition, tree):
    _, people = _rebuild(definition, tree, [{"path": PEOPLE_FILE, "old_str": "display_name: A", "new_str": "display_name: B"}])
    assert people["people"][0]["display_name"] == "B"
    for edits, code in (
        ([{"path": "template.yaml", "old_str": "template_id: _sample", "new_str": "template_id: khac"}],
         "template_file_locked"),
        ([{"path": "roles.yaml", "old_str": "roles:", "new_str": "roles: ["}], "invalid_yaml"),
        ([{"path": ANALYST, "old_str": "member_id: stock-analyst", "new_str": "member_id: doi-ten"}],
         "invalid_configuration"),
        ([{"path": ANALYST, "old_str": "position:", "new_str": "khong_co_truong: 1\nposition:"}], "invalid_configuration"),
    ):
        with pytest.raises(FileEditError) as exc:
            _rebuild(definition, tree, edits)
        assert exc.value.code == code, edits


def test_slots_stay_refs_in_files_and_render_with_the_org_values(tmp_path: Path):
    """Spec 090 §1, §4: file ghi `slot:NAME` như export; dựng lại cho org bằng giá trị slot của org (như seed)."""
    from tests.unit.test_template_definitions import with_slots

    definition = load_definition_dir(with_slots(tmp_path, ["slot:kho"], kho={"type": "drive_folder"}))
    tree = file_tree(definition, PEOPLE)
    assert "- slot:kho" in tree[ANALYST].text
    files, changed = apply_edits(tree, [{"path": ANALYST, "old_str": "Chỉ báo con số", "new_str": "Luôn báo con số"}])
    template, _ = rebuild(definition, files, changed, ORG, {"kho": "folderA"})
    analyst = next(agent for agent in template.agents if agent.member_id == "stock-analyst")
    assert list(analyst.connector_scopes["google-workspace"].read) == ["folderA"]
    assert "Luôn báo con số" in analyst.instructions
    with pytest.raises(FileEditError, match="slot 'khac' chưa khai"):
        files, changed = apply_edits(tree, [{"path": ANALYST, "old_str": "- slot:kho", "new_str": "- slot:khac"}])
        rebuild(definition, files, changed, ORG, {"kho": "folderA"})


def test_diff_card_has_only_the_edited_file_when_slots_come_back_in_jsonb_order(tmp_path: Path):
    """Spec 090 §4: định nghĩa đọc từ DB có `slots` theo thứ tự key của jsonb (key ngắn trước, không theo tên); sửa riêng
    roles.yaml thì thẻ duyệt chỉ có roles.yaml, không có diff giả ở template.yaml vì thứ tự slot."""
    from task_services.template_update import _State, _file_items, _people, _tree
    from tests.unit.test_template_definitions import with_slots

    loaded = load_definition_dir(with_slots(tmp_path, ["slot:kho", "slot:bao_cao"], kho={"type": "drive_folder"},
                                            bao_cao={"type": "drive_folder"}))
    jsonb = sorted(loaded.content["slots"], key=lambda name: (len(name), name))
    definition = TemplateDefinition({**loaded.content, "slots": {name: loaded.content["slots"][name] for name in jsonb}})
    assert list(definition.slots) == ["kho", "bao_cao"]
    values = {"kho": "folderA", "bao_cao": "folderB"}
    state = _State(1, None, {}, {}, definition, values)
    files, changed = apply_edits(_tree(state, ORG), [
        {"path": "roles.yaml", "old_str": "title: Giám đốc khu vực", "new_str": "title: Giám đốc vùng"}])
    candidate, _ = rebuild(definition, files, changed, ORG, values)
    items = _file_items(state, ORG, candidate, _people(ORG, {}, {}), [], {})
    assert [(item["path"], item["change"]) for item in items] == [("roles.yaml", "update")]


def test_template_yaml_edits_default_scopes_with_slots(tmp_path: Path):
    """Spec 047: `default_scopes` của template.yaml sửa được (như name, description), slot dựng theo org."""
    from tests.unit.test_template_definitions import with_slots

    definition = load_definition_dir(with_slots(tmp_path, ["slot:kho"], kho={"type": "drive_folder"},
                                                bao_cao={"type": "drive_folder"}))
    tree = file_tree(definition, PEOPLE)
    files, changed = apply_edits(tree, [{"path": "template.yaml", "old_str": "slots:", "new_str": (
        "default_scopes:\n  google-workspace:\n    read: [\"slot:kho\"]\n    write: [\"slot:bao_cao\"]\nslots:")}])
    template, _ = rebuild(definition, files, changed, ORG, {"kho": "folderA", "bao_cao": "folderB"})
    default = template.default_scopes["google-workspace"]
    assert (default.read, default.write) == (("folderA",), ("folderB",))
    with pytest.raises(FileEditError, match="slot 'khac' chưa khai"):
        files, changed = apply_edits(tree, [{"path": "template.yaml", "old_str": "slots:", "new_str": (
            "default_scopes:\n  google-workspace:\n    read: [\"slot:khac\"]\nslots:")}])
        rebuild(definition, files, changed, ORG, {"kho": "folderA", "bao_cao": "folderB"})
