"""Bảng kỳ vọng authorization cho MỌI route của API (scope §5 bước 5, route-coverage).

Mỗi route (method, path) phải có đúng một entry: hoặc nằm trong `PUBLIC_ROUTES` (không cần danh
tính), hoặc trong `ROUTES` với mã HTTP mong đợi khi gọi bằng **member không role/grant** của org mẫu
(`user-sample-no-role` trong people file local) trên resource của người khác. Mặc định là 403; mã
khác phải ghi lý do trong `reason`. Thêm route mới mà chưa review và khai entry ở đây thì
`tests/unit/test_route_authorization_table.py` fail; hành vi thật được kiểm ở
`tests/integration/test_route_authorization_coverage.py`.

Placeholder trong `url` (`{conversation_id}`, `{task_id}`...) lấy từ dữ liệu seed của test
integration (flow `_sample` thật: conversation/request/run/proposal/task/notification/routine
của người khác).
"""

from dataclasses import dataclass, field
from typing import Any

# Cùng lý do cho các route trả 200 vì chỉ lộ dữ liệu của chính viewer.
OWN_ITEMS = ("200: owner rule S2 — danh sách chỉ gồm item của chính viewer (member nào cũng có grant "
             "trên resource = chính mình); không lộ item của người khác.")
DIRECTORY = ("200: danh bạ org (tên, vị trí, role, tuyến báo cáo) hiển thị cho mọi member (ADR 009 §3); "
             "cấu hình agent chỉ trả khi có agent.read.")
HIDDEN = "404: che sự tồn tại item của người khác (lọc theo owner trước khi kiểm grant)."


@dataclass(frozen=True)
class Expectation:
    status: int
    url: str
    body: dict[str, Any] | None = None
    reason: str = ""  # bắt buộc khi status != 403
    params: dict[str, Any] = field(default_factory=dict)


PUBLIC_ROUTES: dict[tuple[str, str], str] = {
    ("GET", "/api/health"): "Liveness, không trả dữ liệu nghiệp vụ.",
    # Spec 103 §4: ALB/deploy gọi không có danh tính; chỉ trả ready/not_ready và mã lý do, không chi tiết hạ tầng.
    ("GET", "/api/health/ready"): "Readiness (DB + migration ở head) cho load balancer; không dữ liệu nghiệp vụ.",
    ("GET", "/openapi.json"): "Contract công khai của API (FastAPI).",
    ("GET", "/docs"): "Swagger UI của FastAPI, chỉ đọc contract.",
    ("GET", "/docs/oauth2-redirect"): "Trang redirect tĩnh của Swagger UI.",
    ("GET", "/redoc"): "ReDoc của FastAPI, chỉ đọc contract.",
    # Spec 057 §1: trang đăng nhập chưa có danh tính. config chỉ trả hai cờ bật/tắt (không dữ liệu nghiệp vụ); start tạo
    # state/nonce một lần rồi chuyển tới Google; callback do Google chuyển trình duyệt về, xác minh ID token rồi mới tạo
    # phiên (không khớp → /login?error=google_not_linked, không lộ người nào tồn tại). Thiếu cấu hình → 404.
    ("GET", "/api/v1/auth/config"): "Cờ đăng nhập Google / người mẫu cho trang đăng nhập; không dữ liệu nghiệp vụ.",
    # Bộ chọn người mẫu: chỉ khi CAI_DEV_IDENTITY=1 (local/test/demo, demo sau access gate) — ở đó ai cũng đăng nhập được
    # bằng mọi người mẫu qua X-Dev-User, nên danh sách không lộ gì thêm. Dev identity tắt → 404 dev_identity_disabled.
    ("GET", "/api/v1/auth/dev-personas"): "Người mẫu cho màn đăng nhập; chỉ khi bật dev identity (local/test/demo).",
    ("GET", "/api/v1/auth/google/start"): "Bắt đầu đăng nhập Google (chưa có danh tính); chỉ chuyển trình duyệt.",
    ("GET", "/api/v1/auth/google/callback"): "Google chuyển trình duyệt về; danh tính chỉ có sau khi xác minh ID token.",
    ("POST", "/api/v1/auth/logout"): ("Chỉ thu hồi phiên của cookie chính request gửi; có phiên hợp lệ → authorize "
                                      "identity.link trên chính mình (owner rule S2, có audit); không có → chỉ xóa cookie."),
    # Spec 057 (sửa 06/10/2026): MCP server Google chuyển trình duyệt về sau bước kết nối Calendar nối tiếp đăng nhập.
    # Bước bắt đầu đã authorize identity.link trên chính người đăng nhập (trong callback); route này chỉ đổi tham số
    # kết quả thành `calendar=…` và chuyển về đường dẫn tương đối của web.
    ("GET", "/api/v1/auth/google/calendar-return"): ("Chỉ chuyển trình duyệt về `next` (đường dẫn tương đối) kèm "
                                                     "calendar=connected|skipped|error; không đọc/ghi dữ liệu."),
    # Spec 098: danh tính là cookie `cai_signup` ký từ ID token Google đã xác minh (chưa liên kết với ai); chưa có phiên
    # hay dữ liệu org nào để kiểm grant. Chỉ tạo org MỚI (giới hạn mỗi ngày), audit `org.self_signup`; quyền của admin
    # sau đó sinh từ Template khởi đầu như org tạo bằng lệnh.
    ("GET", "/api/v1/auth/signup"): "Email/tên của chính tài khoản Google trong cookie ký và cờ còn suất; không dữ liệu org.",
    ("POST", "/api/v1/auth/signup/orgs"): ("Tạo org mới cho chính tài khoản Google trong cookie ký (không vào org có "
                                           "sẵn), giới hạn mỗi ngày, có audit."),
    # Spec 114: trang `/invite` gửi token lời mời (từ phần `#` của link, 32 byte ngẫu nhiên, server chỉ giữ hash) trong
    # thân JSON. preview chỉ trả tên tổ chức/người mời/role/space và email được mời đã che; accept cần thêm cookie
    # `cai_signup` (ID token Google đã xác minh, chưa liên kết) và chỉ vào đúng org của lời mời, một lần, có audit.
    ("POST", "/api/v1/auth/signup/invites/preview"): ("Nội dung một lời mời theo token bí mật của nó (không liệt kê, "
                                                      "không dữ liệu nghiệp vụ); token sai/hết hạn → 404."),
    ("POST", "/api/v1/auth/signup/invites/accept"): ("Nhận lời mời theo token bằng tài khoản Google trong cookie ký "
                                                     "(chưa thuộc ai): vào đúng org/space/role của lời mời, một lần, audit."),
    # Spec 165 §3: hệ thống bên ngoài gọi webhook của routine, không có phiên. Danh tính là khóa riêng của routine
    # (Bearer, so hash bằng compare_digest); khóa sai/thiếu → 401 như nhau. Khóa đúng thì lần chạy dùng quyền HIỆN HÀNH
    # của người tạo (authorize như lần chạy theo lịch), chờ duyệt mọi hành động ghi (`plan_first`), có audit.
    ("POST", "/api/v1/hooks/routines/{routine_id}"): ("Webhook routine: xác thực bằng khóa riêng của routine; lần chạy "
                                                      "theo quyền hiện hành của người tạo, hành động ghi chờ duyệt."),
    # Spec 173 §2: helper trên máy người dùng chưa có danh tính; mã ghép một lần (10 phút, hash) do chính người đó tạo
    # trong Cài đặt là bằng chứng. Máy mới thuộc đúng người tạo mã; sai mã tối đa 10 lần mỗi IP trong 10 phút (429).
    ("POST", "/api/v1/computer/helper/pair"): ("Helper đổi mã ghép một lần lấy token máy của chính người tạo mã; giới "
                                               "hạn lần sai theo IP, có audit computer.device_paired."),
}

# Mã mong đợi khi gọi route công khai không tham số trong môi trường test (mặc định 200). Đăng nhập Google chưa cấu hình
# ở test route-coverage → 404 `google_signin_disabled` (luồng bật kiểm ở tests/integration/test_google_sign_in.py).
PUBLIC_STATUS: dict[tuple[str, str], int] = {
    ("GET", "/api/v1/auth/google/start"): 404,
    ("GET", "/api/v1/auth/google/callback"): 404,
    ("GET", "/api/v1/auth/google/calendar-return"): 302,
    # Đăng nhập Google chưa cấu hình → 404 `signup_disabled`; POST thiếu Idempotency-Key và body → 422 (luồng thật ở
    # tests/integration/test_self_signup.py).
    ("GET", "/api/v1/auth/signup"): 404,
    ("POST", "/api/v1/auth/signup/orgs"): 422,
    # Thiếu body → 422 (luồng thật ở tests/integration/test_invites.py).
    ("POST", "/api/v1/auth/signup/invites/preview"): 422,
    ("POST", "/api/v1/auth/signup/invites/accept"): 422,
    # Không có khóa → 401 `invalid_webhook_key` (luồng thật ở tests/integration/test_routines.py).
    ("POST", "/api/v1/hooks/routines/{routine_id}"): 401,
    # Thiếu body → 422 (luồng ghép thật ở tests/integration/test_computer_devices.py).
    ("POST", "/api/v1/computer/helper/pair"): 422,
}

_CONFIGURATION = {
    "expected_version": 0, "name": "Điều phối (sửa)", "description": "Mô tả tổng hợp", "role": "Điều phối",
    "instructions": "Chỉ dẫn tổng hợp", "model_ref": "{model_ref}", "skill_ids": [], "tool_ids": [],
    "delegate_agent_ids": [],
}

V1 = "/api/v1"
_COMPUTER_SESSION = f"cs_{'0' * 32}"
_COMPUTER_DEVICE = f"cd_{'0' * 32}"

ROUTES: dict[tuple[str, str], Expectation] = {
    # --- Conversation / request ---
    ("GET", f"{V1}/conversations"): Expectation(200, f"{V1}/conversations", reason=OWN_ITEMS),
    ("POST", f"{V1}/conversations"): Expectation(403, f"{V1}/conversations", {"target_agent_id": "{agent_id}"}),
    ("POST", f"{V1}/conversations/{{conversation_id}}/messages"): Expectation(
        403, f"{V1}/conversations/{{conversation_id}}/messages", {"text": "Xin chào", "target_agent_id": "{agent_id}"}),
    ("GET", f"{V1}/conversations/{{conversation_id}}/messages"): Expectation(
        403, f"{V1}/conversations/{{conversation_id}}/messages"),
    # Spec 060: cùng điều kiện đọc hội thoại như GET messages (thành viên + conversation.read) nên người ngoài nhận 403.
    ("POST", f"{V1}/conversations/{{conversation_id}}/typing"): Expectation(
        403, f"{V1}/conversations/{{conversation_id}}/typing", {"typing": True}),
    # Spec 140 §6: mốc đã đọc cần quyền đọc history (thành viên + conversation.read) → người ngoài nhận 403.
    ("POST", f"{V1}/conversations/{{conversation_id}}/read"): Expectation(
        403, f"{V1}/conversations/{{conversation_id}}/read", {"through_sequence": 1}),
    # Xóa mềm hội thoại riêng (migration 0066): thành viên (chỉ người tạo) + conversation.write → người ngoài nhận 403.
    ("DELETE", f"{V1}/conversations/{{conversation_id}}"): Expectation(
        403, f"{V1}/conversations/{{conversation_id}}"),
    ("PATCH", f"{V1}/conversations/{{conversation_id}}"): Expectation(
        403, f"{V1}/conversations/{{conversation_id}}", {"title": "Đổi tên", "expected_version": 1}),
    ("GET", f"{V1}/search"): Expectation(200, f"{V1}/search", reason=OWN_ITEMS, params={"q": "xin"}),
    # Spec 140 §7: góp ý gửi dưới tên chính mình (owner rule S2 `feedback.submit`), không đọc/ghi item của người khác.
    ("POST", f"{V1}/feedback"): Expectation(
        201, f"{V1}/feedback", {"category": "idea", "message": "Góp ý thử"},
        reason="201: owner rule S2 — ai cũng gửi được góp ý của chính mình; chỉ admin đọc (admin/feedback)."),
    ("GET", f"{V1}/conversations/{{conversation_id}}/requests"): Expectation(
        403, f"{V1}/conversations/{{conversation_id}}/requests"),
    # Spec 037: trao đổi giữa agent — đọc như history hội thoại (thành viên + conversation.read); gửi tin luôn bị từ
    # chối, nhưng quyền đọc được kiểm trước nên người ngoài nhận 403 (người đọc được nhận 409 agent_thread_read_only).
    ("GET", f"{V1}/conversations/{{conversation_id}}/summaries"): Expectation(
        403, f"{V1}/conversations/{{conversation_id}}/summaries"),
    ("GET", f"{V1}/conversations/{{conversation_id}}/threads"): Expectation(
        403, f"{V1}/conversations/{{conversation_id}}/threads"),
    ("GET", f"{V1}/conversations/{{conversation_id}}/threads/{{thread_id}}"): Expectation(
        403, f"{V1}/conversations/{{conversation_id}}/threads/{{thread_id}}"),
    ("POST", f"{V1}/conversations/{{conversation_id}}/threads/{{thread_id}}/messages"): Expectation(
        403, f"{V1}/conversations/{{conversation_id}}/threads/{{thread_id}}/messages", {"text": "Xin chào"}),
    # Spec 026: file hội thoại. Tải lên kiểm thành viên + conversation.read trước khi đọc body (body JSON ở đây không
    # phải multipart nhưng bị từ chối vì quyền trước); tải về/liệt kê như đọc hội thoại; xóa: người tải lên hoặc admin.
    ("POST", f"{V1}/conversations/{{conversation_id}}/files"): Expectation(
        403, f"{V1}/conversations/{{conversation_id}}/files", {}),
    ("GET", f"{V1}/conversations/{{conversation_id}}/files"): Expectation(
        403, f"{V1}/conversations/{{conversation_id}}/files"),
    ("GET", f"{V1}/files/{{file_id}}/content"): Expectation(403, f"{V1}/files/{{file_id}}/content"),
    # Spec 140 §8b: xem trước file kiểm quyền như tải về.
    ("GET", f"{V1}/files/{{file_id}}/preview"): Expectation(403, f"{V1}/files/{{file_id}}/preview"),
    ("DELETE", f"{V1}/files/{{file_id}}"): Expectation(403, f"{V1}/files/{{file_id}}"),
    ("POST", f"{V1}/requests/{{request_id}}/cancel"): Expectation(
        403, f"{V1}/requests/{{request_id}}/cancel", {"expected_version": 1}),
    # Spec 030 B1: hủy request đang chờ người cần `request.cancel` trên requester (owner rule hoặc grant Template).
    ("POST", f"{V1}/requests/{{request_id}}/cancel-waiting"): Expectation(
        403, f"{V1}/requests/{{request_id}}/cancel-waiting", {"expected_version": 1}),
    # Spec 045: tạm dừng cần `request.cancel` trên requester (như hủy); tiếp tục chỉ requester + `request.reply`.
    ("POST", f"{V1}/requests/{{request_id}}/pause"): Expectation(
        403, f"{V1}/requests/{{request_id}}/pause", {"expected_version": 1}),
    ("POST", f"{V1}/requests/{{request_id}}/resume"): Expectation(
        403, f"{V1}/requests/{{request_id}}/resume", {"expected_version": 1, "text": "Chỉ dẫn tổng hợp"}),
    # --- Run / task ---
    ("POST", f"{V1}/runs/{{run_id}}/replies"): Expectation(
        403, f"{V1}/runs/{{run_id}}/replies", {"wait_id": "wait-x", "wait_revision": 1, "text": "Trả lời"}),
    ("GET", f"{V1}/runs/{{run_id}}"): Expectation(403, f"{V1}/runs/{{run_id}}"),
    # Spec 055 §4: Điều hướng/Dừng riêng một run — chỉ requester của request chứa run (membership `request_not_owner`,
    # có audit) rồi `request.reply` / `request.cancel` trên requester.
    ("POST", f"{V1}/runs/{{run_id}}/guidance"): Expectation(
        403, f"{V1}/runs/{{run_id}}/guidance", {"text": "Chỉ dẫn tổng hợp", "expected_version": 1}),
    ("POST", f"{V1}/runs/{{run_id}}/stop"): Expectation(403, f"{V1}/runs/{{run_id}}/stop", {}),
    # Spec 019: cùng quyền đọc như GET run (membership conversation + grant) trước khi đọc tranh luận.
    ("GET", f"{V1}/runs/{{run_id}}/debate"): Expectation(403, f"{V1}/runs/{{run_id}}/debate"),
    # Spec 042: kế hoạch của run, cùng quyền đọc như GET run (quyết định đi qua route approval hiện có).
    ("GET", f"{V1}/runs/{{run_id}}/plan"): Expectation(403, f"{V1}/runs/{{run_id}}/plan"),
    # Spec 024: cùng quyền đọc như GET run trước khi đọc code/output sandbox (nội dung còn kiểm source.read).
    ("GET", f"{V1}/runs/{{run_id}}/sandbox-executions"): Expectation(403, f"{V1}/runs/{{run_id}}/sandbox-executions"),
    # Spec 025: dòng hoạt động (bước, args tool rút gọn, tóm tắt suy nghĩ) theo đúng quyền đọc run.
    ("GET", f"{V1}/runs/{{run_id}}/activity"): Expectation(403, f"{V1}/runs/{{run_id}}/activity"),
    ("GET", f"{V1}/tasks"): Expectation(200, f"{V1}/tasks", reason=OWN_ITEMS),
    ("GET", f"{V1}/tasks/{{task_id}}"): Expectation(403, f"{V1}/tasks/{{task_id}}"),
    ("POST", f"{V1}/tasks/{{task_id}}/result"): Expectation(
        403, f"{V1}/tasks/{{task_id}}/result", {"outcome": "done", "summary": "Xong"}),
    ("POST", f"{V1}/tasks/{{task_id}}/cancel"): Expectation(403, f"{V1}/tasks/{{task_id}}/cancel", {}),
    ("GET", f"{V1}/tasks/{{task_id}}/detail"): Expectation(403, f"{V1}/tasks/{{task_id}}/detail"),
    ("GET", f"{V1}/sources/{{source_id}}"): Expectation(
        403, f"{V1}/sources/{{source_id}}", params={"expected_hash": "sha256:khong-quan-trong"}),
    # --- Member / Template ---
    ("GET", f"{V1}/members"): Expectation(200, f"{V1}/members", reason=DIRECTORY),
    ("GET", f"{V1}/members/{{member_id}}"): Expectation(200, f"{V1}/members/{{member_id}}", reason=DIRECTORY),
    # Spec 057 §2: gán/gỡ email Google của một người cần role.manage trên org của viewer (kiểm trước khi tra người).
    ("PUT", f"{V1}/members/{{member_id}}/google-identity"): Expectation(
        403, f"{V1}/members/{{member_id}}/google-identity", {"email": "route-coverage@example.test"}),
    ("DELETE", f"{V1}/members/{{member_id}}/google-identity"): Expectation(
        403, f"{V1}/members/{{member_id}}/google-identity"),
    # Spec 057 §1: danh tính của chính viewer (identity.read trên chính mình, owner rule S2); đăng xuất chỉ thu hồi phiên
    # của cookie chính request gửi (không có cookie → 200, signed_out false), không đụng phiên của người khác.
    ("GET", f"{V1}/auth/me"): Expectation(200, f"{V1}/auth/me", reason=(
        "200: owner rule S2 — chỉ trả danh tính của chính viewer (identity.read trên principal của mình).")),
    # Spec 112 §3: phiên đăng nhập của chính viewer (identity.read / identity.link trên chính mình, owner rule S2).
    ("GET", f"{V1}/me/sessions"): Expectation(200, f"{V1}/me/sessions", reason=(
        "200: owner rule S2 — chỉ phiên của chính viewer; người mẫu không có phiên → danh sách rỗng.")),
    ("DELETE", f"{V1}/me/sessions/{{session_id}}"): Expectation(404, f"{V1}/me/sessions/{{session_id}}", reason=(
        "404: phiên của người khác → session_not_found như phiên không tồn tại (không dò được ID); không đổi gì.")),
    ("POST", f"{V1}/me/sessions/revoke-others"): Expectation(409, f"{V1}/me/sessions/revoke-others", {}, reason=(
        "409: chỉ đụng phiên của chính viewer; đi bằng người mẫu (không có phiên hiện tại) → no_current_session.")),
    # Spec 087 §7: org của chính viewer cho bộ chuyển org, cùng quyền như /auth/me.
    ("GET", f"{V1}/auth/memberships"): Expectation(200, f"{V1}/auth/memberships", reason=(
        "200: org của chính viewer (identity.read trên principal của mình, owner rule S2); luôn có org hiện tại.")),
    ("GET", f"{V1}/templates/current"): Expectation(200, f"{V1}/templates/current", reason=(
        "200: tóm tắt Template (role, danh bạ agent) cho mọi member; corpus/effect/chi tiết agent lọc theo quyền.")),
    # --- Phòng (Spec 055 slice 4) ---
    ("GET", f"{V1}/rooms"): Expectation(200, f"{V1}/rooms", reason=(
        "200: chỉ phòng mà viewer đang giữ role của phòng (owner rule S2 trên conversation.read của chính mình); member "
        "không role không có phòng nào.")),
    ("POST", f"{V1}/rooms/{{room_id}}/open"): Expectation(404, f"{V1}/rooms/{{room_id}}/open", reason=(
        "404: không phải thành viên phòng (không giữ role của phòng) → che sự tồn tại phòng, deny membership có audit.")),
    ("POST", f"{V1}/messages/{{message_id}}/share"): Expectation(403, f"{V1}/messages/{{message_id}}/share"),
    # --- Approval / effect ---
    ("GET", f"{V1}/approvals/{{proposal_id}}"): Expectation(403, f"{V1}/approvals/{{proposal_id}}"),
    ("POST", f"{V1}/approvals/{{proposal_id}}/decisions"): Expectation(
        403, f"{V1}/approvals/{{proposal_id}}/decisions",
        {"proposal_revision": 1, "expected_version": 0, "choice": "approve"}),
    ("GET", f"{V1}/approvals/{{proposal_id}}/effect"): Expectation(
        403, f"{V1}/approvals/{{proposal_id}}/effect", params={"revision": 1}),
    # --- Notification / stream ---
    ("GET", f"{V1}/notifications"): Expectation(200, f"{V1}/notifications", reason=OWN_ITEMS),
    # Spec 096 §2: đếm/đọc hết chỉ trên inbox của chính viewer (recipient resolve từ identity, không nhận tham số người
    # khác); member không role chỉ đếm/đánh dấu được inbox rỗng của mình.
    ("GET", f"{V1}/notifications/unread-count"): Expectation(
        200, f"{V1}/notifications/unread-count", reason=OWN_ITEMS),
    ("POST", f"{V1}/notifications/read-all"): Expectation(200, f"{V1}/notifications/read-all", {}, reason=OWN_ITEMS),
    ("POST", f"{V1}/notifications/{{notification_id}}/read"): Expectation(
        404, f"{V1}/notifications/{{notification_id}}/read", reason=HIDDEN),
    ("GET", f"{V1}/stream"): Expectation(200, f"{V1}/stream", reason=(
        "200: stream theo viewer; mọi event (replay và live) lọc theo quyền hiện hành, không lộ event của "
        "người khác.")),
    # --- Config editor ---
    ("GET", f"{V1}/agents"): Expectation(200, f"{V1}/agents", reason=(
        "200: danh sách agent chỉ gồm trường danh bạ (tên, mô tả, role), như GET /members; instructions/"
        "model/tools cần agent.read ở GET /agents/{id}/configuration.")),
    ("GET", f"{V1}/agents/{{agent_id}}/configuration"): Expectation(403, f"{V1}/agents/{{agent_id}}/configuration"),
    # Tạo / tắt agent (Spec 014): `agent.create` trên org, `agent.configure` trên agent.
    ("GET", f"{V1}/agents/creation-options"): Expectation(403, f"{V1}/agents/creation-options"),
    ("POST", f"{V1}/agents"): Expectation(403, f"{V1}/agents", {
        "expected_template_version": 0, "member_id": "agent-route-coverage", "display_name": "Agent tổng hợp",
        "position": "Tra cứu", "instructions": "Chỉ dẫn tổng hợp", "supervisor_role": "reviewer"}),
    ("POST", f"{V1}/agents/{{agent_id}}/status"): Expectation(
        403, f"{V1}/agents/{{agent_id}}/status", {"expected_template_version": 0, "disabled": True}),
    ("POST", f"{V1}/agents/{{agent_id}}/configuration-revisions"): Expectation(
        403, f"{V1}/agents/{{agent_id}}/configuration-revisions", _CONFIGURATION),
    ("POST", f"{V1}/agents/{{agent_id}}/configuration-revisions/{{revision}}/apply"): Expectation(
        403, f"{V1}/agents/{{agent_id}}/configuration-revisions/0/apply", {"expected_version": 0}),
    # F16: memory của agent — cần `memory.read`/`memory.write` trên agent (Template role khai);
    # không-role thì 403 như mặc định.
    ("GET", f"{V1}/agents/{{agent_id}}/memory"): Expectation(403, f"{V1}/agents/{{agent_id}}/memory"),
    ("GET", f"{V1}/agents/{{agent_id}}/memory/content"): Expectation(
        403, f"{V1}/agents/{{agent_id}}/memory/content", params={"path": "/memories/MEMORY.md"}),
    ("PUT", f"{V1}/agents/{{agent_id}}/memory/content"): Expectation(
        403, f"{V1}/agents/{{agent_id}}/memory/content",
        {"path": "/memories/MEMORY.md", "content": "Ghi đè (tổng hợp)"}),
    ("DELETE", f"{V1}/agents/{{agent_id}}/memory/content"): Expectation(
        403, f"{V1}/agents/{{agent_id}}/memory/content", params={"path": "/memories/MEMORY.md"}),
    # --- Thiết lập model của org (Spec 033): `agent.configure` trên mọi agent của org ---
    # Spec 040: agent ghim — danh sách của chính mình (owner rule S2 preference.*); ghim cần agent.execute.
    ("GET", f"{V1}/agent-pins"): Expectation(200, f"{V1}/agent-pins", reason=(
        "200: owner rule S2 — chỉ trả agent ghim của chính viewer; chưa ghim → agent_ids rỗng.")),
    ("PUT", f"{V1}/agent-pins"): Expectation(403, f"{V1}/agent-pins", {"agent_ids": ["{agent_id}"]}),
    # Spec 140 §6 (AG-4): agent ẩn khỏi thanh bên của chính viewer (owner rule S2 preference.*), không kiểm agent.
    ("GET", f"{V1}/hidden-agents"): Expectation(200, f"{V1}/hidden-agents", reason=(
        "200: owner rule S2 — chỉ trả agent ẩn của chính viewer; chưa ẩn → agent_ids rỗng.")),
    ("PUT", f"{V1}/hidden-agents"): Expectation(200, f"{V1}/hidden-agents", {"agent_ids": ["{agent_id}"]}, reason=(
        "200: owner rule S2 — chỉ đổi thanh bên của chính viewer, không đổi quyền hay dữ liệu của người khác.")),
    # Spec 140 PR 8b: cờ mục dùng được của chính viewer; mỗi cờ là kết quả kiểm quyền (có audit) của route tương ứng.
    ("GET", f"{V1}/me/access"): Expectation(200, f"{V1}/me/access", reason=(
        "200: chỉ trả cờ của chính viewer (member không role: mọi cờ false); không lộ dữ liệu, route thật vẫn kiểm quyền.")),
    # Spec 168: kênh thông báo ngoài app của chính viewer (owner rule S2 preference.*); không có route cho người khác.
    ("GET", f"{V1}/muted-agents"): Expectation(200, f"{V1}/muted-agents", reason=OWN_ITEMS),
    ("PUT", f"{V1}/muted-agents"): Expectation(200, f"{V1}/muted-agents", {"agent_ids": ["{agent_id}"]}, reason=(
        "200: owner rule S2 — chỉ tắt push/email của chính viewer; không đổi quyền hay thông báo của người khác.")),
    ("PUT", f"{V1}/presence"): Expectation(204, f"{V1}/presence", {"device_id": "route-coverage", "active": True},
                                           reason="204: owner rule S2 — chỉ ghi hiện diện thiết bị của chính viewer."),
    ("GET", f"{V1}/push/config"): Expectation(200, f"{V1}/push/config", reason=(
        "200: owner rule S2 — chỉ cờ bật/tắt và khóa công khai VAPID (công khai theo thiết kế của Push API).")),
    ("GET", f"{V1}/push/subscriptions"): Expectation(200, f"{V1}/push/subscriptions", reason=OWN_ITEMS),
    ("POST", f"{V1}/push/subscriptions"): Expectation(409, f"{V1}/push/subscriptions", {
        "endpoint": "https://fcm.googleapis.com/fcm/send/route-coverage",
        "keys": {"p256dh": "route-coverage", "auth": "route-coverage"}}, reason=(
        "409: owner rule S2 cho phép (thiết bị của chính viewer); môi trường test không đặt khóa VAPID nên push_disabled.")),
    ("DELETE", f"{V1}/push/subscriptions/{{subscription_id}}"): Expectation(
        404, f"{V1}/push/subscriptions/psub_route_coverage", reason=HIDDEN),
    # Spec 054 §1: preference của chính viewer (owner rule S2 preference.*); không có route cho preference người khác.
    ("GET", f"{V1}/me/preferences"): Expectation(200, f"{V1}/me/preferences", reason=(
        "200: owner rule S2 — chỉ trả preference của chính viewer; chưa chọn → approval_mode auto.")),
    ("PUT", f"{V1}/me/preferences"): Expectation(
        200, f"{V1}/me/preferences", {"approval_mode": "plan_first", "expected_version": 0}, reason=(
            "200: owner rule S2 — chỉ ghi preference của chính viewer (resource = principal của mình).")),
    # Spec 167: quy tắc duyệt của chính viewer (owner rule S2 preference.*); của tổ chức cần quyền quản trị thiết lập model.
    ("GET", f"{V1}/approval-rules"): Expectation(200, f"{V1}/approval-rules", reason=(
        "200: owner rule S2 — quy tắc của chính viewer và quy tắc của tổ chức (chỉ đọc, member nào cũng chịu); "
        "can_manage_org = false.")),
    ("POST", f"{V1}/approval-rules"): Expectation(
        201, f"{V1}/approval-rules", {"behavior": "ask_first", "text": "Hỏi tôi trước khi gửi email"}, reason=(
            "201: owner rule S2 — quy tắc của chính viewer (scope own), chỉ đổi ai duyệt effect của chính viewer.")),
    ("PUT", f"{V1}/approval-rules/org-settings"): Expectation(
        403, f"{V1}/approval-rules/org-settings", {"members_can_allow": False, "expected_version": 0}),
    ("PUT", f"{V1}/approval-rules/apps/{{connector_id}}"): Expectation(
        403, f"{V1}/approval-rules/apps/google-drive", {"scope": "org", "level": "ask"}),
    ("PUT", f"{V1}/approval-rules/{{rule_id}}"): Expectation(
        404, f"{V1}/approval-rules/arule_{'0' * 32}",
        {"behavior": "ask_first", "text": "Hỏi trước", "expected_version": 1}, reason=HIDDEN),
    ("DELETE", f"{V1}/approval-rules/{{rule_id}}"): Expectation(
        404, f"{V1}/approval-rules/arule_{'0' * 32}", reason=HIDDEN),
    # Trạng thái làm việc của agent (AGENT.md §9.12): chỉ từ run do chính viewer khởi tạo (owner rule S2 request.read).
    ("GET", f"{V1}/agent-activity"): Expectation(200, f"{V1}/agent-activity", reason=OWN_ITEMS),
    # Spec 166: việc chính viewer gửi và routine của chính viewer (owner rule S2 request.read + routine.read).
    ("GET", f"{V1}/activity"): Expectation(200, f"{V1}/activity", reason=OWN_ITEMS),
    ("GET", f"{V1}/settings/model"): Expectation(403, f"{V1}/settings/model"),
    ("GET", f"{V1}/settings/model/revisions"): Expectation(403, f"{V1}/settings/model/revisions"),
    ("PUT", f"{V1}/settings/model"): Expectation(
        403, f"{V1}/settings/model", {"expected_version": 0, "max_output_tokens": 1000, "model_ref": None}),
    # --- Routine ---
    ("GET", f"{V1}/routines"):Expectation(200, f"{V1}/routines", reason=OWN_ITEMS),
    ("GET", f"{V1}/routines/{{routine_id}}"): Expectation(404, f"{V1}/routines/{{routine_id}}", reason=HIDDEN),
    ("POST", f"{V1}/routines"): Expectation(403, f"{V1}/routines", {
        "agent_id": "{agent_id}", "task_content": "Rà soát (tổng hợp)", "schedule": "08:00",
        "timezone": "Asia/Ho_Chi_Minh", "enabled": True}),
    ("PATCH", f"{V1}/routines/{{routine_id}}"): Expectation(
        404, f"{V1}/routines/{{routine_id}}", {"expected_version": 0, "enabled": False}, reason=HIDDEN),
    ("POST", f"{V1}/routines/{{routine_id}}/trigger"): Expectation(
        404, f"{V1}/routines/{{routine_id}}/trigger", reason=HIDDEN),
    ("POST", f"{V1}/routines/{{routine_id}}/webhook"): Expectation(
        404, f"{V1}/routines/{{routine_id}}/webhook", reason=HIDDEN),
    ("DELETE", f"{V1}/routines/{{routine_id}}/webhook"): Expectation(
        404, f"{V1}/routines/{{routine_id}}/webhook", reason=HIDDEN),
    # --- Dashboard quản trị chỉ đọc (Spec 013): cần admin.view trên org của viewer ---
    ("GET", f"{V1}/admin/overview"): Expectation(403, f"{V1}/admin/overview"),
    ("GET", f"{V1}/admin/agent-stats"): Expectation(403, f"{V1}/admin/agent-stats"),
    ("GET", f"{V1}/admin/run-metrics"): Expectation(403, f"{V1}/admin/run-metrics"),
    ("GET", f"{V1}/admin/llm-metrics"): Expectation(403, f"{V1}/admin/llm-metrics"),
    ("GET", f"{V1}/admin/cost-metrics"): Expectation(403, f"{V1}/admin/cost-metrics"),
    ("GET", f"{V1}/admin/traces"): Expectation(403, f"{V1}/admin/traces"),
    ("GET", f"{V1}/admin/feedback-metrics"): Expectation(403, f"{V1}/admin/feedback-metrics"),
    ("GET", f"{V1}/admin/runs"): Expectation(403, f"{V1}/admin/runs"),
    ("GET", f"{V1}/admin/runs/{{run_id}}/trace"): Expectation(403, f"{V1}/admin/runs/{{run_id}}/trace"),
    ("GET", f"{V1}/admin/requests"): Expectation(403, f"{V1}/admin/requests"),
    ("GET", f"{V1}/admin/approvals"): Expectation(403, f"{V1}/admin/approvals"),
    ("GET", f"{V1}/admin/connectors"): Expectation(403, f"{V1}/admin/connectors"),
    ("GET", f"{V1}/admin/audit"): Expectation(403, f"{V1}/admin/audit"),
    # Spec 113 §5: xuất audit cần admin.view như tab Audit.
    ("GET", f"{V1}/admin/audit/export"): Expectation(403, f"{V1}/admin/audit/export"),
    # Spec 113 §2: quyền dữ liệu của tổ chức cần role.manage ở org gốc (kiểm trước khi tra bản xuất).
    ("POST", f"{V1}/org/exports"): Expectation(403, f"{V1}/org/exports"),
    ("GET", f"{V1}/org/exports"): Expectation(403, f"{V1}/org/exports"),
    ("GET", f"{V1}/org/exports/{{export_id}}/download"): Expectation(
        403, f"{V1}/org/exports/exp_{'0' * 32}/download"),
    # Spec 113 §3: xem, lên lịch và hủy lịch xóa tổ chức cũng cần role.manage ở org gốc (kiểm trước khi so tên).
    ("GET", f"{V1}/org/deletion"): Expectation(403, f"{V1}/org/deletion"),
    ("POST", f"{V1}/org/deletion"): Expectation(403, f"{V1}/org/deletion", body={"confirm_org_name": "x"}),
    ("DELETE", f"{V1}/org/deletion"): Expectation(403, f"{V1}/org/deletion"),
    ("GET", f"{V1}/admin/feedback"): Expectation(403, f"{V1}/admin/feedback"),
    ("GET", f"{V1}/admin/template-versions"): Expectation(403, f"{V1}/admin/template-versions"),
    ("GET", f"{V1}/admin/template-versions/diff"): Expectation(
        403, f"{V1}/admin/template-versions/diff", params={"from_version": 1, "to_version": 1}),

    # --- Tab Role config (Spec 056): đọc cần admin.view; ghi cần role.manage trên org của viewer; demo only ---
    ("GET", f"{V1}/admin/roles"): Expectation(403, f"{V1}/admin/roles"),
    ("POST", f"{V1}/admin/roles"): Expectation(
        403, f"{V1}/admin/roles",
        {"role_id": "role-moi", "title": "Role mẫu", "expected_template_version": 1}),
    ("PUT", f"{V1}/admin/roles/{{role_id}}"): Expectation(
        403, f"{V1}/admin/roles/{{role_id}}", {"title": "Role sửa", "expected_template_version": 1}),
    ("DELETE", f"{V1}/admin/roles/{{role_id}}"): Expectation(
        403, f"{V1}/admin/roles/{{role_id}}", params={"expected_template_version": 1}),
    # --- Ma trận Policy theo actor (Spec 069): đọc cần admin.view; ghi cần role.manage trên org; demo only ---
    ("GET", f"{V1}/admin/role-connector-policy"): Expectation(403, f"{V1}/admin/role-connector-policy"),
    ("PUT", f"{V1}/admin/role-connector-policy"): Expectation(
        403, f"{V1}/admin/role-connector-policy",
        {"roles": {"desk-manager": {"directory:servicedesk": "read"}}, "expected_template_version": 1}),
    # --- Cấu hình Template + quản trị thành viên (Spec 061): đọc và ghi cần role.manage trên org; demo only ---
    ("GET", f"{V1}/admin/template-config"): Expectation(403, f"{V1}/admin/template-config"),
    ("GET", f"{V1}/admin/template-config/skill-file"): Expectation(
        403, f"{V1}/admin/template-config/skill-file", params={"skill_id": "stock-review", "path": "references/a.md"}),
    ("PUT", f"{V1}/admin/template-config"): Expectation(
        403, f"{V1}/admin/template-config", {"expected_template_version": 1, "name": "Template sửa"}),
    ("DELETE", f"{V1}/admin/template-config/agents/{{agent_id}}"): Expectation(
        403, f"{V1}/admin/template-config/agents/{{agent_id}}", params={"expected_template_version": 1}),
    # Spec 160/161 (ADR 030): xuất/nhập gói cần role.manage như màn Template; nhập kiểm quyền trước khi đọc body.
    ("GET", f"{V1}/admin/template-config/export"): Expectation(403, f"{V1}/admin/template-config/export"),
    ("POST", f"{V1}/admin/template-config/import/preview"): Expectation(
        403, f"{V1}/admin/template-config/import/preview", {}),
    ("POST", f"{V1}/admin/template-config/import"): Expectation(403, f"{V1}/admin/template-config/import", {}),
    ("GET", f"{V1}/admin/template-config/skills/export"): Expectation(
        403, f"{V1}/admin/template-config/skills/export", params={"skill_ids": "stock-review"}),
    ("POST", f"{V1}/admin/template-config/skills/import/preview"): Expectation(
        403, f"{V1}/admin/template-config/skills/import/preview", {}),
    ("POST", f"{V1}/admin/template-config/skills/import"): Expectation(
        403, f"{V1}/admin/template-config/skills/import", {}),
    # Spec 162: thư viện Template cần role.manage ở org gốc như màn Template.
    ("GET", f"{V1}/admin/library"): Expectation(403, f"{V1}/admin/library"),
    ("GET", f"{V1}/admin/library/catalog/{{entry_id}}"): Expectation(403, f"{V1}/admin/library/catalog/starter"),
    ("GET", f"{V1}/admin/library/templates/{{template_id}}"): Expectation(403, f"{V1}/admin/library/templates/_sample"),
    ("POST", f"{V1}/admin/library/catalog/{{entry_id}}/preview"): Expectation(
        403, f"{V1}/admin/library/catalog/starter/preview", {}),
    ("POST", f"{V1}/admin/library/catalog/{{entry_id}}/add"): Expectation(
        403, f"{V1}/admin/library/catalog/starter/add", {"expected_digest": "sha"}),
    ("POST", f"{V1}/admin/members"): Expectation(
        403, f"{V1}/admin/members",
        {"member_id": "user-moi", "display_name": "Người mới", "expected_template_version": 1}),
    ("PUT", f"{V1}/admin/members/{{member_id}}"): Expectation(
        403, f"{V1}/admin/members/{{member_id}}", {"display_name": "Tên sửa", "expected_template_version": 1}),
    ("DELETE", f"{V1}/admin/members/{{member_id}}"): Expectation(
        403, f"{V1}/admin/members/{{member_id}}", params={"expected_template_version": 1}),
    # --- Lời mời (Spec 114): role.manage trên org gốc (thêm space.manage khi lời mời có space) ---
    ("GET", f"{V1}/admin/invites"): Expectation(403, f"{V1}/admin/invites"),
    ("POST", f"{V1}/admin/invites"): Expectation(403, f"{V1}/admin/invites", {"role_ids": ["sample-role"]}),
    ("DELETE", f"{V1}/admin/invites/{{invite_id}}"): Expectation(
        403, f"{V1}/admin/invites/inv_00000000000000000000000000000000"),
    # --- Spaces (Spec 087 §6): mọi route cần space.manage trên org gốc của caller ---
    ("GET", f"{V1}/admin/spaces"): Expectation(403, f"{V1}/admin/spaces"),
    ("POST", f"{V1}/admin/spaces"): Expectation(
        403, f"{V1}/admin/spaces", {"name": "Space mới", "template_id": "sample-template"}),
    ("PATCH", f"{V1}/admin/spaces/{{org_id}}"): Expectation(
        403, f"{V1}/admin/spaces/org-sample-space", {"name": "Tên mới", "expected_template_version": 1}),
    ("PUT", f"{V1}/admin/spaces/{{org_id}}/members"): Expectation(
        403, f"{V1}/admin/spaces/org-sample-space/members", {"members": [], "expected_template_version": 1}),
    ("POST", f"{V1}/admin/spaces/{{org_id}}/corpora/refresh"): Expectation(
        403, f"{V1}/admin/spaces/org-sample-space/corpora/refresh"),
    ("GET", f"{V1}/admin/spaces/{{org_id}}/export"): Expectation(403, f"{V1}/admin/spaces/org-sample-space/export"),
    # --- Yêu cầu sửa Template (Spec 058): gửi cần template.propose; danh sách cần admin.view hoặc template.propose ---
    ("GET", f"{V1}/template-changes"): Expectation(403, f"{V1}/template-changes"),
    ("POST", f"{V1}/template-changes"): Expectation(
        403, f"{V1}/template-changes",
        {"operation": "role.update", "target": "reviewer",
         "body": {"title": "Role sửa", "expected_template_version": 1}}),
    ("PUT", f"{V1}/template-changes/{{proposal_id}}/dismissal"): Expectation(403, f"{V1}/template-changes/{{proposal_id}}/dismissal"),
    ("DELETE", f"{V1}/template-changes/{{proposal_id}}/dismissal"): Expectation(403, f"{V1}/template-changes/{{proposal_id}}/dismissal"),
    # --- Ticket (Spec 065): ticket.create (của chính mình) hoặc ticket.manage (mọi ticket); kiểm quyền trước khi tra ticket ---
    ("GET", f"{V1}/tickets"): Expectation(403, f"{V1}/tickets"),
    ("POST", f"{V1}/tickets"): Expectation(
        403, f"{V1}/tickets", {"title": "Ticket thử", "type": "other", "description": "Mô tả"}),
    ("GET", f"{V1}/tickets/{{number}}"): Expectation(403, f"{V1}/tickets/1"),
    ("POST", f"{V1}/tickets/{{number}}/comments"): Expectation(403, f"{V1}/tickets/1/comments", {"text": "Bình luận"}),
    ("PUT", f"{V1}/tickets/{{number}}/status"): Expectation(403, f"{V1}/tickets/1/status", {"status": "in_progress"}),
    # --- Khóa API riêng của org (Spec 121): connector.manage trên org gốc, kiểm quyền trước khi đọc hay kiểm khóa. Khóa
    # sai dạng: admin của tenant khác (Spec 110 §6) dừng ở 422, không gọi provider hay KMS ---
    ("GET", f"{V1}/settings/provider-keys"): Expectation(403, f"{V1}/settings/provider-keys"),
    ("PUT", f"{V1}/settings/provider-keys/{{provider}}"): Expectation(
        403, f"{V1}/settings/provider-keys/openai", {"api_key": "not a key"}),
    ("DELETE", f"{V1}/settings/provider-keys/{{provider}}"): Expectation(403, f"{V1}/settings/provider-keys/openai"),
    # --- Chi phí và hạn mức tháng (Spec 122): admin.view trên org của viewer; root thấy cả tenant, space thấy chính nó ---
    ("GET", f"{V1}/settings/usage"): Expectation(403, f"{V1}/settings/usage"),
    # --- Trang Kết nối (Spec 016): cần connector.manage trên org của viewer; kiểm quyền trước khi tra danh mục ---
    ("GET", f"{V1}/connectors"): Expectation(403, f"{V1}/connectors"),
    ("GET", f"{V1}/connectors/{{connector_id}}/tools"): Expectation(403, f"{V1}/connectors/servicedesk/tools"),
    ("POST", f"{V1}/connectors/{{connector_id}}/account-link"): Expectation(
        403, f"{V1}/connectors/google-workspace/account-link"),
    # Spec 130 §9.2: nhiều tài khoản mỗi connector — cùng quyền connector.manage, kiểm trước khi hỏi server.
    ("GET", f"{V1}/connectors/{{connector_id}}/accounts"): Expectation(403, f"{V1}/connectors/google-workspace/accounts"),
    ("POST", f"{V1}/connectors/{{connector_id}}/accounts/{{account_id}}/default"): Expectation(
        403, f"{V1}/connectors/google-workspace/accounts/0123456789abcdef/default"),
    ("DELETE", f"{V1}/connectors/{{connector_id}}/accounts/{{account_id}}"): Expectation(
        403, f"{V1}/connectors/google-workspace/accounts/0123456789abcdef"),
    ("GET", f"{V1}/connectors/{{connector_id}}/assets"): Expectation(403, f"{V1}/connectors/google-workspace/assets"),
    ("POST", f"{V1}/connectors/{{connector_id}}/accounts/{{account_id}}/picker-link"): Expectation(
        403, f"{V1}/connectors/google-workspace/accounts/0123456789abcdef/picker-link"),
    # Spec 135: trần chi tiêu của tài khoản quảng cáo — connector.manage, kiểm trước khi gọi server.
    ("PUT", f"{V1}/connectors/{{connector_id}}/spend-caps/{{ad_account_id}}"): Expectation(
        403, f"{V1}/connectors/google-workspace/spend-caps/act_1001", {"monthly_cap": 5000000}),
    ("POST", f"{V1}/connectors/{{connector_id}}/enable"): Expectation(
        403, f"{V1}/connectors/servicedesk/enable",
        {"expected_template_version": 1, "manifest_digest": "sha256:x", "tools": ["lookup_ticket"]}),
    ("POST", f"{V1}/connectors/{{connector_id}}/disable"): Expectation(
        403, f"{V1}/connectors/servicedesk/disable", {"expected_template_version": 1}),
    # --- Tài khoản cá nhân của chính mình (Spec 032): self-service qua owner rule S2 (identity.read/link trên
    # principal của chính viewer); trả 200 cho no-role member ---
    ("GET", f"{V1}/connectors/my"): Expectation(200, f"{V1}/connectors/my", reason=(
        "200: owner rule S2 — ai cũng xem được trạng thái tài khoản cá nhân của chính mình (identity.read trên "
        "resource = principal của mình); danh mục của test không có mục user_oauth → items rỗng.")),
    ("POST", f"{V1}/connectors/my/{{connector_id}}/account-link"): Expectation(
        404, f"{V1}/connectors/my/google-personal/account-link", reason=(
            "404: owner rule S2 cho phép tự link tài khoản của chính mình; 'google-personal' chưa có trong danh "
            "mục của môi trường test → che tồn tại. Khi mục tồn tại, user thường link được mà không cần role.")),
    ("GET", f"{V1}/connectors/my/{{connector_id}}/accounts"): Expectation(
        404, f"{V1}/connectors/my/google-personal/accounts", reason=(
            "404: owner rule S2 — tài khoản cá nhân của chính mình (identity.read); 'google-personal' chưa có trong "
            "danh mục của môi trường test → che tồn tại.")),
    ("POST", f"{V1}/connectors/my/{{connector_id}}/accounts/{{account_id}}/default"): Expectation(
        404, f"{V1}/connectors/my/google-personal/accounts/0123456789abcdef/default", reason=(
            "404: owner rule S2 cho phép chọn tài khoản cá nhân mặc định của chính mình; 'google-personal' chưa có "
            "trong danh mục của môi trường test → che tồn tại.")),
    ("DELETE", f"{V1}/connectors/my/{{connector_id}}/accounts/{{account_id}}"): Expectation(
        404, f"{V1}/connectors/my/google-personal/accounts/0123456789abcdef", reason=(
            "404: owner rule S2 cho phép tự ngắt một tài khoản cá nhân của chính mình; 'google-personal' chưa có "
            "trong danh mục của môi trường test → che tồn tại.")),
    ("POST", f"{V1}/connectors/my/{{connector_id}}/accounts/{{account_id}}/picker-link"): Expectation(
        404, f"{V1}/connectors/my/google-personal/accounts/0123456789abcdef/picker-link", reason=(
            "404: owner rule S2 cho phép tự mở trang chọn file cho tài khoản cá nhân của chính mình; "
            "'google-personal' chưa có trong danh mục của môi trường test → che tồn tại.")),
    ("GET", f"{V1}/connectors/my/{{connector_id}}/assets"): Expectation(
        404, f"{V1}/connectors/my/google-personal/assets", reason=(
            "404: owner rule S2 — tài sản của tài khoản cá nhân của chính mình (identity.read); 'google-personal' "
            "chưa có trong danh mục của môi trường test → che tồn tại.")),
    ("DELETE", f"{V1}/connectors/my/{{connector_id}}/account"): Expectation(
        404, f"{V1}/connectors/my/google-personal/account", reason=(
            "404: owner rule S2 cho phép tự ngắt tài khoản của chính mình; 'google-personal' chưa có trong danh "
            "mục của môi trường test → che tồn tại.")),
    # --- Đồng ý cho agent dùng tài khoản riêng (Spec 164): owner rule S2 như tài khoản cá nhân ---
    ("GET", f"{V1}/connectors/my/consents"): Expectation(200, f"{V1}/connectors/my/consents", reason=(
        "200: owner rule S2 — ai cũng xem đồng ý của chính mình (identity.read trên principal của mình); chưa có → rỗng.")),
    ("POST", f"{V1}/connectors/my/{{connector_id}}/consents"): Expectation(
        404, f"{V1}/connectors/my/google-personal/consents", {"agent_id": None, "scope": "always"}, reason=(
            "404: owner rule S2 cho phép tự đồng ý cho agent dùng tài khoản của chính mình; 'google-personal' chưa có "
            "trong danh mục của môi trường test → che tồn tại.")),
    ("DELETE", f"{V1}/connectors/my/consents/{{consent_id}}"): Expectation(
        404, f"{V1}/connectors/my/consents/ccon_{'0' * 32}", reason=(
            "404: owner rule S2 — chỉ thu hồi đồng ý của chính mình; đồng ý không có (hoặc của người khác) → che tồn tại.")),
    ("DELETE", f"{V1}/connectors/my/consents"): Expectation(200, f"{V1}/connectors/my/consents", reason=(
        "200: owner rule S2 — thu hồi mọi đồng ý của chính mình; chưa có thì không xóa gì (revoked = 0).")),
    # --- Corpus nguồn Drive (Spec 032 §1): connector.manage trên org của viewer, kiểm trước khi đọc Template ---
    ("GET", f"{V1}/corpora"): Expectation(403, f"{V1}/corpora"),
    ("POST", f"{V1}/corpora/{{corpus_id}}/refresh"): Expectation(403, f"{V1}/corpora/handbook/refresh"),
    # --- Máy tính của agent (Spec 171 §6, Spec 172 §4): chủ phiên = identity.read/link trên chính mình (owner rule S2),
    # phiên của người khác → 404; admin = connector.manage trên org. Websocket live view không nằm trong bảng (không phải
    # route HTTP): vé do `live-ticket` cấp sau khi kiểm chủ phiên, kiểm ở tests/integration/test_computer_api.py. ---
    ("GET", f"{V1}/computer/sessions"): Expectation(200, f"{V1}/computer/sessions", reason=(
        "200: owner rule S2 — scope=mine chỉ trả phiên của chính viewer; scope=org cần connector.manage (403).")),
    ("GET", f"{V1}/computer/sessions/{{session_id}}"): Expectation(
        404, f"{V1}/computer/sessions/{_COMPUTER_SESSION}", reason=HIDDEN),
    ("POST", f"{V1}/computer/sessions/{{session_id}}/control"): Expectation(
        404, f"{V1}/computer/sessions/{_COMPUTER_SESSION}/control", {"action": "take"}, reason=HIDDEN),
    ("POST", f"{V1}/computer/sessions/{{session_id}}/end"): Expectation(
        404, f"{V1}/computer/sessions/{_COMPUTER_SESSION}/end", reason=HIDDEN),
    ("GET", f"{V1}/computer/sessions/{{session_id}}/actions"): Expectation(
        404, f"{V1}/computer/sessions/{_COMPUTER_SESSION}/actions", reason=HIDDEN),
    ("GET", f"{V1}/computer/actions/{{action_id}}/screenshot"): Expectation(
        404, f"{V1}/computer/actions/ca_{'0' * 32}/screenshot", reason=HIDDEN),
    ("POST", f"{V1}/computer/sessions/{{session_id}}/live-ticket"): Expectation(
        404, f"{V1}/computer/sessions/{_COMPUTER_SESSION}/live-ticket", reason=HIDDEN),
    ("POST", f"{V1}/computer/sessions/{{session_id}}/sign-in/fields"): Expectation(
        404, f"{V1}/computer/sessions/{_COMPUTER_SESSION}/sign-in/fields", reason=HIDDEN),
    ("POST", f"{V1}/computer/sessions/{{session_id}}/sign-in"): Expectation(
        404, f"{V1}/computer/sessions/{_COMPUTER_SESSION}/sign-in",
        {"origin": "https://shop.example", "values": {"f_1": "x"}}, reason=HIDDEN),
    ("POST", f"{V1}/computer/sessions/{{session_id}}/sign-in/saved"): Expectation(
        404, f"{V1}/computer/sessions/{_COMPUTER_SESSION}/sign-in/saved", {"login_id": f"cl_{'0' * 32}"},
        reason=HIDDEN),
    ("GET", f"{V1}/computer/saved-logins"): Expectation(200, f"{V1}/computer/saved-logins", reason=OWN_ITEMS),
    ("DELETE", f"{V1}/computer/saved-logins/{{login_id}}"): Expectation(
        404, f"{V1}/computer/saved-logins/cl_{'0' * 32}", reason=HIDDEN),
    ("POST", f"{V1}/computer/agents/{{agent_id}}/reset"): Expectation(
        200, f"{V1}/computer/agents/coordinator/reset", {"logins": True}, reason=(
            "200: owner rule S2 — chỉ kết thúc phiên và xoá hồ sơ/mật khẩu đã lưu của chính viewer với agent đó; "
            "máy của người khác không đổi (admin dùng /computer/admin/reset).")),
    ("GET", f"{V1}/computer/policy"): Expectation(403, f"{V1}/computer/policy"),
    ("PUT", f"{V1}/computer/policy"): Expectation(
        403, f"{V1}/computer/policy", {"mode": "allow_all", "expected_version": 0}),
    ("POST", f"{V1}/computer/admin/reset"): Expectation(
        403, f"{V1}/computer/admin/reset", {"agent_id": "coordinator"}),
    # --- Máy của chính người dùng (Spec 173 §8): identity.read/link trên chính mình (owner rule S2), máy của người khác
    # → 404; admin org = connector.manage (scope=org, ngắt máy). Websocket helper/relay xác thực bằng token máy, vé relay
    # hoặc token phiên, kiểm ở tests/integration/test_computer_devices.py. ---
    ("GET", f"{V1}/computer/devices"): Expectation(200, f"{V1}/computer/devices", reason=(
        "200: owner rule S2 — scope=mine chỉ trả máy của chính viewer; scope=org cần connector.manage (403).")),
    ("POST", f"{V1}/computer/devices/pairings"): Expectation(200, f"{V1}/computer/devices/pairings", reason=(
        "200: owner rule S2 — mã ghép một lần cho máy của chính viewer (identity.link trên chính mình); máy ghép bằng "
        "mã thuộc viewer, không chạm máy của người khác.")),
    ("PATCH", f"{V1}/computer/devices/{{device_id}}"): Expectation(
        404, f"{V1}/computer/devices/{_COMPUTER_DEVICE}", {"name": "Laptop"}, reason=HIDDEN),
    ("DELETE", f"{V1}/computer/devices/{{device_id}}"): Expectation(
        404, f"{V1}/computer/devices/{_COMPUTER_DEVICE}", reason=HIDDEN),
    ("GET", f"{V1}/computer/devices/{{device_id}}/sites"): Expectation(
        404, f"{V1}/computer/devices/{_COMPUTER_DEVICE}/sites", reason=HIDDEN),
    ("POST", f"{V1}/computer/devices/{{device_id}}/sites"): Expectation(
        404, f"{V1}/computer/devices/{_COMPUTER_DEVICE}/sites", {"site": "shop.example"}, reason=HIDDEN),
    ("DELETE", f"{V1}/computer/devices/{{device_id}}/sites/{{site}}"): Expectation(
        404, f"{V1}/computer/devices/{_COMPUTER_DEVICE}/sites/shop.example", reason=HIDDEN),
    ("GET", f"{V1}/computer/conversations/{{conversation_id}}/device"): Expectation(
        403, f"{V1}/computer/conversations/{{conversation_id}}/device"),
    ("PUT", f"{V1}/computer/conversations/{{conversation_id}}/device"): Expectation(
        403, f"{V1}/computer/conversations/{{conversation_id}}/device", {"device_id": None}),
    ("GET", f"{V1}/computer/helper/download"): Expectation(200, f"{V1}/computer/helper/download", reason=(
        "200: owner rule S2 — tải cai-helper (code công khai của chính API, không dữ liệu org) cho máy của chính viewer; "
        "authorize identity.read trên chính mình, có audit.")),
    # --- Workspace, artifact theo người (Spec 068 §4, 084): owner rule S2 preference.* trên viewer; artifact/file người khác → 404 ---
    ("GET", f"{V1}/me/workspace"): Expectation(200, f"{V1}/me/workspace", reason=(
        "200: owner rule S2 — chỉ trả workspace của chính viewer (preference.read trên principal của mình); chưa lưu → "
        "bố cục mặc định, không có widget của người khác.")),
    ("PUT", f"{V1}/me/workspace/layout"): Expectation(
        200, f"{V1}/me/workspace/layout", {"items": [], "expected_version": 0},
        reason="200: owner rule S2 — chỉ ghi bố cục của chính viewer; ref phải là widget viewer thấy được."),
    ("POST", f"{V1}/me/artifacts"): Expectation(
        404, f"{V1}/me/artifacts", {"file_id": "{file_id}"}, reason=(
            "404: file thuộc hội thoại viewer không đọc được (kiểm như GET /files/{id}/content) → che sự tồn tại.")),
    ("POST", f"{V1}/me/artifacts/{{artifact_id}}/versions"): Expectation(
        404, f"{V1}/me/artifacts/{{artifact_id}}/versions", {"file_id": "{file_id}"}, reason=HIDDEN),
    ("PATCH", f"{V1}/me/artifacts/{{artifact_id}}"): Expectation(
        404, f"{V1}/me/artifacts/{{artifact_id}}", {"archived": True}, reason=HIDDEN),
    ("GET", f"{V1}/me/artifacts/{{ref}}/content"): Expectation(
        404, f"{V1}/me/artifacts/{{artifact_ref}}/content", reason=HIDDEN),
    ("GET", f"{V1}/me/artifacts/{{ref}}/data"): Expectation(
        404, f"{V1}/me/artifacts/{{artifact_ref}}/data", reason=HIDDEN),
    ("POST", f"{V1}/me/artifacts/{{ref}}/refresh"): Expectation(
        404, f"{V1}/me/artifacts/{{artifact_ref}}/refresh", reason=HIDDEN),
    ("PUT", f"{V1}/me/artifacts/{{ref}}/state"): Expectation(
        404, f"{V1}/me/artifacts/{{artifact_ref}}/state", {"state": {"done": [True]}, "artifact_version": "1",
                                                         "expected_version": 0}, reason=HIDDEN),
}


def app_routes(app) -> set[tuple[str, str]]:
    """Mọi (method, path) app phục vụ, kể cả router được include; bỏ HEAD tự sinh."""
    found: set[tuple[str, str]] = set()

    def visit(route) -> None:
        contexts = getattr(route, "effective_route_contexts", None)  # router include (FastAPI ≥0.14x)
        if contexts is not None:
            for context in contexts():
                visit(context)
            return
        for method in getattr(route, "methods", None) or ():
            if method != "HEAD":
                found.add((method, route.path))

    for route in app.routes:
        visit(route)
    return found


def fill(template: Any, ids: dict[str, Any]) -> Any:
    """Thay placeholder bằng ID seed; giữ nguyên kiểu của giá trị không phải chuỗi."""
    if isinstance(template, str):
        return template.format(**ids)
    if isinstance(template, dict):
        return {key: fill(value, ids) for key, value in template.items()}
    if isinstance(template, list):
        return [fill(value, ids) for value in template]
    return template
