"""Quy tắc validate chéo khi load Template (Spec 009 §1 "Quy tắc validate khi load").

Mọi vi phạm trả về dạng Issue chỉ rõ file + trường; không tự sửa Template. Vị trí file suy ra từ
layout chuẩn (agent nằm ở `agents/<member_id>.yaml`) nên Template đọc từ DB báo lỗi cùng dạng.
"""

import math
from collections.abc import Callable, Iterable

from pydantic import ValidationError

from domain.canonical import content_digest
from domain.payload_schema import schema_issues
from governance.auth.actions import ACTION_REGISTRY, ResourceType
from runtime_config import ConfigurationError, positive_number, run_budgets_from_env, token_time_budgets_from_env
from template.connectors import CONNECTORS, DIRECTORY_REF_PREFIX, McpParams, WRITE_TIERS, below_floor, default_tier, derived_tier
from template.connector_units import template_units
from template.errors import Issue, field_path, pydantic_issues
from template.definition import ORG_SELF, PROBE_ORG
from template.model import BUILTIN_TOOLS, Template, renamed_tool_hint
from template.secret_scan import scan_data, scan_file_text, scan_text

FULL_CONTEXT_MAX_ENV = "CAI_TEMPLATE_FULL_CONTEXT_MAX_TOKENS"
# Đề xuất, chưa chốt: mức tối đa cứng của platform cho một corpus full_context (ADR 010 §8).
DEFAULT_FULL_CONTEXT_MAX_TOKENS = 50_000
# Ước lượng thô, có chủ đích bảo thủ: ~3 ký tự/token (tiếng Việt có dấu tách token dày hơn
# tiếng Anh ~4 ký tự/token). Chỉ dùng để chặn corpus quá cỡ, không dùng tính chi phí.
CHARS_PER_TOKEN = 3
# Đề xuất, chưa chốt: trần token (ước lượng như trên, tính trên `Skill.prompt_text`) cho một skill
# và cho tổng các skill bind cho một agent. Skill đi vào prompt mỗi lượt model nên giữ nhỏ hơn nhiều so với corpus.
SKILL_MAX_ENV = "CAI_TEMPLATE_SKILL_MAX_TOKENS"
DEFAULT_SKILL_MAX_TOKENS = 2_000
AGENT_SKILLS_MAX_ENV = "CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS"
# Spec 063 §3: prompt native chỉ có danh sách skill (thân nạp bằng `skill_load`), nên trần tổng nâng từ 6 000 lên 12 000.
DEFAULT_AGENT_SKILLS_MAX_TOKENS = 12_000
# Spec 063 §3 (C1, đề xuất): trần byte một file trong thư mục skill (`references/`, `scripts/`, `assets/`) và cả thư mục.
SKILL_FILE_MAX_BYTES_ENV = "CAI_TEMPLATE_SKILL_FILE_MAX_BYTES"
DEFAULT_SKILL_FILE_MAX_BYTES = 1_000_000
SKILL_DIR_MAX_BYTES_ENV = "CAI_TEMPLATE_SKILL_MAX_BYTES"
DEFAULT_SKILL_DIR_MAX_BYTES = 5_000_000
# Spec 048 (đề xuất, chưa chốt): trần token (ước lượng như trên) của quy ước chung `AGENTS.md`. Văn bản này đứng trước
# instructions của **mọi** agent ở mọi lượt model nên giữ nhỏ như một skill.
SHARED_INSTRUCTIONS_MAX_ENV = "CAI_TEMPLATE_SHARED_INSTRUCTIONS_MAX_TOKENS"
DEFAULT_SHARED_INSTRUCTIONS_MAX_TOKENS = 2_000
SHARED_INSTRUCTIONS_FILE = "AGENTS.md"
# Spec 015 (Q15.4): độ sâu tối đa của chuỗi delegate (số cạnh agent → agent), validate từ env.
DELEGATION_MAX_DEPTH_ENV = "CAI_DELEGATION_MAX_DEPTH"
DEFAULT_DELEGATION_MAX_DEPTH = 3
# Spec 019 (D3): trần số vòng tranh luận của platform; Template chọn `interaction.max_rounds` ≤ trần.
DEBATE_MAX_ROUNDS_ENV = "CAI_DEBATE_MAX_ROUNDS"
DEFAULT_DEBATE_MAX_ROUNDS = 5

# Loại resource mà mỗi tiền tố tham chiếu được phép dùng; `self` dùng với mọi action.
RESOURCE_TYPES_BY_PREFIX: dict[str, frozenset[ResourceType]] = {
    "agent": frozenset({ResourceType.AGENT, ResourceType.TASK, ResourceType.MEMORY}),
    "corpus": frozenset({ResourceType.KNOWLEDGE, ResourceType.SOURCE}),
    "role": frozenset({ResourceType.TASK, ResourceType.NOTIFICATION}),
    # `source.read` trên nguồn của tool (đọc kết quả tool được trích, ví dụ người nhận task). Quyền **dùng**
    # tool không khai theo role: sinh từ `agent.execute` trên agent bind tool (Spec 016 §4, Q9e).
    "tool": frozenset({ResourceType.SOURCE}),
    # `admin.view` (Spec 013 §1), `agent.create` (Spec 014), `connector.manage` (Spec 016),
    # `role.manage` (Spec 056), `template.propose` (Spec 058), `ticket.create`/`ticket.manage` (Spec 065),
    # `space.manage` (Spec 087) trên org của chính Template.
    "org": frozenset({ResourceType.ADMIN, ResourceType.AGENT, ResourceType.CONNECTOR, ResourceType.ROLE,
                      ResourceType.SPACE, ResourceType.TEMPLATE, ResourceType.TICKET}),
}

# Action chỉ khai được trên `org:<org_id>` của chính Template (Spec 013 `admin.view`, Spec 014 `agent.create`,
# Spec 016 `connector.manage`, Spec 056 `role.manage`, Spec 058 `template.propose`, Spec 065 `ticket.*`, Spec 087
# `space.manage`); ngược lại tiền tố `org:` chỉ nhận các action này.
ORG_SCOPED_ACTIONS = frozenset({"admin.view", "agent.create", "connector.manage", "role.manage", "space.manage",
                                "template.propose", "ticket.create", "ticket.manage"})

ROLES_FILE = "roles.yaml"
CORPORA_FILE = "corpora.yaml"
TOOLS_FILE = "tools.yaml"
RULES_FILE = "rules.yaml"
TRIGGERS_FILE = "triggers.yaml"
EFFECTS_FILE = "effects.yaml"
ROOMS_FILE = "rooms.yaml"
TEMPLATE_FILE = "template.yaml"


def agent_file(member_id: str) -> str:
    return f"agents/{member_id}.yaml"


def skill_file(skill_id: str) -> str:
    return f"skills/{skill_id}/SKILL.md"


def skill_file_max_bytes() -> int:
    return positive_number(SKILL_FILE_MAX_BYTES_ENV, integer=True, default=str(DEFAULT_SKILL_FILE_MAX_BYTES))


def skill_dir_max_bytes() -> int:
    return positive_number(SKILL_DIR_MAX_BYTES_ENV, integer=True, default=str(DEFAULT_SKILL_DIR_MAX_BYTES))


def full_context_max_tokens() -> int:
    return positive_number(FULL_CONTEXT_MAX_ENV, integer=True, default=str(DEFAULT_FULL_CONTEXT_MAX_TOKENS))


def skill_max_tokens() -> int:
    return positive_number(SKILL_MAX_ENV, integer=True, default=str(DEFAULT_SKILL_MAX_TOKENS))


def agent_skills_max_tokens() -> int:
    return positive_number(AGENT_SKILLS_MAX_ENV, integer=True, default=str(DEFAULT_AGENT_SKILLS_MAX_TOKENS))


def shared_instructions_max_tokens() -> int:
    return positive_number(SHARED_INSTRUCTIONS_MAX_ENV, integer=True, default=str(DEFAULT_SHARED_INSTRUCTIONS_MAX_TOKENS))


def delegation_max_depth() -> int:
    return positive_number(DELEGATION_MAX_DEPTH_ENV, integer=True, default=str(DEFAULT_DELEGATION_MAX_DEPTH))


def debate_max_rounds() -> int:
    return positive_number(DEBATE_MAX_ROUNDS_ENV, integer=True, default=str(DEFAULT_DEBATE_MAX_ROUNDS))


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / CHARS_PER_TOKEN)


def _duplicates(items: Iterable[tuple[str, str, tuple, str]]) -> list[Issue]:
    """items: (file, id, loc, kind); ID trùng báo ở lần xuất hiện thứ hai trở đi."""
    seen: dict[str, str] = {}
    issues = []
    for file, key, loc, kind in items:
        if key in seen:
            issues.append(Issue(file, field_path(loc), f"{kind} '{key}' trùng với ID đã khai ở {seen[key]}"))
        else:
            seen[key] = file
    return issues


def _cycles(parents: dict[str, str | None], report: Callable[[str, list[str]], Issue]) -> list[Issue]:
    """Báo mỗi vòng một lần, tại node có ID nhỏ nhất trong vòng."""
    issues = []
    for start in sorted(parents):
        path, node = [start], parents[start]
        while node is not None and node in parents and node not in path:
            path.append(node)
            node = parents[node]
        if node == start and start == min(path):
            issues.append(report(start, [*path, start]))
    return issues


def _graph_cycles(edges: dict[str, tuple[str, ...]]) -> list[list[str]]:
    """Vòng trong đồ thị delegate (một node có nhiều cạnh); trả mỗi vòng một lần."""
    found, seen_keys = [], set()

    def visit(node: str, stack: list[str]) -> None:
        for nxt in edges.get(node, ()):
            if nxt in stack:
                cycle = stack[stack.index(nxt):]
                key = frozenset(cycle)
                if key not in seen_keys:
                    seen_keys.add(key)
                    found.append([*cycle, nxt])
            elif nxt in edges:
                visit(nxt, [*stack, nxt])

    for start in sorted(edges):
        visit(start, [start])
    return found


def _longest_chain(start: str, edges: dict[str, tuple[str, ...]]) -> list[str]:
    """Chuỗi delegate dài nhất bắt đầu từ `start` (đồ thị đã không vòng); chọn nhánh theo ID tăng dần."""
    best = [start]
    for nxt in sorted(edges.get(start, ())):
        if nxt in edges:
            chain = [start, *_longest_chain(nxt, edges)]
            if len(chain) > len(best):
                best = chain
    return best


def _depth_issues(edges: dict[str, tuple[str, ...]], max_depth: int) -> list[Issue]:
    """Chuỗi delegate vượt `CAI_DELEGATION_MAX_DEPTH` cạnh; báo ở agent đầu chuỗi (không ai giao việc cho nó)."""
    targets = {target for items in edges.values() for target in items}
    issues = []
    for start in sorted(edges):
        if start in targets:
            continue
        chain = _longest_chain(start, edges)
        if len(chain) - 1 > max_depth:
            issues.append(Issue(agent_file(start), "delegates",
                                f"chuỗi delegate sâu {len(chain) - 1} cấp, vượt {DELEGATION_MAX_DEPTH_ENV}="
                                f"{max_depth}: {' → '.join(chain)}"))
    return issues


def _connector_issues(file: str, loc: tuple, connector: str, params: dict, usage: str, template: Template) -> list[Issue]:
    spec = CONNECTORS.get(connector)
    if spec is None:
        return [Issue(file, field_path((*loc, "connector")), f"connector '{connector}' không có trong connector library ({', '.join(sorted(CONNECTORS))})")]
    if usage not in spec.usages:
        return [Issue(file, field_path((*loc, "connector")), f"connector '{connector}' không dùng được cho {usage}")]
    try:
        parsed = spec.params.model_validate(params)
    except ValidationError as exc:
        return pydantic_issues(file, exc, (*loc, "params"))
    # File mà tham số trỏ tới phải có trong Template (dữ liệu fixture / định nghĩa chỉ số).
    for field in ("path", "definitions"):
        referenced = getattr(parsed, field, None)
        if referenced is not None and referenced not in template.files:
            return [Issue(file, field_path((*loc, "params", field)), f"file fixture '{referenced}' không tồn tại trong Template")]
    return []


SANDBOX_TOOL = "sandbox_run"
# Provider model có sandbox chạy code (Spec 024: OpenAI Code Interpreter). Backend docker (Spec 031 §2) chạy trên
# hạ tầng platform nên không ràng buộc provider model.
SANDBOX_MODEL_PROVIDERS = frozenset({"openai"})


def sandbox_enabled() -> bool:
    """`CAI_SANDBOX_BACKEND` hiện hành khác `off` (đọc lúc seed/lưu Template)."""
    from harness.runtime.sandbox.config import sandbox_backend

    return sandbox_backend() != "off"


def validate_template(
    template: Template, *, model_refs: set[str], full_context_max: int,
    skill_max: int | None = None, agent_skills_max: int | None = None, max_delegation_depth: int | None = None,
    max_debate_rounds: int | None = None, model_providers: dict[str, str] | None = None,
    sandbox_on: bool | None = None, run_budget_ceilings: tuple[int, int] | None = None,
    shared_max: int | None = None,
) -> list[Issue]:
    """`model_providers` (model_ref → provider): có thì kiểm `sandbox_run` chỉ bind cho agent model OpenAI.
    `run_budget_ceilings` (lượt model, token của một run; Spec 036): trần env cho `budget` của agent; None = đọc env khi
    có agent khai `budget`.
    `sandbox_on`: None = đọc `CAI_SANDBOX_BACKEND` khi có agent bind `sandbox_run` (Spec 024: `off` → từ chối)."""
    max_delegation_depth = max_delegation_depth if max_delegation_depth is not None else delegation_max_depth()
    max_debate_rounds = max_debate_rounds if max_debate_rounds is not None else debate_max_rounds()
    skill_max = skill_max if skill_max is not None else skill_max_tokens()
    agent_skills_max = agent_skills_max if agent_skills_max is not None else agent_skills_max_tokens()
    issues: list[Issue] = []
    role_ids = {role.role_id for role in template.roles}
    agents = {agent.member_id: agent for agent in template.agents}
    corpus_ids = {corpus.corpus_id for corpus in template.corpora}
    outline_ids = {corpus.corpus_id for corpus in template.corpora if corpus.strategy == "outline"}
    tool_ids = {tool.tool_id for tool in template.tools}
    effect_types = {effect.effect_type for effect in template.effects}
    skills = {skill.skill_id: skill for skill in template.skills}
    write_tools = write_tool_tiers(template)

    # ID duy nhất; role và agent chung một không gian tên member.
    issues += _duplicates(
        [(ROLES_FILE, r.role_id, ("roles", i, "role_id"), "ID") for i, r in enumerate(template.roles)]
        + [(agent_file(a.member_id), a.member_id, ("member_id",), "ID") for a in template.agents]
    )
    issues += _duplicates((CORPORA_FILE, c.corpus_id, ("corpora", i, "corpus_id"), "corpus_id") for i, c in enumerate(template.corpora))
    issues += _duplicates((TOOLS_FILE, t.tool_id, ("tools", i, "tool_id"), "tool_id") for i, t in enumerate(template.tools))
    issues += _duplicates(
        [(RULES_FILE, r.rule_id, ("interactions", i, "rule_id"), "rule_id") for i, r in enumerate(template.rules.interactions)]
        + [(RULES_FILE, r.rule_id, ("evidence", i, "rule_id"), "rule_id") for i, r in enumerate(template.rules.evidence)]
    )
    issues += _duplicates((TRIGGERS_FILE, t.trigger_id, ("triggers", i, "trigger_id"), "trigger_id") for i, t in enumerate(template.triggers))
    issues += _duplicates((EFFECTS_FILE, e.effect_type, ("effects", i, "effect_type"), "effect_type") for i, e in enumerate(template.effects))
    issues += _duplicates((skill_file(s.skill_id), s.skill_id, ("skill_id",), "skill_id") for s in template.skills)

    def resource_exists(prefix: str, key: str) -> bool:
        return {"agent": key in agents, "corpus": key in corpus_ids, "role": key in role_ids, "tool": key in tool_ids,
                "org": key == template.org_id}[prefix]

    # Role của con người. Định nghĩa (Spec 087) khai `org:self`; bản dựng thử mang org `PROBE_ORG`.
    own_org = ORG_SELF if template.org_id == PROBE_ORG else f"org:{template.org_id}"
    units = template_units(template.tools)
    for i, role in enumerate(template.roles):
        loc = ("roles", i)
        # Spec 069: policy role chỉ khai trên đơn vị có tool MCP trong Template (gõ sai đơn vị thì không chặn gì).
        for unit in role.connectors:
            if unit not in units:
                known = ", ".join(sorted(units)) or "không có"
                issues.append(Issue(ROLES_FILE, field_path((*loc, "connectors", unit)),
                                    f"'{unit}' không phải đơn vị connector của tool MCP nào trong Template (đang có: {known})"))
        if role.reports_to is not None:
            if role.reports_to in agents:
                issues.append(Issue(ROLES_FILE, field_path((*loc, "reports_to")), f"con người không báo cáo cho agent '{role.reports_to}'"))
            elif role.reports_to not in role_ids:
                issues.append(Issue(ROLES_FILE, field_path((*loc, "reports_to")), f"role '{role.reports_to}' không tồn tại"))
        for j, permission in enumerate(role.permissions):
            ploc = field_path((*loc, "permissions", j, "resource"))
            resource_type = ACTION_REGISTRY[permission.action].resource_type
            org_scoped = permission.action.value in ORG_SCOPED_ACTIONS
            if permission.action.value == "tool.execute":
                # Spec 016 §4 (Q9e): quyền dùng tool = agent.execute trên agent bind tool; không cấp theo role.
                issues.append(Issue(ROLES_FILE, ploc, "tool.execute không khai theo role: quyền dùng tool sinh từ "
                                                      "agent.execute trên agent được bind tool đó"))
                continue
            if permission.resource == "self":
                if org_scoped:
                    issues.append(Issue(ROLES_FILE, ploc, f"action {permission.action.value} cần resource {own_org}"))
                continue
            prefix, key = permission.resource.split(":", 1)
            if org_scoped != (prefix == "org"):
                issues.append(Issue(ROLES_FILE, ploc, f"action {permission.action.value} không áp dụng cho resource {prefix}:"))
                continue
            if prefix == "org" and not resource_exists(prefix, key):
                issues.append(Issue(ROLES_FILE, ploc, f"org '{key}' không phải org của Template (dùng {own_org})"))
            elif not resource_exists(prefix, key):
                issues.append(Issue(ROLES_FILE, ploc, f"{prefix} '{key}' không tồn tại"))
            if resource_type not in RESOURCE_TYPES_BY_PREFIX[prefix]:
                issues.append(Issue(ROLES_FILE, ploc, f"action {permission.action.value} không áp dụng cho resource {prefix}:"))
    issues += _cycles(
        {r.role_id: r.reports_to for r in template.roles},
        lambda start, path: Issue(ROLES_FILE, field_path(("roles", [r.role_id for r in template.roles].index(start), "reports_to")),
                                  f"vòng báo cáo: {' → '.join(path)}"),
    )

    # Agent member.
    for agent in template.agents:
        file = agent_file(agent.member_id)
        if agent.supervisor_role in agents:
            issues.append(Issue(file, "supervisor_role", f"supervisor_role phải là role của con người, '{agent.supervisor_role}' là agent"))
        elif agent.supervisor_role not in role_ids:
            issues.append(Issue(file, "supervisor_role", f"role '{agent.supervisor_role}' không tồn tại"))
        if agent.reports_to is not None and agent.reports_to not in agents:
            detail = "là role; người giám sát khai ở supervisor_role" if agent.reports_to in role_ids else "không tồn tại"
            issues.append(Issue(file, "reports_to", f"agent '{agent.reports_to}' {detail}"))
        if agent.model_ref not in model_refs:
            issues.append(Issue(file, "model_ref", f"model_ref '{agent.model_ref}' không có trong configs/models.json"))
        # Graph hợp nhất (Spec 015): agent bất kỳ được delegate, bind tool connector (ADR 011 D12 sửa)
        # và effect; chỉ giữ luật tham chiếu, không tự delegate, không vòng và độ sâu.
        seen_targets: set[str] = set()
        for j, target in enumerate(agent.delegates):
            if target == agent.member_id:
                issues.append(Issue(file, f"delegates[{j}]", "agent không delegate cho chính mình"))
            elif target not in agents:
                issues.append(Issue(file, f"delegates[{j}]", f"member '{target}' không tồn tại hoặc không phải agent"))
            elif target in seen_targets:
                issues.append(Issue(file, f"delegates[{j}]", f"agent '{target}' khai trùng"))
            seen_targets.add(target)
        for j, tool in enumerate(agent.tools):
            if tool not in tool_ids:
                hint = renamed_tool_hint(tool)
                issues.append(Issue(file, f"tools[{j}]", hint or f"tool '{tool}' chưa được binding trong tools.yaml"))
            elif tool == SANDBOX_TOOL:
                issues += _sandbox_issues(file, f"tools[{j}]", agent, model_providers, sandbox_on)
                if sandbox_on is None:
                    try:
                        sandbox_on = sandbox_enabled()
                    except ConfigurationError:
                        sandbox_on = False  # cấu hình sai đã báo trong _sandbox_issues
        for j, corpus in enumerate(agent.corpora):
            if corpus not in corpus_ids:
                issues.append(Issue(file, f"corpora[{j}]", f"corpus '{corpus}' không tồn tại"))
            elif corpus in outline_ids and "knowledge_read" not in agent.tools:
                # Spec 053: agent chỉ thấy mục lục; nội dung section đọc qua knowledge_read(section_refs) (Spec 063).
                issues.append(Issue(file, f"corpora[{j}]", f"corpus outline '{corpus}' cần tool knowledge_read để "
                                                           "đọc section"))
        for j, effect_type in enumerate(agent.effects):
            if effect_type not in effect_types:
                issues.append(Issue(file, f"effects[{j}]", f"effect '{effect_type}' không có trong effects.yaml"))
        issues += _agent_skill_issues(file, agent, skills, agent_skills_max)
        issues += _interaction_issues(file, agent, agents, max_debate_rounds)
        if agent.budget is not None:
            if run_budget_ceilings is None:
                run_budget_ceilings = (run_budgets_from_env()[0], token_time_budgets_from_env()[0])
            issues += _budget_issues(file, agent.budget, run_budget_ceilings)
    issues += _cycles(
        {a.member_id: a.reports_to for a in template.agents},
        lambda start, path: Issue(agent_file(start), "reports_to", f"vòng báo cáo: {' → '.join(path)}"),
    )
    delegate_edges = {a.member_id: tuple(t for t in a.delegates if t in agents) for a in template.agents}
    cycles = _graph_cycles(delegate_edges)
    for cycle in cycles:
        issues.append(Issue(agent_file(cycle[0]), "delegates", f"vòng delegate: {' → '.join(cycle)}"))
    if not cycles:
        issues += _depth_issues(delegate_edges, max_delegation_depth)

    # Corpus: connector, cap full_context/outline (cùng mức tối đa platform, Spec 053 §1), reader.
    for i, corpus in enumerate(template.corpora):
        loc = ("corpora", i)
        issues += _connector_issues(CORPORA_FILE, (*loc, "source"), corpus.source.connector, corpus.source.params, "corpus", template)
        if corpus.strategy in ("full_context", "outline") and corpus.max_tokens is not None:
            if corpus.max_tokens > full_context_max:
                issues.append(Issue(CORPORA_FILE, field_path((*loc, "max_tokens")),
                                    f"max_tokens {corpus.max_tokens} vượt mức tối đa của platform {full_context_max}"))
            path = corpus.source.params.get("path")
            if corpus.source.connector == "fixture_file" and path in template.files:
                size = estimate_tokens(template.files[path])
                if size > min(corpus.max_tokens, full_context_max):
                    issues.append(Issue(CORPORA_FILE, field_path((*loc, "max_tokens")),
                                        f"nội dung '{path}' ước lượng {size} token, vượt cap {min(corpus.max_tokens, full_context_max)}"))
        for j, reader in enumerate(corpus.readers):
            if reader not in role_ids:
                issues.append(Issue(CORPORA_FILE, field_path((*loc, "readers", j)), f"role '{reader}' không tồn tại"))
        if corpus.requires_approval and corpus.strategy != "indexed":
            # full_context nạp nguyên văn đầu run, không qua bước truy xuất để dừng chờ duyệt (v1); outline chưa hỗ trợ
            # (Spec 053 §1).
            issues.append(Issue(CORPORA_FILE, field_path((*loc, "requires_approval")),
                                "requires_approval chỉ hỗ trợ corpus indexed (truy xuất qua knowledge_search)"))

    for i, tool in enumerate(template.tools):
        if tool.connector is not None:
            usage = "metrics" if tool.tool_id in BUILTIN_TOOLS else "tool"
            issues += _connector_issues(TOOLS_FILE, ("tools", i), tool.connector, tool.params, usage, template)
        if tool.result == "file" and (tool.connector != "mcp" or tool.tool_id in BUILTIN_TOOLS or tool.tool_id in write_tools):
            # Spec 024 §2: chỉ kết quả tool connector đọc (R/RX) lưu thành file của run.
            issues.append(Issue(TOOLS_FILE, field_path(("tools", i, "result")),
                                "result: file chỉ dùng cho tool connector mcp đọc (tier R/RX)"))
    issues += _manifest_issues(template)

    # Rules.
    for i, rule in enumerate(template.rules.interactions):
        for field in ("assigner", "assignee"):
            prefix, key = getattr(rule, field).split(":", 1)
            if not resource_exists(prefix, key):
                issues.append(Issue(RULES_FILE, field_path(("interactions", i, field)), f"{prefix} '{key}' không tồn tại"))
    seen_roles: set[str] = set()
    for i, rule in enumerate(template.rules.approval_rules):
        loc = field_path(("approval_rules", i, "role"))
        if rule.role not in role_ids:
            issues.append(Issue(RULES_FILE, loc, f"role '{rule.role}' không tồn tại"))
        elif rule.role in seen_roles:
            issues.append(Issue(RULES_FILE, loc, f"role '{rule.role}' đã có approval rule {rule.kind}"))
        seen_roles.add(rule.role)
    for i, rule in enumerate(template.rules.evidence):
        for j, requirement in enumerate(rule.require):
            if requirement.tool not in tool_ids:
                issues.append(Issue(RULES_FILE, field_path(("evidence", i, "require", j, "tool")),
                                    renamed_tool_hint(requirement.tool)
                                    or f"tool '{requirement.tool}' chưa được binding trong tools.yaml"))

    for i, trigger in enumerate(template.triggers):
        if trigger.target not in agents:
            issues.append(Issue(TRIGGERS_FILE, field_path(("triggers", i, "target")), f"agent '{trigger.target}' không tồn tại"))

    # Spec 091 §2, §5: binding tool ghi mang `approval` / `attendee_field` của effect ngầm; tool đọc không có effect.
    for i, binding in enumerate(template.tools):
        for name in ("approval", "attendee_field"):
            if getattr(binding, name) is not None and binding.tool_id not in write_tools:
                issues.append(Issue(TOOLS_FILE, field_path(("tools", i, name)),
                                    f"{name} chỉ dùng cho tool ghi (tool connector tier W/X)"))
        if binding.attendee_field is not None and binding.tool_id in write_tools:
            issues += _attendee_issues(template, binding.tool_id, binding.attendee_field,
                                       TOOLS_FILE, field_path(("tools", i, "attendee_field")))

    for i, effect in enumerate(template.effects):
        if effect.kind == "task" and effect.effect_type in write_tools:
            # Spec 091 §2: tool ghi là effect ngầm có effect_type = tool_id.
            issues.append(Issue(EFFECTS_FILE, field_path(("effects", i, "effect_type")),
                                f"effect_type '{effect.effect_type}' trùng tool ghi trong tools.yaml"))
        if effect.kind == "tool":
            # Spec 022 §2: effect gọi tool ghi; tool phải tồn tại, là tool connector tier W/X.
            loc = field_path(("effects", i, "tool"))
            if effect.tool not in tool_ids:
                issues.append(Issue(EFFECTS_FILE, loc, f"tool '{effect.tool}' chưa được binding trong tools.yaml"))
            elif effect.tool not in write_tools:
                issues.append(Issue(EFFECTS_FILE, loc, f"tool '{effect.tool}' không phải tool ghi (tier W/X); "
                                                       "effect kind: tool chỉ trỏ tới tool W/X"))
            elif effect.attendee_field is not None:
                issues += _attendee_issues(template, effect.tool, effect.attendee_field,
                                           EFFECTS_FILE, field_path(("effects", i, "attendee_field")))
        elif effect.recipient_role not in role_ids:
            issues.append(Issue(EFFECTS_FILE, field_path(("effects", i, "recipient_role")), f"role '{effect.recipient_role}' không tồn tại"))
        if not effect.requires_approval:
            issues.append(Issue(EFFECTS_FILE, field_path(("effects", i, "requires_approval")),
                                "requires_approval: false chưa được hỗ trợ (ADR 009: phê duyệt trước mọi effect)"))
            if effect.always_ask_human:
                # Spec 054 §7: "luôn cần người duyệt" chỉ có nghĩa khi effect cần duyệt.
                issues.append(Issue(EFFECTS_FILE, field_path(("effects", i, "always_ask_human")),
                                    "always_ask_human: true cần requires_approval: true"))

    # Skill: tool cần dùng phải có binding, cap từng skill và secret. Skill không agent nào bind vẫn hợp
    # lệ (catalog); loader chưa có kênh cảnh báo nên không báo.
    for skill in template.skills:
        file = skill_file(skill.skill_id)
        for j, tool in enumerate(skill.required_tools):
            if tool not in tool_ids:
                issues.append(Issue(file, f"required_tools[{j}]", f"tool '{tool}' chưa được binding trong tools.yaml"))
        size = estimate_tokens(skill.prompt_text)
        if size > skill_max:
            issues.append(Issue(file, "instructions", f"skill ước lượng {size} token, vượt cap {skill_max}"))
        issues += [Issue(file, field_path(loc), reason) for loc, reason in scan_data(skill.model_dump(mode="json"))]
        issues += _skill_size_issues(skill)

    issues += _shared_instruction_issues(template, shared_max)
    issues += _room_issues(template, role_ids, agents)
    issues += _artifact_issues(template, role_ids)

    for path, text in sorted(template.files.items()):
        reason = scan_file_text(text)
        if reason:
            issues.append(Issue(path, "", reason))
    return issues


def _room_issues(template: Template, role_ids: set[str], agents: dict) -> list[Issue]:
    """Phòng (Spec 055 §1): `id` không trùng; role là role của con người, agent là agent của Template, không khai trùng;
    `lead ∈ agents`; agent khác lead phải nằm trong `delegates` của lead (lead giao được; không bắt buộc ngược lại)."""
    issues = _duplicates((ROOMS_FILE, room.id, ("rooms", i, "id"), "id phòng") for i, room in enumerate(template.rooms))
    for i, room in enumerate(template.rooms):
        loc = ("rooms", i)
        for field, known, kind in (("roles", role_ids, "role"), ("agents", agents, "agent")):
            seen: set[str] = set()
            for j, ref in enumerate(getattr(room, field)):
                path = field_path((*loc, field, j))
                if ref in seen:
                    issues.append(Issue(ROOMS_FILE, path, f"{kind} '{ref}' khai trùng"))
                elif ref not in known:
                    issues.append(Issue(ROOMS_FILE, path, f"{kind} '{ref}' không tồn tại"))
                seen.add(ref)
        if room.lead not in room.agents:
            issues.append(Issue(ROOMS_FILE, field_path((*loc, "lead")), f"lead '{room.lead}' phải nằm trong agents của phòng"))
            continue
        lead = agents.get(room.lead)
        if lead is None:
            continue  # đã báo ở agents
        for j, ref in enumerate(room.agents):
            if ref != room.lead and ref in agents and ref not in lead.delegates:
                issues.append(Issue(ROOMS_FILE, field_path((*loc, "agents", j)),
                                    f"agent '{ref}' không nằm trong delegates của lead '{room.lead}'"))
    return issues


def _artifact_issues(template: Template, role_ids: set[str]) -> list[Issue]:
    """Artifact của Template (Spec 068 §2): `artifact_key` không trùng, `roles` là role của Template, `sources` (§7.2) là
    tool đọc bind cho agent của Template (không tool ghi, không `result: file`; `args` kiểm theo inputSchema lúc làm
    mới), và HTML qua `artifact_html_problem` (rỗng, quá dài, tài liệu đầy đủ, tham chiếu mạng, bộ nhớ trình duyệt) — kiểm
    khi có byte (Template đọc từ thư mục); Template dựng từ DB đã kiểm lúc seed. Lỗi chỉ đúng file thẻ."""
    from harness.runtime.types import parse_artifact_header, artifact_html_problem

    issues = _duplicates((w.file.path, w.artifact_key, ("artifact_key",), "artifact_key") for w in template.artifacts)
    for artifact in template.artifacts:
        for j, role in enumerate(artifact.roles):
            if role not in role_ids:
                issues.append(Issue(artifact.file.path, f"roles[{j}]", f"role '{role}' không tồn tại"))
        for j, source in enumerate(artifact.sources):
            problem = artifact_source_problem(template, source.agent_id, source.tool_id)
            if problem:
                issues.append(Issue(artifact.file.path, f"sources[{j}]", problem))
        content = template.skill_blob(artifact.file.sha256)
        if content is None:
            continue
        _, html = parse_artifact_header(content.decode("utf-8", errors="replace"))
        problem = artifact_html_problem(html)
        if problem:
            issues.append(Issue(artifact.file.path, "", problem))
    return issues


def _shared_instruction_issues(template: Template, shared_max: int | None) -> list[Issue]:
    """Quy ước chung `AGENTS.md` (Spec 048): không chỉ khoảng trắng, trong cap, không chứa secret."""
    text = template.shared_instructions
    if not text:
        return []
    if not text.strip():
        return [Issue(SHARED_INSTRUCTIONS_FILE, "", "AGENTS.md rỗng; bỏ file nếu Template không có quy ước chung")]
    shared_max = shared_max if shared_max is not None else shared_instructions_max_tokens()
    issues = []
    size = estimate_tokens(text)
    if size > shared_max:
        issues.append(Issue(SHARED_INSTRUCTIONS_FILE, "", f"quy ước chung ước lượng {size} token, vượt cap {shared_max} "
                                                          f"({SHARED_INSTRUCTIONS_MAX_ENV})"))
    # Cùng luật secret như thân skill (prompt đi tới model ở mọi lượt).
    reason = scan_text(text)
    if reason:
        issues.append(Issue(SHARED_INSTRUCTIONS_FILE, "", reason))
    return issues


def _manifest_issues(template: Template) -> list[Issue]:
    """Manifest tool connector (Spec 012 §3): mỗi binding `mcp` có đúng một manifest khớp, và ngược lại.

    Discovery ghi manifest lúc seed/validate; ở đây chỉ kiểm tính nhất quán (Template đọc từ DB hay
    đã sửa qua config editor cũng qua cùng luật): tool tồn tại đúng tên, inputSchema nằm trong tập
    con JSON Schema được hỗ trợ và khớp digest, server không tự khai `destructiveHint: true`.
    """
    issues: list[Issue] = []
    manifests: dict[str, list[int]] = {}
    for j, manifest in enumerate(template.tool_manifests):
        manifests.setdefault(manifest.tool_id, []).append(j)
    bindings = {tool.tool_id: (i, tool) for i, tool in enumerate(template.tools)}
    for tool_id, positions in manifests.items():
        binding = bindings.get(tool_id)
        if binding is None or binding[1].connector != "mcp":
            issues.append(Issue(TOOLS_FILE, f"tool_manifests[{positions[0]}]", f"manifest của '{tool_id}' không có binding mcp"))
        elif len(positions) > 1:
            issues.append(Issue(TOOLS_FILE, f"tool_manifests[{positions[1]}]", f"manifest của '{tool_id}' bị trùng"))
    for tool_id, (i, binding) in bindings.items():
        if binding.connector != "mcp" or tool_id in BUILTIN_TOOLS:
            continue  # built-in bind mcp đã bị báo ở _connector_issues
        try:
            params = McpParams.model_validate(binding.params)
        except ValidationError:
            continue  # lỗi tham số đã báo ở _connector_issues
        loc = ("tools", i, "params")
        positions = manifests.get(tool_id)
        if not positions:
            issues.append(Issue(TOOLS_FILE, field_path((*loc, "remote_tool")),
                                "chưa có manifest discover từ MCP server (seed/validate cần server truy cập được)"))
            continue
        manifest = template.tool_manifests[positions[0]]
        if manifest.remote_tool != params.remote_tool:
            issues.append(Issue(TOOLS_FILE, field_path((*loc, "remote_tool")),
                                f"manifest là của tool '{manifest.remote_tool}', không khớp binding"))
        problems = schema_issues(manifest.input_schema)
        if problems:
            issues.append(Issue(TOOLS_FILE, field_path((*loc, "remote_tool")),
                                "inputSchema không hợp lệ hoặc ngoài tập con JSON Schema được hỗ trợ: " + "; ".join(problems)))
        elif manifest.input_schema_digest != content_digest(manifest.input_schema):
            issues.append(Issue(TOOLS_FILE, field_path((*loc, "remote_tool")), "digest inputSchema của manifest không khớp"))
        if params.risk_tier is not None and below_floor(params.risk_tier, manifest.annotations):
            # Spec 091 §1 (ADR 017): annotation của server đặt sàn tier; Template chỉ được bằng hoặc cao hơn.
            issues.append(Issue(TOOLS_FILE, field_path((*loc, "risk_tier")),
                                f"server khai '{params.remote_tool}' là tier {derived_tier(manifest.annotations)} "
                                f"({_hints(manifest.annotations)}); không bind được tier {params.risk_tier} thấp hơn"))
    return issues


def _hints(annotations: dict) -> str:
    return ", ".join(f"{name}: {str(annotations[name]).lower()}"
                     for name in ("readOnlyHint", "destructiveHint", "openWorldHint") if name in annotations) or "không khai"


def fill_tiers(template: Template) -> Template:
    """Spec 091 §1: điền `risk_tier` suy ra từ annotation của manifest đã pin cho binding `mcp` không khai tier.

    Discover (seed) điền trước kèm tier của mục danh mục; bước này phủ binding bị xóa tier ở màn sửa Template. Binding
    đã có tier giữ nguyên, nên version cũ không đổi nội dung/digest."""
    manifests = {manifest.tool_id: manifest for manifest in template.tool_manifests}
    tools = []
    changed = False
    for binding in template.tools:
        manifest = manifests.get(binding.tool_id)
        if (binding.connector == "mcp" and manifest is not None and binding.tool_id not in BUILTIN_TOOLS
                and binding.params.get("risk_tier") is None):
            binding = binding.model_copy(update={"params": {**binding.params,
                                                            "risk_tier": default_tier(manifest.annotations)}})
            changed = True
        tools.append(binding)
    return template.model_copy(update={"tools": tuple(tools)}) if changed else template


def _attendee_issues(template: Template, tool_id: str, field: str, file: str, path: str) -> list[Issue]:
    """Spec 057 §5: đối số chứa email người được mời phải là đối số chuỗi của tool (theo manifest đã pin)."""
    manifest = next((m for m in template.tool_manifests if m.tool_id == tool_id), None)
    spec = (manifest.input_schema.get("properties") or {}).get(field) if manifest is not None else None
    if manifest is not None and (not isinstance(spec, dict) or spec.get("type") != "string"):
        return [Issue(file, path, f"tool '{tool_id}' không có đối số chuỗi '{field}'")]
    return []


def binding_connector(binding) -> str | None:
    """`connector_id` của binding `mcp` trỏ mục danh mục (`server_ref: directory:<id>`); None nếu không."""
    if binding.connector != "mcp":
        return None
    ref = str(binding.params.get("server_ref") or "")
    return ref[len(DIRECTORY_REF_PREFIX):] if ref.startswith(DIRECTORY_REF_PREFIX) else None


def agent_connectors(template: Template, agent) -> set[str]:
    """Connector mà agent dùng: qua tool gọi trực tiếp và tool ghi của effect `kind: tool` (Spec 039)."""
    bindings = {binding.tool_id: binding for binding in template.tools}
    effects = {effect.effect_type: effect for effect in template.effects}
    tools = [*agent.tools, *(effects[e].tool for e in agent.effects
                             if e in effects and effects[e].kind == "tool" and effects[e].tool)]
    return {connector for tool in tools if tool in bindings
            for connector in [binding_connector(bindings[tool])] if connector is not None}


# Tham số binding chỉ là phạm vi tài nguyên (Spec 039): hai binding chỉ khác các tham số này là bản sao theo agent.
SCOPE_PARAMS = ("allowed_folders",)


def template_warnings(template: Template) -> list[Issue]:
    """Cảnh báo không chặn seed (Spec 039): cấu hình hợp lệ nhưng nên sửa.

    - Binding `mcp` trùng nhau, chỉ khác phạm vi (`allowed_folders`): khai tool một lần, phạm vi chuyển sang
      `connector_scopes` của agent.
    - Agent khai `connector_scopes` cho connector mà không tool/effect nào của agent dùng (phạm vi thừa, có thể gõ sai).
    - `default_scopes` (Spec 047) cho connector mà không tool nào của Template dùng.
    - Effect `kind: tool` khai trong `effects.yaml` (cách cũ): tool ghi nay liệt kê thẳng trong `tools` của agent (Spec 091 §2).
    """
    issues: list[Issue] = []
    for i, effect in enumerate(template.effects):
        if effect.kind == "tool":
            issues.append(Issue(EFFECTS_FILE, field_path(("effects", i, "kind")),
                                f"effect kind: tool là cách cũ: liệt kê tool '{effect.tool}' trong tools của agent, "
                                "khai approval/attendee_field trên binding (Spec 091)"))
    groups: dict[str, list[str]] = {}
    for binding in template.tools:
        if binding.connector != "mcp" or not any(binding.params.get(name) for name in SCOPE_PARAMS):
            continue
        key = content_digest({"connector": binding.connector, "result": binding.result,
                              "params": {k: v for k, v in binding.params.items() if k not in SCOPE_PARAMS}})
        groups.setdefault(key, []).append(binding.tool_id)
    for tool_ids in groups.values():
        if len(tool_ids) > 1:
            issues.append(Issue(TOOLS_FILE, "tools", f"{len(tool_ids)} binding chỉ khác phạm vi ({', '.join(tool_ids)}): "
                                                     "khai tool một lần và đặt phạm vi ở connector_scopes của agent (Spec 039)"))
    for agent in template.agents:
        used = agent_connectors(template, agent)
        for connector in agent.connector_scopes:
            if connector not in used:
                issues.append(Issue(agent_file(agent.member_id), f"connector_scopes.{connector}",
                                    f"agent không dùng tool nào của connector '{connector}'"))
    connectors = {binding_connector(binding) for binding in template.tools}
    for connector in template.default_scopes:
        if connector not in connectors:
            issues.append(Issue(TEMPLATE_FILE, f"default_scopes.{connector}",
                                f"Template không có tool nào của connector '{connector}'"))
    return issues


def write_tool_tiers(template: Template) -> dict[str, str]:
    """`tool_id` → tier của các binding `mcp` khai tier ghi (W/X, Spec 022); tham số sai thì bỏ qua (báo ở chỗ khác)."""
    tiers: dict[str, str] = {}
    for binding in template.tools:
        if binding.connector != "mcp" or binding.tool_id in BUILTIN_TOOLS:
            continue
        # Chưa điền tier (chưa có manifest) coi là tool ghi, như `McpParams.writes`.
        tier = binding.params.get("risk_tier") or "X"
        if tier in WRITE_TIERS:
            tiers[binding.tool_id] = str(tier)
    return tiers


def artifact_source_problem(template: Template, agent_id: str, tool_id: str) -> str | None:
    """Lý do tool không làm nguồn số liệu làm mới được của artifact (Spec 068 §7), None = dùng được: agent có trong
    Template, tool bind cho agent đó, là tool connector `mcp` đọc (không phải tool ghi) và binding không `result: file`
    (kết quả vào file, không có JSON để thẻ vẽ). Một luật cho `check_template` (thẻ Template), lúc ghim thẻ cá nhân và
    cổng `McpToolGateway.source_problem` của `artifact_render` / "Làm mới"."""
    agent = next((item for item in template.agents if item.member_id == agent_id), None)
    if agent is None:
        return f"agent '{agent_id}' không có trong Template"
    binding = next((item for item in template.tools if item.tool_id == tool_id), None)
    if binding is None or tool_id not in agent.tools:
        return f"tool '{tool_id}' không được bind cho agent '{agent_id}'"
    if binding.connector != "mcp":
        return f"tool '{tool_id}' không phải tool connector (chỉ tool connector đọc mới làm nguồn số liệu)"
    tier = write_tool_tiers(template).get(tool_id)
    if tier is not None:
        return f"tool '{tool_id}' là tool ghi (tier {tier}), không làm nguồn số liệu"
    if binding.result == "file":
        return f"tool '{tool_id}' khai result: file (kết quả vào file của run, không có JSON để thẻ vẽ)"
    return None


def destructive_hint(annotations: dict) -> bool:
    """Server tự khai tool có thể phá dữ liệu. Chỉ dùng để từ chối (phòng thủ), không bao giờ để cấp gì."""
    return annotations.get("destructiveHint") is True


def _sandbox_issues(file: str, path: str, agent, model_providers: dict[str, str] | None,
                    sandbox_on: bool | None) -> list[Issue]:
    """`sandbox_run` (Spec 024 §1, Spec 031 §2, acceptance 1, 6): backend hosted chỉ cho agent model OpenAI; backend
    docker/agentcore chạy trên hạ tầng platform nên không ràng buộc provider. Deployment tắt sandbox thì từ chối (không
    lặng lẽ bỏ tool)."""
    from harness.runtime.sandbox.config import EXEC_BACKENDS, sandbox_backend

    issues = []
    try:
        backend = sandbox_backend()
    except ConfigurationError as exc:
        return [Issue(file, path, f"{SANDBOX_TOOL}: {exc}")]
    provider = (model_providers or {}).get(agent.model_ref)
    if model_providers is not None and backend not in EXEC_BACKENDS and provider is not None \
            and provider not in SANDBOX_MODEL_PROVIDERS:
        issues.append(Issue(file, path, f"{SANDBOX_TOOL} backend hosted chỉ bind được cho agent dùng model provider "
                                        f"openai (model_ref '{agent.model_ref}' là {provider})"))
    if sandbox_on is None:
        sandbox_on = backend != "off"
    if not sandbox_on:
        issues.append(Issue(file, path, f"{SANDBOX_TOOL} cần sandbox được bật ở deployment "
                                        "(CAI_SANDBOX_BACKEND=docker|agentcore|openai_code_interpreter); hiện là off"))
    return issues


def _budget_issues(file: str, budget, ceilings: tuple[int, int]) -> list[Issue]:
    """`budget` của agent (Spec 036) chỉ hạ trần: không vượt trần env của một run (lỗi rõ thay vì bị min() lặng lẽ)."""
    issues: list[Issue] = []
    for field, value, ceiling, env in (("max_model_steps", budget.max_model_steps, ceilings[0], "CAI_RUN_MAX_MODEL_STEPS"),
                                       ("max_tokens", budget.max_tokens, ceilings[1], "CAI_RUN_MAX_TOKENS")):
        if value is not None and value > ceiling:
            issues.append(Issue(file, f"budget.{field}", f"{field} {value} vượt trần {env}={ceiling}; budget của agent "
                                                         "chỉ hạ được trần"))
    return issues


def _interaction_issues(file: str, agent, agents: dict, max_rounds: int) -> list[Issue]:
    """`interaction.mode: debate` (Spec 019 §1): participant là agent trong delegates, ≥ 2, không trùng,
    không phải chính moderator; `max_rounds` trong 1..CAI_DEBATE_MAX_ROUNDS."""
    interaction = agent.interaction
    if interaction is None:
        return []
    issues: list[Issue] = []
    if len(interaction.participants) < 2:
        issues.append(Issue(file, "interaction.participants",
                            f"tranh luận cần ít nhất 2 participant (đang có {len(interaction.participants)})"))
    seen: set[str] = set()
    for j, participant in enumerate(interaction.participants):
        path = f"interaction.participants[{j}]"
        if participant in seen:
            issues.append(Issue(file, path, f"participant '{participant}' khai trùng"))
            continue
        seen.add(participant)
        if participant == agent.member_id:
            issues.append(Issue(file, path, "moderator không tham gia tranh luận của chính mình"))
        elif participant not in agents:
            issues.append(Issue(file, path, f"participant '{participant}' không tồn tại hoặc không phải agent"))
        elif participant not in agent.delegates:
            issues.append(Issue(file, path, f"participant '{participant}' phải nằm trong delegates của moderator"))
    if not 1 <= interaction.max_rounds <= max_rounds:
        issues.append(Issue(file, "interaction.max_rounds",
                            f"max_rounds {interaction.max_rounds} phải từ 1 tới {DEBATE_MAX_ROUNDS_ENV}={max_rounds}"))
    return issues


def _agent_skill_issues(file: str, agent, skills: dict, agent_skills_max: int) -> list[Issue]:
    """Skill bind cho agent: tồn tại, không trùng, đủ tool cần dùng, tổng thân trong cap."""
    issues, seen, total = [], set(), 0
    for j, skill_id in enumerate(agent.skills):
        skill = skills.get(skill_id)
        if skill_id in seen:
            issues.append(Issue(file, f"skills[{j}]", f"skill '{skill_id}' chọn trùng"))
            continue
        seen.add(skill_id)
        if skill is None:
            issues.append(Issue(file, f"skills[{j}]", f"skill '{skill_id}' không có trong skills/"))
            continue
        missing = [tool for tool in skill.required_tools if tool not in agent.tools]
        if missing:
            issues.append(Issue(file, f"skills[{j}]", f"skill '{skill_id}' cần tool {', '.join(missing)} nhưng agent chưa được bind"))
        total += estimate_tokens(skill.prompt_text)
    if total > agent_skills_max:
        issues.append(Issue(file, "skills", f"tổng skill ước lượng {total} token, vượt cap {agent_skills_max}"))
    return issues


def _skill_size_issues(skill) -> list[Issue]:
    """Spec 063 §3 (C1): trần byte từng file và cả thư mục skill (áp cả cho Template đọc từ DB / sửa ở màn Template)."""
    file_max, dir_max = skill_file_max_bytes(), skill_dir_max_bytes()
    folder = f"skills/{skill.skill_id}"
    issues = [Issue(f"{folder}/{path}", "", f"file {size} byte vượt trần {file_max} byte của một file skill")
              for path, size in skill.file_list() if size > file_max]
    if skill.size_bytes > dir_max:
        issues.append(Issue(folder, "", f"thư mục skill {skill.size_bytes} byte vượt trần {dir_max} byte"))
    return issues
