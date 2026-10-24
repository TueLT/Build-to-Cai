"""Định nghĩa Template, slot và bản dựng cho org (Spec 087 §3–§5, giai đoạn 1)."""

import shutil
from pathlib import Path

import pytest
import yaml

from template.definition import (
    ORG_SELF, SlotError, definition_from_rendered, definition_issues, parse_slots, render_content, unfilled_slots,
)
from template.errors import TemplateError
from template.loader import (
    export_definition_dir, export_template_dir, load_definition_dir, load_template_dir, template_content,
)
from tests.template_fixtures import FIXTURE_TEMPLATES, REPO

SAMPLE = FIXTURE_TEMPLATES / "_sample"
ANALYST = "agents/stock-analyst.yaml"


def copy_sample(tmp_path: Path) -> Path:
    target = tmp_path / "_sample"
    shutil.copytree(SAMPLE, target)
    return target


def edit(path: Path, change) -> None:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    change(data)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def with_slots(tmp_path: Path, read: list[str], **slots) -> Path:
    """`_sample` khai slot và dùng chúng ở phạm vi đọc Drive của stock-analyst (chỉ cảnh báo phạm vi thừa)."""
    directory = copy_sample(tmp_path)
    edit(directory / "template.yaml", lambda d: d.update(slots=slots))
    edit(directory / ANALYST, lambda d: d.update(connector_scopes={"google-workspace": {"read": read}}))
    return directory


def errors(directory: Path) -> str:
    with pytest.raises(TemplateError) as exc:
        load_definition_dir(directory)
    return str(exc.value)


def test_definition_has_no_org_and_renders_per_org():
    definition = load_definition_dir(SAMPLE)
    assert definition.content["format_version"] == 3 and "org_id" not in definition.content
    resources = {p["resource"] for role in definition.content["roles"] for p in role.get("permissions", ())}
    assert ORG_SELF in resources and not any(r.startswith("org:org-") for r in resources)

    a, b = definition.render("org-sample"), definition.render("org-khac")
    assert (a.org_id, a.format_version, b.org_id) == ("org-sample", 2, "org-khac")
    assert "org:org-sample" in {p.resource for role in a.roles for p in role.permissions}
    assert template_content(a) == render_content(definition.content, "org-sample", {})
    # Cùng định nghĩa thì cùng nội dung trừ org: đổi org không đổi gì khác.
    assert definition_from_rendered(template_content(a)) == definition_from_rendered(template_content(b))


def test_rendered_template_converts_back_to_the_same_definition():
    definition = load_definition_dir(SAMPLE)
    rendered = template_content(definition.render("org-sample"))
    assert definition_from_rendered(rendered) == definition.content


def test_format_2_folder_is_rejected_with_migration_hint(tmp_path):
    directory = copy_sample(tmp_path)
    edit(directory / "template.yaml", lambda d: d.update(format_version=2, org_id="org-sample"))
    message = errors(directory)
    assert "template.yaml: format_version: định dạng 2 không còn đọc được (Spec 087)" in message
    assert "org:self" in message


def test_concrete_org_in_definition_is_rejected(tmp_path):
    directory = copy_sample(tmp_path)
    edit(directory / "roles.yaml", lambda d: d["roles"][1]["permissions"][7].update(resource="org:org-sample"))
    assert "roles.yaml: roles[1].permissions[7].resource: định nghĩa không khai org cụ thể; dùng org:self" in errors(directory)


def test_slots_fill_per_org_and_round_trip(tmp_path):
    directory = with_slots(tmp_path, ["slot:kho", "slot:phu", "env:KHO_CHUNG"],
                           kho={"type": "drive_folder"}, phu={"type": "drive_folder", "required": False})
    definition = load_definition_dir(directory)
    assert set(definition.slots) == {"kho", "phu"} and not definition.slots["phu"].required

    def scopes(template):
        analyst = next(a for a in template.agents if a.member_id == "stock-analyst")
        return list(analyst.connector_scopes["google-workspace"].read)

    full = definition.render("org-sample", {"kho": "folderA", "phu": "env:KHO_PHU"})
    assert scopes(full) == ["folderA", "env:KHO_PHU", "env:KHO_CHUNG"]
    # Slot tùy chọn chưa điền: bỏ phần tử khỏi danh sách.
    assert scopes(definition.render("org-sample", {"kho": "folderA"})) == ["folderA", "env:KHO_CHUNG"]
    # Bản dựng → định nghĩa theo slot và giá trị slot của org.
    back = definition_from_rendered(template_content(full), slots=definition.slots,
                                    slot_values={"kho": "folderA", "phu": "env:KHO_PHU"})
    assert back == definition.content
    assert unfilled_slots(definition.content, {"kho": "folderA"}) == ["phu"]


@pytest.mark.parametrize(("values", "code", "message"), [
    ({}, "slot_missing", "slots: kho: slot bắt buộc chưa điền"),
    ({"kho": "thư mục"}, "slot_invalid", "slots: kho: cần id Drive"),
    ({"kho": "folderA", "la": "x"}, "slot_invalid", "slots: la: Template không khai slot này"),
])
def test_slot_values_are_checked(tmp_path, values, code, message):
    definition = load_definition_dir(with_slots(tmp_path, ["slot:kho"], kho={"type": "drive_folder"}))
    with pytest.raises(SlotError) as exc:
        definition.render("org-sample", values)
    assert exc.value.code == code and message in str(exc.value)


def test_load_template_dir_renders_for_given_org(tmp_path):
    directory = with_slots(tmp_path, ["slot:kho"], kho={"type": "drive_folder"})
    template = load_template_dir(directory, org_id="org-sample", slot_values={"kho": "folderA"})
    assert template.org_id == "org-sample"
    with pytest.raises(SlotError):
        load_template_dir(directory, org_id="org-sample")


@pytest.mark.parametrize(("change", "message"), [
    (lambda d: d.update(connector_scopes={"google-workspace": {"read": ["slot:chua_khai"]}}),
     "slot 'chua_khai' chưa khai trong template.yaml (slots)"),
    (lambda d: d.update(display_name="slot:kho"),
     "agents/stock-analyst.yaml: display_name: chỉ dùng slot ở phạm vi connector"),
])
def test_slot_refs_are_checked(tmp_path, change, message):
    directory = copy_sample(tmp_path)
    edit(directory / "template.yaml", lambda d: d.update(slots={"kho": {"type": "drive_folder"}}))
    edit(directory / ANALYST, change)
    assert message in errors(directory)


def test_slot_kind_and_optional_scalar_rules():
    content = {"format_version": 3, "template_id": "t", "name": "T",
               "slots": {"tep": {"type": "drive_file"}, "phu": {"type": "drive_folder", "required": False}},
               "corpora": [{"corpus_id": "c", "source": {"connector": "workspace_drive",
                                                          "params": {"folder_id": "slot:tep"}}},
                           {"corpus_id": "d", "source": {"connector": "workspace_drive",
                                                          "params": {"folder_id": "slot:phu"}}}]}
    messages = [issue.message for issue in definition_issues(content)]
    assert messages == ["slot 'tep' kiểu drive_file, chỗ này nhận drive_folder",
                        "slot 'phu' tùy chọn; chỗ nhận một giá trị chỉ dùng slot bắt buộc"]
    assert parse_slots(content["slots"])["phu"].required is False


def test_export_writes_definition_that_reloads_identically(tmp_path):
    directory = with_slots(tmp_path / "src", ["slot:kho"], kho={"type": "drive_folder"})
    definition = load_definition_dir(directory)
    export_definition_dir(definition, tmp_path / "out")
    meta = yaml.safe_load((tmp_path / "out" / "template.yaml").read_text(encoding="utf-8"))
    assert meta["format_version"] == 3 and "org_id" not in meta and meta["slots"] == {"kho": {"type": "drive_folder"}}
    assert "slot:kho" in (tmp_path / "out" / ANALYST).read_text(encoding="utf-8")
    assert "org:self" in (tmp_path / "out" / "roles.yaml").read_text(encoding="utf-8")
    assert load_definition_dir(tmp_path / "out").digest == definition.digest

    # Export một bản dựng (không slot): định nghĩa đổi org về org:self, load lại cho cùng bản dựng.
    rendered = load_template_dir(SAMPLE, org_id="org-sample")
    export_template_dir(rendered, tmp_path / "plain")
    reloaded = load_template_dir(tmp_path / "plain", org_id="org-sample")
    assert template_content(reloaded) == template_content(rendered)


def test_default_scopes_render_per_org_export_back_and_keep_old_digests(tmp_path):
    """Spec 047: `default_scopes` trong template.yaml nhận slot như phạm vi của agent; không khai thì nội dung không đổi."""
    assert "default_scopes" not in load_definition_dir(SAMPLE).content
    directory = with_slots(tmp_path / "src", ["slot:kho"], kho={"type": "drive_folder"},
                           bao_cao={"type": "drive_folder", "required": False})
    edit(directory / "template.yaml", lambda d: d.update(default_scopes={
        "google-workspace": {"read": ["slot:kho", "env:KHO_CHUNG"], "write": ["slot:bao_cao"]}}))
    definition = load_definition_dir(directory)
    assert definition.content["default_scopes"] == {
        "google-workspace": {"read": ["slot:kho", "env:KHO_CHUNG"], "write": ["slot:bao_cao"]}}

    rendered = definition.render("org-sample", {"kho": "folderA", "bao_cao": "folderB"})
    default = rendered.default_scopes["google-workspace"]
    assert (default.read, default.write) == (("folderA", "env:KHO_CHUNG"), ("folderB",))
    # Slot tùy chọn chưa điền: bỏ khỏi danh sách (ghi rỗng = không được ghi).
    assert definition.render("org-sample", {"kho": "folderA"}).default_scopes["google-workspace"].write == ()
    assert definition_from_rendered(template_content(rendered), slots=definition.slots,
                                    slot_values={"kho": "folderA", "bao_cao": "folderB"}) == definition.content

    export_definition_dir(definition, tmp_path / "out")
    meta = yaml.safe_load((tmp_path / "out" / "template.yaml").read_text(encoding="utf-8"))
    assert meta["default_scopes"] == {"google-workspace": {"read": ["slot:kho", "env:KHO_CHUNG"],
                                                           "write": ["slot:bao_cao"]}}
    assert load_definition_dir(tmp_path / "out").digest == definition.digest


@pytest.mark.parametrize(("scopes", "message"), [
    ({"google-workspace": {"read": ["slot:chua_khai"]}},
     "template.yaml: default_scopes.google-workspace.read[0]: slot 'chua_khai' chưa khai trong template.yaml (slots)"),
    ({"google-workspace": {"read": ["slot:ghi_chu"]}},
     "template.yaml: default_scopes.google-workspace.read[0]: slot 'ghi_chu' kiểu text, chỗ này nhận drive_file, "
     "drive_folder"),
    ({"Google": {"read": ["x"]}}, "template.yaml: default_scopes.Google"),
])
def test_default_scope_refs_are_checked(tmp_path, scopes, message):
    directory = with_slots(tmp_path, ["slot:kho"], kho={"type": "drive_folder"}, ghi_chu={"type": "text"})
    edit(directory / "template.yaml", lambda d: d.update(default_scopes=scopes))
    assert message in errors(directory)


def test_repo_templates_are_definitions():
    for directory in [REPO / "templates" / "green_sm_fleet", *sorted(FIXTURE_TEMPLATES.iterdir())]:
        meta = yaml.safe_load((directory / "template.yaml").read_text(encoding="utf-8"))
        assert meta["format_version"] == 3 and "org_id" not in meta, directory.name
        assert "org:org-" not in (directory / "roles.yaml").read_text(encoding="utf-8"), directory.name
