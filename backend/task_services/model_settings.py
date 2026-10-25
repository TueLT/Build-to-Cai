"""Thiết lập model của org (Spec 033): trần token, model áp cho mọi agent, budget lượt model, tóm tắt suy nghĩ.

Thiết lập ảnh hưởng mọi agent của org nên đọc/lưu cần `agent.configure` trên **mọi** agent của Template hiện hành
(người giám sát các agent đó); thiếu một agent là 403. Như config editor, chạy ở mọi môi trường (Spec 112 §3.8).

Giá trị None = không ghi đè. Env là trần, giá trị org chỉ hạ xuống:
- `max_output_tokens`: 1..CAI_MODEL_MAX_OUTPUT_TOKENS.
- `model_ref`: có trong catalog `models.json`; áp cho mọi agent thay model riêng (trang Tác tử).
- `max_model_steps` / `tree_max_model_steps`: 1..CAI_RUN_MAX_MODEL_STEPS / 1..CAI_RUN_TREE_MAX_MODEL_STEPS; budget cây
  hiệu lực không nhỏ hơn budget một run hiệu lực (Spec 015 §2).
- `reasoning_summary`: `off` | `auto` | `detailed`; env `off` (mặc định production) thì chỉ nhận `off`.
- Spec 036: `max_tokens` / `tree_max_tokens` (token vào + ra của một run / cả cây): 1..CAI_RUN_MAX_TOKENS /
  1..CAI_RUN_TREE_MAX_TOKENS, cây hiệu lực không nhỏ hơn một run hiệu lực; `tree_max_seconds` (thời gian chạy của cây,
  không tính lúc chờ người): 1..CAI_RUN_TREE_MAX_SECONDS.
- Spec 054 §1: `auto_mode_disabled` = tắt chế độ duyệt `auto` cho cả org; request mới của mọi người chạy `plan_first`
  (request đang chạy giữ chế độ đã pin).
- Spec 055 §7: `compaction_soft_pct` / `compaction_hard_pct` = ngưỡng tóm tắt hội thoại (% cửa sổ context của model trên
  tổng input của lượt), mặc định 50 / 75, 0 < mềm < cứng ≤ 100. Không có trần env; áp cho lượt bắt đầu sau khi lưu.

Mỗi lần lưu là revision mới (append-only), có `expected_version` chống ghi đè và Idempotency-Key; lịch sử đọc qua
`history`, "dùng lại" một revision là lưu revision mới với giá trị cũ. Run mới pin giá trị hiệu lực vào snapshot; run
đang chạy giữ giá trị đã pin.
"""
import hashlib
import json

from sqlalchemy import insert, select

from agents.effective import effective_registry
from api.errors import ApiError
from domain.canonical import canonical_json, proposal_content_digest
from governance.auth.actions import Action, ResourceType
from persistence.audit import append_audit
from persistence.model_settings import EnvDefaults, OrgModelSettings, current_model_settings, model_settings_history
from persistence.schema import org_model_settings
from runtime_config import (
    positive_number, reasoning_summary_mode, run_budgets_from_env, token_time_budgets_from_env,
)
from task_services.agent_configuration import config_directory
from task_services.pagination import paginate_authorized
from task_services.platform import Conflict, Denied
from task_services.provider_keys import catalog_unavailable
from template.store import lock_org

SETTING_FIELDS = ("max_output_tokens", "model_ref", "max_model_steps", "tree_max_model_steps", "reasoning_summary",
                  "max_tokens", "tree_max_tokens", "tree_max_seconds", "auto_mode_disabled", "compaction_soft_pct",
                  "compaction_hard_pct")


def env_defaults() -> EnvDefaults:
    per_run, per_tree = run_budgets_from_env()
    run_tokens, tree_tokens, tree_seconds = token_time_budgets_from_env()
    return EnvDefaults(max_output_tokens=positive_number("CAI_MODEL_MAX_OUTPUT_TOKENS", integer=True),
                       max_model_steps=per_run, tree_max_model_steps=per_tree,
                       reasoning_summary=reasoning_summary_mode(), max_tokens=run_tokens,
                       tree_max_tokens=tree_tokens, tree_max_seconds=tree_seconds)


def _invalid(message: str) -> ApiError:
    return ApiError(422, "invalid_configuration", message)


class ModelSettingsServices:
    def __init__(self, services, config_dir=None):
        self.services = services
        self.engine = services.engine
        self.config_dir = config_dir or config_directory()

    def _context(self, caller):
        return self.services.viewer(caller)

    def _authorize_all(self, context, digest):
        """`agent.configure` trên mọi agent của org; dừng ở agent đầu tiên bị từ chối (Denied → 403)."""
        agent_ids = sorted(effective_registry(self.engine, self.config_dir, context.org_id).agents())
        if not agent_ids:
            raise Denied("no_agents")
        for agent_id in agent_ids:
            self.services.authorize(context, Action.AGENT_CONFIGURE, ResourceType.AGENT, agent_id,
                                    payload_digest=digest)

    def _authorize_read(self, context, purpose):
        # Đọc không có payload: digest dò (probe) chỉ để đi qua cùng đường kiểm grant của effect.
        probe = proposal_content_digest(action=purpose, recipient_ref=context.org_id, canonical_payload={})
        self._authorize_all(context, probe)

    def _models(self):
        return json.loads((self.config_dir / "models.json").read_text(encoding="utf-8"))["models"]

    @staticmethod
    def _revision(settings: OrgModelSettings):
        return {field: getattr(settings, field) for field in SETTING_FIELDS} | dict(
            version=settings.revision, updated_by=settings.updated_by,
            updated_at=settings.updated_at.isoformat() if settings.updated_at else None)

    def _view(self, current: OrgModelSettings, org_id: str):
        env = env_defaults()
        effective = current.effective(env)
        models = self._models()
        return self._revision(current) | dict(
            effective_max_output_tokens=effective.max_output_tokens, max_output_tokens_ceiling=env.max_output_tokens,
            effective_max_model_steps=effective.max_model_steps, max_model_steps_ceiling=env.max_model_steps,
            effective_tree_max_model_steps=effective.tree_max_model_steps,
            tree_max_model_steps_ceiling=env.tree_max_model_steps,
            effective_max_tokens=effective.max_tokens, max_tokens_ceiling=env.max_tokens,
            effective_tree_max_tokens=effective.tree_max_tokens, tree_max_tokens_ceiling=env.tree_max_tokens,
            effective_tree_max_seconds=effective.tree_max_seconds, tree_max_seconds_ceiling=env.tree_max_seconds,
            effective_reasoning_summary=effective.reasoning_summary, default_reasoning_summary=env.reasoning_summary,
            reasoning_summary_available=env.reasoning_summary != "off",
            model_catalog=sorted(models), model_labels={key: value["model"] for key, value in models.items()},
            model_unavailable=catalog_unavailable(self.engine, org_id, self.config_dir, models))

    def _validate(self, body):
        env = env_defaults()
        for field, ceiling, name in (("max_output_tokens", env.max_output_tokens, "CAI_MODEL_MAX_OUTPUT_TOKENS"),
                                     ("max_model_steps", env.max_model_steps, "CAI_RUN_MAX_MODEL_STEPS"),
                                     ("tree_max_model_steps", env.tree_max_model_steps, "CAI_RUN_TREE_MAX_MODEL_STEPS"),
                                     ("max_tokens", env.max_tokens, "CAI_RUN_MAX_TOKENS"),
                                     ("tree_max_tokens", env.tree_max_tokens, "CAI_RUN_TREE_MAX_TOKENS"),
                                     ("tree_max_seconds", env.tree_max_seconds, "CAI_RUN_TREE_MAX_SECONDS")):
            value = getattr(body, field)
            if value is not None and value > ceiling:
                raise _invalid(f"{field} không được vượt {ceiling} ({name}).")
        requested = OrgModelSettings(max_model_steps=body.max_model_steps, tree_max_model_steps=body.tree_max_model_steps)
        per_run = min(body.max_model_steps or env.max_model_steps, env.max_model_steps)
        if requested.effective(env).tree_max_model_steps < per_run:
            raise _invalid("Budget cả cây run không được nhỏ hơn budget một run.")
        run_tokens = min(body.max_tokens or env.max_tokens, env.max_tokens)
        if min(body.tree_max_tokens or env.tree_max_tokens, env.tree_max_tokens) < run_tokens:
            raise _invalid("Budget token của cả cây run không được nhỏ hơn budget token một run.")
        if not 0 < body.compaction_soft_pct < body.compaction_hard_pct <= 100:
            raise _invalid("Ngưỡng tóm tắt hội thoại phải thỏa 0 < ngưỡng mềm < ngưỡng cứng ≤ 100 (%).")
        if body.model_ref is not None and body.model_ref not in self._models():
            raise _invalid("Model không có trong catalog.")
        if env.reasoning_summary == "off" and body.reasoning_summary not in (None, "off"):
            raise _invalid("Deployment đã tắt tóm tắt suy nghĩ (CAI_REASONING_SUMMARY=off); org không bật lại được.")

    def can_read(self, caller) -> bool:
        """Probe có audit cho `GET /me/access` (Spec 140 PR 8b): cùng kiểm quyền với `get`."""
        try:
            self._authorize_read(self._context(caller), "model_settings.read")
        except Denied:
            return False
        return True

    def get(self, caller):
        context = self._context(caller)
        self._authorize_read(context, "model_settings.read")
        with self.engine.connect() as conn:
            current = current_model_settings(conn, context.org_id)
        return self._view(current, context.org_id)

    def history(self, caller, *, cursor=None, limit=None):
        """Các revision đã lưu, mới nhất trước; cùng quyền với đọc thiết lập."""
        context = self._context(caller)
        self._authorize_read(context, "model_settings.history")
        with self.engine.connect() as conn:
            rows = [self._revision(item) for item in model_settings_history(conn, context.org_id)]
        return paginate_authorized(rows, limit=limit, kind=f"model-settings:{context.org_id}", cursor=cursor,
                                   key_of=lambda row: {"version": row["version"]}, descending=True)

    def save(self, caller, body, idempotency_key):
        context = self._context(caller)
        org = context.org_id
        digest = hashlib.sha256(canonical_json({"org_id": org, **body.model_dump(mode="json")}).encode()).hexdigest()
        self._authorize_all(context, digest)
        self._validate(body)
        with self.engine.begin() as conn:
            lock_org(conn, org)
            previous = conn.execute(select(org_model_settings.c.request_digest).where(
                org_model_settings.c.org_id == org, org_model_settings.c.actor_id == caller,
                org_model_settings.c.idempotency_key == idempotency_key)).scalar_one_or_none()
            if previous is not None:
                if previous != digest:
                    raise Conflict("Idempotency-Key đã được dùng cho thiết lập khác.")
                return self._view(current_model_settings(conn, org), org)
            current = current_model_settings(conn, org)
            if body.expected_version != current.revision:
                raise Conflict("Thiết lập đã được sửa. Tải lại trước khi lưu để tránh ghi đè.")
            revision = current.revision + 1
            conn.execute(insert(org_model_settings).values(
                org_id=org, revision=revision, actor_id=caller, idempotency_key=idempotency_key, request_digest=digest,
                **{field: getattr(body, field) for field in SETTING_FIELDS}))
            append_audit(conn, org_id=org, actor_id=caller, event="org.model_settings.applied",
                         resource_type="org", resource_id=org, decision="allow",
                         reason_code=f"revision_{revision}", payload_digest=digest)
            return self._view(current_model_settings(conn, org), org)
