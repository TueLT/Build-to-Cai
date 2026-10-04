"""Trạng thái làm việc của agent theo run của chính viewer (sơ đồ agent ở màn Workspace, apps/web/AGENT.md §9.12).

Sơ đồ trước đây suy trạng thái từ task, nhưng task chỉ sinh cho run gốc (assignee là agent gốc, P01.6) nên agent con
luôn hiện "không có việc" và agent gốc hiện "đang chờ" khi đang điều phối. Nguồn ở đây là run đang hoạt động:

- Chỉ run do chính viewer khởi tạo (`runs.initiator_id`, gồm cả run con vì run con mang initiator của run gốc), qua owner
  rule S2 (`request.read` trên resource = principal của mình; Template không khai). Không lộ việc của người khác.
- `working`: có run `queued`/`running`/`waiting_children` (đang làm hoặc đang điều phối việc đã giao);
  `waiting`: chỉ còn run `waiting_human` (chờ người trả lời/duyệt/cấp quyền). Agent không có run đang hoạt động thì
  không có trong danh sách (FE coi là không có việc).
"""
from typing import Any

from sqlalchemy import func, select

from governance.auth.actions import Action, ResourceType
from persistence.schema import runs
from task_services.platform import PlatformServices

# Spec 055 §5: run con `waiting_parent` (chờ agent cha trả lời) vẫn là đang làm, không chờ người.
WORKING_STATUSES = ("queued", "running", "waiting_children", "waiting_parent")
WAITING_STATUSES = ("waiting_human",)


class AgentActivityServices:
    def __init__(self, services: PlatformServices):
        self.services = services
        self.engine = services.engine

    def list(self, caller: str) -> dict[str, Any]:
        context = self.services.viewer(caller)
        viewer = context.initiator_user_id
        self.services.authorize(context, Action.REQUEST_READ, ResourceType.REQUEST, viewer)
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(runs.c.agent_id, runs.c.status, runs.c.wait_reason, func.count())
                .where(
                    runs.c.org_id == context.org_id,
                    runs.c.initiator_id == viewer,
                    runs.c.status.in_(WORKING_STATUSES + WAITING_STATUSES),
                )
                .group_by(runs.c.agent_id, runs.c.status, runs.c.wait_reason)
            ).all()
        by_agent: dict[str, dict[str, Any]] = {}
        for agent_id, status, wait_reason, count in rows:
            entry = by_agent.setdefault(agent_id, {"agent_id": agent_id, "working_runs": 0, "waiting_runs": 0})
            # Spec 051: run chờ provider vẫn là đang làm (không phải chờ người).
            working = status in WORKING_STATUSES or wait_reason == "provider_backoff"
            entry["working_runs" if working else "waiting_runs"] += count
        items = [
            {**entry, "state": "working" if entry["working_runs"] else "waiting"}
            for entry in sorted(by_agent.values(), key=lambda item: item["agent_id"])
        ]
        return {"items": items}
