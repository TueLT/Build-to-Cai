"""Thiết lập model của org (Spec 033): đọc revision hiện hành/lịch sử của `org_model_settings`, tính giá trị hiệu lực.

API (trang Cài đặt) và worker (pin snapshot run mới) dùng chung. Org chưa lưu lần nào = revision 0, không ghi đè gì.
Env là trần: giá trị org chỉ hạ xuống, không nâng lên (kể cả khi env bị hạ sau khi lưu).
"""
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select

from persistence.schema import org_model_settings
from runtime_config import DEFAULT_RUN_MAX_TOKENS, DEFAULT_RUN_TREE_MAX_SECONDS, DEFAULT_RUN_TREE_MAX_TOKENS


@dataclass(frozen=True)
class EnvDefaults:
    """Giá trị env của platform (CAI_MODEL_MAX_OUTPUT_TOKENS, CAI_RUN_MAX_MODEL_STEPS, CAI_RUN_TREE_MAX_MODEL_STEPS,
    CAI_REASONING_SUMMARY; Spec 036: CAI_RUN_MAX_TOKENS, CAI_RUN_TREE_MAX_TOKENS, CAI_RUN_TREE_MAX_SECONDS): mặc định khi
    org không ghi đè và trần của giá trị org. Giá trị mặc định của ba field Spec 036 khớp `runtime_config`."""

    max_output_tokens: int
    max_model_steps: int
    tree_max_model_steps: int
    reasoning_summary: str
    max_tokens: int = DEFAULT_RUN_MAX_TOKENS
    tree_max_tokens: int = DEFAULT_RUN_TREE_MAX_TOKENS
    tree_max_seconds: int = DEFAULT_RUN_TREE_MAX_SECONDS


@dataclass(frozen=True)
class Effective:
    max_output_tokens: int
    max_model_steps: int
    tree_max_model_steps: int
    reasoning_summary: str
    max_tokens: int = DEFAULT_RUN_MAX_TOKENS
    tree_max_tokens: int = DEFAULT_RUN_TREE_MAX_TOKENS
    tree_max_seconds: int = DEFAULT_RUN_TREE_MAX_SECONDS


@dataclass(frozen=True)
class OrgModelSettings:
    revision: int = 0
    # None = không ghi đè: env hoặc model riêng của từng agent.
    max_output_tokens: int | None = None
    model_ref: str | None = None
    max_model_steps: int | None = None
    tree_max_model_steps: int | None = None
    reasoning_summary: str | None = None
    max_tokens: int | None = None
    tree_max_tokens: int | None = None
    tree_max_seconds: int | None = None
    # Spec 054 §1: admin org tắt chế độ duyệt `auto` cho cả org (request mới của mọi người chạy `plan_first`).
    auto_mode_disabled: bool = False
    # Spec 055 §7: ngưỡng tóm tắt hội thoại, % cửa sổ context của model trên tổng input của lượt (mặc định 50 / 75).
    compaction_soft_pct: int = 50
    compaction_hard_pct: int = 75
    updated_by: str | None = None
    updated_at: datetime | None = None

    def effective_max_output_tokens(self, ceiling: int) -> int:
        """Trần của một lượt model: giá trị org chọn, không vượt CAI_MODEL_MAX_OUTPUT_TOKENS (giảm env sau khi lưu)."""
        return min(self.max_output_tokens or ceiling, ceiling)

    def effective(self, env: EnvDefaults) -> Effective:
        """Giá trị run mới dùng. Budget cây không nhỏ hơn budget một run (Spec 015 §2): budget một run bị hạ theo cây.
        Env tắt tóm tắt suy nghĩ (`off`, mặc định ở production) thì org không bật lại được."""
        tree = min(self.tree_max_model_steps or env.tree_max_model_steps, env.tree_max_model_steps)
        per_run = min(self.max_model_steps or env.max_model_steps, env.max_model_steps, tree)
        reasoning = "off" if env.reasoning_summary == "off" else (self.reasoning_summary or env.reasoning_summary)
        # Spec 036: cùng luật cho token (cây không nhỏ hơn một run) và thời gian của cây.
        tree_tokens = min(self.tree_max_tokens or env.tree_max_tokens, env.tree_max_tokens)
        run_tokens = min(self.max_tokens or env.max_tokens, env.max_tokens, tree_tokens)
        seconds = min(self.tree_max_seconds or env.tree_max_seconds, env.tree_max_seconds)
        return Effective(max_output_tokens=self.effective_max_output_tokens(env.max_output_tokens),
                         max_model_steps=per_run, tree_max_model_steps=tree, reasoning_summary=reasoning,
                         max_tokens=run_tokens, tree_max_tokens=tree_tokens, tree_max_seconds=seconds)


def _settings(row) -> OrgModelSettings:
    return OrgModelSettings(revision=row.revision, max_output_tokens=row.max_output_tokens, model_ref=row.model_ref,
                            max_model_steps=row.max_model_steps, tree_max_model_steps=row.tree_max_model_steps,
                            reasoning_summary=row.reasoning_summary, max_tokens=row.max_tokens,
                            tree_max_tokens=row.tree_max_tokens, tree_max_seconds=row.tree_max_seconds,
                            auto_mode_disabled=bool(row.auto_mode_disabled),
                            compaction_soft_pct=row.compaction_soft_pct, compaction_hard_pct=row.compaction_hard_pct,
                            updated_by=row.actor_id, updated_at=row.created_at)


def current_model_settings(conn, org_id: str) -> OrgModelSettings:
    row = conn.execute(select(org_model_settings).where(org_model_settings.c.org_id == org_id)
                       .order_by(org_model_settings.c.revision.desc()).limit(1)).one_or_none()
    return OrgModelSettings() if row is None else _settings(row)


def model_settings_history(conn, org_id: str) -> list[OrgModelSettings]:
    """Mọi revision của org, mới nhất trước (lịch sử trên trang Cài đặt)."""
    rows = conn.execute(select(org_model_settings).where(org_model_settings.c.org_id == org_id)
                        .order_by(org_model_settings.c.revision.desc())).all()
    return [_settings(row) for row in rows]
