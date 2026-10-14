"""Đọc tranh luận của một run và kiểm phân xử của requester (Spec 019 §3).

Quyền đọc theo run như `GET /runs/{id}` (kế thừa quyền đọc conversation/task của run, qua
`PlatformServices.get_run` → `authorize`). Lập luận/tổng hợp suy ra từ nguồn nên viewer phải còn
`source.read` trên mọi nguồn được cite, như history của conversation: thiếu quyền thì nội dung bị ẩn,
giữ cấu trúc vòng. Phân xử (`judgment`) là dữ liệu cho moderator; chỉ nhận cho wait phân xử đang mở.
"""

from typing import Any

from sqlalchemy import Engine

from api.errors import ApiError
from governance.auth.actions import Action, ResourceType
from harness.runtime.debate import is_debate_judgment_wait
from harness.runtime.messages import platform_message
from persistence.debates import load_debate
from task_services.platform import Conflict, Denied, NotFound

WITHHELD = platform_message("content.withheld")


def _more_round_allowed(debate: dict[str, Any]) -> bool:
    return int(debate["rounds_completed"]) < int(debate["config"]["max_rounds"])


def check_judgment(engine: Engine, org_id: str, run: dict[str, Any], judgment: dict[str, Any] | None) -> None:
    """Phân xử có cấu trúc chỉ cho wait phân xử tranh luận đang mở; lựa chọn phải hợp lệ với tranh luận.

    Reply không kèm phân xử cho wait phân xử là "kết luận khác" bằng chính văn bản reply.
    """
    judging = is_debate_judgment_wait(run.get("wait_id"))
    if judgment is None:
        return
    if not judging:
        raise Conflict("wait hiện tại không phải wait phân xử tranh luận; không nhận judgment")
    with engine.connect() as conn:
        debate = load_debate(conn, org_id, run["run_id"])
    if debate is None or debate["status"] != "awaiting_judgment":
        raise Conflict("tranh luận của run không chờ phân xử")
    choice = judgment.get("choice")
    if choice == "side" and judgment.get("participant_id") not in debate["config"]["participants"]:
        raise ApiError(422, "invalid_judgment", "participant_id phải là một bên của tranh luận.")
    if choice == "more_round" and not _more_round_allowed(debate):
        raise ApiError(409, "debate_max_rounds_reached",
                       f"Tranh luận đã chạy đủ {debate['config']['max_rounds']} vòng; không thêm vòng được.")


class DebateServices:
    def __init__(self, services: Any) -> None:
        self._services = services

    def get(self, verified_user_id: str, run_id: str) -> dict[str, Any]:
        run = self._services.get_run(verified_user_id, run_id=run_id)  # authorize theo quyền đọc run
        context = self._services.viewer(verified_user_id)
        with self._services.engine.connect() as conn:
            debate = load_debate(conn, context.org_id, run_id)
        if debate is None:
            raise NotFound(run_id)
        readable: dict[str, bool] = {}

        def can_read(source_id: str) -> bool:
            if source_id not in readable:
                try:
                    self._services.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, source_id)
                    readable[source_id] = True
                except Denied:
                    readable[source_id] = False
            return readable[source_id]

        assessments = {item["round"]: item for item in debate["assessments"]}
        rounds: dict[int, list[dict[str, Any]]] = {}
        for row in debate["arguments"]:
            visible = all(can_read(citation["source_id"]) for citation in row["citations"])
            rounds.setdefault(row["round"], []).append({
                "participant_id": row["participant_id"], "status": row["status"],
                "argument": row["argument"] if visible else WITHHELD,
                "citations": row["citations"] if visible else [], "withheld": not visible,
                "child_run_id": row["child_run_id"], "failure_code": row["failure_code"],
            })
        order = {participant: index for index, participant in enumerate(debate["config"]["participants"])}
        summary = debate["summary"]
        summary_withheld = False
        if summary is not None:
            cited = [ref for point in summary.get("disputed_points", []) for position in point.get("positions", [])
                     for ref in position.get("source_refs", [])]
            if not all(can_read(source_id) for source_id in cited):
                summary, summary_withheld = None, True
        pending = None
        if (run["status"] == "waiting_human" and is_debate_judgment_wait(run.get("wait_id"))
                and debate["status"] == "awaiting_judgment"):
            pending = {"wait_id": run["wait_id"], "wait_revision": run["wait_revision"],
                       "more_round_allowed": _more_round_allowed(debate),
                       "can_judge": run["initiator_id"] == verified_user_id}
        config = debate["config"]
        return {
            "run_id": run_id, "moderator_ref": debate["moderator_id"], "question": debate["question"],
            "participants": list(config["participants"]), "max_rounds": config["max_rounds"],
            "stop": config["stop"], "judge": config["judge"], "status": debate["status"],
            "end_reason": debate["end_reason"], "rounds_completed": debate["rounds_completed"],
            "rounds": [{"round": number,
                        "arguments": sorted(items, key=lambda item: order.get(item["participant_id"], len(order))),
                        "assessment": assessments.get(number)}
                       for number, items in sorted(rounds.items())],
            "summary": summary, "summary_withheld": summary_withheld,
            "judgments": [{key: item.get(key) for key in ("choice", "participant_id", "text", "actor_id", "after_round")}
                          for item in debate["judgments"]],
            "pending_judgment": pending,
        }
