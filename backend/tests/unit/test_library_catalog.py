"""Danh mục Template của deployment (Spec 162): mọi thư mục `templates/*/library.yaml` hợp lệ, metadata chặt, digest nguồn
không phụ thuộc `library.yaml`, loader bỏ qua `library.yaml`. Không cần mạng hay DB."""

import shutil
from pathlib import Path

import pytest

from template import catalog
from template.errors import TemplateError
from template.loader import load_definition_dir

FIXTURE_CATALOG = Path(__file__).resolve().parents[1] / "fixtures" / "catalog"


@pytest.fixture(autouse=True)
def _skills_limit(monkeypatch):
    # Trần token skill của agent như .env của deployment.
    monkeypatch.setenv("CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS", "16000")
    catalog._cache.clear()


def copy_entry(tmp_path: Path, name: str = "content_team") -> Path:
    target = tmp_path / "catalog" / name
    shutil.copytree(FIXTURE_CATALOG / "content_team", target)
    return target


def test_deployment_catalog_has_starter_and_gsm_showcase(monkeypatch):
    """Spec 179: starter vẫn là mặc định; GSM trở lại dưới dạng sample showcase."""
    monkeypatch.delenv(catalog.CATALOG_DIRS_ENV, raising=False)
    assert catalog.catalog_issues() == {}
    entries = {entry.entry_id: entry for entry in catalog.load_catalog()}
    assert set(entries) == {"starter", "green_sm_fleet"}
    assert entries["starter"].meta.signup and not entries["starter"].meta.sample
    assert entries["green_sm_fleet"].meta.sample and not entries["green_sm_fleet"].meta.signup


def test_catalog_dirs_env_only_counts_in_test(monkeypatch):
    monkeypatch.setenv(catalog.CATALOG_DIRS_ENV, str(FIXTURE_CATALOG))
    monkeypatch.setenv("CAI_ENV", "demo")
    assert catalog.catalog_dirs() == [catalog.TEMPLATES_ROOT]
    monkeypatch.setenv("CAI_ENV", "test")
    assert catalog.catalog_dirs() == [catalog.TEMPLATES_ROOT, FIXTURE_CATALOG]
    assert catalog.get_entry("content_team") is not None
    assert catalog.get_entry("ops_sample").meta.sample


def test_fixture_entry_reads_without_network_and_loads_fully():
    entry = catalog.load_entry(FIXTURE_CATALOG / "content_team")
    assert entry.template_id == "content_team"
    assert entry.meta.title.en == "Content team (test)"
    assert entry.source == f"catalog:content_team@{entry.source_digest[:16]}"
    assert catalog.parse_source(entry.source) == ("content_team", entry.source_digest[:16])
    assert catalog.load_full(entry).template_id == "content_team"


def test_source_digest_ignores_library_yaml_but_not_template_files(tmp_path):
    directory = copy_entry(tmp_path)
    before = catalog.source_digest(directory)
    (directory / "library.yaml").write_text((directory / "library.yaml").read_text() + "\n# đổi thẻ\n")
    assert catalog.source_digest(directory) == before
    (directory / "AGENTS.md").write_text("# Quy ước khác\n")
    assert catalog.source_digest(directory) != before


def test_loader_accepts_library_yaml_in_layout(tmp_path):
    directory = copy_entry(tmp_path)
    assert load_definition_dir(directory).template_id == "content_team"


@pytest.mark.parametrize(("text", "message"), [
    ("title: {vi: A, en: B}\nsummary: {vi: A, en: B}\ncategory: games\n", "category"),
    ("title: {vi: A}\nsummary: {vi: A, en: B}\ncategory: general\n", "title.en"),
    ("title: {vi: A, en: B}\nsummary: {vi: A, en: B}\ncategory: general\nprice: 10\n", "price"),
])
def test_bad_metadata_is_an_issue(tmp_path, text, message):
    directory = copy_entry(tmp_path)
    (directory / "library.yaml").write_text(text)
    with pytest.raises(TemplateError) as raised:
        catalog.load_entry(directory)
    assert any(issue.file == "library.yaml" and message in issue.path for issue in raised.value.issues)


def test_signup_entry_needs_admin_role(tmp_path):
    directory = copy_entry(tmp_path)
    roles = (directory / "roles.yaml").read_text().replace("role_id: org-admin", "role_id: editor-admin")
    (directory / "roles.yaml").write_text(roles)
    agent = (directory / "agents" / "content-editor.yaml").read_text().replace("supervisor_role: org-admin",
                                                                              "supervisor_role: editor-admin")
    (directory / "agents" / "content-editor.yaml").write_text(agent)
    with pytest.raises(TemplateError) as raised:
        catalog.load_entry(directory)
    assert any("org-admin" in issue.message for issue in raised.value.issues)


def test_catalog_agents_need_a_first_task_suggestion(tmp_path):
    """TP-4: agent đang bật trong danh mục có starters hoặc skill (tự giới thiệu, gợi ý việc đầu tiên)."""
    directory = copy_entry(tmp_path)
    path = directory / "agents" / "content-editor.yaml"
    text = path.read_text()
    bare = text.replace("skills: [getting-started]\n", "skills: []\n").split("starters:")[0] + "instructions:" \
        + text.split("instructions:")[1]
    path.write_text(bare)
    with pytest.raises(TemplateError) as raised:
        catalog.load_entry(directory)
    assert [(issue.file, issue.path) for issue in raised.value.issues] == [("agents/content-editor.yaml", "starters")]
    path.write_text(bare.replace("skills: []\n", "skills: []\nstarters: [Viết một bài đăng]\n"))
    assert catalog.load_entry(directory).entry_id == "content_team"
    path.write_text(bare.replace("skills: []\n", "skills: []\ndisabled: true\n"))
    with pytest.raises(TemplateError) as raised:
        catalog.load_entry(directory)
    assert "ít nhất một agent đang bật" in raised.value.issues[0].message


def test_broken_entry_is_left_out_and_reported(tmp_path, monkeypatch):
    directory = copy_entry(tmp_path, "broken_team")
    (directory / "library.yaml").write_text("title: x\n")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv(catalog.CATALOG_DIRS_ENV, str(directory.parent))
    assert "broken_team" in catalog.catalog_issues()
    assert catalog.get_entry("broken_team") is None
    assert catalog.get_entry("starter") is not None


def test_cache_reloads_when_a_file_changes(tmp_path, monkeypatch):
    directory = copy_entry(tmp_path)
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv(catalog.CATALOG_DIRS_ENV, str(directory.parent))
    first = catalog.get_entry("content_team")
    assert catalog.get_entry("content_team") is first
    (directory / "library.yaml").write_text((directory / "library.yaml").read_text().replace("order: 20", "order: 5"))
    assert catalog.get_entry("content_team").meta.order == 5


def test_validate_cli_checks_the_library_card(tmp_path, capsys):
    from template import cli

    directory = copy_entry(tmp_path)
    assert cli.main(["validate", str(directory)]) == 0
    assert "Thẻ thư viện hợp lệ: Đội nội dung (test) (marketing, chọn được khi đăng ký)" in capsys.readouterr().out
    (directory / "library.yaml").write_text("title: {vi: A, en: B}\nsummary: {vi: A, en: B}\ncategory: games\n")
    assert cli.main(["validate", str(directory)]) == 1
    assert "library.yaml" in capsys.readouterr().err
