"""Loader/validate Template và people file (Spec 009 §1, §2, §8)."""

import re
import shutil
from pathlib import Path

import pytest
import yaml

from template.errors import TemplateError
from template.loader import export_template_dir, template_digest
from tests.template_fixtures import load_template_dir
from template.people import bind_people, load_people_file
from tests.template_fixtures import FIXTURE_PEOPLE, FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
TEMPLATES = FIXTURE_TEMPLATES
PEOPLE = FIXTURE_PEOPLE
SAMPLES = ("_sample", "_sample_b")
SCENARIO_WORDS = ("gsm", "tài xế", "tai_xe", "driver", "nhân lực", "headline", "vnexpress",
                  "user-van-hanh", "user-nhan-luc", "agent-coordinator", "agent-headline")


def copy_sample(tmp_path: Path, name: str) -> Path:
    target = tmp_path / name
    shutil.copytree(TEMPLATES / name, target)
    return target


def edit(path: Path, change) -> None:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    result = change(data)
    path.write_text(yaml.safe_dump(data if result is None else result, allow_unicode=True, sort_keys=False), encoding="utf-8")


def errors(directory: Path, **kwargs) -> str:
    with pytest.raises(TemplateError) as exc:
        load_template_dir(directory, **kwargs)
    return str(exc.value)


@pytest.mark.parametrize("name", SAMPLES)
def test_sample_templates_load_and_bind_people(name):
    template = load_template_dir(TEMPLATES / name)
    assert template.template_id == name
    profiles = bind_people(load_people_file(PEOPLE), template)
    agents = {p.principal_id: p for p in profiles if p.kind == "agent"}
    assert set(agents) == {a.member_id for a in template.agents}
    assert all(p.supervisor_principal_id for p in agents.values())
    # Mỗi org mẫu có một tài khoản không role để kiểm deny.
    assert any(p.kind == "user" and not p.role_ids for p in profiles)


def test_sample_shapes_differ_as_spec_table():
    a, b = (load_template_dir(TEMPLATES / name) for name in SAMPLES)
    assert [x.strategy for x in a.corpora] == ["full_context"]
    assert sorted(x.strategy for x in b.corpora) == ["full_context", "indexed"]
    assert {t.tool_id for t in a.tools} == {"memory", "metrics_query", "template_request_change", "plan_update", "routine_list", "routine_create", "routine_update", "routine_delete", "files_save"}
    assert a.triggers and not a.rules.investigate_gate
    assert not any(t.tool_id == "metrics_query" for t in b.tools) and not b.triggers and b.rules.investigate_gate
    assert a.effects[0].recipient_role == "reviewer" and b.effects[0].recipient_role == "ops-lead"
    nested = {x.member_id: x for x in b.agents}
    assert nested["desk-orchestrator"].delegates == ("triage-lead",)
    assert nested["triage-lead"].delegates == ("kb-researcher",)
    assert any(r.assignee.startswith("role:") and r.assigner.startswith("agent:") for r in b.rules.interactions)


def test_supervisor_resolution():
    people = load_people_file(PEOPLE)
    a = {p.principal_id: p for p in bind_people(people, load_template_dir(TEMPLATES / "_sample"))}
    assert a["sample-orchestrator"].supervisor_principal_id == "user-sample-manager"  # role có một người
    b = {p.principal_id: p for p in bind_people(people, load_template_dir(TEMPLATES / "_sample_b"))}
    assert b["kb-researcher"].supervisor_principal_id == "user-b-desk-deputy"  # chỉ định rõ (S3)


@pytest.mark.parametrize("name", SAMPLES)
def test_samples_have_no_scenario_words(name):
    for path in (TEMPLATES / name).rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            assert not any(word in text.lower() for word in SCENARIO_WORDS), path
            assert "HR" not in text, path
    people = PEOPLE.read_text(encoding="utf-8").lower()
    assert not any(word in people for word in SCENARIO_WORDS)


@pytest.mark.parametrize("name", SAMPLES)
def test_export_then_load_gives_same_digest(tmp_path, name):
    template = load_template_dir(TEMPLATES / name)
    export_template_dir(template, tmp_path / "out")
    assert template_digest(load_template_dir(tmp_path / "out")) == template_digest(template)
    with pytest.raises(FileExistsError):
        export_template_dir(template, tmp_path / "out")


def _append(key, item):
    return lambda data: data[key].append(item)


def _set(**values):
    return lambda data: data.update(values)


CASES = [
    # (template, file, change, expected)
    ("_sample", "roles.yaml", _append("roles", {"role_id": "reviewer", "title": "x"}),
     "roles.yaml: roles[4].role_id: ID 'reviewer' trùng"),
    ("_sample", "roles.yaml", _append("roles", {"role_id": "stock-analyst", "title": "x"}),
     "agents/stock-analyst.yaml: member_id: ID 'stock-analyst' trùng"),
    ("_sample", "agents/sample-orchestrator.yaml", _set(delegates=["stock-analyst", "x"]),
     "agents/sample-orchestrator.yaml: delegates[1]: member 'x' không tồn tại"),
    ("_sample", "agents/sample-orchestrator.yaml", _set(delegates=["sample-orchestrator"]),
     "delegates[0]: agent không delegate cho chính mình"),
    ("_sample", "agents/sample-orchestrator.yaml", _set(delegates=["stock-analyst", "stock-analyst"]),
     "agents/sample-orchestrator.yaml: delegates[1]: agent 'stock-analyst' khai trùng"),
    ("_sample", "agents/sample-orchestrator.yaml", _set(delegates=["ops-manager"]),
     "agents/sample-orchestrator.yaml: delegates[0]: member 'ops-manager' không tồn tại hoặc không phải agent"),
    ("_sample", "agents/stock-analyst.yaml", _set(supervisor_role="nobody"),
     "agents/stock-analyst.yaml: supervisor_role: role 'nobody' không tồn tại"),
    ("_sample", "agents/stock-analyst.yaml", _set(supervisor_role="policy-reader"),
     "supervisor_role: supervisor_role phải là role của con người"),
    ("_sample", "agents/stock-analyst.yaml", _set(reports_to="ops-manager"),
     "agents/stock-analyst.yaml: reports_to: agent 'ops-manager' là role"),
    ("_sample", "agents/stock-analyst.yaml", _set(model_ref="model-x"),
     "agents/stock-analyst.yaml: model_ref: model_ref 'model-x' không có trong configs/models.json"),
    ("_sample", "agents/stock-analyst.yaml", _set(tools=["knowledge_search"]),
     "agents/stock-analyst.yaml: tools[0]: tool 'knowledge_search' chưa được binding"),
    ("_sample", "agents/policy-reader.yaml", _set(corpora=["missing"]),
     "agents/policy-reader.yaml: corpora[0]: corpus 'missing' không tồn tại"),
    ("_sample", "agents/policy-reader.yaml", _set(member_id="other-name"),
     "agents/policy-reader.yaml: member_id: member_id 'other-name' phải trùng tên file"),
    # Format 2 (Spec 015): khối `delegation` cũ là field lạ.
    ("_sample", "agents/policy-reader.yaml", _set(delegation={"role": "specialist"}),
     "agents/policy-reader.yaml: delegation: Extra inputs are not permitted"),
    ("_sample", "roles.yaml", lambda d: d["roles"][1].update(reports_to="nobody"),
     "roles.yaml: roles[1].reports_to: role 'nobody' không tồn tại"),
    ("_sample", "roles.yaml", lambda d: d["roles"][1].update(reports_to="sample-orchestrator"),
     "roles.yaml: roles[1].reports_to: con người không báo cáo cho agent 'sample-orchestrator'"),
    ("_sample", "roles.yaml", lambda d: d["roles"][0].update(reports_to="reviewer"),
     "roles.yaml: roles[0].reports_to: vòng báo cáo: area-director → reviewer → ops-manager → area-director"),
    ("_sample", "agents/sample-orchestrator.yaml", _set(reports_to="policy-reader"),
     "agents/policy-reader.yaml: reports_to: vòng báo cáo: policy-reader → sample-orchestrator → policy-reader"),
    ("_sample_b", "agents/triage-lead.yaml", _set(delegates=["kb-researcher", "desk-orchestrator"]),
     "agents/desk-orchestrator.yaml: delegates: vòng delegate: desk-orchestrator → triage-lead → desk-orchestrator"),
    ("_sample", "roles.yaml", lambda d: d["roles"][1]["permissions"].append({"action": "task.create", "resource": "role:ghost"}),
     "roles.yaml: roles[1].permissions[11].resource: role 'ghost' không tồn tại"),
    ("_sample", "roles.yaml", lambda d: d["roles"][1]["permissions"].append({"action": "knowledge.retrieve", "resource": "role:reviewer"}),
     "roles.yaml: roles[1].permissions[11].resource: action knowledge.retrieve không áp dụng cho resource role:"),
    ("_sample", "roles.yaml", lambda d: d["roles"][1]["permissions"].append({"action": "task.create", "resource": "*"}),
     "roles.yaml: roles[1].permissions[11].resource: String should match pattern"),
    # Spec 016 §4: quyền dùng tool không khai theo role (sinh từ agent.execute trên agent bind tool).
    ("_sample", "roles.yaml", lambda d: d["roles"][1]["permissions"].append({"action": "tool.execute", "resource": "tool:metrics_query"}),
     "roles.yaml: roles[1].permissions[11].resource: tool.execute không khai theo role"),
    ("_sample", "corpora.yaml", lambda d: d["corpora"][0].update(readers=["ops-manager", "ghost"]),
     "corpora.yaml: corpora[0].readers[1]: role 'ghost' không tồn tại"),
    ("_sample", "corpora.yaml", lambda d: d["corpora"][0].update(max_tokens=10),
     "corpora.yaml: corpora[0].max_tokens: nội dung 'fixtures/stock-policy.md' ước lượng"),
    ("_sample", "corpora.yaml", lambda d: d["corpora"][0].update(max_tokens=900000),
     "corpora.yaml: corpora[0].max_tokens: max_tokens 900000 vượt mức tối đa của platform 50000"),
    ("_sample", "corpora.yaml", lambda d: d["corpora"][0].update(strategy="indexed"),
     "corpora.yaml: corpora[0]: Value error, indexed cần top_k"),
    ("_sample", "corpora.yaml", lambda d: d["corpora"][0]["source"].update(connector="sharepoint"),
     "corpora.yaml: corpora[0].source.connector: connector 'sharepoint' không có trong connector library"),
    ("_sample", "corpora.yaml", lambda d: d["corpora"][0]["source"].update(params={"path": "fixtures/missing.md"}),
     "corpora.yaml: corpora[0].source.params.path: file fixture 'fixtures/missing.md' không tồn tại"),
    ("_sample", "corpora.yaml", lambda d: d["corpora"][0]["source"].update(params={"path": "../secrets.md"}),
     "corpora.yaml: corpora[0].source.params.path: Value error, path phải là đường dẫn tương đối trong fixtures/"),
    ("_sample", "corpora.yaml", lambda d: d["corpora"][0]["source"].update(connector="google_drive", params={"folder_ref": "1AbCdEf"}),
     "corpora.yaml: corpora[0].source.params.folder_ref: String should match pattern"),
    ("_sample", "tools.yaml", lambda d: d["tools"][0].update(connector="google_drive", params={"folder_ref": "env:X"}),
     "tools.yaml: tools[0].connector: connector 'google_drive' không dùng được cho metrics"),
    ("_sample", "tools.yaml", lambda d: d["tools"][0].update(connector="google_sheets", params={"spreadsheet_ref": "env:SHEET", "sheet": "x"}),
     "tools.yaml: tools[0].params.sheet: Extra inputs are not permitted"),
    ("_sample", "tools.yaml", lambda d: d["tools"][0]["params"].update(api_key="abc123"),
     "tools.yaml: tools[0].params.api_key: trường dạng secret phải dùng env:NAME"),
    ("_sample", "template.yaml", _set(description="khóa sk-abcdefghijklmnopqrstuvwx"),
     "template.yaml: description: giá trị giống secret/credential"),
    ("_sample", "template.yaml", _set(description="GOCSPX-anything"),
     "template.yaml: description: giá trị giống secret/credential"),
    ("_sample", "agents/policy-reader.yaml", _set(instructions="Dùng Zx9Qw3Er7Ty1Ui5Op2As8Df4Gh6Jk0L"),
     "agents/policy-reader.yaml: instructions: giá trị giống token entropy cao"),
    ("_sample", "template.yaml", _set(description="env:lower-case"),
     "template.yaml: description: tham chiếu môi trường phải có dạng env:NAME"),
    ("_sample", "rules.yaml", lambda d: d["evidence"][0]["require"].append({"tool": "knowledge_search", "status": "ok"}),
     "rules.yaml: evidence[0].require[1].tool: tool 'knowledge_search' chưa được binding"),
    ("_sample", "rules.yaml", lambda d: d["evidence"][0]["require"][0].update(status="no_evidence"),
     "rules.yaml: evidence[0].require[0]: Value error, status của metrics_query phải thuộc"),
    ("_sample_b", "rules.yaml", lambda d: d["interactions"][0].update(assignee="role:ghost"),
     "rules.yaml: interactions[0].assignee: role 'ghost' không tồn tại"),
    ("_sample", "triggers.yaml", lambda d: d["triggers"][0].update(target="ghost-agent"),
     "triggers.yaml: triggers[0].target: agent 'ghost-agent' không tồn tại"),
    ("_sample", "triggers.yaml", lambda d: d["triggers"][0].update(timezone="Mars/Base"),
     "triggers.yaml: triggers[0].timezone: Value error, timezone phải là IANA timezone hợp lệ"),
    ("_sample", "effects.yaml", lambda d: d["effects"][0].update(recipient_role="ghost"),
     "effects.yaml: effects[0].recipient_role: role 'ghost' không tồn tại"),
    ("_sample", "effects.yaml", lambda d: d["effects"][0].update(payload_schema={"type": "string"}),
     "effects.yaml: effects[0].payload_schema: Value error, payload_schema: type phải là object"),
    # Effect gắn với agent (Spec 009 phase C).
    ("_sample", "agents/sample-orchestrator.yaml", _set(effects=["ghost_effect"]),
     "agents/sample-orchestrator.yaml: effects[0]: effect 'ghost_effect' không có trong effects.yaml"),
    ("_sample", "effects.yaml", lambda d: d["effects"][0].update(requires_approval=False),
     "effects.yaml: effects[0].requires_approval: requires_approval: false chưa được hỗ trợ"),
    ("_sample", "effects.yaml", lambda d: d["effects"][0]["payload_schema"]["required"].remove("summary"),
     "effects.yaml: effects[0].payload_schema: Value error, payload_schema: phải khai 'summary' kiểu string"),
    ("_sample", "effects.yaml", lambda d: d["effects"][0]["payload_schema"]["properties"]["title"].update(pattern="x"),
     "effects.yaml: effects[0].payload_schema: Value error, payload_schema: properties.title: keyword 'pattern' không được hỗ trợ"),
    # Skill bind cho agent (Phase G).
    ("_sample", "agents/stock-analyst.yaml", _set(skills=["ghost"]),
     "agents/stock-analyst.yaml: skills[0]: skill 'ghost' không có trong skills/"),
    ("_sample", "agents/stock-analyst.yaml", _set(skills=["stock-review", "stock-review"]),
     "agents/stock-analyst.yaml: skills[1]: skill 'stock-review' chọn trùng"),
    ("_sample", "agents/policy-reader.yaml", _set(skills=["stock-review"]),
     "agents/policy-reader.yaml: skills[0]: skill 'stock-review' cần tool metrics_query nhưng agent chưa được bind"),
    ("_sample", "agents/stock-analyst.yaml", _set(skills=["Stock_Review"]),
     "agents/stock-analyst.yaml: skills[0]: String should match pattern"),
    # Approval rule (Phase H): chỉ hai loại, tham chiếu phải tồn tại.
    ("_sample", "rules.yaml", lambda d: d["approval_rules"].append({"kind": "assign_to_role", "role": "ghost"}),
     "rules.yaml: approval_rules[1].role: role 'ghost' không tồn tại"),
    ("_sample", "rules.yaml", lambda d: d["approval_rules"].append({"kind": "assign_to_role", "role": "reviewer"}),
     "rules.yaml: approval_rules[1].role: role 'reviewer' đã có approval rule assign_to_role"),
    ("_sample", "rules.yaml", lambda d: d["approval_rules"].append({"kind": "any_step", "role": "reviewer"}),
     "rules.yaml: approval_rules[1].kind: Input should be 'assign_to_role'"),
    ("_sample", "rules.yaml", lambda d: d["approval_rules"].append({"kind": "assign_to_role"}),
     "rules.yaml: approval_rules[1].role: Field required"),
    ("_sample", "rules.yaml", lambda d: d["approval_rules"].append({"kind": "assign_to_role", "role": "reviewer",
                                                                    "requires": "all"}),
     "rules.yaml: approval_rules[1].requires: Extra inputs are not permitted"),
    ("_sample", "corpora.yaml", lambda d: d["corpora"][0].update(requires_approval=True),
     "corpora.yaml: corpora[0].requires_approval: requires_approval chỉ hỗ trợ corpus indexed"),
    ("_sample_b", "corpora.yaml", lambda d: d["corpora"][0].update(requires_approval="sometimes"),
     "corpora.yaml: corpora[0].requires_approval: Input should be a valid boolean"),
]


@pytest.mark.parametrize(("name", "file", "change", "expected"), CASES, ids=[c[3][:60] for c in CASES])
def test_validation_rule_reports_file_and_field(tmp_path, name, file, change, expected):
    directory = copy_sample(tmp_path, name)
    edit(directory / file, change)
    assert expected in errors(directory)


def test_format_version_1_is_rejected_with_migration_hint(tmp_path):
    directory = copy_sample(tmp_path, "_sample")
    edit(directory / "template.yaml", _set(format_version=1))
    with pytest.raises(TemplateError) as exc:
        load_template_dir(directory)
    (issue,) = exc.value.issues  # một lỗi rõ ràng, không liệt kê lỗi từng file agent
    assert str(issue).startswith("template.yaml: format_version: format_version 1 không còn được hỗ trợ")
    assert "delegates: [...]" in str(issue)


def test_template_from_db_content_with_format_1_is_rejected():
    from template.loader import template_content, template_from_content
    content = template_content(load_template_dir(TEMPLATES / "_sample")) | {"format_version": 1}
    with pytest.raises(TemplateError, match="reset DB rồi seed lại"):
        template_from_content(content)


# --- Spec 062 (sửa đổi 10/10/2026): kế hoạch = built-in tool `plan_update` + skill, không còn khối `planning` ---

PLAN_SKILL = (
    "---\nskill_id: planning-work\nname: Planning work\ndescription: Khi yêu cầu cần nhiều bước\n"
    "required_tools: [plan_update]\n---\n\nGọi tool plan_update trước lần giao việc đầu; mỗi bước một agent.\n")


def _with_plan_tool(directory: Path, *, declare: bool = True, bind: bool = True, skill: bool = True) -> None:
    # `_sample` khai sẵn `plan_update` trong tools.yaml (chưa agent nào bind).
    if not declare:
        edit(directory / "tools.yaml",
             lambda data: data.update(tools=[t for t in data["tools"] if t["tool_id"] != "plan_update"]))
    if skill:
        (directory / "skills" / "planning-work.md").write_text(PLAN_SKILL, encoding="utf-8")
    edit(directory / "agents/sample-orchestrator.yaml",
         lambda data: data.update(tools=[*data["tools"], *(["plan_update"] if bind else [])],
                                  skills=[*data.get("skills", []), *(["planning-work"] if skill else [])]))


def test_plan_tool_and_planning_skill_validate(tmp_path):
    from harness.coordination.runner import plan_policy_for
    from template.runtime import agent_config

    directory = copy_sample(tmp_path, "_sample")
    _with_plan_tool(directory)
    template = load_template_dir(directory)
    agent = {a.member_id: a for a in template.agents}["sample-orchestrator"]
    assert "plan_update" in agent.tools and "planning-work" in agent.skills
    assert plan_policy_for(agent_config(agent, revision=1)) is not None
    export_template_dir(template, tmp_path / "out")
    assert template_digest(load_template_dir(tmp_path / "out")) == template_digest(template)


def test_planning_skill_requires_plan_tool_bound_and_declared(tmp_path):
    unbound = copy_sample(tmp_path / "unbound", "_sample")
    _with_plan_tool(unbound, bind=False)
    assert "skill 'planning-work' cần tool plan_update nhưng agent chưa được bind" in errors(unbound)
    undeclared = copy_sample(tmp_path / "undeclared", "_sample")
    _with_plan_tool(undeclared, declare=False)
    assert "tool 'plan_update' chưa được binding trong tools.yaml" in errors(undeclared)
    connector = copy_sample(tmp_path / "connector", "_sample")
    edit(connector / "tools.yaml", lambda data: data.update(tools=[
        {**t, "connector": "mcp", "params": {"x": "y"}} if t["tool_id"] == "plan_update" else t for t in data["tools"]]))
    assert "plan_update là tool của platform" in errors(connector)


def test_planning_block_is_rejected_in_new_template_input(tmp_path):
    directory = copy_sample(tmp_path, "_sample")
    edit(directory / "agents/sample-orchestrator.yaml", _set(planning={"mode": "required", "min_steps": 2}))
    assert "agents/sample-orchestrator.yaml: planning: khối planning đã bỏ (Spec 062)" in errors(directory)


def test_template_from_db_content_ignores_legacy_planning():
    """Template version lưu trước sửa đổi còn `planning` trong agent: đọc được (bỏ khối cũ), không crash."""
    from template.loader import template_content, template_from_content
    template = load_template_dir(TEMPLATES / "_sample")
    content = template_content(template)
    content["agents"] = [{**agent, "planning": {"mode": "required", "min_steps": 2}} for agent in content["agents"]]
    loaded = template_from_content(content)
    assert template_digest(loaded) == template_digest(template)
    assert all("planning" in agent for agent in content["agents"])  # không sửa bản lưu


def _chain(directory: Path, agents: list[str]) -> None:
    """Thêm agent vào `_sample` thành chuỗi delegate sample-orchestrator → agents[0] → ... → agents[-1]."""
    source = yaml.safe_load((directory / "agents/policy-reader.yaml").read_text(encoding="utf-8"))
    for index, member_id in enumerate(agents):
        data = dict(source, member_id=member_id, display_name=member_id, reports_to=None,
                    delegates=[agents[index + 1]] if index + 1 < len(agents) else [])
        (directory / "agents" / f"{member_id}.yaml").write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    edit(directory / "agents/sample-orchestrator.yaml", _set(delegates=["stock-analyst", agents[0]]))


def test_delegate_depth_limit_is_enforced_from_environment(tmp_path, monkeypatch):
    directory = copy_sample(tmp_path, "_sample")
    _chain(directory, ["chain-a", "chain-b", "chain-c"])  # sample-orchestrator → a → b → c: 3 cạnh
    monkeypatch.delenv("CAI_DELEGATION_MAX_DEPTH", raising=False)
    load_template_dir(directory)  # mặc định 3: vừa đủ
    monkeypatch.setenv("CAI_DELEGATION_MAX_DEPTH", "2")
    assert ("agents/sample-orchestrator.yaml: delegates: chuỗi delegate sâu 3 cấp, vượt CAI_DELEGATION_MAX_DEPTH=2: "
            "sample-orchestrator → chain-a → chain-b → chain-c") in errors(directory)
    monkeypatch.setenv("CAI_DELEGATION_MAX_DEPTH", "0")
    from runtime_config import ConfigurationError
    with pytest.raises(ConfigurationError):
        load_template_dir(directory)


def test_default_delegate_depth_rejects_four_levels(tmp_path, monkeypatch):
    monkeypatch.delenv("CAI_DELEGATION_MAX_DEPTH", raising=False)
    directory = copy_sample(tmp_path, "_sample")
    _chain(directory, ["chain-a", "chain-b", "chain-c", "chain-d"])
    assert "chuỗi delegate sâu 4 cấp, vượt CAI_DELEGATION_MAX_DEPTH=3" in errors(directory)


def test_agent_may_combine_tools_effects_and_delegates(tmp_path):
    """Spec 015: không còn luật specialist/coordinator; agent vừa có tool, effect vừa delegate."""
    directory = copy_sample(tmp_path, "_sample")
    edit(directory / "agents/stock-analyst.yaml", _set(delegates=["policy-reader"], effects=["assign_task"]))
    template = load_template_dir(directory)
    analyst = next(agent for agent in template.agents if agent.member_id == "stock-analyst")
    assert analyst.tools == ("metrics_query",) and analyst.delegates == ("policy-reader",)
    assert analyst.effects == ("assign_task",)


def test_platform_max_from_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("CAI_TEMPLATE_FULL_CONTEXT_MAX_TOKENS", "1000")
    assert "corpora.yaml: corpora[0].max_tokens: max_tokens 4000 vượt mức tối đa của platform 1000" in errors(TEMPLATES / "_sample")


def test_env_reference_is_accepted(tmp_path):
    directory = copy_sample(tmp_path, "_sample_b")
    edit(directory / "corpora.yaml", lambda d: d["corpora"][0].update(
        source={"connector": "google_drive", "params": {"folder_ref": "env:SAMPLE_DRIVE_FOLDER"}}))
    load_template_dir(directory)


def test_all_errors_are_collected(tmp_path):
    directory = copy_sample(tmp_path, "_sample")
    edit(directory / "agents/stock-analyst.yaml", _set(model_ref="model-x", supervisor_role="nobody"))
    with pytest.raises(TemplateError) as exc:
        load_template_dir(directory)
    assert len(exc.value.issues) == 2


def test_layout_and_yaml_errors(tmp_path):
    directory = copy_sample(tmp_path, "_sample")
    (directory / "notes.txt").write_text("x", encoding="utf-8")
    assert "notes.txt: <root>: không thuộc layout Template" in errors(directory)
    (directory / "notes.txt").unlink()
    (directory / "roles.yaml").unlink()
    assert "roles.yaml: <root>: thiếu file bắt buộc" in errors(directory)
    (directory / "roles.yaml").write_text("roles: []\nroles: []\n", encoding="utf-8")
    assert "roles.yaml: <root>: YAML không hợp lệ" in errors(directory)
    (directory / "fixtures" / "secret.txt").write_text("token=sk-abcdefghijklmnopqrstuvwx", encoding="utf-8")
    (directory / "roles.yaml").write_text(yaml.safe_dump(yaml.safe_load((TEMPLATES / "_sample/roles.yaml").read_text(encoding="utf-8"))), encoding="utf-8")
    assert "fixtures/secret.txt: <root>: nội dung giống secret/credential" in errors(directory)


def _people(tmp_path, change) -> Path:
    path = tmp_path / "people.yaml"
    shutil.copy(PEOPLE, path)
    edit(path, change)
    return path


PEOPLE_CASES = [
    ("_sample_b", lambda d: d.update(supervisors=[]),
     "people.yaml: supervisors: agent 'desk-orchestrator': role 'desk-manager' có 2 người (user-b-desk-deputy, user-b-desk-head); cần chỉ định rõ"),
    ("_sample", lambda d: d["people"][1].update(role_ids=[]),
     "people.yaml: supervisors: agent 'policy-reader': role 'ops-manager' chưa có người nào trong org org-sample"),
    ("_sample", lambda d: d["people"][2].update(reports_to="stock-analyst"),
     "people.yaml: people[2].reports_to: con người không báo cáo cho agent 'stock-analyst'"),
    ("_sample", lambda d: d["people"][2].update(role_ids=["ghost"]),
     "people.yaml: people[2].role_ids[0]: role 'ghost' không có trong Template _sample"),
    ("_sample", lambda d: d["people"][2].update(reports_to="user-b-ops-lead"),
     "people.yaml: people[2].reports_to: người 'user-b-ops-lead' không có trong org org-sample"),
    ("_sample", lambda d: d["people"][0].update(reports_to="user-sample-manager"),
     "people.yaml: people[0].reports_to: vòng báo cáo: user-sample-director → user-sample-manager → user-sample-director"),
    ("_sample_b", lambda d: d["supervisors"][0].update(principal_id="user-b-ops-lead"),
     "people.yaml: supervisors[0].principal_id: 'user-b-ops-lead' không giữ role 'desk-manager' trong org org-sample-b"),
    ("_sample", lambda d: d["people"][4].update(principal_id="stock-analyst"),
     "people.yaml: people[4].principal_id: 'stock-analyst' đã là agent member của Template"),
]


@pytest.mark.parametrize(("name", "change", "expected"), PEOPLE_CASES, ids=[c[2][:60] for c in PEOPLE_CASES])
def test_people_validation(tmp_path, name, change, expected):
    template = load_template_dir(TEMPLATES / name)
    with pytest.raises(TemplateError) as exc:
        bind_people(load_people_file(_people(tmp_path, change)), template)
    assert expected in str(exc.value)


def test_people_file_rejects_duplicate_principal(tmp_path):
    appended: list[int] = []

    def duplicate_first(d):
        d["people"].append(dict(d["people"][0]))
        appended.append(len(d["people"]) - 1)  # vị trí phụ thuộc số người trong people file local

    path = _people(tmp_path, duplicate_first)
    with pytest.raises(TemplateError, match=rf"people\[{appended[0]}\]\.principal_id: principal_id 'user-sample-director' trùng"):
        load_people_file(path)



def test_people_file_memberships_form_gives_one_person_per_org(tmp_path):
    """Spec 087 §7: người ở nhiều org khai `memberships`; mỗi org có role, báo cáo và vị trí riêng."""

    def two_orgs(d):
        entry = next(p for p in d["people"] if p["principal_id"] == "user-sample-manager")
        for key in ("org_id", "role_ids", "reports_to", "availability"):
            entry.pop(key, None)
        entry["memberships"] = [
            {"org_id": "org-sample", "role_ids": ["ops-manager"], "reports_to": "user-sample-director"},
            {"org_id": "org-sample-b", "role_ids": ["desk-manager"], "position": "Phó bàn dịch vụ"},
        ]

    people = load_people_file(_people(tmp_path, two_orgs))
    entries = [(p.org_id, p.role_ids, p.reports_to) for p in people.people if p.principal_id == "user-sample-manager"]
    assert entries == [("org-sample", ("ops-manager",), "user-sample-director"), ("org-sample-b", ("desk-manager",), None)]
    for name in SAMPLES:
        profiles = {p.principal_id: p for p in bind_people(people, load_template_dir(TEMPLATES / name))}
        assert "user-sample-manager" in profiles
    assert profiles["user-sample-manager"].position == "Phó bàn dịch vụ"


@pytest.mark.parametrize(("change", "expected"), [
    (lambda e: e.update(memberships=[{"org_id": "org-sample"}]), "khai org_id (một org) hoặc memberships"),
    (lambda e: (e.pop("org_id"), e.update(memberships=[{"org_id": "org-sample"}])),
     "dạng memberships khai role/vị trí trong từng membership"),
    (lambda e: [e.pop(k) for k in ("org_id", "role_ids", "reports_to", "availability")] and e.update(
        memberships=[{"org_id": "org-sample"}, {"org_id": "org-sample"}]), "memberships trùng org"),
], ids=["both-forms", "roles-outside", "duplicate-org"])
def test_people_file_memberships_form_is_validated(tmp_path, change, expected):
    def apply(d):
        change(next(p for p in d["people"] if p["principal_id"] == "user-sample-manager"))

    with pytest.raises(TemplateError, match=re.escape(expected)):
        load_people_file(_people(tmp_path, apply))


# --- Skill trong Template (Phase G) ---

SKILL = "skills/stock-review/SKILL.md"


def _skill(front: str, body: str = "1. Bước một.\n") -> str:
    return f"---\n{front}---\n\n{body}"


REVIEW_FRONT = "skill_id: stock-review\nname: Rà soát\ndescription: Khi rà soát kho\nrequired_tools: [metrics_query]\n"

SKILL_FILE_CASES = [
    # (tên file, nội dung, lỗi mong đợi)
    ("stock-review/SKILL.md", _skill(REVIEW_FRONT.replace("skill_id: stock-review", "skill_id: other-review")),
     "skills/stock-review/SKILL.md: skill_id: skill_id 'other-review' phải trùng tên thư mục/file 'stock-review'"),
    ("stock-review/SKILL.md", "Chỉ có thân, không front matter\n",
     "skills/stock-review/SKILL.md: <root>: thiếu front matter YAML"),
    ("stock-review/SKILL.md", _skill(REVIEW_FRONT, body="   \n"),
     "skills/stock-review/SKILL.md: instructions: String should have at least 1 character"),
    ("stock-review/SKILL.md", _skill(REVIEW_FRONT + "instructions: x\n"),
     "skills/stock-review/SKILL.md: instructions: instructions là phần thân file"),
    ("stock-review/SKILL.md", _skill(REVIEW_FRONT.replace("[metrics_query]", "[shell]")),
     "skills/stock-review/SKILL.md: required_tools[0]: tool 'shell' chưa được binding trong tools.yaml"),
    ("stock-review/SKILL.md", _skill(REVIEW_FRONT, body="Dùng khóa sk-abcdefghijklmnopqrstuvwx để gọi.\n"),
     "skills/stock-review/SKILL.md: instructions: giá trị giống secret/credential"),
    ("stock-review/SKILL.md", _skill(REVIEW_FRONT.replace("Khi rà soát kho", "Zx9Qw3Er7Ty1Ui5Op2As8Df4Gh6Jk0L")),
     "skills/stock-review/SKILL.md: description: giá trị giống token entropy cao"),
    ("notes.txt", "x", "skills/notes.txt: <root>: chỉ nhận thư mục skills/<skill_id>/ (có SKILL.md)"),
]


@pytest.mark.parametrize(("filename", "text", "expected"), SKILL_FILE_CASES, ids=[c[2][:60] for c in SKILL_FILE_CASES])
def test_skill_file_rules(tmp_path, filename, text, expected):
    directory = copy_sample(tmp_path, "_sample")
    (directory / "skills" / filename).write_text(text, encoding="utf-8")
    assert expected in errors(directory)


def test_skill_size_caps_from_environment(tmp_path, monkeypatch):
    template = load_template_dir(TEMPLATES / "_sample")
    monkeypatch.setenv("CAI_TEMPLATE_SKILL_MAX_TOKENS", "10")
    assert "skills/stock-review/SKILL.md: instructions: skill ước lượng" in errors(TEMPLATES / "_sample")
    assert "vượt cap 10" in errors(TEMPLATES / "_sample")
    monkeypatch.delenv("CAI_TEMPLATE_SKILL_MAX_TOKENS")
    # Mỗi skill trong cap nhưng tổng skill của một agent vượt cap theo agent.
    directory = copy_sample(tmp_path, "_sample")
    (directory / "skills" / "stock-extra.md").write_text(  # skill phẳng cũ vẫn đọc được (Spec 063 §3)
        _skill(REVIEW_FRONT.replace("stock-review", "stock-extra"), body="Kiểm thêm một bước.\n"), encoding="utf-8")
    edit(directory / "agents/stock-analyst.yaml", _set(skills=["stock-review", "stock-extra"]))
    size = sum(len(skill.prompt_text) for skill in template.skills) // 3
    monkeypatch.setenv("CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS", str(size + 5))
    assert "agents/stock-analyst.yaml: skills: tổng skill ước lượng" in errors(directory)
    monkeypatch.setenv("CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS", "5000")
    load_template_dir(directory)


def test_unbound_skill_is_allowed_and_round_trips(tmp_path):
    directory = copy_sample(tmp_path, "_sample")
    (directory / "skills" / "spare-check.md").write_text(
        _skill("skill_id: spare-check\nname: Kiểm dự phòng\ndescription: Chưa agent nào dùng\n", "Ghi chú.\n"),
        encoding="utf-8")
    template = load_template_dir(directory)
    assert [s.skill_id for s in template.skills] == ["spare-check", "stock-review"]
    assert template.skills[0].required_tools == () and template.skills[0].instructions == "Ghi chú."
    export_template_dir(template, tmp_path / "out")
    assert (tmp_path / "out" / "skills" / "spare-check" / "SKILL.md").is_file()  # export luôn dạng thư mục
    assert template_digest(load_template_dir(tmp_path / "out")) == template_digest(template)


def test_skill_text_is_part_of_digest(tmp_path):
    directory = copy_sample(tmp_path, "_sample")
    before = template_digest(load_template_dir(directory))
    path = directory / SKILL
    path.write_text(path.read_text(encoding="utf-8") + "5. Bước thêm.\n", encoding="utf-8")
    assert template_digest(load_template_dir(directory)) != before


@pytest.mark.parametrize(("name", "agent", "skill"), [("_sample", "stock-analyst", "stock-review"),
                                                      ("_sample_b", "triage-lead", "ticket-triage")])
def test_samples_bind_one_skill(name, agent, skill):
    template = load_template_dir(TEMPLATES / name)
    assert [s.skill_id for s in template.skills] == [skill]
    assert {a.member_id: a.skills for a in template.agents if a.skills} == {agent: (skill,)}


def test_samples_declare_one_approval_rule_each():
    """Phase H: `_sample` khai assign_to_role cho reviewer, `_sample_b` đánh dấu sổ tay cần duyệt."""
    a, b = (load_template_dir(TEMPLATES / name) for name in SAMPLES)
    assert [(rule.kind, rule.role) for rule in a.rules.approval_rules] == [("assign_to_role", "reviewer")]
    assert not any(corpus.requires_approval for corpus in a.corpora) and not b.rules.approval_rules
    assert [corpus.corpus_id for corpus in b.corpora if corpus.requires_approval] == ["service-handbook"]
