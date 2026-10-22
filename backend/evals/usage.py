"""Chi phí và model đã phục vụ của lần chạy eval, đọc từ sổ usage (Spec 122) trên DB eval.

Chi phí từng lần chạy = tổng `run_usage.cost_micros` của các cây run của ca. Bảng theo provider/model (`model_usage_hourly`
của các org eval) cho biết model nào thật sự trả lời, kể cả khi có dự phòng: điều kiện để so OpenAI với Anthropic (C1)
là đúng model. Đọc trong phạm vi tenant của từng org eval (Spec 110), bằng vai trò chủ bảng của DB eval.
"""

from sqlalchemy import func, select
from sqlalchemy.engine import Engine

from persistence.db import app_engine, normalize_url
from persistence.schema import model_usage_hourly, run_usage
from persistence.tenancy import tenant_scope


class UsageReader:
    def __init__(self, database_url: str) -> None:
        self._engine: Engine = app_engine(normalize_url(database_url))

    def close(self) -> None:
        self._engine.dispose()

    def run_cost_usd(self, org_id: str, root_run_ids: list[str]) -> float:
        if not root_run_ids:
            return 0.0
        with tenant_scope(org_id), self._engine.connect() as conn:
            micros = conn.execute(select(func.coalesce(func.sum(run_usage.c.cost_micros), 0))
                                  .where(run_usage.c.root_run_id.in_(root_run_ids))).scalar_one()
        return int(micros) / 1_000_000

    def models(self, org_ids: list[str]) -> list[dict]:
        """Lời gọi theo (provider, model, mục đích) của các org eval trong suốt lần chạy (DB eval dựng mới mỗi lần)."""
        totals: dict[tuple[str, str, str], dict] = {}
        for org_id in sorted(set(org_ids)):
            with tenant_scope(org_id), self._engine.connect() as conn:
                rows = conn.execute(select(model_usage_hourly.c.provider, model_usage_hourly.c.model,
                                           model_usage_hourly.c.purpose,
                                           func.sum(model_usage_hourly.c.calls), func.sum(model_usage_hourly.c.cost_micros))
                                    .where(model_usage_hourly.c.org_id == org_id)
                                    .group_by(model_usage_hourly.c.provider, model_usage_hourly.c.model,
                                              model_usage_hourly.c.purpose)).all()
            for provider, model, purpose, calls, micros in rows:
                entry = totals.setdefault((provider, model, purpose), {"provider": provider, "model": model,
                                                                       "purpose": purpose, "calls": 0, "cost_usd": 0.0})
                entry["calls"] += int(calls or 0)
                entry["cost_usd"] = round(entry["cost_usd"] + int(micros or 0) / 1_000_000, 6)
        return sorted(totals.values(), key=lambda item: (item["provider"], item["model"], item["purpose"]))
