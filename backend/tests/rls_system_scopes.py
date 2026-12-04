"""Bảng đã review các chỗ code của app đi qua mọi tenant (Spec 110 §5, ADR 020).

Mỗi `system_scope("lý do")` hoặc `@system_entry("lý do")` ngoài `persistence/tenancy.py` phải có đúng một dòng ở đây (file
→ các lý do); `tests/unit/test_rls_system_scopes.py` so khớp hai chiều. Chỉ thêm khi việc đó thật sự cần dữ liệu của nhiều
tenant hoặc chạy trước khi biết tenant (tra danh tính, quét hàng đợi, tạo tenant mới), và phần việc theo từng org bên trong
vẫn vào `acting_in_org`/`tenant_scope`.
"""

SYSTEM_SCOPES: dict[str, tuple[str, ...]] = {
    # Danh tính chưa biết org: tra phiên theo hash cookie, các org của người đã xác minh (một người có thể ở nhiều org gốc).
    "api/dev_identity.py": (
        "auth: tra phiên đăng nhập theo cookie trước khi biết org",
        "auth: org mà người đã xác minh là thành viên (mọi tenant)",
    ),
    "task_services/auth.py": (
        "auth: tìm người theo tài khoản Google trước khi biết org",
        "auth: audit đăng nhập bị từ chối trước khi biết org",
        "auth: tra phiên đăng nhập theo cookie trước khi biết org",
        "dev identity: người mẫu của mọi org gốc (chỉ local/test/demo)",
        "auth: org mà người đã xác minh là thành viên (mọi tenant)",
    ),
    # Một principal_id không được dùng lại ở tenant khác (admin không kéo người của tổ chức khác vào org mình).
    "task_services/member_admin.py": ("member: định danh đã dùng ở tenant khác (chỉ org và loại)",),
    # Tự đăng ký (Spec 098): giới hạn mỗi ngày đếm trên cả deployment; org mới là tenant mới.
    "task_services/signup.py": (
        "signup: đếm org tự đăng ký hôm nay và tạo tenant mới",
        "signup: audit từ chối khi hết suất (org _unknown)",
        "signup: đếm org tự đăng ký hôm nay (mọi tenant)",
    ),
    # Lời mời (Spec 114): tìm lời mời theo token trước khi biết org; email Google và định danh người là duy nhất toàn cục.
    "task_services/invites.py": (
        "invite: tìm lời mời theo token trước khi biết org",
        "invite: email Google đã liên kết ở tenant khác",
        "invite: định danh người mới chưa dùng ở tenant nào",
    ),
    "task_services/platform.py": (
        "audit: danh tính không resolve được (org _unknown)",
    ),
    # Outbox email (Spec 102): worker nhận và dọn email của mọi org; lệnh vận hành xem/đưa lại email hỏng.
    "mailer/outbox.py": (
        "email: nhận email tới hạn của mọi org",
        "email: xóa email đã xong quá hạn giữ của mọi org",
    ),
    "mailer/__main__.py": ("cli: outbox email của mọi org",),
    # Spec 168 §3: worker leader xét thông báo chưa đọc của mọi org để gửi push/email, và dọn kết quả gửi/hiện diện cũ.
    "notify/dispatcher.py": (
        "notify: thông báo chưa đọc tới hạn gửi ra ngoài app của mọi org",
        "notify: dọn kết quả gửi và hiện diện cũ của mọi org",
    ),
    # Vòng worker: chỉ bước quét/nhận việc; lượt của từng run chạy trong `acting_in_org` (tenant của run).
    "harness/coordination/worker.py": (
        "worker: nhận request kế tiếp của mọi org",
        "worker: thu hồi lease hết hạn của mọi org",
        "worker: tìm lượt bị gián đoạn của mọi org",
        "worker: tìm run có quyết định duyệt của mọi org",
        "worker: tìm thay đổi Template đã duyệt của mọi org",
        "worker: tìm đề xuất hết hạn của mọi org",
        "worker: tìm run pin graph cũ của mọi org",
        "worker: tìm run có câu trả lời của mọi org",
        "worker: tìm run được tiếp tục của mọi org",
        "worker: tìm run hết thời gian chờ provider của mọi org",
        "worker: tìm run chờ bị dừng của mọi org",
        "worker: tìm kết quả task của người ở mọi org",
        "worker: tìm assignment đã xong của mọi org",
        "worker: nhận job tóm tắt hội thoại của mọi org",
    ),
    # Spec 165 §3: webhook công khai — tìm routine theo id để so khóa trước khi biết org (chỉ đọc org_id + hash).
    "task_services/routines.py": (
        "scheduler: routine đến hạn của mọi org",
        "routine webhook: tìm routine theo id và khóa trước khi biết org",
    ),
    "task_services/task_result_turns.py": ("worker: task có kết quả chờ đánh thức agent ở mọi org",),
    "knowledge/corpus_autoload.py": ("corpus autoload: corpus Drive chưa nạp của mọi org",),
    # Dọn dẹp của leader: không đọc nội dung, chỉ khóa/ID hết hạn.
    "persistence/outbox.py": ("outbox: gán delivery_seq cho event của mọi org",),
    "persistence/blobs.py": ("blob gc: tìm blob mồ côi của mọi org",),
    # Spec 113 §2: worker nhận bản xuất của mọi org và cho bản quá hạn hết hạn; dựng archive chạy trong `tenant_scope`.
    "persistence/org_export.py": (
        "org export: nhận việc xuất dữ liệu",
        "org export: cho bản xuất hết hạn",
    ),
    # Spec 113 §3: worker nhận lịch xóa tới hạn của mọi org; leader thử lại thu hồi token connector của tổ chức đã xóa.
    # Các bước xóa dữ liệu chạy trong `tenant_scope` của org gốc đang xóa.
    "persistence/org_deletion.py": (
        "org deletion: nhận lịch xóa tổ chức tới hạn",
        "org deletion: thử lại thu hồi token connector của tổ chức đã xóa",
    ),
    "persistence/sandbox.py": ("sandbox cleanup: container/file hết hạn của mọi org",),
    # Máy tính của agent (Spec 170 §2): leader kết thúc phiên rảnh/quá tuổi/kẹt (mỗi phiên trong tenant của nó) và xoá
    # trace quá hạn giữ; chỉ cột trạng thái/thời gian, không đọc nội dung.
    "computer/service.py": (
        "computer: phiên rảnh, quá tuổi hoặc kẹt của mọi org",
        "computer: trace quá hạn giữ của mọi org",
    ),
    # Máy của người dùng (Spec 173 §2–§3): helper chỉ mang mã ghép hoặc token máy, chưa biết org; tra một dòng theo hash
    # (unique), phần ghi sau đó trong tenant của máy.
    "computer/devices.py": (
        "computer device: tra mã ghép theo hash trước khi biết org",
        "computer device: tra máy theo hash token trước khi biết org",
    ),
    # Số đo của deployment cho CloudWatch (Spec 103 §4): chỉ đếm, không trả dòng của org nào.
    "observability/worker_vitals.py": ("worker vitals: đếm hàng đợi của mọi org",),
    "persistence/tool_memos.py": ("dọn memo tool của run đã xong ở mọi org",),
    # Lệnh vận hành chạy trên máy chủ bằng shell (đã là toàn quyền): đi qua mọi org bằng vai trò quản trị.
    "template/cli.py": ("cli: lệnh Template/org của người vận hành trên mọi org",),
    "scripts/migrate_blobs.py": ("cli: chuyển blob sang kho mới cho mọi org",),
    "scripts/blob_tools.py": ("cli: blob mà DB của mọi org trỏ tới",),
    "scripts/reset_demo.py": ("cli: dọn dữ liệu demo của các org được chọn",),
    "scripts/clear_conversations.py": ("cli: xóa hội thoại theo bộ lọc của người vận hành",),
    "scripts/reset_template_tests.py": ("cli: dọn dữ liệu thử Template của các org được chọn",),
    "scripts/open_spaces.py": ("cli: mở space theo file của người vận hành",),
    "knowledge/search_cli.py": ("cli: thử tìm kiếm corpus của một org",),
    "task_services/usage_report.py": ("cli: báo cáo dùng model của một org",),
    # Spec 122 §6: owner nền tảng xem chi phí của mọi org gốc và đặt hạn mức tháng của một org.
    "task_services/usage_admin.py": ("cli: chi phí model và hạn mức của mọi org",),
    # Spec 113 §3: người vận hành xem/lên lịch/hủy/đẩy nhanh/chạy lại lịch xóa tổ chức (yêu cầu gửi qua hỗ trợ).
    "task_services/org_deletion_admin.py": ("cli: lịch xóa tổ chức của mọi org",),
    "tools/google/ingest_demo_corpus.py": ("cli: nạp corpus demo cho org được chọn",),
    "tools/fleet_db/verify_gsm_rag.py": ("cli: kiểm tra RAG tổng hợp của GSM showcase",),
}
