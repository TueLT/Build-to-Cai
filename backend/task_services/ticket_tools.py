"""Built-in ticket + công cụ trợ lý quản trị của agent (Spec 065 §4, §5).

- `ticket_create` / `ticket_list` / `ticket_read` / `ticket_comment` / `ticket_update_status` (`TicketToolPort`): gọi
  `TicketServices` dưới danh tính requester của run (authorize + audit như trang Tickets); bình luận/đổi trạng thái ghi
  `via_agent_id` = agent gọi. `ticket_create` dựng trích đoạn từ yêu cầu trước của chính requester (`excerpt_from`), có chế
  độ `preview` để agent hiện bản nháp (gồm trích đoạn) cho requester xác nhận trước khi tạo (xác nhận theo skill, §4).
- `template_read`: cây file của Template hiện hành hoặc nguyên văn một file (Spec 090 §2), sau `TemplateConfigServices.view`
  (cần `role.manage` của requester).
- `trace_read`: cây bước của run qua `AdminServices.run_trace` (Spec 062, `observability.trace_reader`: chỉ cấu trúc — tên
  bước, loại, trạng thái, thời lượng, token, mã lỗi; không input/output), cần `admin.view` của requester.
- `admin_overview` / `run_list` / `approval_list` / `connector_status` / `audit_search` (sửa đổi 13/10/2026): công cụ ĐỌC ngang
  các tab Tổng quan, Lượt chạy, Phê duyệt, Kết nối, Audit của màn Quản trị — gọi `AdminServices` dưới danh tính requester (cần
  `admin.view`, có audit), trả bản gọn: không input/output của run, không comment của người duyệt, không nội dung hội thoại.
- `template_update`: effect của platform (`harness.runtime.template_update_effect`); sau khi requester duyệt,
  `template_update_effect_caller` áp bằng `task_services.template_update.apply_update`.

Không có grant riêng cho agent: quyền = requester có `agent.execute` trên agent ∩ agent bind tool ∩ quyền của requester
(kiểm ở service). Core không có code riêng của trợ lý quản trị: PA chỉ là agent của Template bind các tool này.
"""

import json
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select

from api.errors import ApiError
from harness.runtime.types import ADMIN_READ_TOOL_IDS, PLATFORM_QUERY_MODELS, ToolCallError, ToolCallResult
from persistence.schema import runs
from task_services.agent_routines import RoutineEffectOutcome
from task_services.platform import Conflict, Denied, NotFound
from task_services.tickets import TicketError, TicketServices, build_excerpt, parse_ticket_ref, ticket_ref
from template.errors import TemplateNotConfigured
from template.store import TemplateManagedByParent

RESULT_MAX_CHARS = 30_000
LIST_COMMENT_CHARS = 300
TRACE_MAX_SPANS = 200
ADMIN_LIST_DEFAULT = 20
CONNECTOR_CALLS_SHOWN = 10


def _day(value: Any) -> str:
    return str(value)[:19].replace("T", " ") if value else ""


def admin_read(admin, tool: str, args, requester: str) -> Any:
    """Công cụ đọc ngang các tab Quản trị: bản gọn của dữ liệu `AdminServices` (cùng gate `admin.view` và audit như màn Quản trị).
    Chỉ trường cấu trúc/đếm; không input/output của run, không comment của người duyệt."""
    limit = getattr(args, "limit", None) or ADMIN_LIST_DEFAULT
    if tool == "admin_overview":
        view = admin.overview(requester)
        return {"hiện_tại": {"run_đang_chạy": view["runs_running"], "run_đang_chờ": view["runs_waiting"],
                             "phê_duyệt_đang_chờ": view["approvals_pending"]},
                "24_giờ_qua": {"run_lỗi": view["runs_failed"], "phê_duyệt_hết_hạn": view["approvals_expired"],
                               "dead_letter": view["dead_letters"], "lỗi_tool_call": view["tool_call_errors"]},
                "tracing_bật": view.get("tracing_enabled"), "từ": _day(view["window_start"])}
    if tool == "run_list":
        page = admin.runs(requester, status=args.status, agent_id=args.agent_id, root_only=bool(args.root_only), limit=limit)
        lines = [{"run": item["run_id"], "trạng_thái": item["status"], "chờ_vì": item["wait_reason"], "agent": item["agent_id"],
                  "người_yêu_cầu": item["initiator_id"], "run_cha": item["parent_run_id"], "mã_lỗi": item["failure_code"],
                  "tạo_lúc": _day(item["created_at"])} for item in page.items]
        return {"runs": lines, "còn_nữa": page.next_cursor is not None} if lines else "Không có run nào khớp."
    if tool == "approval_list":
        page = admin.approvals(requester, kind=args.kind, state=args.state, limit=limit)
        lines = [{"proposal": item["proposal_id"], "loại": item["kind"], "hành_động": item["action"], "trạng_thái": item["state"],
                  "người_duyệt": item["approver_ref"], "quyết_định": (item["decision"] or {}).get("choice"),
                  "hết_hạn": _day(item["expires_at"]), "tạo_lúc": _day(item["created_at"])} for item in page.items]
        return {"phê_duyệt": lines, "còn_nữa": page.next_cursor is not None} if lines else "Không có phê duyệt nào khớp."
    if tool == "connector_status":
        view = admin.connectors(requester)
        drifting = [{"tool": item["tool_id"], "drift": item["drift"], "lý_do": item["drift_reason"],
                     "agent_bind": item["bound_agents"]} for item in view["tools"] if item["drift"] != "in_sync"]
        return {"template_version": view["template_version"],
                "máy_chủ": [{"origin": item["origin"], "truy_cập": item["reachability"], "mã_lỗi": item["error_code"],
                             "độ_trễ_ms": item["latency_ms"], "tool": len(item["tool_ids"])} for item in view["servers"]],
                "số_tool": len(view["tools"]), "tool_lệch_manifest": drifting,
                "lời_gọi_gần_đây": [{"tool": call["tool_id"], "agent": call["agent_id"], "kết_quả": call["result"],
                                     "thời_lượng_ms": call["duration_ms"], "lúc": _day(call["created_at"])}
                                    for call in view["recent_calls"][:CONNECTOR_CALLS_SHOWN]]}
    if tool == "audit_search":
        page = admin.audit(requester, action=args.action, actor_id=args.actor_id, decision=args.decision, limit=limit,
                           scope="all" if args.include_views else "significant")
        lines = [{"lúc": _day(item["created_at"]), "event": item["event"], "người": item["actor_id"], "agent": item["agent_id"],
                  "tài_nguyên": f"{item['resource_type']}:{item['resource_id']}", "kết_quả": item["decision"],
                  "lý_do": item["reason_code"]} for item in page.items]
        return {"sự_kiện": lines, "còn_nữa": page.next_cursor is not None} if lines else "Không có sự kiện audit nào khớp."
    raise ValueError(f"{tool} không phải tool đọc quản trị")


def _error(tool_id: str, call_id: str, code: str, message: str, args: dict | None = None) -> ToolCallResult:
    return ToolCallResult(tool_id=tool_id, call_id=call_id, status="error",
                          error=ToolCallError(code=code, message=message), args=args)  # type: ignore[arg-type]


def _ok(tool_id: str, call_id: str, payload: Any, args: dict | None) -> ToolCallResult:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, default=str)
    if len(text) > RESULT_MAX_CHARS:
        text = text[:RESULT_MAX_CHARS] + " … [đã cắt]"
    return ToolCallResult(tool_id=tool_id, call_id=call_id, status="ok", args=args, limitations=[text])


def _comment_line(item: dict[str, Any] | None) -> dict[str, Any] | None:
    if item is None:
        return None
    text = item["text"]
    return {"by": item["author_name"] + (f" (qua {item['via_agent_name']})" if item.get("via_agent_name") else ""),
            "kind": item["kind"], "text": text if len(text) <= LIST_COMMENT_CHARS else text[:LIST_COMMENT_CHARS] + "…",
            "at": str(item["created_at"])}


def _ticket_line(item: dict[str, Any]) -> dict[str, Any]:
    line = {"ticket": item["ref"], "title": item["title"], "type": item["type"], "status": item["status"],
            "area": item.get("area"), "created_by": item["created_by_name"], "updated_at": str(item["updated_at"]),
            "resolved_version": item.get("resolved_version"), "latest_comment": _comment_line(item.get("last_comment"))}
    if item.get("source_org_id"):
        line["from_space"] = item.get("source_org_name") or item["source_org_id"]  # Spec 087 §9; area theo Template space
    return line


def _ticket_detail(item: dict[str, Any]) -> dict[str, Any]:
    return {**_ticket_line(item), "description": item["description"], "excerpt": item.get("excerpt"),
            "source": item.get("source"), "comments": [_comment_line(comment) for comment in item.get("comments") or []]}


class TicketToolPort:
    """Một port cho bảy tool đọc/ghi trực tiếp (ticket_*, template_read, trace_read); `request` là `ToolRequestOutcome`."""

    def __init__(self, services) -> None:
        self.services = services
        self.engine = services.engine

    def run(self, request, *, run_id: str, agent_id: str, scope_ref: str, call_id: str) -> ToolCallResult:
        tool = request.tool
        raw = dict(request.platform_query or {})
        with self.engine.connect() as conn:
            run = conn.execute(select(runs.c.org_id, runs.c.initiator_id).where(
                runs.c.run_id == run_id, runs.c.execution_scope_ref == scope_ref)).one_or_none()
        if run is None:
            return ToolCallResult(tool_id=tool, call_id=call_id, status="denied")
        try:
            args = PLATFORM_QUERY_MODELS[tool].model_validate(raw)
        except ValidationError as exc:
            return _error(tool, call_id, "invalid_args", f"Đối số không hợp lệ: {exc.errors()[0]['msg']}", raw)
        requester = run.initiator_id
        try:
            return _ok(tool, call_id, self._dispatch(tool, args, requester, run_id, agent_id), raw)
        except (TicketError, ValueError) as exc:
            return _error(tool, call_id, "invalid_args", str(exc), raw)
        except Denied as exc:
            return _error(tool, call_id, "not_allowed", _denied_message(tool, exc.reason_code), raw)
        except NotFound as exc:
            return _error(tool, call_id, "invalid_args", f"Không tìm thấy {exc} (hoặc requester không xem được).", raw)
        except (Conflict, TemplateNotConfigured) as exc:
            return _error(tool, call_id, "tool_error", str(exc), raw)
        except ApiError as exc:
            return _error(tool, call_id, "tool_error", exc.message, raw)

    def _dispatch(self, tool: str, args, requester: str, run_id: str, agent_id: str) -> Any:
        tickets = TicketServices(self.services)
        if tool == "ticket_create":
            excerpt = source = None
            if args.excerpt_from:
                excerpt, source = build_excerpt(self.engine, run_id, requester, args.excerpt_from)
            if args.preview:
                _, can_create, _ = tickets.access(requester)
                if not can_create:
                    raise Denied("ticket_create_denied")
                return {"draft": {"title": args.title, "type": args.type, "area": args.area,
                                  "description": args.description, "excerpt": excerpt},
                        "note": "Bản nháp, CHƯA tạo ticket. Hiện toàn bộ bản nháp (gồm trích đoạn) cho requester và chờ "
                                "requester đồng ý rồi mới gọi ticket_create với preview=false."}
            view = tickets.create(requester, title=args.title, type=args.type, description=args.description,
                                  area=args.area, excerpt=excerpt, source=source, via_agent_id=agent_id, run_id=run_id)
            return {"created": view["ref"], "ticket": _ticket_detail(view)}
        if tool == "ticket_list":
            listing = tickets.listing(requester, status=args.status, query=args.query)
            items = [_ticket_line(item) for item in listing["items"]]
            return {"tickets": items, "scope": "mọi ticket của org" if listing["can_manage"] else "ticket của requester"} \
                if items else "Không có ticket nào khớp."
        if tool == "ticket_read":
            return _ticket_detail(tickets.get(requester, parse_ticket_ref(args.ticket)))
        if tool == "ticket_comment":
            view = tickets.comment(requester, parse_ticket_ref(args.ticket), args.text, via_agent_id=agent_id,
                                   run_id=run_id)
            return {"commented": view["ref"], "latest_comment": _comment_line(view.get("last_comment"))}
        if tool == "ticket_update_status":
            view = tickets.set_status(requester, parse_ticket_ref(args.ticket), args.status, via_agent_id=agent_id,
                                      run_id=run_id)
            return {"ticket": view["ref"], "status": view["status"]}
        if tool == "template_read":
            from task_services.template_update import read_file

            return read_file(self.services, requester, args.path, args.from_line, getattr(args, "template_id", None))
        if tool == "trace_read":
            return _trace_text(self.services, requester, args.run)
        if tool in ADMIN_READ_TOOL_IDS:
            from task_services.admin import AdminServices

            return admin_read(AdminServices(self.services), tool, args, requester)
        raise ValueError(f"{tool} không phải tool ticket")


def _denied_message(tool: str, reason: str) -> str:
    need = {"ticket_update_status": "ticket.manage", "template_read": "role.manage (quyền sửa Template)",
            "trace_read": "admin.view", **{admin_tool: "admin.view" for admin_tool in ADMIN_READ_TOOL_IDS}}.get(
                tool, "ticket.create hoặc ticket.manage")
    return f"Requester không có quyền ({need}); không làm thay được ({reason})."


def _trace_text(services, requester: str, run_id: str) -> str:
    """Cây span chỉ cấu trúc: mỗi dòng `tên [loại] trạng thái thời lượng token mã lỗi`, thụt theo độ sâu."""
    from task_services.admin import AdminServices

    view = AdminServices(services).run_trace(requester, run_id)
    if view["state"] != "ok":
        return f"Trace của {run_id}: {view['state']} (tracing tắt, LangSmith không đọc được hoặc chưa có span)."
    lines = [f"Trace {run_id}: {view['total_ms']} ms, {view['total_tokens']} token"
             + (" (đã cắt)" if view["truncated"] else "")]
    for span in view["spans"][:TRACE_MAX_SPANS]:
        extra = "".join([f" {span['tokens']} tok" if span.get("tokens") else "",
                         f" lỗi={span['error_code']}" if span.get("error_code") else ""])
        lines.append(f"{'  ' * span['depth']}- {span['name']} [{span['kind']}] {span['status']} "
                     f"{span['duration_ms']} ms{extra}")
    if len(view["spans"]) > TRACE_MAX_SPANS:
        lines.append(f"… còn {len(view['spans']) - TRACE_MAX_SPANS} bước")
    return "\n".join(lines)


def template_update_effect_caller(services):
    """Thực thi effect `template_update` đã duyệt (gọi trong `PgEffectPort`): áp dưới danh tính requester rồi ghi ticket."""
    from task_services.template_update import UpdateError, access_warning_text, apply_update, proposal_base_version

    def call(request) -> RoutineEffectOutcome:
        tool_id, args = request.tool_id, dict(request.args)
        call_id = request.effect_key

        def failed(code: str, message: str) -> RoutineEffectOutcome:
            return RoutineEffectOutcome(result=_error(tool_id, call_id, code, message, args), dispatched=False)

        with services.engine.connect() as conn:
            run = conn.execute(select(runs.c.initiator_id, runs.c.agent_id).where(
                runs.c.run_id == request.run_id)).one_or_none()
        if run is None:
            return failed("not_allowed", "Không tìm thấy run của effect.")
        requester = run.initiator_id
        try:
            receipt = apply_update(services, requester, args, idempotency_key=f"tu:{request.effect_key}",
                                   base_version=proposal_base_version(services.engine, request.run_id))
        except UpdateError as exc:
            return failed("invalid_args", str(exc))
        except Denied as exc:
            return failed("not_allowed", f"Requester không có quyền lưu thay đổi này ({exc.reason_code}): cần role.manage "
                                         "và agent.configure trên agent bị sửa, như khi tự lưu ở màn Template.")
        except (Conflict, NotFound, TemplateNotConfigured, TemplateManagedByParent) as exc:
            return failed("tool_error", str(exc))
        except ApiError as exc:
            return failed("tool_error", f"{exc.code}: {exc.message}")
        version = receipt["template_version"]
        resolved = TicketServices(services).record_resolution(requester, receipt.get("tickets") or [], version,
                                                              via_agent_id=request.agent_id or run.agent_id,
                                                              run_id=request.run_id)
        payload = {"status": "applied", "template_version": version, "files": receipt.get("files") or [],
                   "agents_created": receipt.get("agents_created") or [],
                   "agents_toggled": receipt.get("agents_toggled") or [],
                   "tickets_noted": [ticket_ref(number) for number in resolved]}
        # Spec 087 §11: Template của space (org không dùng) — space chỉ đổi khi admin nâng version ở tab Spaces.
        head = (f"Đã lưu Template {receipt['template_id']} v{version} (space dùng Template này chỉ đổi khi admin bấm "
                f"\"Nâng lên v{version}\" ở Quản trị › Spaces): " if receipt.get("template_id")
                else f"Đã áp Template v{version}: ")
        # Spec 095 §1: role chạy được agent nhưng chưa đọc được corpus của agent — để trợ lý nói với admin.
        warnings = receipt.get("access_warnings") or []
        return RoutineEffectOutcome(result=ToolCallResult(
            tool_id=tool_id, call_id=call_id, status="ok", args=args,
            limitations=[head + json.dumps(payload, ensure_ascii=False),
                         *([access_warning_text(warnings)] if warnings else [])]))

    return call
