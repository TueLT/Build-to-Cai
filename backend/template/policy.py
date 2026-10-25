"""Sinh PolicyDocument từ Template version + member (Spec 009 §4, §9; S2, S8).

Grant không viết tay mà được mở rộng lúc load:

- **Role** → mọi principal giữ role đó (`role_memberships` của đúng version). Resource:
  `self` → chính principal; `role:<id>` → từng member giữ role; `agent:`/`corpus:`/`tool:` → ID;
  `org:<org_id>` (chỉ org của Template, `admin.view` Spec 013, `role.manage` Spec 056, `template.propose`
  Spec 058) → org ID.
- **Quyền dùng tool (Spec 016 §4, Q9e/Q9e')** → member có `agent.execute` trên agent A (từ role) được
  quyền dùng mọi tool bind cho A và cho mọi delegate của A (bắc cầu, vì run con chạy dưới scope của run
  gốc): `metrics_query` → `source.read`; tool connector → `tool.execute` + `source.read` trên `<tool_id>`.
  Spec 069: grant tool sinh qua `agent.execute` cho **con người** chỉ có khi policy role trên đơn vị connector của
  tool cho phép (hợp các role của member; role chưa khai đơn vị = không giới hạn; R/RX cần `read`, W/X cần `write`).
  Grant bị giữ lại ghi vào `withheld` để evaluator trả `role_connector_denied`.
  Không còn grant tool theo role phía requester; `roles.yaml` chỉ còn khai được `source.read` trên
  `tool:<id>` để đọc kết quả tool được trích (ví dụ người nhận task). Gate vẫn kiểm binding của chính
  agent gọi tool và requester ∩ agent ∩ scope như trước. Corpus giữ `readers` (ADR 010).
- **Owner (S2)** → platform rule trong `governance.auth.owner`, cho mọi user member của org.
- **Reader của corpus** (`corpora.yaml` `readers`) → mọi member giữ role đó có
  `knowledge.retrieve` + `source.read` trên corpus; không cần khai lại trong `roles.yaml`.
- **Agent** → suy ra từ binding:
  - tool `metrics_query` → `source.read` trên nguồn của binding;
  - tool connector (ví dụ `mcp`, Spec 012 §4.2) → `tool.execute` + `source.read` trên `<tool_id>`:
    gọi tool và đọc kết quả tool trả về (evidence `mcp:<tool_id>:<call_id>` kiểm quyền trên `<tool_id>`);
  - corpus được bind → `knowledge.retrieve` + `source.read` trên corpus;
  - agent có `delegates` → quyền đọc của mọi delegate (bắc cầu), vì kết quả con đi qua context của agent
    giao việc và evidence được trích lại trong proposal; kèm `tool.execute` của delegate để scope
    con (giao scope cha với grant agent con) còn chứa quyền gọi tool. Grant kế thừa không cho agent
    giao việc gọi tool của delegate: gate `tool.execute` kiểm binding của chính agent trước quyền;
  - effect agent khai trong `effects` → `task.create` + `notification.create` tới member của
    `recipient_role` của effect đó (chỉ agent được bind, Spec 009 §5);
  - effect `kind: tool` (Spec 022) → `tool.execute` + `source.read` trên tool ghi của effect, như tool bind trực
    tiếp (và requester có `agent.execute` trên agent được quyền dùng tool đó); tool ghi vẫn chỉ chạy qua effect
    đã được con người duyệt;
  - interaction rule `agent:X → role:R|agent:Y` → X có `task.create` + `notification.create`;
    agent có `delegates` nhận thêm quyền này của mọi delegate (bắc cầu) như quyền đọc, vì scope của agent
    con chỉ hẹp hơn scope cha (delegation không mở rộng quyền): thiếu ở cha thì con cũng không có.
    Quyền không kèm rule không cho agent tự giao việc: admission human task còn kiểm
    interaction rule của chính agent giao việc (`template.interactions`).
- **Người giám sát** → `agent.configure` + `agent.read` trên agent mình giám sát.
- **Approval rule `assign_to_role`** (`rules.yaml` `approval_rules`, Phase H) → approval rule của
  policy trên `task.create` tới từng member giữ role: evaluator trả `approval: required`, admission
  human task đưa assignment vào `pending_approval` (proposal duyệt giao việc) kể cả khi người nhận
  nằm trong chuỗi của requester. Effect vốn luôn cần duyệt. Approval rule không cấp quyền.
  Corpus `requires_approval` không sinh approval rule ở đây: runtime dừng trước bước truy xuất
  theo Template version run đã pin (`KnowledgeRouter.approval_targets`).

Quy ước ID resource nguồn (đề xuất, Phase D source registry phải phát đúng ID này):
`tool:<tool_id>` → source `<tool_id>`; `corpus:<corpus_id>` → source/knowledge `<corpus_id>`.
Tool ID có gạch dưới, corpus ID chỉ gạch ngang nên không trùng nhau.

Evaluator không đổi: khớp chính xác sau khi mở rộng, không wildcard, fail-closed.
"""

import hashlib
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from governance.auth.actions import ACTION_REGISTRY, Action, registry_snapshot
from governance.auth.owner import OWNER_ACTIONS, owner_grants
from governance.auth.policy import ApprovalRule, Grant, PolicyDocument, PrincipalType
from template.connector_units import binding_unit, effective_level, permits, required_level
from template.model import BUILTIN_TOOLS, AgentMember, Effect, Template

# Tăng khi đổi quy tắc sinh grant; nằm trong policy_version để decision cũ không bị hiểu nhầm.
# 2: grant effect theo binding `effects` của agent thay cho mọi coordinator (Spec 009 phase C).
# 3: grant theo `readers` của corpus; coordinator kế thừa quyền giao việc của delegate (phase E).
# 4: approval rule `assign_to_role` → approval rule `task.create` theo member (Phase H).
# 5: tool connector → `tool.execute` + `source.read` trên tool (Spec 012 §5).
# 6: resource `org:<org_id>` cho `admin.view` (dashboard quản trị chỉ đọc, Spec 013 §1).
# 7: graph hợp nhất (Spec 015): mọi agent có `delegates` kế thừa quyền đọc/giao việc của delegate (bắc
#    cầu), không còn điều kiện `delegation.role == coordinator`.
# 8: quyền dùng tool của requester sinh từ `agent.execute` trên agent bind tool (Spec 016 §4); resource
#    `org:<org_id>` nhận `connector.manage`.
# 9: effect `kind: tool` → `tool.execute` + `source.read` trên tool ghi của effect (Spec 022); effect tool không
#    sinh `task.create`/`notification.create`.
# 10: built-in `sandbox_run` → `source.read` trên `sandbox_run` (nguồn `sandbox:<call_id>`, Spec 024).
# 11: built-in `memory` → `source.read` trên `memory` (nguồn `memory:<path>@<revision>`, F16).
# 12: resource `org:<org_id>` nhận `role.manage` (quản trị role của org, Spec 056).
# 13: built-in `calendar_find_free_slots` → `source.read` trên `calendar_find_free_slots` (tìm giờ họp, Spec 057).
# 14: resource `org:<org_id>` nhận `template.propose` (yêu cầu sửa Template gửi admin duyệt, Spec 058); agent bind
#     built-in `template_request_change` → `template.propose` trên org của Template (chỉ grant agent, Spec 058 §8).
# 15: người giám sát chỉ tự có `agent.read` trên agent mình giám sát, không còn tự có `agent.configure` (Spec 058 §12).
# 16: đổi tên built-in theo Spec 063 (resource của grant `source.read` theo tên mới: `metrics_query`, `sandbox_run`,
#     `files_list`/`files_read`/`files_save` thay `conversation_files`, `calendar_find_free_slots`; `template.propose` theo
#     `template_request_change`).
# 17: resource `org:<org_id>` nhận `ticket.create` / `ticket.manage` (ticket yêu cầu thay đổi, Spec 065).
# 18: grant tool của con người qua `agent.execute` lọc theo policy role trên connector (`roles.yaml` `connectors`, Spec 069).
# 19: `widget_render` đổi tên thành `artifact_render` (resource của grant `source.read`, Spec 084).
# 20: resource `org:<org_id>` nhận `space.manage` (mở và quản lý org con, Spec 087 §6).
DERIVATION_VERSION = 20


@dataclass(frozen=True)
class Member:
    """Member của đúng Template version (member_profiles + role_memberships + principals)."""

    principal_id: str
    kind: str
    role_ids: tuple[str, ...] = ()
    supervisor_principal_id: str | None = None


class TemplatePolicyDocument(PolicyDocument):
    """policy_version = digest(Template version digest + member), không phải digest nội dung grant.

    Grant là hàm tất định của (Template, member, quy tắc sinh) nên hai cách tính cùng đổi khi
    quyền đổi; dùng digest nguồn để decision/audit trỏ được về đúng Template version.
    """

    source_digest: str
    # Spec 069: (principal_id, action, resource_id) của grant tool bị policy role trên connector giữ lại.
    withheld: frozenset[tuple[str, str, str]] = frozenset()

    def model_post_init(self, __context: Any) -> None:
        self._policy_version = "sha256:" + self.source_digest

    def withholds(self, principal_id: str, action: Action | str, resource_id: str) -> bool:
        return (principal_id, Action(action).value, resource_id) in self.withheld


def source_digest(template_digest: str, members: Sequence[Member]) -> str:
    content = {
        "registry": registry_snapshot(),
        "derivation_version": DERIVATION_VERSION,
        "owner_actions": [action.value for action in OWNER_ACTIONS],
        "template_digest": template_digest,
        "members": sorted(
            [m.principal_id, m.kind, sorted(m.role_ids), m.supervisor_principal_id] for m in members
        ),
    }
    encoded = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class _Grants:
    """Gom grant, bỏ trùng theo grant_id (cùng nguồn + cùng quyền)."""

    def __init__(self) -> None:
        self._items: dict[str, Grant] = {}

    def add(self, origin: str, principal_type: PrincipalType, principal_id: str,
            action: Action, resource_id: str) -> None:
        resource_type = ACTION_REGISTRY[action].resource_type
        grant_id = f"{origin}:{principal_id}:{action.value}:{resource_id}"
        self._items.setdefault(grant_id, Grant(
            grant_id=grant_id, principal_type=principal_type, principal_id=principal_id,
            action=action, resource_type=resource_type, resource_id=resource_id,
        ))

    def extend(self, grants: Iterable[Grant]) -> None:
        for grant in grants:
            self._items.setdefault(grant.grant_id, grant)

    def values(self) -> tuple[Grant, ...]:
        return tuple(sorted(self._items.values(), key=lambda grant: grant.grant_id))


def _resource_ids(spec: str, principal_id: str, role_members: dict[str, list[str]]) -> list[str]:
    if spec == "self":
        return [principal_id]
    prefix, key = spec.split(":", 1)
    if prefix == "role":
        return role_members.get(key, [])
    return [key]


def effect_tools(agent: AgentMember, effects: Iterable[Effect] = ()) -> list[str]:
    """Tool ghi agent dùng qua effect `kind: tool` khai trong `effects` của agent (Spec 022)."""
    by_type = {effect.effect_type: effect for effect in effects}
    return [by_type[effect_type].tool for effect_type in agent.effects
            if effect_type in by_type and by_type[effect_type].kind == "tool" and by_type[effect_type].tool]


def agent_tool_resources(agent: AgentMember, effects: Iterable[Effect] = ()) -> set[tuple[Action, str]]:
    """Quyền dùng tool mà binding của chính agent cần (không gồm corpus, không gồm delegate).

    `metrics_query` → `source.read`; tool connector → `tool.execute` (gọi) + `source.read` (đọc kết quả).
    `knowledge_search`/`knowledge_read` không có quyền riêng: quyền nằm ở từng corpus. `sandbox_run` (Spec 024) → `source.read` trên
    `sandbox_run` (đọc kết quả chạy code, nguồn `sandbox:<call_id>`). `memory` (F16) → `source.read` trên
    `memory` (đọc nội dung kho `/memories`, nguồn `memory:<path>@<revision>`). `files_list`/`files_read`/`files_save` (Spec 031 §1,
    Spec 063) → `source.read` trên chính tool đó. `effects` (effect của Template): tool ghi
    của effect `kind: tool` agent khai cũng cần `tool.execute` + `source.read` (Spec 022).
    """
    uses: set[tuple[Action, str]] = set()
    if "metrics_query" in agent.tools:
        uses.add((Action.SOURCE_READ, "metrics_query"))
    if "sandbox_run" in agent.tools:
        uses.add((Action.SOURCE_READ, "sandbox_run"))
    if "memory" in agent.tools:
        uses.add((Action.SOURCE_READ, "memory"))
    for files_tool in ("files_list", "files_read", "files_save", "artifact_render"):
        if files_tool not in agent.tools:
            continue
        # Spec 031 §1: quyền dùng tool file của hội thoại; từng file còn kiểm nguồn riêng của nó (file của run, file
        # hội thoại và mọi nguồn của file agent lưu).
        uses.add((Action.SOURCE_READ, files_tool))
    if "calendar_find_free_slots" in agent.tools:
        uses.add((Action.SOURCE_READ, "calendar_find_free_slots"))
    for computer_tool in ("browser", "computer"):
        # Spec 170 §1: đọc trang/màn hình của máy tính riêng của agent (nguồn `computer:<action_id>`).
        if computer_tool in agent.tools:
            uses.add((Action.SOURCE_READ, computer_tool))
    for tool_id in [*agent.tools, *effect_tools(agent, effects)]:
        if tool_id not in BUILTIN_TOOLS:
            uses.add((Action.TOOL_EXECUTE, tool_id))
            uses.add((Action.SOURCE_READ, tool_id))
    return uses


def agent_read_resources(agent: AgentMember, effects: Iterable[Effect] = ()) -> set[tuple[Action, str]]:
    """Resource mà binding của chính agent dùng: đọc nguồn và gọi tool connector (chưa gồm delegate)."""
    reads = agent_tool_resources(agent, effects)
    for corpus_id in agent.corpora:
        reads.add((Action.KNOWLEDGE_RETRIEVE, corpus_id))
        reads.add((Action.SOURCE_READ, corpus_id))
    return reads


def _transitive_delegates(agent_id: str, agents: dict[str, AgentMember]) -> list[str]:
    seen: list[str] = []
    stack = list(agents[agent_id].delegates)
    while stack:
        target = stack.pop()
        if target in seen or target not in agents:
            continue
        seen.append(target)
        stack.extend(agents[target].delegates)
    return seen


def build_template_policy(
    template: Template, *, template_digest: str, members: Sequence[Member]
) -> TemplatePolicyDocument:
    grants = _Grants()
    role_members: dict[str, list[str]] = {}
    for member in members:
        for role_id in member.role_ids:
            role_members.setdefault(role_id, []).append(member.principal_id)
    for principals in role_members.values():
        principals.sort()
    roles = {role.role_id: role for role in template.roles}
    agents = {agent.member_id: agent for agent in template.agents}
    # Spec 069: tool connector → (đơn vị, mức cần) để lọc grant tool của con người theo policy role.
    tool_units = {binding.tool_id: (unit, required_level(binding.params))
                  for binding in template.tools if (unit := binding_unit(binding)) is not None}
    withheld: set[tuple[str, str, str]] = set()

    # Role → grant theo principal.
    for member in sorted(members, key=lambda m: m.principal_id):
        principal_type = PrincipalType.AGENT if member.kind == "agent" else PrincipalType.USER
        role_levels = [roles[role_id].connectors for role_id in member.role_ids if role_id in roles]

        def tool_allowed(tool_resource: str) -> bool:
            # Policy role chỉ áp cho con người; agent giữ role (hiếm) không bị lọc.
            if principal_type is not PrincipalType.USER or tool_resource not in tool_units:
                return True
            unit, needed = tool_units[tool_resource]
            return permits(effective_level(role_levels, unit), needed)

        for role_id in member.role_ids:
            role = roles.get(role_id)
            if role is None:
                continue
            for permission in role.permissions:
                for resource_id in _resource_ids(permission.resource, member.principal_id, role_members):
                    grants.add(f"role:{role_id}", principal_type, member.principal_id, permission.action, resource_id)
                    if permission.action is Action.AGENT_EXECUTE and resource_id in agents:
                        # Spec 016 §4: chạy được agent thì dùng được tool bind cho agent và delegate của nó.
                        for agent_id in [resource_id, *_transitive_delegates(resource_id, agents)]:
                            for action, tool_resource in sorted(agent_tool_resources(agents[agent_id],
                                                                                       template.effects)):
                                if not tool_allowed(tool_resource):
                                    withheld.add((member.principal_id, action.value, tool_resource))
                                    continue
                                grants.add(f"agent_tool:{resource_id}", principal_type, member.principal_id,
                                           action, tool_resource)
        if member.kind == "user":
            grants.extend(owner_grants(member.principal_id))

    # Agent → grant suy ra từ binding.
    effects = {effect.effect_type: effect for effect in template.effects}
    for agent in template.agents:
        reads = set(agent_read_resources(agent, template.effects))
        # Agent có delegate kế thừa quyền đọc của mọi delegate (bắc cầu) để scope con không bị chặn.
        for target in _transitive_delegates(agent.member_id, agents):
            reads |= agent_read_resources(agents[target], template.effects)
        for effect_type in agent.effects:
            effect = effects.get(effect_type)
            if effect is None or effect.kind != "task":
                continue  # effect tool: quyền là tool.execute ở trên, không giao việc cho ai
            for recipient in role_members.get(effect.recipient_role, []):
                grants.add(f"effect:{effect_type}", PrincipalType.AGENT, agent.member_id, Action.TASK_CREATE, recipient)
                grants.add(f"effect:{effect_type}", PrincipalType.AGENT, agent.member_id, Action.NOTIFICATION_CREATE, recipient)
        for action, resource_id in sorted(reads):
            grants.add("binding", PrincipalType.AGENT, agent.member_id, action, resource_id)
        if "template_request_change" in agent.tools:
            # Spec 058 §8: agent bind `template_request_change` gửi được yêu cầu sửa Template thay requester (requester vẫn phải
            # có `template.propose` từ role). Chỉ cấp cho agent, không lan sang người chạy agent như grant tool khác.
            grants.add("binding", PrincipalType.AGENT, agent.member_id, Action.TEMPLATE_PROPOSE, template.org_id)

    # Interaction rule agent → role/agent; coordinator kế thừa của delegate (bắc cầu).
    assigns: dict[str, set[tuple[str, Action, str]]] = {}
    for rule in template.rules.interactions:
        prefix, assigner = rule.assigner.split(":", 1)
        if prefix != "agent":
            continue  # Rule con người → agent chưa sinh grant (routing theo role của con người).
        kind, key = rule.assignee.split(":", 1)
        targets = role_members.get(key, []) if kind == "role" else [key]
        for target in targets:
            assigns.setdefault(assigner, set()).add((rule.rule_id, Action.TASK_CREATE, target))
            if kind == "role":
                assigns.setdefault(assigner, set()).add((rule.rule_id, Action.NOTIFICATION_CREATE, target))
    for agent in template.agents:
        inherited = _transitive_delegates(agent.member_id, agents)
        for source in [agent.member_id, *inherited]:
            for rule_id, action, target in sorted(assigns.get(source, ()), key=lambda item: (item[0], item[1].value, item[2])):
                grants.add(f"interaction:{rule_id}", PrincipalType.AGENT, agent.member_id, action, target)

    # Reader của corpus → knowledge.retrieve + source.read cho member giữ role (con người).
    kinds = {member.principal_id: member.kind for member in members}
    for corpus in template.corpora:
        for role_id in corpus.readers:
            for principal_id in role_members.get(role_id, []):
                principal_type = PrincipalType.AGENT if kinds.get(principal_id) == "agent" else PrincipalType.USER
                for action in (Action.KNOWLEDGE_RETRIEVE, Action.SOURCE_READ):
                    grants.add(f"corpus:{corpus.corpus_id}:reader:{role_id}", principal_type, principal_id,
                               action, corpus.corpus_id)

    # Người giám sát tự có quyền đọc đầy đủ agent của mình. KHÔNG tự có `agent.configure` (Spec 058 §12): quyền lưu trực
    # tiếp cấu hình chỉ đến từ roles.yaml (role quản trị); người giám sát sửa cấu hình qua yêu cầu gửi admin duyệt.
    for member in members:
        if member.kind == "agent" and member.supervisor_principal_id:
            grants.add("supervisor", PrincipalType.USER, member.supervisor_principal_id, Action.AGENT_READ, member.principal_id)

    # Approval rule assign_to_role → approval rule `task.create` tới từng member giữ role.
    approval_rules = [
        ApprovalRule(rule_id=f"approval:{rule.kind}:{rule.role}:{principal_id}", action=Action.TASK_CREATE,
                     resource_id=principal_id)
        for rule in template.rules.approval_rules
        for principal_id in role_members.get(rule.role, [])
    ]

    return TemplatePolicyDocument(
        org_id=template.org_id,
        grants=grants.values(),
        approval_rules=tuple(approval_rules),
        source_digest=source_digest(template_digest, members),
        withheld=frozenset(withheld),
    )



def access_gaps(template: Template) -> set[tuple[str, str, str]]:
    """Khoảng hở quyền (Spec 095 §1): (role, agent, corpus) khi role có `agent.execute` trực tiếp trên agent (`agent:<id>`)
    nhưng không nằm trong `readers` của corpus bind cho agent đó. `agent.execute` chỉ kéo theo tool, corpus chỉ cấp qua
    `readers` (ADR 010), nên role chạy được agent mà không đọc được tài liệu của nó. Agent tắt bỏ qua."""
    agents = {agent.member_id: agent for agent in template.agents if not agent.disabled}
    readers = {corpus.corpus_id: set(corpus.readers) for corpus in template.corpora}
    gaps: set[tuple[str, str, str]] = set()
    for role in template.roles:
        for permission in role.permissions:
            if permission.action is not Action.AGENT_EXECUTE or not permission.resource.startswith("agent:"):
                continue
            agent = agents.get(permission.resource.removeprefix("agent:"))
            if agent is None:
                continue
            gaps |= {(role.role_id, agent.member_id, corpus_id) for corpus_id in agent.corpora
                     if corpus_id in readers and role.role_id not in readers[corpus_id]}
    return gaps
