import pytest
from fastapi.testclient import TestClient

from api.main import create_app

READ_ROUTES = [
    ("get", "/api/v1/conversations"),
    ("get", "/api/v1/conversations/{conversation_id}/messages"),
    ("get", "/api/v1/conversations/{conversation_id}/requests"),
    # Trao đổi giữa agent (Spec 037): chỉ đọc; POST luôn 409 `agent_thread_read_only` sau kiểm quyền đọc.
    ("get", "/api/v1/conversations/{conversation_id}/threads"),
    ("get", "/api/v1/conversations/{conversation_id}/threads/{thread_id}"),
    ("post", "/api/v1/conversations/{conversation_id}/threads/{thread_id}/messages"),
    ("get", "/api/v1/tasks"),
    ("get", "/api/v1/tasks/{task_id}"),
    ("get", "/api/v1/tasks/{task_id}/detail"),
    ("get", "/api/v1/sources/{source_id}"),
    ("get", "/api/v1/runs/{run_id}"),
    ("get", "/api/v1/runs/{run_id}/debate"),
    ("get", "/api/v1/runs/{run_id}/plan"),
    ("get", "/api/v1/runs/{run_id}/sandbox-executions"),
    ("get", "/api/v1/runs/{run_id}/activity"),
    # File tải lên hội thoại (Spec 026).
    ("get", "/api/v1/conversations/{conversation_id}/files"),
    ("get", "/api/v1/files/{file_id}/content"),
    ("get", "/api/v1/files/{file_id}/preview"),
    ("get", "/api/v1/approvals/{proposal_id}"),
    ("get", "/api/v1/approvals/{proposal_id}/effect"),
    ("get", "/api/v1/notifications"),
    ("get", "/api/v1/notifications/unread-count"),
    # Spec 140 D4: tìm tin nhắn và tệp.
    ("get", "/api/v1/search"),
    # Spec 140 §7: góp ý (admin đọc).
    ("get", "/api/v1/admin/feedback"),
    ("get", "/api/v1/stream"),
    ("get", "/api/v1/agents"),
    ("get", "/api/v1/agents/creation-options"),
    ("get", "/api/v1/agents/{agent_id}/configuration"),
    # Memory bền của agent (Spec 054).
    ("get", "/api/v1/agents/{agent_id}/memory"),
    ("get", "/api/v1/agents/{agent_id}/memory/content"),
    ("get", "/api/v1/routines"),
    ("get", "/api/v1/routines/{routine_id}"),
    # Spec 165 §3: tạo/xoay khóa webhook (mỗi lần gọi là một khóa mới, khóa cũ hết hiệu lực) và tắt webhook (lặp lại
    # không đổi gì): không cần Idempotency-Key. Webhook công khai xác thực bằng khóa của routine, không phiên đăng nhập.
    ("post", "/api/v1/routines/{routine_id}/webhook"),
    ("delete", "/api/v1/routines/{routine_id}/webhook"),
    ("post", "/api/v1/hooks/routines/{routine_id}"),
    ("get", "/api/v1/members"),
    ("get", "/api/v1/members/{member_id}"),
    ("get", "/api/v1/templates/current"),
    # Phòng (Spec 055 slice 4).
    ("get", "/api/v1/rooms"),
    # Bản tóm tắt hội thoại (Spec 055 §7, slice 5).
    ("get", "/api/v1/conversations/{conversation_id}/summaries"),
    # Dashboard quản trị chỉ đọc (Spec 013).
    ("get", "/api/v1/admin/overview"),
    ("get", "/api/v1/admin/agent-stats"),
    ("get", "/api/v1/admin/run-metrics"),
    ("get", "/api/v1/admin/llm-metrics"),
    ("get", "/api/v1/admin/cost-metrics"),
    ("get", "/api/v1/admin/traces"),
    ("get", "/api/v1/admin/feedback-metrics"),
    ("get", "/api/v1/admin/runs"),
    ("get", "/api/v1/admin/runs/{run_id}/trace"),
    ("get", "/api/v1/admin/requests"),
    ("get", "/api/v1/admin/approvals"),
    ("get", "/api/v1/admin/connectors"),
    ("get", "/api/v1/admin/audit"),
    # Spec 113 §5: tải audit theo bộ lọc (CSV/JSONL), cần admin.view.
    ("get", "/api/v1/admin/audit/export"),
    ("get", "/api/v1/admin/template-versions"),
    ("get", "/api/v1/admin/template-versions/diff"),
    # Tab Role config (Spec 056): đọc cần admin.view; ghi cần role.manage.
    ("get", "/api/v1/admin/roles"),
    # Ma trận Policy theo actor (Spec 069): đọc cần admin.view.
    ("get", "/api/v1/admin/role-connector-policy"),
    # Cấu hình Template (Spec 061): đọc cần role.manage.
    ("get", "/api/v1/admin/template-config"),
    # Spec 063 §3: một file của thư mục skill (cùng quyền đọc cấu hình).
    ("get", "/api/v1/admin/template-config/skill-file"),
    # Gói cai-bundle (ADR 030, Spec 160/161): xuất là đọc; xem trước nhập không ghi gì nên không cần Idempotency-Key.
    ("get", "/api/v1/admin/template-config/export"),
    ("post", "/api/v1/admin/template-config/import/preview"),
    ("get", "/api/v1/admin/template-config/skills/export"),
    ("post", "/api/v1/admin/template-config/skills/import/preview"),
    ("get", "/api/v1/admin/spaces/{org_id}/export"),
    # Thư viện Template (Spec 162): đọc cần role.manage; xem trước thêm không ghi gì nên không cần Idempotency-Key.
    ("get", "/api/v1/admin/library"),
    ("get", "/api/v1/admin/library/catalog/{entry_id}"),
    ("get", "/api/v1/admin/library/templates/{template_id}"),
    ("post", "/api/v1/admin/library/catalog/{entry_id}/preview"),
    # Spaces (Spec 087 §6): org con của org gốc, cần space.manage.
    ("get", "/api/v1/admin/spaces"),
    # Lời mời vào tổ chức (Spec 114): `role.manage` ở org gốc; tạo và thu hồi trong MUTATIONS.
    ("get", "/api/v1/admin/invites"),
    # Yêu cầu sửa Template (Spec 058): danh sách cần admin.view hoặc template.propose.
    ("get", "/api/v1/template-changes"),
    # Spec 058: Ẩn/bỏ ẩn yêu cầu đã xử lý là idempotent, không cần Idempotency-Key.
    ("put", "/api/v1/template-changes/{proposal_id}/dismissal"),
    ("delete", "/api/v1/template-changes/{proposal_id}/dismissal"),
    # Ticket (Spec 065): đọc cần ticket.create (của mình) hoặc ticket.manage; đổi trạng thái là PUT idempotent (đã ở
    # trạng thái đó thì không đổi gì), không cần Idempotency-Key.
    ("get", "/api/v1/tickets"),
    ("get", "/api/v1/tickets/{number}"),
    ("put", "/api/v1/tickets/{number}/status"),
    ("get", "/api/v1/connectors/my"),
    ("post", "/api/v1/connectors/my/{connector_id}/account-link"),
    ("delete", "/api/v1/connectors/my/{connector_id}/account"),
    ("get", "/api/v1/connectors/my/consents"),
    ("post", "/api/v1/connectors/my/{connector_id}/consents"),
    ("delete", "/api/v1/connectors/my/consents/{consent_id}"),
    ("delete", "/api/v1/connectors/my/consents"),
    ("get", "/api/v1/connectors/my/{connector_id}/accounts"),
    ("post", "/api/v1/connectors/my/{connector_id}/accounts/{account_id}/default"),
    ("delete", "/api/v1/connectors/my/{connector_id}/accounts/{account_id}"),
    ("post", "/api/v1/connectors/my/{connector_id}/accounts/{account_id}/picker-link"),
    ("get", "/api/v1/connectors/my/{connector_id}/assets"),
    ("get", "/api/v1/connectors/{connector_id}/accounts"),
    ("post", "/api/v1/connectors/{connector_id}/accounts/{account_id}/default"),
    ("delete", "/api/v1/connectors/{connector_id}/accounts/{account_id}"),
    ("get", "/api/v1/connectors/{connector_id}/assets"),
    ("post", "/api/v1/connectors/{connector_id}/accounts/{account_id}/picker-link"),
    ("put", "/api/v1/connectors/{connector_id}/spend-caps/{ad_account_id}"),
    ("put", "/api/v1/connectors/{connector_id}/account-mode"),
    ("get", "/api/v1/connectors"),
    ("get", "/api/v1/connectors/{connector_id}/tools"),
    ("post", "/api/v1/connectors/{connector_id}/account-link"),
    ("post", "/api/v1/connectors/{connector_id}/enable"),
    ("post", "/api/v1/connectors/{connector_id}/disable"),
    # Thiết lập model của org (Spec 033).
    ("get", "/api/v1/agent-pins"),
    ("put", "/api/v1/agent-pins"),
    # Spec 140 §6 (AG-4): agent ẩn khỏi thanh bên của chính mình.
    ("get", "/api/v1/hidden-agents"),
    ("put", "/api/v1/hidden-agents"),
    # Spec 140 PR 8b: mục dùng được của chính người dùng.
    ("get", "/api/v1/me/access"),
    # Spec 168: thông báo ngoài app của chính mình (agent tắt thông báo, hiện diện, thiết bị web push).
    ("get", "/api/v1/muted-agents"),
    ("put", "/api/v1/muted-agents"),
    ("put", "/api/v1/presence"),
    ("get", "/api/v1/push/config"),
    ("get", "/api/v1/push/subscriptions"),
    ("post", "/api/v1/push/subscriptions"),
    ("delete", "/api/v1/push/subscriptions/{subscription_id}"),
    # Spec 054 §1: chế độ duyệt của chính người dùng.
    ("get", "/api/v1/me/preferences"),
    ("put", "/api/v1/me/preferences"),
    # Spec 167 §8: quy tắc duyệt của mình / của tổ chức, mức theo ứng dụng.
    ("get", "/api/v1/approval-rules"),
    ("post", "/api/v1/approval-rules"),
    ("put", "/api/v1/approval-rules/org-settings"),
    ("put", "/api/v1/approval-rules/apps/{connector_id}"),
    ("put", "/api/v1/approval-rules/{rule_id}"),
    ("delete", "/api/v1/approval-rules/{rule_id}"),
    # Spec 112 §3: phiên đăng nhập của chính mình.
    ("get", "/api/v1/me/sessions"),
    ("delete", "/api/v1/me/sessions/{session_id}"),
    ("post", "/api/v1/me/sessions/revoke-others"),
    ("get", "/api/v1/agent-activity"),
    ("get", "/api/v1/activity"),
    ("get", "/api/v1/settings/model"),
    ("get", "/api/v1/settings/model/revisions"),
    ("put", "/api/v1/settings/model"),
    # Thiết lập của tổ chức (Spec 177 §3): múi giờ, giờ làm việc, hạn duyệt.
    ("get", "/api/v1/settings/organization"),
    ("put", "/api/v1/settings/organization"),
    # Khóa API riêng của org (Spec 121): đọc; PUT/DELETE trong MUTATIONS.
    ("get", "/api/v1/settings/provider-keys"),
    # Chi phí và hạn mức tháng (Spec 122): chỉ đọc; hạn mức đổi bằng lệnh của owner nền tảng.
    ("get", "/api/v1/settings/usage"),
    # Xuất dữ liệu của tổ chức (Spec 113 §2): `role.manage` ở org gốc. POST lặp lại an toàn (mỗi org một bản đang làm,
    # 409 `export_in_progress`), không cần Idempotency-Key.
    ("post", "/api/v1/org/exports"),
    ("get", "/api/v1/org/exports"),
    ("get", "/api/v1/org/exports/{export_id}/download"),
    # Xóa tổ chức (Spec 113 §3): `role.manage` ở org gốc. Mỗi org gốc một lịch đang chờ (409 `deletion_scheduled`), hủy
    # lần hai 409 `no_deletion_scheduled`, nên không cần Idempotency-Key.
    ("get", "/api/v1/org/deletion"),
    ("post", "/api/v1/org/deletion"),
    ("delete", "/api/v1/org/deletion"),
    # Workspace theo người (Spec 068): đọc; PUT bố cục/state và PATCH artifact lưu đè có expected_version (hoặc idempotent),
    # không cần Idempotency-Key.
    ("get", "/api/v1/me/workspace"),
    ("get", "/api/v1/me/artifacts/{ref}/content"),
    ("put", "/api/v1/me/workspace/layout"),
    ("patch", "/api/v1/me/artifacts/{artifact_id}"),
    ("put", "/api/v1/me/artifacts/{ref}/state"),
    # Số liệu làm mới được của thẻ (Spec 068 §7): đọc snapshot; làm mới lặp lại là làm mới lần nữa (chống bấm dồn bằng
    # 429), không cần Idempotency-Key.
    ("get", "/api/v1/me/artifacts/{ref}/data"),
    ("post", "/api/v1/me/artifacts/{ref}/refresh"),
    # Máy tính của agent (Spec 171 §6, Spec 172 §4): thao tác theo trạng thái (tiếp quản khi đã tiếp quản, kết thúc/đặt lại
    # máy đã dừng không đổi gì), vé live view và đăng nhập riêng không lặp lại được (giá trị chỉ trong body), chính sách
    # mạng ghi đè theo expected_version — không cần Idempotency-Key.
    ("get", "/api/v1/computer/sessions"),
    ("get", "/api/v1/computer/sessions/{session_id}"),
    ("post", "/api/v1/computer/sessions/{session_id}/control"),
    ("post", "/api/v1/computer/sessions/{session_id}/end"),
    ("get", "/api/v1/computer/sessions/{session_id}/actions"),
    ("get", "/api/v1/computer/actions/{action_id}/screenshot"),
    ("post", "/api/v1/computer/sessions/{session_id}/live-ticket"),
    ("post", "/api/v1/computer/sessions/{session_id}/sign-in/fields"),
    ("post", "/api/v1/computer/sessions/{session_id}/sign-in"),
    ("post", "/api/v1/computer/sessions/{session_id}/sign-in/saved"),
    ("get", "/api/v1/computer/saved-logins"),
    ("delete", "/api/v1/computer/saved-logins/{login_id}"),
    ("post", "/api/v1/computer/agents/{agent_id}/reset"),
    ("get", "/api/v1/computer/policy"),
    ("put", "/api/v1/computer/policy"),
    ("post", "/api/v1/computer/admin/reset"),
    # Máy tính của người dùng (Spec 173 §3, §5–§6): mã ghép dùng một lần (lần thứ hai là pairing_invalid), đổi tên, ngắt
    # máy, thêm/bỏ site và chọn máy cho hội thoại theo trạng thái — không cần Idempotency-Key.
    ("get", "/api/v1/computer/devices"),
    ("post", "/api/v1/computer/devices/pairings"),
    ("patch", "/api/v1/computer/devices/{device_id}"),
    ("delete", "/api/v1/computer/devices/{device_id}"),
    ("get", "/api/v1/computer/devices/{device_id}/sites"),
    ("post", "/api/v1/computer/devices/{device_id}/sites"),
    ("delete", "/api/v1/computer/devices/{device_id}/sites/{site}"),
    ("get", "/api/v1/computer/conversations/{conversation_id}/device"),
    ("put", "/api/v1/computer/conversations/{conversation_id}/device"),
    ("get", "/api/v1/computer/helper/download"),
    ("post", "/api/v1/computer/helper/pair"),
]

# (method, path template, request path, json body)
MUTATIONS = [
    ("post", "/api/v1/conversations", "/api/v1/conversations", {"target_agent_id": "a1"}),
    (
        "post",
        "/api/v1/conversations/{conversation_id}/messages",
        "/api/v1/conversations/c1/messages",
        {"text": "hi", "target_agent_id": "a1"},
    ),
    # Spec 060: chỉ báo "đang nhập" (frame tạm, 204; header Idempotency-Key theo quy ước nhưng không dedupe).
    ("post", "/api/v1/conversations/{conversation_id}/typing", "/api/v1/conversations/c1/typing", {"typing": True}),
    # Spec 140 §6 (AC-3): mốc đã đọc của chính mình (header Idempotency-Key theo quy ước nhưng không dedupe).
    ("post", "/api/v1/conversations/{conversation_id}/read", "/api/v1/conversations/c1/read", {"through_sequence": 3}),
    # Xóa mềm hội thoại riêng (migration 0066): 204, chỉ người tạo.
    ("delete", "/api/v1/conversations/{conversation_id}", "/api/v1/conversations/c1", None),
    # Spec 140 §7: góp ý trong app.
    ("post", "/api/v1/feedback", "/api/v1/feedback", {"category": "bug", "message": "Lỗi"}),
    # Spec 140 D18: đặt tên hội thoại riêng (expected_version).
    (
        "patch",
        "/api/v1/conversations/{conversation_id}",
        "/api/v1/conversations/c1",
        {"title": "Tên", "expected_version": 1},
    ),
    (
        "post",
        "/api/v1/requests/{request_id}/cancel",
        "/api/v1/requests/r1/cancel",
        {"expected_version": 1},
    ),
    (
        "post",
        "/api/v1/requests/{request_id}/cancel-waiting",
        "/api/v1/requests/r1/cancel-waiting",
        {"expected_version": 1},
    ),
    # Spec 045: tạm dừng / tiếp tục request.
    (
        "post",
        "/api/v1/requests/{request_id}/pause",
        "/api/v1/requests/r1/pause",
        {"expected_version": 1},
    ),
    (
        "post",
        "/api/v1/requests/{request_id}/resume",
        "/api/v1/requests/r1/resume",
        {"expected_version": 1, "text": "Chỉ dẫn"},
    ),
    (
        "post",
        "/api/v1/runs/{run_id}/replies",
        "/api/v1/runs/run1/replies",
        {"wait_id": "w1", "wait_revision": 1, "text": "ok"},
    ),
    # Spec 055 §4: Điều hướng / Dừng riêng một run.
    (
        "post",
        "/api/v1/runs/{run_id}/guidance",
        "/api/v1/runs/run1/guidance",
        {"text": "Chỉ dẫn", "expected_version": 1},
    ),
    ("post", "/api/v1/runs/{run_id}/stop", "/api/v1/runs/run1/stop", None),
    (
        "post",
        "/api/v1/approvals/{proposal_id}/decisions",
        "/api/v1/approvals/p1/decisions",
        {"proposal_revision": 1, "expected_version": 1, "choice": "approve"},
    ),
    (
        "post",
        "/api/v1/notifications/{notification_id}/read",
        "/api/v1/notifications/n1/read",
        None,
    ),
    ("post", "/api/v1/notifications/read-all", "/api/v1/notifications/read-all", None),
    (
        "post",
        "/api/v1/agents/{agent_id}/configuration-revisions",
        "/api/v1/agents/a1/configuration-revisions",
        {
            "expected_version": 1,
            "name": "Agent",
            "description": "",
            "role": "r",
            "instructions": "test instructions", "model_ref": "model-test-1",
            "skill_ids": [],
            "tool_ids": [],
            "delegate_agent_ids": [],
        },
    ),
    (
        "post",
        "/api/v1/agents/{agent_id}/configuration-revisions/{revision}/apply",
        "/api/v1/agents/a1/configuration-revisions/2/apply",
        {"expected_version": 1},
    ),
    # Memory của agent (Spec 054): ghi đè nguyên file; xóa là mutation không body.
    ("put", "/api/v1/agents/{agent_id}/memory/content", "/api/v1/agents/a1/memory/content",
     {"path": "/memories/MEMORY.md", "content": "Nội dung tổng hợp"}),
    ("delete", "/api/v1/agents/{agent_id}/memory/content", "/api/v1/agents/a1/memory/content", None),
    # Tạo / tắt agent (Spec 014).
    ("post", "/api/v1/agents", "/api/v1/agents",
        {"expected_template_version": 1, "member_id": "agent-moi", "display_name": "Agent mới",
         "position": "Tra cứu", "instructions": "Hướng dẫn", "supervisor_role": "r1"}),
    ("post", "/api/v1/agents/{agent_id}/status", "/api/v1/agents/a1/status",
        {"expected_template_version": 1, "disabled": True}),
    (
        "post",
        "/api/v1/routines",
        "/api/v1/routines",
        {
            "agent_id": "a1",
            "task_content": "t",
            "schedule": "09:00",
            "timezone": "Asia/Ho_Chi_Minh",
            "enabled": True,
        },
    ),
    ("patch", "/api/v1/routines/{routine_id}", "/api/v1/routines/rt1", {"expected_version": 1, "enabled": False}),
    ("post", "/api/v1/routines/{routine_id}/trigger", "/api/v1/routines/rt1/trigger", None),
    ("post", "/api/v1/tasks/{task_id}/result", "/api/v1/tasks/t1/result", {"outcome": "done", "summary": "xong"}),
    ("post", "/api/v1/tasks/{task_id}/cancel", "/api/v1/tasks/t1/cancel", {}),
    # Spec 026: tải lên là multipart (body JSON ở đây chỉ để kiểm header/danh tính), xóa mềm file.
    ("post", "/api/v1/conversations/{conversation_id}/files", "/api/v1/conversations/c1/files", None),
    ("delete", "/api/v1/files/{file_id}", "/api/v1/files/f1", None),
    # Phòng (Spec 055 slice 4): mở phòng (tạo lười), chia sẻ câu trả lời "xem riêng".
    ("post", "/api/v1/rooms/{room_id}/open", "/api/v1/rooms/phong-1/open", None),
    ("post", "/api/v1/messages/{message_id}/share", "/api/v1/messages/m1/share", None),
    # Tab Role config (Spec 056): mỗi lần lưu ghi Template version mới.
    ("post", "/api/v1/admin/roles", "/api/v1/admin/roles",
     {"role_id": "role-moi", "title": "Role mới", "responsibilities": "", "reports_to": None,
      "permissions": [], "expected_template_version": 1}),
    ("put", "/api/v1/admin/roles/{role_id}", "/api/v1/admin/roles/role-moi",
     {"title": "Role sửa", "responsibilities": "", "reports_to": None, "permissions": [],
      "expected_template_version": 1}),
    ("delete", "/api/v1/admin/roles/{role_id}", "/api/v1/admin/roles/role-moi?expected_template_version=1", None),
    # Ma trận Policy theo actor (Spec 069): một lần lưu = Template version mới.
    ("put", "/api/v1/admin/role-connector-policy", "/api/v1/admin/role-connector-policy",
     {"roles": {"role-moi": {"directory:servicedesk": "read"}}, "expected_template_version": 1}),
    # Cấu hình Template + quản trị thành viên (Spec 061): mỗi lần lưu ghi Template version mới.
    ("put", "/api/v1/admin/template-config", "/api/v1/admin/template-config",
     {"expected_template_version": 1, "name": "Template sửa"}),
    ("post", "/api/v1/admin/members", "/api/v1/admin/members",
     {"member_id": "user-moi", "display_name": "Người mới", "expected_template_version": 1}),
    ("put", "/api/v1/admin/members/{member_id}", "/api/v1/admin/members/user-moi",
     {"display_name": "Tên sửa", "expected_template_version": 1}),
    ("delete", "/api/v1/admin/members/{member_id}", "/api/v1/admin/members/user-moi?expected_template_version=1", None),
    # Spaces (Spec 087 §6): mở space, đổi tên/trạng thái/version/slot, thay người.
    ("post", "/api/v1/admin/spaces", "/api/v1/admin/spaces", {"name": "Lớp A", "template_id": "_sample"}),
    ("patch", "/api/v1/admin/spaces/{org_id}", "/api/v1/admin/spaces/org-sample-lop-a",
     {"status": "disabled", "expected_template_version": 1}),
    ("put", "/api/v1/admin/spaces/{org_id}/members", "/api/v1/admin/spaces/org-sample-lop-a/members",
     {"members": [], "expected_template_version": 1}),
    # Lời mời vào tổ chức (Spec 114): tạo (email hoặc link), thu hồi.
    ("post", "/api/v1/admin/invites", "/api/v1/admin/invites", {"role_ids": ["reviewer"]}),
    ("delete", "/api/v1/admin/invites/{invite_id}", f"/api/v1/admin/invites/inv_{'0' * 32}", None),
    ("delete", "/api/v1/admin/template-config/agents/{agent_id}", "/api/v1/admin/template-config/agents/policy-reader?expected_template_version=1", None),
    # Nhập gói cai-bundle (Spec 160/161): multipart, áp bản đã xem trước.
    ("post", "/api/v1/admin/template-config/import", "/api/v1/admin/template-config/import", None),
    ("post", "/api/v1/admin/template-config/skills/import", "/api/v1/admin/template-config/skills/import", None),
    # Thư viện Template (Spec 162): chép mục danh mục thành định nghĩa org sở hữu.
    ("post", "/api/v1/admin/library/catalog/{entry_id}/add", "/api/v1/admin/library/catalog/starter/add",
     {"expected_digest": "sha"}),
    # Yêu cầu sửa Template (Spec 058): gửi yêu cầu cho admin duyệt.
    ("post", "/api/v1/template-changes", "/api/v1/template-changes",
     {"operation": "role.update", "target": "reviewer", "body": {"title": "Role sửa", "expected_template_version": 1}}),
    # Ticket (Spec 065): tạo ticket và bình luận.
    ("post", "/api/v1/tickets", "/api/v1/tickets", {"title": "Ticket thử", "type": "other", "description": "Mô tả"}),
    ("post", "/api/v1/tickets/{number}/comments", "/api/v1/tickets/1/comments", {"text": "Bình luận"}),
    # Spec 068: ghim artifact và "Dựng lại" (version mới) từ file `.artifact.html` của hội thoại.
    ("post", "/api/v1/me/artifacts", "/api/v1/me/artifacts", {"file_id": "cf_1"}),
    ("post", "/api/v1/me/artifacts/{artifact_id}/versions", "/api/v1/me/artifacts/wg_1/versions",
     {"file_id": "cf_2"}),
    # Spec 057 §2: liên kết tài khoản Google của một người (`role.manage`).
    ("put", "/api/v1/members/{member_id}/google-identity", "/api/v1/members/m1/google-identity",
     {"email": "an@example.test"}),
    ("delete", "/api/v1/members/{member_id}/google-identity", "/api/v1/members/m1/google-identity", None),
    # Spec 121: khóa API riêng của org (`connector.manage`, org gốc).
    ("put", "/api/v1/settings/provider-keys/{provider}", "/api/v1/settings/provider-keys/openai",
     {"api_key": "sk-route-test-0000000000000000"}),
    ("delete", "/api/v1/settings/provider-keys/{provider}", "/api/v1/settings/provider-keys/openai", None),
]

# Spec 057 §1: route đăng nhập. config/google/start/google/callback công khai (không cần danh tính), logout chỉ thu hồi
# phiên của cookie đang gửi (không cần Idempotency-Key); me cần danh tính như route đọc khác.
AUTH_ROUTES = [
    ("get", "/api/v1/auth/config"),
    ("get", "/api/v1/auth/dev-personas"),
    ("get", "/api/v1/auth/me"),
    ("get", "/api/v1/auth/memberships"),
    ("post", "/api/v1/auth/logout"),
    ("get", "/api/v1/auth/google/start"),
    ("get", "/api/v1/auth/google/callback"),
    # Spec 098: tự đăng ký org theo cookie `cai_signup` (công khai; POST cần Idempotency-Key).
    ("get", "/api/v1/auth/signup"),
    ("post", "/api/v1/auth/signup/orgs"),
    # Spec 114: trang nhận lời mời (công khai; token trong thân JSON, danh tính là cookie `cai_signup`).
    ("post", "/api/v1/auth/signup/invites/preview"),
    ("post", "/api/v1/auth/signup/invites/accept"),
]

# Route đã nối persistence + policy (cần danh tính); còn lại vẫn trả 501.
IMPLEMENTED = {
    ("get", "/api/v1/agents"),
    ("get", "/api/v1/agents/creation-options"),
    ("post", "/api/v1/agents"),
    ("post", "/api/v1/agents/{agent_id}/status"),
    ("get", "/api/v1/agents/{agent_id}/configuration"),
    ("post", "/api/v1/agents/{agent_id}/configuration-revisions"),
    ("post", "/api/v1/agents/{agent_id}/configuration-revisions/{revision}/apply"),
    # Memory của agent (Spec 054): đã triển khai.
    ("put", "/api/v1/agents/{agent_id}/memory/content"),
    ("delete", "/api/v1/agents/{agent_id}/memory/content"),
    ("get", "/api/v1/routines"),
    ("get", "/api/v1/routines/{routine_id}"),
    ("post", "/api/v1/routines"),
    ("patch", "/api/v1/routines/{routine_id}"),
    ("post", "/api/v1/routines/{routine_id}/trigger"),
    ("get", "/api/v1/conversations"),
    ("get", "/api/v1/conversations/{conversation_id}/messages"),
    ("post", "/api/v1/runs/{run_id}/replies"),
    ("post", "/api/v1/conversations"),
    ("post", "/api/v1/conversations/{conversation_id}/messages"),
    ("post", "/api/v1/conversations/{conversation_id}/typing"),
    ("post", "/api/v1/conversations/{conversation_id}/read"),
    ("delete", "/api/v1/conversations/{conversation_id}"),
    ("patch", "/api/v1/conversations/{conversation_id}"),
    ("get", "/api/v1/search"),
    ("post", "/api/v1/feedback"),
    ("get", "/api/v1/admin/feedback"),
    ("get", "/api/v1/conversations/{conversation_id}/requests"),
    ("post", "/api/v1/requests/{request_id}/cancel"),
    ("post", "/api/v1/requests/{request_id}/cancel-waiting"),
    ("post", "/api/v1/requests/{request_id}/pause"),
    ("post", "/api/v1/requests/{request_id}/resume"),
    ("post", "/api/v1/runs/{run_id}/guidance"),
    ("post", "/api/v1/runs/{run_id}/stop"),
    ("get", "/api/v1/runs/{run_id}"),
    ("get", "/api/v1/runs/{run_id}/debate"),
    ("get", "/api/v1/runs/{run_id}/plan"),
    ("get", "/api/v1/runs/{run_id}/sandbox-executions"),
    ("get", "/api/v1/runs/{run_id}/activity"),
    ("get", "/api/v1/tasks"),
    ("get", "/api/v1/tasks/{task_id}"),
    ("get", "/api/v1/tasks/{task_id}/detail"),
    ("get", "/api/v1/sources/{source_id}"),
    ("get", "/api/v1/approvals/{proposal_id}"),
    ("post", "/api/v1/approvals/{proposal_id}/decisions"),
    ("get", "/api/v1/approvals/{proposal_id}/effect"),
    ("get", "/api/v1/notifications"),
    ("post", "/api/v1/notifications/{notification_id}/read"),
    # Spec 096 §2: đếm chưa đọc và "Đọc tất cả".
    ("get", "/api/v1/notifications/unread-count"),
    ("post", "/api/v1/notifications/read-all"),
    # SSE thật; thiếu DB hoặc thiếu tham số T08 đều trả 503 như route nghiệp vụ khác.
    ("get", "/api/v1/stream"),
    # Tab Role config (Spec 056): đã triển khai qua PlatformServices.authorize + TemplateStore.
    ("get", "/api/v1/admin/roles"),
    ("post", "/api/v1/admin/roles"),
    ("put", "/api/v1/admin/roles/{role_id}"),
    ("delete", "/api/v1/admin/roles/{role_id}"),
    ("get", "/api/v1/admin/role-connector-policy"),
    ("put", "/api/v1/admin/role-connector-policy"),
    ("get", "/api/v1/admin/template-config"),
    ("get", "/api/v1/admin/template-config/skill-file"),
    ("put", "/api/v1/admin/template-config"),
    ("delete", "/api/v1/admin/template-config/agents/{agent_id}"),
    ("get", "/api/v1/admin/template-config/export"),
    ("post", "/api/v1/admin/template-config/import/preview"),
    ("post", "/api/v1/admin/template-config/import"),
    ("get", "/api/v1/admin/template-config/skills/export"),
    ("post", "/api/v1/admin/template-config/skills/import/preview"),
    ("post", "/api/v1/admin/template-config/skills/import"),
    ("get", "/api/v1/admin/spaces/{org_id}/export"),
    ("get", "/api/v1/admin/library"),
    ("get", "/api/v1/admin/library/catalog/{entry_id}"),
    ("get", "/api/v1/admin/library/templates/{template_id}"),
    ("post", "/api/v1/admin/library/catalog/{entry_id}/preview"),
    ("post", "/api/v1/admin/library/catalog/{entry_id}/add"),
    ("post", "/api/v1/admin/members"),
    ("put", "/api/v1/admin/members/{member_id}"),
    ("delete", "/api/v1/admin/members/{member_id}"),
    ("get", "/api/v1/admin/spaces"),
    ("post", "/api/v1/admin/spaces"),
    ("patch", "/api/v1/admin/spaces/{org_id}"),
    ("put", "/api/v1/admin/spaces/{org_id}/members"),
    ("get", "/api/v1/admin/invites"),
    ("post", "/api/v1/admin/invites"),
    ("delete", "/api/v1/admin/invites/{invite_id}"),
    ("get", "/api/v1/template-changes"),
    ("post", "/api/v1/template-changes"),
    ("put", "/api/v1/template-changes/{proposal_id}/dismissal"),
    ("delete", "/api/v1/template-changes/{proposal_id}/dismissal"),
    ("get", "/api/v1/tickets"),
    ("post", "/api/v1/tickets"),
    ("get", "/api/v1/tickets/{number}"),
    ("post", "/api/v1/tickets/{number}/comments"),
    ("put", "/api/v1/tickets/{number}/status"),
    # Spec 009 phase E.
    ("get", "/api/v1/members"),
    ("get", "/api/v1/members/{member_id}"),
    ("put", "/api/v1/members/{member_id}/google-identity"),
    ("delete", "/api/v1/members/{member_id}/google-identity"),
    ("get", "/api/v1/templates/current"),
    ("post", "/api/v1/tasks/{task_id}/result"),
    ("post", "/api/v1/tasks/{task_id}/cancel"),
    ("delete", "/api/v1/agents/{agent_id}/memory/content"),
    ("post", "/api/v1/conversations/{conversation_id}/files"),
    ("get", "/api/v1/conversations/{conversation_id}/files"),
    ("get", "/api/v1/files/{file_id}/content"),
    ("delete", "/api/v1/files/{file_id}"),
    ("get", "/api/v1/rooms"),
    ("post", "/api/v1/rooms/{room_id}/open"),
    ("post", "/api/v1/messages/{message_id}/share"),
    ("get", "/api/v1/conversations/{conversation_id}/summaries"),
    # Spec 068: workspace theo người.
    ("get", "/api/v1/me/workspace"),
    ("get", "/api/v1/me/artifacts/{ref}/data"),
    ("post", "/api/v1/me/artifacts"),
    ("post", "/api/v1/me/artifacts/{artifact_id}/versions"),
    ("get", "/api/v1/settings/provider-keys"),
    ("put", "/api/v1/settings/provider-keys/{provider}"),
    ("delete", "/api/v1/settings/provider-keys/{provider}"),
    ("get", "/api/v1/admin/audit/export"),
    ("post", "/api/v1/org/exports"),
    ("get", "/api/v1/org/exports"),
    ("get", "/api/v1/org/exports/{export_id}/download"),
    ("get", "/api/v1/org/deletion"),
    ("post", "/api/v1/org/deletion"),
    ("delete", "/api/v1/org/deletion"),
}

# (template, request path)
READ_REQUESTS = [
    ("/api/v1/conversations", "/api/v1/conversations"),
    ("/api/v1/conversations/{conversation_id}/messages", "/api/v1/conversations/c1/messages?after_sequence=3"),
    ("/api/v1/conversations/{conversation_id}/requests", "/api/v1/conversations/c1/requests"),
    ("/api/v1/tasks", "/api/v1/tasks"),
    ("/api/v1/tasks/{task_id}", "/api/v1/tasks/t1"),
    ("/api/v1/tasks/{task_id}/detail", "/api/v1/tasks/t1/detail"),
    ("/api/v1/sources/{source_id}", "/api/v1/sources/s1?expected_hash=hash1"),
    ("/api/v1/runs/{run_id}", "/api/v1/runs/run1"),
    ("/api/v1/approvals/{proposal_id}", "/api/v1/approvals/p1"),
    ("/api/v1/approvals/{proposal_id}/effect", "/api/v1/approvals/p1/effect?revision=1"),
    ("/api/v1/notifications", "/api/v1/notifications"),
    ("/api/v1/notifications/unread-count", "/api/v1/notifications/unread-count"),
    ("/api/v1/stream", "/api/v1/stream"),
    ("/api/v1/agents", "/api/v1/agents"),
    ("/api/v1/agents/creation-options", "/api/v1/agents/creation-options"),
    ("/api/v1/agents/{agent_id}/configuration", "/api/v1/agents/a1/configuration"),
    ("/api/v1/routines", "/api/v1/routines"),
    ("/api/v1/routines/{routine_id}", "/api/v1/routines/rt1"),
    ("/api/v1/members", "/api/v1/members?kind=user&role=r1"),
    ("/api/v1/members/{member_id}", "/api/v1/members/m1"),
    ("/api/v1/templates/current", "/api/v1/templates/current"),
    ("/api/v1/conversations/{conversation_id}/files", "/api/v1/conversations/c1/files"),
    ("/api/v1/files/{file_id}/content", "/api/v1/files/f1/content"),
    ("/api/v1/rooms", "/api/v1/rooms"),
    ("/api/v1/conversations/{conversation_id}/summaries", "/api/v1/conversations/c1/summaries"),
    ("/api/v1/tickets", "/api/v1/tickets"),
    ("/api/v1/tickets/{number}", "/api/v1/tickets/1"),
    ("/api/v1/me/workspace", "/api/v1/me/workspace"),
    ("/api/v1/me/artifacts/{ref}/data", "/api/v1/me/artifacts/user:wg_1/data"),
    ("/api/v1/admin/audit/export", "/api/v1/admin/audit/export?format=jsonl"),
    ("/api/v1/org/exports", "/api/v1/org/exports"),
    ("/api/v1/org/exports/{export_id}/download", f"/api/v1/org/exports/exp_{'0' * 32}/download"),
    ("/api/v1/org/deletion", "/api/v1/org/deletion"),
    ("/api/v1/admin/invites", "/api/v1/admin/invites"),
]

PENDING_READS = [(template, path) for template, path in READ_REQUESTS if ("get", template) not in IMPLEMENTED]
IMPLEMENTED_READS = [(template, path) for template, path in READ_REQUESTS if ("get", template) in IMPLEMENTED]
PENDING_MUTATIONS = [item for item in MUTATIONS if (item[0], item[1]) not in IMPLEMENTED]
IMPLEMENTED_MUTATIONS = [item for item in MUTATIONS if (item[0], item[1]) in IMPLEMENTED]


@pytest.fixture
def dev_identity(monkeypatch):
    """Bật nhận diện tạm cho local và bỏ cấu hình DB để kiểm nhánh 503."""
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.delenv("CAI_DATABASE_URL", raising=False)
    from api import deps

    deps.reset_services_cache()
    yield {"X-Dev-User": "user-test"}
    deps.reset_services_cache()


@pytest.fixture
def stub_services(client, dev_identity):
    """Service giả để kiểm validation của request mà không cần database."""

    class Unused:
        def __getattr__(self, name):
            raise AssertionError(f"handler không được gọi service.{name} khi request sai")

    client.app.state.services = Unused()
    yield dev_identity
    client.app.state.services = None


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def openapi():
    return create_app().openapi()


def _assert_not_implemented(response):
    assert response.status_code == 501
    body = response.json()
    assert set(body) == {"code", "message", "correlation_id", "retryable"}
    assert body["code"] == "not_implemented"
    assert body["retryable"] is False
    assert body["correlation_id"]


def test_openapi_has_exactly_spec_routes(openapi):
    expected = {(method, path) for method, path in READ_ROUTES}
    expected |= {(method, path) for method, path, _, _ in MUTATIONS}
    expected |= set(AUTH_ROUTES)
    actual = {
        (method, path)
        for path, operations in openapi["paths"].items()
        if path.startswith("/api/v1/")
        for method in operations
    }
    assert actual == expected
    assert "/api/health" in openapi["paths"]


def test_knowledge_base_routes_are_not_mounted(client):
    """Spec 176: kho tri thức đã tháo; `api.corpora` và route làm mới corpus của space không gắn vào app."""
    assert client.get("/api/v1/corpora").status_code == 404
    assert client.post("/api/v1/corpora/handbook/refresh").status_code == 404
    assert client.post("/api/v1/admin/spaces/org-sample-space/corpora/refresh").status_code == 404


def test_no_webhooks_for_sse(openapi):
    assert not openapi.get("webhooks")


@pytest.mark.parametrize(("method", "template", "_path", "_body"), MUTATIONS)
def test_mutation_declares_required_idempotency_key(openapi, method, template, _path, _body):
    params = openapi["paths"][template][method].get("parameters", [])
    header = [p for p in params if p["in"] == "header" and p["name"] == "Idempotency-Key"]
    assert header and header[0]["required"] is True


@pytest.mark.parametrize(("method", "_template", "path", "body"), PENDING_MUTATIONS)
def test_pending_mutation_without_idempotency_key_is_422(client, method, _template, path, body):
    response = client.request(method.upper(), path, json=body)
    assert response.status_code == 422


@pytest.mark.parametrize(("method", "_template", "path", "body"), IMPLEMENTED_MUTATIONS)
def test_mutation_without_idempotency_key_is_422(client, stub_services, method, _template, path, body):
    response = client.request(method.upper(), path, json=body, headers=stub_services)
    assert response.status_code == 422


@pytest.mark.parametrize(("method", "_template", "path", "body"), PENDING_MUTATIONS)
def test_pending_mutation_returns_501_error_body(client, method, _template, path, body):
    response = client.request(
        method.upper(), path, json=body, headers={"Idempotency-Key": "key-1"}
    )
    _assert_not_implemented(response)


@pytest.mark.parametrize(("_template", "path"), PENDING_READS)
def test_pending_read_returns_501_error_body(client, _template, path):
    _assert_not_implemented(client.get(path))


@pytest.mark.parametrize(("_template", "path"), IMPLEMENTED_READS)
def test_implemented_read_requires_identity(client, _template, path):
    response = client.get(path)
    assert response.status_code == 401
    assert response.json()["code"] == "unauthenticated"


@pytest.mark.parametrize(("method", "_template", "path", "body"), IMPLEMENTED_MUTATIONS)
def test_implemented_mutation_requires_identity(client, method, _template, path, body):
    response = client.request(method.upper(), path, json=body, headers={"Idempotency-Key": "key-1"})
    assert response.status_code == 401


@pytest.mark.parametrize(("_template", "path"), IMPLEMENTED_READS)
def test_implemented_read_without_database_is_503(client, dev_identity, _template, path):
    response = client.get(path, headers=dev_identity)
    assert response.status_code == 503
    body = response.json()
    assert body["code"] == "dependency_unavailable" and body["retryable"] is True


def test_dev_identity_disabled_by_default(client):
    """Mặc định không có authentication: route nghiệp vụ đóng, health vẫn mở."""
    assert client.get("/api/v1/tasks", headers={"X-Dev-User": "user-test"}).status_code == 401
    assert client.get("/api/health").status_code == 200


def test_dev_identity_refused_outside_local(monkeypatch):
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "production")
    with pytest.raises(RuntimeError, match="CAI_DEV_IDENTITY"):
        create_app()


def test_unknown_body_field_is_422_before_handler(client, stub_services):
    response = client.post(
        "/api/v1/conversations/c1/messages",
        json={"text": "hi", "target_agent_id": "a1", "client_message_id": "x"},
        headers={"Idempotency-Key": "key-1", **stub_services},
    )
    assert response.status_code == 422


def test_handoff_requires_revision_query(client, stub_services):
    assert client.get("/api/v1/approvals/p1/effect", headers=stub_services).status_code == 422


def test_health_behaviour_unchanged(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "cai-api"}


def test_response_models_are_declared(openapi):
    def ref(method, path, code):
        content = openapi["paths"][path][method]["responses"][code]["content"]
        return content["application/json"]["schema"]["$ref"].rsplit("/", 1)[-1]

    assert ref("post", "/api/v1/conversations/{conversation_id}/messages", "202") == "AcceptedRequest"
    assert ref("post", "/api/v1/approvals/{proposal_id}/decisions", "202") == "DecisionReceipt"
    assert ref("get", "/api/v1/approvals/{proposal_id}", "200") == "ApprovalView"
    assert ref("get", "/api/v1/approvals/{proposal_id}/effect", "200") == "EffectView"
    assert ref("get", "/api/v1/runs/{run_id}", "200") == "RunView"
    assert ref("get", "/api/v1/tasks/{task_id}", "200") == "TaskView"
    assert ref("post", "/api/v1/conversations", "201") == "ConversationView"
    assert ref("get", "/api/v1/runs/{run_id}", "501") == "ErrorBody"
    assert ref("post", "/api/v1/tasks/{task_id}/result", "202") == "TaskResultReceipt"
    assert ref("post", "/api/v1/tasks/{task_id}/cancel", "202") == "TaskResultReceipt"
    assert ref("get", "/api/v1/members", "200") == "MemberPage"
    assert ref("get", "/api/v1/members/{member_id}", "200") == "MemberView"
    assert ref("get", "/api/v1/templates/current", "200") == "TemplateSummaryView"


def test_task_result_rejects_unknown_outcome(client, stub_services):
    response = client.post("/api/v1/tasks/t1/result", json={"outcome": "maybe", "summary": "x"},
                           headers={"Idempotency-Key": "key-1", **stub_services})
    assert response.status_code == 422


def test_members_rejects_unknown_kind(client, stub_services):
    assert client.get("/api/v1/members?kind=robot", headers=stub_services).status_code == 422
