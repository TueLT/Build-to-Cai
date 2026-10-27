"""Schema PostgreSQL tuần 1 theo record logic Spec 003 §2 (SQLAlchemy Core).

Đây là đề xuất schema để review trong PR (Project Lead chọn cách B ngày 19/09); migration
`0001` sinh từ metadata này. Mọi record có org_id; khóa ngoại kèm org_id để DB từ chối
liên kết khác org. Bảng checkpoint của LangGraph do PostgresSaver tự quản lý, không nằm ở đây.
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Computed,
    Date,
    Double,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    SmallInteger,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.types import UserDefinedType
from sqlalchemy.dialects.postgresql import JSONB as _PgJSONB
from sqlalchemy.dialects.postgresql import ARRAY, TIMESTAMP, TSVECTOR

from domain.approval import ProposalStatus


def JSONB() -> _PgJSONB:
    """Python None ghi thành SQL NULL (không phải JSON null) để `IS NULL` và CAS hoạt động đúng."""
    return _PgJSONB(none_as_null=True)

metadata = MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)

RUN_STATUSES = ("queued", "running", "waiting_children", "waiting_human", "succeeded", "failed", "cancelled",
                # Spec 055 §5 (migration 0048): run con đã hỏi agent cha (`ask_parent`), chờ câu trả lời.
                "waiting_parent")
# `paused` (Spec 045, migration 0037): run dừng ở điểm an toàn theo yêu cầu tạm dừng của request, chờ requester tiếp tục.
# `provider_backoff` (Spec 051, migration 0040): lỗi tạm thời của provider hết retry trong lượt; worker chạy tiếp cùng run
# sau `runs.resume_after`. Không phải chờ người: không vào "Cần xử lý", không thông báo.
# `parent` (Spec 055 §5, migration 0048): lý do chờ của run `waiting_parent` (wait `<run>:ask_parent:<n>`).
WAIT_REASONS = ("approval", "access", "input", "paused", "provider_backoff", "parent")
TASK_STATUSES = ("open", "in_progress", "waiting", "completed", "failed", "cancelled")
# Spec 085 (migration 0070): task do effect bật `wake_agent_on_result` tạo — `pending` chờ kết quả của người nhận;
# `enqueued` đã mở lượt mới cho agent; `skipped` kết quả không đánh thức (requester hủy…); `undeliverable` không mở được
# lượt (hội thoại đã xóa, mất quyền, agent tắt…). NULL = task không đánh thức agent.
TASK_WAKE_STATES = ("pending", "enqueued", "skipped", "undeliverable")
# Spec 004 chưa có enum trạng thái request; đây là đề xuất tối thiểu cho queue FIFO.
# `failed`: dead letter sau khi hết lượt xử lý (B5, migration 0017), kèm `failure_code`.
REQUEST_STATUSES = ("queued", "active", "finished", "cancelled", "failed")
# `pending_approval`: giao việc cho người ngoài chuỗi requester/theo interaction rule chờ duyệt (S5).
ASSIGNMENT_STATUSES = ("pending_approval", "pending_dispatch", "dispatched", "completed")
# Người nhận assignment (Spec 009 §3): agent (child run) hoặc con người (task).
ASSIGNEE_KINDS = ("agent", "user")
PROPOSAL_STATUSES = tuple(status.value for status in ProposalStatus)
DECISION_CHOICES = ("approve", "reject", "revise")
# Giá trị status giữ nguyên trong DB (S6); chỉ đổi tên hằng trong code.
# `executing`: effect tool đã ghi trước khi gọi tool; `unconfirmed`: đã gửi lời gọi mà không rõ kết quả (Spec 022).
EFFECT_STATUSES = ("pending", "waiting_access", "succeeded", "failed", "executing", "unconfirmed")
OUTCOME_KINDS = ("tool_request", "delegate", "human_request", "final", "failure")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _created() -> Column:
    return Column("created_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now())


def _created_seq() -> Column:
    """Thứ tự tạo đơn điệu cho list "mới nhất trước" (migration 0016).

    `created_at` theo đồng hồ server DB có thể lùi giữa hai connection nên không dùng làm khóa thứ
    tự/cursor; identity cấp lúc insert thì dòng insert sau luôn lớn hơn.
    """
    return Column("created_seq", BigInteger, Identity(), nullable=False)


def _updated() -> Column:
    return Column("updated_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now())


def _version() -> Column:
    return Column("version", Integer, nullable=False, server_default=text("0"))


def _same_org_fk(columns: list[str], table: str, ref_columns: list[str]) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["org_id", *columns], [f"{table}.org_id", *(f"{table}.{c}" for c in ref_columns)])


# Spec 054 §1: chế độ duyệt của người dùng / pin theo request.
APPROVAL_MODES = ("auto", "plan_first")
PRINCIPAL_KINDS = ("user", "agent", "service")
PRINCIPAL_STATUSES = ("active", "disabled")

# Bundle theo org của config editor cũ (trước Template). Bảng giữ trong DB (0008) nhưng không còn
# code đọc/ghi: config editor tạo Template version mới (Spec 009). Xóa bảng cần migration riêng.
agent_config_bundles = Table(
    "agent_config_bundles", metadata,
    Column("org_id", Text, primary_key=True),
    Column("agents", JSONB(), nullable=False),
    _version(), _updated(),
)
agent_config_revisions = Table(
    "agent_config_revisions", metadata,
    Column("org_id", Text, primary_key=True),
    Column("agent_id", Text, primary_key=True),
    Column("revision", Integer, primary_key=True),
    Column("actor_id", Text, nullable=False),
    Column("idempotency_key", Text, nullable=False),
    Column("request_digest", Text, nullable=False),
    Column("response", JSONB(), nullable=False),
    _created(),
    UniqueConstraint("org_id", "actor_id", "idempotency_key"),
)

MEMBER_AVAILABILITY = ("available", "unavailable")

# Template theo org (Spec 009 §1, §9): mỗi version bất biến (migration 0011 thêm trigger chặn
# UPDATE/DELETE); `content` là Template đã validate, `digest` là SHA-256 canonical JSON của nó.
template_versions = Table(
    "template_versions", metadata,
    Column("org_id", Text, primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("template_id", Text, nullable=False),
    Column("content", JSONB(), nullable=False),
    Column("digest", Text, nullable=False),
    Column("created_by", Text, nullable=False),
    # Spec 061 (migration 0055): lý do admin nhập khi lưu từ màn Template; không thuộc nội dung nên không đổi digest.
    Column("change_note", Text),
    _created(),
    CheckConstraint("version >= 1", name="version_positive"),
    CheckConstraint("change_note IS NULL OR char_length(change_note) <= 500", name="change_note_length"),
)
template_current = Table(
    "template_current", metadata,
    Column("org_id", Text, primary_key=True),
    Column("version", Integer, nullable=False),
    _updated(),
    ForeignKeyConstraint(["org_id", "version"], ["template_versions.org_id", "template_versions.version"]),
)
# Spec 063 §3 (migration 0060): file `scripts/`/`assets/` của skill mà một Template version tham chiếu (byte trong kho blob
# theo (org, sha256), Spec 064). Ghi cùng transaction với version; GC blob coi digest còn dòng ở đây là còn sống (run đã
# pin version cũ vẫn cần file).
template_blobs = Table(
    "template_blobs", metadata,
    Column("org_id", Text, primary_key=True),
    Column("digest", Text, primary_key=True),
    Column("template_version", Integer, primary_key=True),
    _created(),
    ForeignKeyConstraint(["org_id", "template_version"], ["template_versions.org_id", "template_versions.version"]),
)

# Spec 087 §2 (migration 0071): bản ghi org và định nghĩa Template. Org gốc có `parent_org_id` NULL; org con có cha là org
# gốc. Org ghim một định nghĩa (org sở hữu, template_id, version) kèm giá trị slot: org gốc chỉ ghim định nghĩa của chính
# nó, org con chỉ ghim định nghĩa của cha. `template_versions` của org là bản dựng từ định nghĩa đó (runtime đọc như cũ).
orgs = Table(
    "orgs", metadata,
    Column("org_id", Text, primary_key=True),
    Column("parent_org_id", Text),
    Column("name", Text, nullable=False),
    Column("template_owner_org_id", Text),
    Column("template_id", Text),
    Column("template_version", Integer),
    Column("slot_values", JSONB(), nullable=False, server_default=text("'{}'::jsonb")),
    Column("status", Text, nullable=False, server_default=text("'active'")),
    Column("created_by", Text, nullable=False),
    _version(),
    _created(),
    _updated(),
    CheckConstraint("status IN ('active', 'disabled')", name="status_valid"),
    CheckConstraint("parent_org_id IS NULL OR parent_org_id <> org_id", name="parent_not_self"),
    CheckConstraint("(template_owner_org_id IS NULL) = (template_id IS NULL) "
                    "AND (template_id IS NULL) = (template_version IS NULL)", name="template_pin_complete"),
    CheckConstraint("template_owner_org_id IS NULL OR template_owner_org_id = COALESCE(parent_org_id, org_id)",
                    name="template_owner"),
    ForeignKeyConstraint(["parent_org_id"], ["orgs.org_id"]),
    ForeignKeyConstraint(["template_owner_org_id", "template_id", "template_version"],
                         ["template_defs.owner_org_id", "template_defs.template_id", "template_defs.version"],
                         name="fk_orgs_template_defs", use_alter=True),
)
# Spec 110 §7: policy RLS tìm space của org gốc theo cha.
Index("ix_orgs_parent_org_id", orgs.c.parent_org_id)
# Định nghĩa Template theo org sở hữu (Spec 087 §2): định dạng 3, không có `org_id`; mỗi version bất biến (trigger như
# `template_versions`).
template_defs = Table(
    "template_defs", metadata,
    Column("owner_org_id", Text, primary_key=True),
    Column("template_id", Text, primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("content", JSONB(), nullable=False),
    Column("digest", Text, nullable=False),
    Column("created_by", Text, nullable=False),
    Column("note", Text),
    # Spec 162: `catalog:<mục>@<digest nguồn>` (thêm từ thư viện), `bundle:<digest gói>` (nhập gói, Spec 161), hoặc NULL.
    Column("source", Text),
    _created(),
    CheckConstraint("version >= 1", name="version_positive"),
    CheckConstraint("note IS NULL OR char_length(note) <= 500", name="note_length"),
    CheckConstraint("source IS NULL OR char_length(source) <= 200", name="source_length"),
    ForeignKeyConstraint(["owner_org_id"], ["orgs.org_id"]),
)
# Byte file skill/artifact mà một version định nghĩa tham chiếu (kho blob của org sở hữu); GC giữ các blob này.
template_def_blobs = Table(
    "template_def_blobs", metadata,
    Column("owner_org_id", Text, primary_key=True),
    Column("template_id", Text, primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("digest", Text, primary_key=True),
    _created(),
    ForeignKeyConstraint(["owner_org_id", "template_id", "version"],
                         ["template_defs.owner_org_id", "template_defs.template_id", "template_defs.version"],
                         name="fk_template_def_blobs_template_defs"),
)

# Danh tính nội bộ; mapping tới external IdP bổ sung khi có SSO (T05).
# Spec 087 §7 (migration 0073): cùng `principal_id` có một dòng ở mỗi org mà người/agent thuộc về (khóa chính
# `(principal_id, org_id)`); khóa ngoại vào bảng này luôn là `(org_id, principal_id)` qua ràng buộc unique bên dưới.
principals = Table(
    "principals",
    metadata,
    Column("principal_id", Text, primary_key=True),
    Column("org_id", Text, primary_key=True),
    Column("kind", Text, nullable=False),
    Column("display_name", Text, nullable=False),
    Column("external_ref", Text),
    Column("status", Text, nullable=False, server_default=text("'active'")),
    _created(),
    _version(),
    UniqueConstraint("org_id", "principal_id"),
    UniqueConstraint("org_id", "external_ref"),
    CheckConstraint(_in("kind", PRINCIPAL_KINDS), name="kind"),
    CheckConstraint(_in("status", PRINCIPAL_STATUSES), name="status"),
)

# Member profile chung cho người và agent theo version Template (Spec 009 §2, migration 0012).
# supervisor_principal_id chỉ dùng cho agent; availability loại member khỏi routing.
member_profiles = Table(
    "member_profiles", metadata,
    Column("org_id", Text, primary_key=True),
    Column("template_version", Integer, primary_key=True),
    Column("principal_id", Text, primary_key=True),
    Column("position", Text, nullable=False),
    Column("responsibilities", Text, nullable=False, server_default=text("''")),
    Column("reports_to_principal_id", Text),
    Column("supervisor_principal_id", Text),
    Column("availability", Text, nullable=False, server_default=text("'available'")),
    _created(),
    _updated(),
    CheckConstraint(_in("availability", MEMBER_AVAILABILITY), name="availability"),
    ForeignKeyConstraint(["org_id", "template_version"], ["template_versions.org_id", "template_versions.version"]),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
    _same_org_fk(["reports_to_principal_id"], "principals", ["principal_id"]),
    _same_org_fk(["supervisor_principal_id"], "principals", ["principal_id"]),
)

# Người gắn vào role của Template lúc chạy; policy hiện chỉ có grant theo principal (S8).
role_memberships = Table(
    "role_memberships", metadata,
    Column("org_id", Text, primary_key=True),
    Column("template_version", Integer, primary_key=True),
    Column("principal_id", Text, primary_key=True),
    Column("role_id", Text, primary_key=True),
    _created(),
    ForeignKeyConstraint(["org_id", "template_version"], ["template_versions.org_id", "template_versions.version"]),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
)
Index("ix_role_memberships_org_id_template_version_role_id",
      role_memberships.c.org_id, role_memberships.c.template_version, role_memberships.c.role_id)

# Execution scope đã resolve (Spec 005 §2): child bằng hoặc hẹp hơn parent.
execution_scopes = Table(
    "execution_scopes",
    metadata,
    Column("scope_ref", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("initiator_user_id", Text, nullable=False),
    Column("agent_id", Text),
    Column("parent_scope_ref", Text),
    _created(),
    UniqueConstraint("org_id", "scope_ref"),
    _same_org_fk(["initiator_user_id"], "principals", ["principal_id"]),
    _same_org_fk(["parent_scope_ref"], "execution_scopes", ["scope_ref"]),
)

scope_entries = Table(
    "scope_entries",
    metadata,
    Column("scope_ref", Text, primary_key=True),
    Column("action", Text, primary_key=True),
    Column("resource_type", Text, primary_key=True),
    Column("resource_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    _same_org_fk(["scope_ref"], "execution_scopes", ["scope_ref"]),
)

conversations = Table(
    "conversations",
    metadata,
    Column("conversation_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("created_by", Text, nullable=False),
    Column("target_agent_id", Text, nullable=False),
    _created(),
    _version(),
    UniqueConstraint("org_id", "conversation_id"),
)
conversations.append_column(_created_seq())
Index("ix_conversations_org_id_created_by_created_seq", conversations.c.org_id, conversations.c.created_by,
      conversations.c.created_seq)
# Spec 055 §1 (migration 0049): hội thoại riêng (`direct`, như trước) hoặc phòng của Template (`room`, `room_id` = `id`
# trong `rooms.yaml`); mỗi (org, room_id) tối đa một hội thoại phòng.
CONVERSATION_KINDS = ("direct", "room")
conversations.append_column(Column("kind", Text, nullable=False, server_default=text("'direct'")))
conversations.append_column(Column("room_id", Text))
conversations.append_constraint(CheckConstraint(_in("kind", CONVERSATION_KINDS), name="kind"))
conversations.append_constraint(CheckConstraint("(kind = 'room') = (room_id IS NOT NULL)", name="room_id_by_kind"))
Index("uq_conversations_org_id_room_id", conversations.c.org_id, conversations.c.room_id, unique=True,
      postgresql_where=text("kind = 'room'"))
# Xóa hội thoại riêng (migration 0066): xóa mềm — ẩn khỏi danh sách, đọc/gửi tin trả 404, dữ liệu (run, duyệt, effect,
# audit) giữ nguyên. Chỉ người tạo xóa được; phòng và hội thoại của routine không xóa.
conversations.append_column(Column("deleted_at", TIMESTAMP(timezone=True)))
conversations.append_column(Column("deleted_by", Text))
# Spec 140 D18 (migration 0077): tên người dùng đặt; NULL = tên tự động từ tin nhắn đầu (Spec 020).
conversations.append_column(Column("title", Text))
conversations.append_constraint(CheckConstraint("title IS NULL OR char_length(title) BETWEEN 1 AND 80", name="title"))

messages = Table(
    "messages",
    metadata,
    Column("message_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("conversation_id", Text, nullable=False),
    Column("sequence", BigInteger, nullable=False),
    Column("author_ref", Text, nullable=False),
    Column("request_id", Text),
    Column("run_id", Text),
    Column("text", Text),
    Column("content_ref", Text),
    Column("source_refs", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    _created(),
    UniqueConstraint("org_id", "message_id"),
    UniqueConstraint("org_id", "conversation_id", "sequence"),
    CheckConstraint("text IS NOT NULL OR content_ref IS NOT NULL", name="has_content"),
    _same_org_fk(["conversation_id"], "conversations", ["conversation_id"]),
)
# File đính kèm của tin nhắn/reply (Spec 026, migration 0026): `file_id` trong `conversation_files` của chính hội thoại.
messages.append_column(Column("attachment_refs", JSONB(), nullable=False, server_default=text("'[]'::jsonb")))
# Trao đổi giữa agent (Spec 037, migration 0031): `assignment_id` của trao đổi mà message CHỈ hiện trong đó (kết quả cuối
# của run con); NULL = hội thoại chính. History của model lọc `thread_id IS NULL` (không bao giờ vào model). Không FK
# (assignments không có unique (org_id, assignment_id)); service kiểm cùng org.
messages.append_column(Column("thread_id", Text))
Index("ix_messages_org_id_thread_id", messages.c.org_id, messages.c.thread_id,
      postgresql_where=text("thread_id IS NOT NULL"))
# Spec 054 §4 (migration 0043): observation/giả thuyết/giới hạn của tin kết quả/chờ duyệt dạng cấu trúc (`text` chỉ còn
# summary); NULL với tin khác và tin cũ.
messages.append_column(Column("report", JSONB()))
# Spec 055 §2 (migration 0046): ref được @ (`agent:<id>`, `user:<id>`); `[]` = không nhắc ai / tin cũ.
messages.append_column(Column("addressed_to", JSONB(), nullable=False, server_default=text("'[]'::jsonb")))
# Spec 055 §6 (migration 0049): `private` = câu trả lời trích nguồn mà có thành viên phòng không đọc được, chỉ requester
# thấy tới khi chia sẻ; `room` (mặc định, tin cũ) = mọi thành viên.
MESSAGE_VISIBILITIES = ("room", "private")
messages.append_column(Column("visibility", Text, nullable=False, server_default=text("'room'")))
messages.append_constraint(CheckConstraint(_in("visibility", MESSAGE_VISIBILITIES), name="visibility"))
# Issue #109: người hỏi đã chia sẻ câu trả lời "xem riêng" cho cả phòng sau khi xác nhận có thành viên không đọc được nguồn.
# Có `shared_by` thì người xem thiếu quyền nguồn vẫn đọc chữ của câu trả lời (nguồn, báo cáo, file vẫn ẩn theo quyền từng người).
messages.append_column(Column("shared_by", Text))
messages.append_column(Column("shared_at", TIMESTAMP(timezone=True)))
# Spec 086 (migration 0072): câu hỏi trắc nghiệm của tin câu hỏi (`wait:`) — danh sách `ChoiceQuestion`; NULL với tin khác
# và tin cũ. `text` vẫn chỉ là câu dẫn.
messages.append_column(Column("choices", JSONB()))

# Intake dedupe (Spec 003 §2): cùng key + payload trả kết quả cũ, khác payload là conflict.
idempotency_keys = Table(
    "idempotency_keys",
    metadata,
    Column("org_id", Text, primary_key=True),
    Column("requester_id", Text, primary_key=True),
    Column("operation", Text, primary_key=True),
    Column("idempotency_key", Text, primary_key=True),
    Column("payload_digest", Text, nullable=False),
    Column("result_ref", JSONB(), nullable=False),
    _created(),
)

turn_requests = Table(
    "turn_requests",
    metadata,
    Column("request_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("conversation_id", Text, nullable=False),
    Column("requester_id", Text, nullable=False),
    Column("enqueue_sequence", BigInteger, nullable=False),
    Column("message_id", Text, nullable=False),
    Column("target_agent_id", Text, nullable=False),
    Column("status", Text, nullable=False, server_default=text("'queued'")),
    Column("run_id", Text),
    Column("claimed_at", TIMESTAMP(timezone=True)),
    _created(),
    _updated(),
    _version(),
    # Lease/attempt của lượt xử lý (B3/B5, migration 0017): NULL = không worker nào giữ.
    Column("lease_expires_at", TIMESTAMP(timezone=True)),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("failure_code", Text),
    _created_seq(),
    # Backoff (Phase H, migration 0018): lượt thử kế tiếp không bắt đầu trước thời điểm này.
    Column("next_attempt_at", TIMESTAMP(timezone=True)),
    # Tạm dừng và đổi hướng (Spec 045, migration 0037): cờ tạm dừng của cả cây run (NULL = không dừng) và message chỉ
    # dẫn của lần tiếp tục gần nhất (NULL = tiếp tục không chỉ dẫn).
    Column("pause_requested_at", TIMESTAMP(timezone=True)),
    Column("resume_message_id", Text),
    # Fencing token của lượt (Spec 044, migration 0038): tăng mỗi lượt, không đặt lại.
    Column("fencing_token", BigInteger, nullable=False, server_default=text("0")),
    # Chế độ duyệt pin lúc tạo request (Spec 054 §1, migration 0044): cả cây run của request dùng giá trị này.
    Column("approval_mode", Text, nullable=False, server_default=text("'auto'")),
    UniqueConstraint("org_id", "request_id"),
    UniqueConstraint("org_id", "conversation_id", "enqueue_sequence"),
    CheckConstraint(_in("status", REQUEST_STATUSES), name="status"),
    CheckConstraint(_in("approval_mode", APPROVAL_MODES), name="approval_mode"),
    _same_org_fk(["conversation_id"], "conversations", ["conversation_id"]),
    _same_org_fk(["message_id"], "messages", ["message_id"]),
)
# Bộ duyệt tự động (Spec 054 slice 3, migration 0045): số lần chặn trong request (tổng / liên tiếp) cho ngưỡng 20 / 3.
turn_requests.append_column(Column("auto_review_blocks", Integer, nullable=False, server_default=text("0")))
turn_requests.append_column(Column("auto_review_consecutive_blocks", Integer, nullable=False, server_default=text("0")))
# Hỏi tiếp trong việc đã xong của agent (migration 0052): assignment mà request này tiếp nối; NULL = tin thường.
turn_requests.append_column(Column("follow_up_assignment_id", Text))
# Spec 062 §4 (migration 0058): số việc `#n` tăng dần theo hội thoại, gán cho request gốc tạo từ tin người dùng; NULL =
# request tiếp nối việc của agent con, request hệ thống, request cũ.
turn_requests.append_column(Column("task_number", Integer))
turn_requests.append_constraint(CheckConstraint("task_number IS NULL OR task_number >= 1", name="task_number"))
# Spec 085 (migration 0070): task do effect tạo mà kết quả của người nhận đã mở request này (lượt do platform mở, tin
# của `system:<org>`); NULL = request thường. Unique: một task mở tối đa một request, kể cả khi hai worker chạy song song.
turn_requests.append_column(Column("result_task_id", Text))
Index("uq_turn_requests_org_id_result_task_id", turn_requests.c.org_id, turn_requests.c.result_task_id, unique=True,
      postgresql_where=text("result_task_id IS NOT NULL"))
# Spec 062 §4 (migration 0058, thay unique index một-request-active của 0047): một requester tới
# `CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER` request active trong một conversation — trần kiểm ở claim dưới khóa advisory
# theo (org, conversation, requester); index này cho câu đếm.
Index(
    "ix_turn_requests_active_per_requester",
    turn_requests.c.org_id,
    turn_requests.c.conversation_id,
    turn_requests.c.requester_id,
    postgresql_where=text("status = 'active'"),
)
# Claim FIFO giữa các conversation theo `created_seq` (0017), không theo đồng hồ DB.
Index("ix_turn_requests_queued_created_seq", turn_requests.c.created_seq, postgresql_where=text("status = 'queued'"))
# Spec 166 (0091): việc của một người (màn Hoạt động), mới nhất trước.
Index("ix_turn_requests_org_id_requester_id_created_seq", turn_requests.c.org_id, turn_requests.c.requester_id,
      turn_requests.c.created_seq)
# Reclaim request có lease hết hạn (worker chết giữa lượt).
# Giới hạn request theo tenant (Spec 112 §7, migration 0084): đếm request của org trong 60 phút gần nhất.
Index("ix_turn_requests_org_id_created_at", turn_requests.c.org_id, turn_requests.c.created_at)
Index("ix_turn_requests_active_lease", turn_requests.c.lease_expires_at,
      postgresql_where=text("status = 'active' AND lease_expires_at IS NOT NULL"))

tasks = Table(
    "tasks",
    metadata,
    Column("task_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("requester_id", Text, nullable=False),
    Column("assignee_ref", Text, nullable=False),
    Column("objective", Text, nullable=False),
    Column("conversation_id", Text),
    Column("source_task_id", Text),
    Column("status", Text, nullable=False, server_default=text("'open'")),
    # result_ref là ID theo Spec 004; nội dung bàn giao nằm ở result_payload.
    Column("result_ref", Text),
    Column("result_payload", JSONB()),
    _created(),
    _updated(),
    _version(),
    UniqueConstraint("org_id", "task_id"),
    CheckConstraint(_in("status", TASK_STATUSES), name="status"),
    _same_org_fk(["conversation_id"], "conversations", ["conversation_id"]),
    _same_org_fk(["source_task_id"], "tasks", ["task_id"]),
)
# Run đã giao task (human task, effect; Spec 009 §3, §10). Không FK tới `runs` vì `runs.task_id`
# đã trỏ ngược về `tasks` (tránh vòng khóa ngoại); org của run được kiểm ở code.
tasks.append_column(Column("source_run_id", Text))
Index("ix_tasks_source_run_id", tasks.c.source_run_id)

# List task lọc membership (requester/assignee) trong SQL kèm cursor created_seq (0016)
# (ADR 007: "cần tối ưu query khi tăng dữ liệu"); hai index cho planner quét bitmap OR.
tasks.append_column(_created_seq())
Index("ix_tasks_org_id_requester_id_created_seq", tasks.c.org_id, tasks.c.requester_id, tasks.c.created_seq)
Index("ix_tasks_org_id_assignee_ref_created_seq", tasks.c.org_id, tasks.c.assignee_ref, tasks.c.created_seq)
# Spec 085 (migration 0070): đánh thức agent đã đề xuất effect khi người nhận gửi kết quả (`TASK_WAKE_STATES`).
tasks.append_column(Column("wake_state", Text))
tasks.append_constraint(CheckConstraint(f"wake_state IS NULL OR {_in('wake_state', TASK_WAKE_STATES)}",
                                        name="wake_state"))
Index("ix_tasks_wake_pending", tasks.c.created_seq, postgresql_where=text("wake_state = 'pending'"))

runs = Table(
    "runs",
    metadata,
    Column("run_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("request_id", Text),
    Column("task_id", Text),
    Column("conversation_id", Text),
    Column("initiator_id", Text, nullable=False),
    Column("agent_id", Text, nullable=False),
    Column("config_version", Text),
    Column("execution_scope_ref", Text, nullable=False),
    Column("parent_run_id", Text),
    Column("objective", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("wait_reason", Text),
    # Danh tính của lần chờ human hiện tại: API đối chiếu reply với đúng wait (Spec 004 §2).
    # Wait approval dùng proposal_id/revision làm wait_id/wait_revision; wait input có ID riêng.
    Column("wait_id", Text),
    Column("wait_revision", Integer),
    Column("proposal", JSONB()),
    Column("last_decision", JSONB()),
    Column("output", JSONB()),
    Column("failure", JSONB()),
    _created(),
    _updated(),
    _version(),
    # Spec 051 (migration 0040): run `waiting_human/provider_backoff` được worker chạy tiếp từ thời điểm này.
    Column("resume_after", TIMESTAMP(timezone=True)),
    UniqueConstraint("org_id", "run_id"),
    CheckConstraint(_in("status", RUN_STATUSES), name="status"),
    CheckConstraint(f"wait_reason IS NULL OR {_in('wait_reason', WAIT_REASONS)}", name="wait_reason"),
    CheckConstraint("wait_id IS NULL OR wait_reason IS NOT NULL", name="wait_id_needs_reason"),
    CheckConstraint("wait_revision IS NULL OR wait_revision >= 0", name="wait_revision_non_negative"),
    _same_org_fk(["request_id"], "turn_requests", ["request_id"]),
    _same_org_fk(["task_id"], "tasks", ["task_id"]),
    _same_org_fk(["conversation_id"], "conversations", ["conversation_id"]),
    _same_org_fk(["parent_run_id"], "runs", ["run_id"]),
    _same_org_fk(["initiator_id"], "principals", ["principal_id"]),
    _same_org_fk(["execution_scope_ref"], "execution_scopes", ["scope_ref"]),
)
# Spec 055 §6 (migration 0049): người được hỏi của wait `input` do `ask_member` mở (NULL = chờ requester như trước).
runs.append_column(Column("wait_addressee", Text))

run_config_snapshots = Table(
    "run_config_snapshots", metadata,
    Column("run_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("config_version", Text, nullable=False),
    Column("snapshot", JSONB(), nullable=False),
    _created(),
    _same_org_fk(["run_id"], "runs", ["run_id"]),
)
# Budget lượt model của cả cây run (Spec 015 §2, `CAI_RUN_TREE_MAX_MODEL_STEPS`, migration 0021): một
# dòng theo run gốc, tăng nguyên tử mỗi lượt model của bất kỳ run nào trong cây.
run_tree_budgets = Table(
    "run_tree_budgets", metadata,
    Column("root_run_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("model_steps", Integer, nullable=False, server_default=text("0")),
    _created(),
    _updated(),
    # Spec 036 (migration 0030): token vào/ra của cả cây và thời gian chạy (hợp các khoảng worker chạy graph của một
    # run trong cây; `active_count` khoảng đang mở, `active_since` lúc khoảng hợp hiện tại bắt đầu).
    Column("input_tokens", BigInteger, nullable=False, server_default=text("0")),
    Column("output_tokens", BigInteger, nullable=False, server_default=text("0")),
    Column("active_ms", BigInteger, nullable=False, server_default=text("0")),
    Column("active_since", TIMESTAMP(timezone=True)),
    Column("active_count", Integer, nullable=False, server_default=text("0")),
    # Spec 041 (migration 0033): phần token vào đọc từ prompt cache (đã nằm trong `input_tokens`).
    Column("cached_input_tokens", BigInteger, nullable=False, server_default=text("0")),
    _same_org_fk(["root_run_id"], "runs", ["run_id"]),
)

# Usage của từng run (Spec 036, migration 0030): lượt model, token vào/ra, thời gian worker chạy graph của run. Kết
# quả (succeeded/failed, kết quả một phần và lý do) đọc ở `runs`; báo cáo `npm run usage:report` gộp theo agent/cây.
run_usage = Table(
    "run_usage", metadata,
    Column("run_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("root_run_id", Text, nullable=False),
    Column("agent_id", Text, nullable=False),
    Column("model_steps", Integer, nullable=False, server_default=text("0")),
    Column("input_tokens", BigInteger, nullable=False, server_default=text("0")),
    Column("output_tokens", BigInteger, nullable=False, server_default=text("0")),
    Column("active_ms", BigInteger, nullable=False, server_default=text("0")),
    _created(),
    _updated(),
    # Spec 041 (migration 0033): phần token vào đọc từ prompt cache (đã nằm trong `input_tokens`).
    Column("cached_input_tokens", BigInteger, nullable=False, server_default=text("0")),
    # Spec 051 (migration 0040): số lần thử lại sau lỗi tạm thời của provider và tổng thời gian chờ provider (trong lượt:
    # retry + chờ chỗ bucket TPM; ngoài lượt: run chờ `provider_backoff`). Chi tiết từng lần thử chỉ ở span LangSmith.
    Column("model_retries", Integer, nullable=False, server_default=text("0")),
    Column("provider_wait_ms", BigInteger, nullable=False, server_default=text("0")),
    _same_org_fk(["run_id"], "runs", ["run_id"]),
    _same_org_fk(["root_run_id"], "runs", ["run_id"]),
    Index("ix_run_usage_org_id_root_run_id", "org_id", "root_run_id"),
)
Index("ix_runs_parent", runs.c.parent_run_id)
# Thứ tự tạo cho dashboard quản trị (Spec 013 §2, migration 0020): list theo sequence, không theo created_at.
runs.append_column(_created_seq())
Index("ix_runs_org_id_created_seq", runs.c.org_id, runs.c.created_seq)

assignments = Table(
    "assignments",
    metadata,
    Column("assignment_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("parent_run_id", Text, nullable=False),
    # Child run được tạo lúc dispatch, sau assignment; không đặt FK để ghi assignment trước.
    # Human task không có child run (NULL); kết quả đi qua task của người nhận.
    Column("child_run_id", Text, unique=True),
    Column("delegation_key", Text, nullable=False),
    Column("target_agent_id", Text, nullable=False),
    Column("objective", Text, nullable=False),
    Column("input_refs", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    Column("allowed_scope_ref", Text, nullable=False),
    Column("status", Text, nullable=False, server_default=text("'pending_dispatch'")),
    Column("result", JSONB()),
    _created(),
    _updated(),
    Column("assignee_kind", Text, nullable=False, server_default=text("'agent'")),
    Column("task_id", Text, unique=True),
    _created_seq(),
    UniqueConstraint("org_id", "parent_run_id", "delegation_key"),
    CheckConstraint(_in("status", ASSIGNMENT_STATUSES), name="status"),
    CheckConstraint(_in("assignee_kind", ASSIGNEE_KINDS), name="assignee_kind"),
    _same_org_fk(["parent_run_id"], "runs", ["run_id"]),
    _same_org_fk(["task_id"], "tasks", ["task_id"]),
)
Index("ix_assignments_parent_run_id_created_seq", assignments.c.parent_run_id, assignments.c.created_seq)
# Spec 055 §5 (Q19, migration 0048): việc trước của cùng agent đích trong hội thoại mà việc này tiếp nối; `[]` = việc đầu
# / dữ liệu cũ.
assignments.append_column(Column("reference_assignment_ids", JSONB(), nullable=False,
                                 server_default=text("'[]'::jsonb")))
# Spec 066 §2 (migration 0064): việc đầu của chuỗi việc tiếp nối (`continue_task`) mà việc này thuộc về — web gộp chuỗi
# thành một luồng; NULL = việc không tiếp nối (kể cả liên kết tự điền cũ của Spec 055 Q19).
assignments.append_column(Column("thread_root_id", Text))
Index("ix_assignments_thread_root_id", assignments.c.thread_root_id,
      postgresql_where=text("thread_root_id IS NOT NULL"))

runtime_outcomes = Table(
    "runtime_outcomes",
    metadata,
    Column("activation_id", Text, nullable=False),
    Column("org_id", Text, nullable=False),
    Column("run_id", Text, nullable=False),
    Column("outcome_kind", Text, nullable=False),
    Column("payload_digest", Text, nullable=False),
    Column("receipt_ref", Text),
    _created(),
    UniqueConstraint("org_id", "activation_id"),
    CheckConstraint(_in("outcome_kind", OUTCOME_KINDS), name="outcome_kind"),
    _same_org_fk(["run_id"], "runs", ["run_id"]),
)

# Human reply cho một input wait cụ thể (Spec 003 §5: lưu reply trước khi đánh thức run).
# Unique theo (org, run, wait) nên một wait chỉ được trả lời một lần; worker resume sau.
run_replies = Table(
    "run_replies",
    metadata,
    Column("reply_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("run_id", Text, nullable=False),
    Column("wait_id", Text, nullable=False),
    Column("wait_revision", Integer, nullable=False),
    Column("actor_id", Text, nullable=False),
    Column("message_id", Text, nullable=False),
    # Spec 019 (migration 0022): phân xử có cấu trúc cho wait phân xử tranh luận
    # (`{choice, participant_id}`); NULL với reply thường. Là dữ liệu cho moderator, không phải chỉ dẫn.
    Column("judgment", JSONB()),
    _created(),
    UniqueConstraint("org_id", "run_id", "wait_id", "wait_revision"),
    CheckConstraint("wait_revision >= 0", name="wait_revision_non_negative"),
    _same_org_fk(["run_id"], "runs", ["run_id"]),
    _same_org_fk(["message_id"], "messages", ["message_id"]),
    _same_org_fk(["actor_id"], "principals", ["principal_id"]),
)
# Spec 086 (migration 0072): lựa chọn trên thẻ trắc nghiệm (`[{question_index, selected, other_text}]`, đã kiểm theo câu
# đã hỏi); NULL với reply bằng chữ. Chữ của tin trả lời do server dựng từ đây.
run_replies.append_column(Column("choice_answers", JSONB()))

# Tranh luận có điều phối (Spec 019, migration 0022): một dòng theo run moderator + lập luận bất biến
# theo (vòng, participant) để hiển thị và audit. Trạng thái nguồn nằm ở checkpoint của run; bảng này là
# bản đọc bền do orchestrator ghi sau mỗi lượt.
DEBATE_STATUSES = ("running", "awaiting_judgment", "concluded")
run_debates = Table(
    "run_debates", metadata,
    Column("run_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("moderator_id", Text, nullable=False),
    Column("question", Text, nullable=False),
    # `interaction` đã pin: participants, max_rounds, stop, judge.
    Column("config", JSONB(), nullable=False),
    Column("status", Text, nullable=False),
    Column("end_reason", Text),
    Column("rounds_completed", Integer, nullable=False, server_default=text("0")),
    Column("assessments", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    Column("summary", JSONB()),
    Column("judgments", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    _created(),
    _updated(),
    CheckConstraint(_in("status", DEBATE_STATUSES), name="status"),
    _same_org_fk(["run_id"], "runs", ["run_id"]),
)
run_debate_arguments = Table(
    "run_debate_arguments", metadata,
    Column("run_id", Text, primary_key=True),
    Column("round", Integer, primary_key=True),
    Column("participant_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("child_run_id", Text),
    Column("status", Text, nullable=False),
    Column("argument", Text, nullable=False),
    # [{source_id, label}] đã lọc về ID trả về trong cây của participant.
    Column("citations", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    Column("failure_code", Text),
    _created(),
    CheckConstraint("round >= 1", name="round_positive"),
    CheckConstraint(_in("status", ("succeeded", "failed")), name="status"),
    _same_org_fk(["run_id"], "runs", ["run_id"]),
)

# Spec 042: kế hoạch của run (plan & execute). Một dòng theo run lập kế hoạch; `plan` = PlanState của graph (bản đã
# duyệt, bản đang chờ, lần giao việc của từng bước). Orchestrator ghi sau mỗi lượt graph; trạng thái từng bước suy ra lúc
# đọc từ lần giao việc + assignment/run con.
PLAN_STATUSES = ("proposed", "revising", "approved", "rejected", "not_approved")
run_plans = Table(
    "run_plans", metadata,
    Column("run_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("agent_id", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("plan", JSONB(), nullable=False),
    _created(),
    _updated(),
    # Spec 054 (migration 0044): tăng mỗi lần kế hoạch đổi; `aggregate_version` của event `run.plan_updated`.
    Column("version", Integer, nullable=False, server_default=text("1")),
    CheckConstraint(_in("status", PLAN_STATUSES), name="status"),
    _same_org_fk(["run_id"], "runs", ["run_id"]),
)

proposals = Table(
    "proposals",
    metadata,
    Column("proposal_id", Text, primary_key=True),
    Column("revision", Integer, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("run_id", Text, nullable=False),
    Column("action", Text, nullable=False),
    Column("recipient_ref", Text, nullable=False),
    Column("approver_ref", Text, nullable=False),
    # Payload immutable của revision này; gate recompute digest từ đây (Spec 005 §4).
    Column("payload_ref", Text, nullable=False, unique=True),
    Column("payload", JSONB(), nullable=False),
    Column("content_digest", Text, nullable=False),
    # Ứng viên người nhận platform giải từ role lúc đề xuất (Spec 009 §4); ngoài digest, chỉ để hiển thị.
    Column("recipient_candidates", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    # Bản xem trước (dry-run) của effect `kind: tool` lúc đề xuất (Spec 032 §3, migration 0028); ngoài digest,
    # dữ liệu server trả (không tin cậy), chỉ để hiển thị trên thẻ duyệt.
    Column("preview", JSONB()),
    Column("status", Text, nullable=False, server_default=text("'pending'")),
    Column("expires_at", TIMESTAMP(timezone=True), nullable=False),
    _created(),
    _version(),
    UniqueConstraint("org_id", "proposal_id", "revision"),
    CheckConstraint("revision >= 1", name="revision_positive"),
    CheckConstraint(_in("status", PROPOSAL_STATUSES), name="status"),
    _same_org_fk(["run_id"], "runs", ["run_id"]),
)
# Thứ tự tạo của từng revision cho dashboard quản trị (Spec 013 §2, migration 0020).
proposals.append_column(_created_seq())
# Spec 054 slice 3 (migration 0045): kết luận của bộ duyệt tự động cho revision này (`verdict`, `reason`, `model`); NULL =
# không qua bộ duyệt. Ngoài digest, chỉ để hiển thị/đối soát.
proposals.append_column(Column("auto_review", JSONB()))
# Spec 175 §3.5 (migration 0101): chế độ tài khoản của effect `kind: tool` lúc đề xuất; ngoài digest. Lúc thực thi chế độ
# hiệu lực khác → effect `failed` `account_mode_changed`. NULL = không có tài khoản hoặc proposal cũ (không kiểm).
proposals.append_column(Column("account_mode", Text))
Index("ix_proposals_org_id_created_seq", proposals.c.org_id, proposals.c.created_seq)

# Append-only: migration thêm trigger chặn UPDATE/DELETE.
decisions = Table(
    "decisions",
    metadata,
    Column("decision_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("proposal_id", Text, nullable=False),
    Column("revision", Integer, nullable=False),
    Column("actor_id", Text, nullable=False),
    Column("choice", Text, nullable=False),
    Column("comment", Text),
    _created(),
    _created_seq(),
    # Spec 042: nội dung người duyệt gửi kèm quyết định — kế hoạch đã sửa khi duyệt `plan.approval`; NULL = không có.
    Column("payload", JSONB()),
    CheckConstraint(_in("choice", DECISION_CHOICES), name="choice"),
    CheckConstraint("choice <> 'revise' OR (comment IS NOT NULL AND comment <> '')", name="revise_has_comment"),
    _same_org_fk(["proposal_id", "revision"], "proposals", ["proposal_id", "revision"]),
)
# Spec 054 slice 3 (migration 0045): decision do bộ duyệt tự động ghi thay requester này (`actor_id` là bộ duyệt); NULL =
# con người tự quyết.
decisions.append_column(Column("on_behalf_of", Text))

effects = Table(
    "effects",
    metadata,
    Column("effect_key", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    # Tên cột giữ nguyên (S6); code/API gọi là effect_id.
    Column("handoff_id", Text, unique=True),
    # effect_type trong catalog của Template; 0013, row cũ backfill từ proposal.
    Column("effect_type", Text),
    Column("proposal_id", Text),
    Column("proposal_revision", Integer),
    Column("requester_id", Text, nullable=False),
    Column("run_id", Text, nullable=False),
    Column("payload_digest", Text, nullable=False),
    Column("status", Text, nullable=False, server_default=text("'pending'")),
    Column("failure_code", Text),
    _created(),
    _updated(),
    _version(),
    UniqueConstraint("org_id", "effect_key"),
    CheckConstraint(_in("status", EFFECT_STATUSES), name="status"),
    _same_org_fk(["run_id"], "runs", ["run_id"]),
    _same_org_fk(["proposal_id", "proposal_revision"], "proposals", ["proposal_id", "revision"]),
)

receipts = Table(
    "receipts",
    metadata,
    Column("effect_key", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("proposal_id", Text),
    Column("proposal_revision", Integer),
    # Effect task: task + notification; effect tool (Spec 022, 0023): tool, call_id, status + digest kết quả.
    Column("task_id", Text),
    Column("notification_id", Text),
    Column("tool_id", Text),
    Column("call_id", Text),
    Column("result_status", Text),
    Column("result_digest", Text),
    Column("committed_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint(
        "(task_id IS NOT NULL AND notification_id IS NOT NULL) OR (tool_id IS NOT NULL AND call_id IS NOT NULL"
        " AND result_status IS NOT NULL AND result_digest IS NOT NULL)", name="target"),
    _same_org_fk(["effect_key"], "effects", ["effect_key"]),
    _same_org_fk(["task_id"], "tasks", ["task_id"]),
)

notifications = Table(
    "notifications",
    metadata,
    Column("notification_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("recipient_id", Text, nullable=False),
    Column("sequence", BigInteger, nullable=False),
    Column("kind", Text, nullable=False),
    Column("target_ref", Text, nullable=False),
    Column("summary", Text, nullable=False),
    Column("source_effect_key", Text),
    Column("read_at", TIMESTAMP(timezone=True)),
    _created(),
    # Spec 168 §6: agent gây ra thông báo (null = không do agent, hoặc thông báo trước 0095); công tắc theo agent dùng nó.
    Column("source_agent_id", Text),
    UniqueConstraint("org_id", "recipient_id", "sequence"),
    UniqueConstraint("org_id", "source_effect_key", "recipient_id"),
)
# Spec 168 §3: điều phối kênh ngoài app quét thông báo chưa đọc mới tạo.
Index("ix_notifications_unread_created_at", notifications.c.created_at, postgresql_where=text("read_at IS NULL"))

routines = Table(
    "routines",
    metadata,
    Column("routine_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("creator_id", Text, nullable=False),
    Column("agent_id", Text, nullable=False),
    Column("task_content", Text, nullable=False),
    # Daily HH:MM; timezone IANA, demo dùng Asia/Ho_Chi_Minh.
    Column("schedule", Text, nullable=False),
    Column("timezone", Text, nullable=False),
    Column("enabled", Boolean, nullable=False, server_default=text("true")),
    Column("conversation_id", Text),
    Column("next_scheduled_at", TIMESTAMP(timezone=True)),
    _created(),
    _updated(),
    _version(),
    UniqueConstraint("org_id", "routine_id"),
    _same_org_fk(["conversation_id"], "conversations", ["conversation_id"]),
)
# Spec 063 §3 (C4, migration 0061): ngày chạy trong tuần (ISO 1 = thứ Hai … 7 = Chủ nhật); NULL/rỗng = mọi ngày. `deleted_at`:
# routine đã xóa (tool `routine_delete`) — ẩn khỏi danh sách, không chạy; lịch sử occurrence giữ nguyên.
routines.append_column(Column("weekdays", ARRAY(SmallInteger)))
routines.append_column(Column("deleted_at", TIMESTAMP(timezone=True)))
# Spec 165 (migration 0087): dạng lịch (`domain.routine_schedule`), lúc thành Đã xong, webhook (chỉ SHA-256 + 4 ký tự cuối
# của khóa).
for _column in (
    Column("frequency", Text, nullable=False, server_default=text("'daily'")),
    Column("every_hours", SmallInteger),
    Column("until_time", Text),
    Column("month_day", SmallInteger),
    Column("run_on", Date),
    Column("ends_on", Date),
    Column("completed_at", TIMESTAMP(timezone=True)),
    Column("webhook_token_hash", Text),
    Column("webhook_token_hint", Text),
    Column("webhook_created_at", TIMESTAMP(timezone=True)),
):
    routines.append_column(_column)
for _check, _name in (
    (_in("frequency", ("daily", "hourly", "monthly", "once")), "frequency"),
    (("(frequency = 'hourly') = (every_hours IS NOT NULL) AND (every_hours IS NULL OR every_hours BETWEEN 1 AND 12) "
      "AND (until_time IS NULL OR frequency = 'hourly')"), "hourly_fields"),
    ("(frequency = 'monthly') = (month_day IS NOT NULL) AND (month_day IS NULL OR month_day BETWEEN 1 AND 31)",
     "monthly_fields"),
    ("(frequency = 'once') = (run_on IS NOT NULL) AND (ends_on IS NULL OR frequency <> 'once')", "once_fields"),
    (("(webhook_token_hash IS NULL) = (webhook_token_hint IS NULL) "
      "AND (webhook_token_hash IS NULL) = (webhook_created_at IS NULL)"), "webhook"),
):
    routines.append_constraint(CheckConstraint(_check, name=_name))

routine_occurrences = Table(
    "routine_occurrences",
    metadata,
    Column("occurrence_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("routine_id", Text, nullable=False),
    Column("scheduled_at", TIMESTAMP(timezone=True)),
    Column("trigger_kind", Text, nullable=False, server_default=text("'scheduled'")),
    Column("routine_version", Integer, nullable=False, server_default=text("0")),
    Column("status", Text, nullable=False),
    Column("request_id", Text),
    _created(),
    _created_seq(),
    UniqueConstraint("org_id", "routine_id", "scheduled_at"),
    # Spec 165 §3: `webhook` như `manual` (không có giờ lịch).
    CheckConstraint(_in("trigger_kind", ("scheduled", "manual", "webhook")), name="trigger_kind"),
    CheckConstraint("(trigger_kind = 'scheduled' AND scheduled_at IS NOT NULL) OR (trigger_kind IN ('manual', 'webhook') AND scheduled_at IS NULL)", name="trigger_time"),
    CheckConstraint(_in("status", ("submitted", "skipped", "failed")), name="status"),
    _same_org_fk(["routine_id"], "routines", ["routine_id"]),
)
Index("ix_routine_occurrences_org_id_routine_id_created_seq", routine_occurrences.c.org_id,
      routine_occurrences.c.routine_id, routine_occurrences.c.created_seq)
# Spec 166 (0091): routine đã mở một request.
Index("ix_routine_occurrences_org_id_request_id", routine_occurrences.c.org_id, routine_occurrences.c.request_id,
      postgresql_where=text("request_id IS NOT NULL"))

# Outbox cùng transaction với business mutation (Spec 003 §5). delivery_seq do dispatcher gán
# SAU khi event đã commit, nên thứ tự replay không bị lệch bởi transaction commit đảo thứ tự.
outbox_events = Table(
    "outbox_events",
    metadata,
    Column("event_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("aggregate_type", Text, nullable=False),
    Column("aggregate_id", Text, nullable=False),
    Column("aggregate_version", BigInteger),
    Column("event_type", Text, nullable=False),
    Column("schema_version", Text, nullable=False),
    Column("payload", JSONB(), nullable=False),
    Column("audience", JSONB(), nullable=False),
    Column("correlation_id", Text, nullable=False),
    Column("causation_id", Text),
    Column("delivery_seq", BigInteger, unique=True),
    Column("dispatched_at", TIMESTAMP(timezone=True)),
    _created(),
    _created_seq(),
)
Index("ix_outbox_events_undispatched", outbox_events.c.created_seq, postgresql_where=text("delivery_seq IS NULL"))


# Audit metadata append-only qua service; không có endpoint update/delete.
audit_events = Table(
    "audit_events", metadata,
    Column("event_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("actor_id", Text, nullable=False),
    Column("agent_id", Text),
    Column("run_id", Text),
    Column("event", Text, nullable=False),
    Column("resource_type", Text, nullable=False),
    Column("resource_id", Text, nullable=False),
    Column("decision", Text, nullable=False),
    Column("decision_id", Text),
    Column("policy_version", Text),
    Column("reason_code", Text),
    Column("payload_digest", Text),
    # Audit `tool_call` (Spec 012 §4.8, migration 0019): lần gọi, connector, origin server, thời lượng.
    Column("call_id", Text),
    Column("connector", Text),
    Column("target_origin", Text),
    Column("duration_ms", Integer),
    # Spec 032 (migration 0028): subject (principal id) khi binding `account: user` — chủ thể token phía server.
    Column("subject_id", Text),
    # Spec 175 §3 (migration 0101): chế độ tài khoản của lời gọi tool (`personal` | `shared`); NULL = không có tài khoản.
    Column("account_mode", Text),
    _created(),
    # Thứ tự ghi cho tìm kiếm audit của dashboard quản trị (Spec 013 §2, migration 0020).
    _created_seq(),
    Index("ix_audit_events_org_run", "org_id", "run_id"),
    Index("ix_audit_events_org_id_created_seq", "org_id", "created_seq"),
)


class PgVector(UserDefinedType):
    """Cột pgvector; dimension ghim theo pin embedding trong configs/models.json (ADR 005).

    Do dimension đổi là phải reindex toàn bộ corpus, migration phải sửa kèm
    (hiện 1536 theo đề xuất T06 — ADR 008 §6, chờ Project Lead chốt).
    """

    cache_ok = True

    def __init__(self, dimension: int = 1536) -> None:
        self.dimension = dimension
        super().__init__()

    def get_col_spec(self, **_: object) -> str:
        return f"vector({self.dimension})"


# Registry corpus theo org + Template version (Spec 009 §7, migration 0014): nguồn, chiến lược,
# mô tả, cap. Seed và config editor ghi cùng version Template; `source` là binding connector.
CORPUS_STRATEGIES = ("full_context", "indexed", "outline")  # outline: Spec 053, migration 0039
corpora = Table(
    "corpora", metadata,
    Column("org_id", Text, primary_key=True),
    Column("template_version", Integer, primary_key=True),
    Column("corpus_id", Text, primary_key=True),
    Column("source", JSONB(), nullable=False),
    Column("strategy", Text, nullable=False),
    Column("description", Text, nullable=False),
    Column("max_tokens", Integer),
    Column("top_k", Integer),
    Column("min_similarity", Double),
    _created(),
    CheckConstraint(_in("strategy", CORPUS_STRATEGIES), name="strategy"),
    ForeignKeyConstraint(["org_id", "template_version"], ["template_versions.org_id", "template_versions.version"]),
)

# Chunk của corpus `indexed` theo (org_id, corpus_id), kèm vector và provenance (ADR 010 §7).
# Ghi qua `knowledge.ingest` (raw SQL với cast(:v as vector)); generation cũ bị thay trọn vẹn
# trong một transaction, ingest lỗi giữ nguyên generation hiện hành (Spec 006 §4).
# `search_vector` (migration 0036, ADR 010 sửa đổi 01/10/2026): tsvector `simple` + `unaccent` (hàm IMMUTABLE
# `cai_search_text`) của tiêu đề/đường dẫn heading (A) và nội dung (B), cột generated nên ingest không phải ghi.
KNOWLEDGE_SEARCH_VECTOR_SQL = (
    "setweight(to_tsvector('simple'::regconfig, cai_search_text(passage_locator)), 'A') || "
    "setweight(to_tsvector('simple'::regconfig, cai_search_text(content)), 'B')"
)
knowledge_chunks = Table(
    "knowledge_chunks", metadata,
    Column("org_id", Text, primary_key=True),
    Column("corpus_id", Text, primary_key=True),
    Column("chunk_id", Text, primary_key=True),
    Column("document_id", Text, nullable=False),
    Column("source_version", Text, nullable=False),
    Column("passage_locator", Text, nullable=False),
    Column("content", Text, nullable=False),
    Column("content_hash", Text, nullable=False),
    Column("source_ref_json", JSONB(), nullable=False),
    Column("embedding", PgVector(1536), nullable=False),
    Column("embedding_config_version", Text, nullable=False),
    Column("index_generation", Text, nullable=False),
    Column("ingested_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    Column("search_vector", TSVECTOR, Computed(KNOWLEDGE_SEARCH_VECTOR_SQL, persisted=True)),
    Index("ix_knowledge_chunks_org_id_corpus_id_index_generation", "org_id", "corpus_id", "index_generation"),
    Index("ix_knowledge_chunks_search_vector", "search_vector", postgresql_using="gin"),
)

knowledge_index_current = Table(
    "knowledge_index_current", metadata,
    Column("org_id", Text, primary_key=True),
    Column("corpus_id", Text, primary_key=True),
    Column("index_generation", Text, nullable=False),
    Column("embedding_config_version", Text, nullable=False),
    Column("dimension", Integer, nullable=False),
    Column("updated_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
)

# Corpus nguồn Drive qua kết nối Google của org (Spec 032 §1, migration 0028): snapshot bất biến (run ghim
# `snapshot_id`) + trạng thái nạp theo (org, corpus): `pending` = chưa có snapshot dùng được, `ready` = con trỏ.
corpus_snapshots = Table(
    "corpus_snapshots", metadata,
    Column("org_id", Text, primary_key=True),
    Column("corpus_id", Text, primary_key=True),
    Column("snapshot_id", Text, primary_key=True),
    # Tham số nguồn của corpus (như trong Template) lúc nạp; nguồn đổi thì snapshot cũ không còn là bản hiện hành.
    Column("source", JSONB(), nullable=False),
    Column("content_hash", Text, nullable=False),
    # [{document_id, title, text, version, name, mime_type, source_id, link}]
    Column("documents", JSONB(), nullable=False),
    # File trong thư mục không nạp được (loại không hỗ trợ, lỗi đọc): [{file_id, name, mime_type, reason}]
    Column("skipped", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    Column("created_by", Text, nullable=False),
    _created(),
)

CORPUS_STATUSES = ("pending", "ready")
corpus_states = Table(
    "corpus_states", metadata,
    Column("org_id", Text, primary_key=True),
    Column("corpus_id", Text, primary_key=True),
    Column("status", Text, nullable=False, server_default=text("'pending'")),
    Column("snapshot_id", Text),
    Column("last_error_code", Text),
    Column("last_error_message", Text),
    Column("last_attempt_at", TIMESTAMP(timezone=True)),
    Column("refreshed_at", TIMESTAMP(timezone=True)),
    _version(),
    _created(),
    CheckConstraint(_in("status", CORPUS_STATUSES), name="status"),
    CheckConstraint("(status = 'ready') = (snapshot_id IS NOT NULL)", name="snapshot"),
    ForeignKeyConstraint(["org_id", "corpus_id", "snapshot_id"],
                         ["corpus_snapshots.org_id", "corpus_snapshots.corpus_id", "corpus_snapshots.snapshot_id"]),
)

# Liên kết định danh ngoài của principal (ADR 012, Spec 027, migration 0027). Unique (channel,
# external_id) toàn cục: một tài khoản Telegram chỉ liên kết được một account = một org (D9).
CHANNELS = ("telegram",)
channel_identities = Table(
    "channel_identities", metadata,
    Column("channel", Text, primary_key=True),
    Column("external_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("principal_id", Text, nullable=False),
    Column("display_name", Text, nullable=False, server_default=text("''")),
    _created(),
    CheckConstraint(_in("channel", CHANNELS), name="channel"),
    UniqueConstraint("org_id", "principal_id", "channel"),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
)
Index("ix_channel_identities_org_id_principal_id", channel_identities.c.org_id, channel_identities.c.principal_id)

# Code liên kết một lần (ADR 012 D3, Spec 027): chỉ lưu hash, TTL ngắn, tiêu thụ đúng một lần.
identity_link_codes = Table(
    "identity_link_codes", metadata,
    Column("code_hash", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("principal_id", Text, nullable=False),
    Column("expires_at", TIMESTAMP(timezone=True), nullable=False),
    Column("consumed_at", TIMESTAMP(timezone=True)),
    _created(),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
)

# --- Sandbox chạy code (Spec 024, migration 0024) ---

# Nguồn của file: kết quả tool `result: file`, file code sinh ra trong sandbox, `attachment` = bản chép file người dùng
# đính kèm hội thoại được đưa cho run (Spec 026; `origin_source_id = file:<file_id>`, `call_id = file_id`).
# Spec 052: `meta` = `<tên>.meta.json` cạnh file kết quả tool (tool, args, meta, source_id); `reused` = dòng trỏ tới file
# gốc (`reused_from`) khi kết quả tool đọc được tái dùng trong cùng request. Hai loại này không tính vào trần số file.
RUN_FILE_ORIGINS = ("tool_call", "sandbox", "attachment", "meta", "reused")
# `active`: container đang dùng của run; `retired`: bị thay (hết hạn, quyền đổi), chờ dọn; `deleted`: đã xóa trên
# provider (hoặc không còn).
SANDBOX_CONTAINER_STATUSES = ("active", "retired", "deleted")

# File của cây run: thuộc run gốc (`root_run_id`), `run_id` là run tạo ra file. Nội dung nằm trong kho blob của platform
# (Spec 064, khóa (org_id, digest), `persistence.blobs`), không vào context model. `remote_file_id`: bản đã upload lên provider sandbox; job dọn xóa
# bản đó (`remote_deleted_at`) sau khi cây run kết thúc + `CAI_SANDBOX_FILE_RETENTION_HOURS`.
run_files = Table(
    "run_files", metadata,
    Column("file_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("root_run_id", Text, nullable=False),
    Column("run_id", Text, nullable=False),
    Column("agent_id", Text, nullable=False),
    Column("origin", Text, nullable=False),
    # Nguồn cite được đã tạo ra file (`mcp:<tool_id>:<call_id>`, `sandbox:<call_id>`); quyền đọc file = `source.read`
    # hiện hành trên nguồn này.
    Column("origin_source_id", Text, nullable=False),
    Column("tool_id", Text, nullable=False),
    Column("call_id", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("mime_type", Text, nullable=False),
    Column("size_bytes", BigInteger, nullable=False),
    Column("digest", Text, nullable=False),
    Column("row_count", Integer),
    Column("columns", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    # Chỉ dòng cũ (trước migration 0059, chưa chạy `storage:migrate-blobs`) còn byte ở đây; ghi mới để NULL (Spec 064).
    # Dòng `reused` đọc nội dung từ file gốc `reused_from` (Spec 052).
    Column("content", LargeBinary),
    Column("remote_file_id", Text),
    # File do sandbox sinh ra: id của file trong container (không tải lại lần hai).
    Column("container_file_id", Text),
    Column("uploaded_at", TIMESTAMP(timezone=True)),
    Column("remote_deleted_at", TIMESTAMP(timezone=True)),
    _created(),
    CheckConstraint(_in("origin", RUN_FILE_ORIGINS), name="origin"),
    CheckConstraint("size_bytes >= 0", name="size_non_negative"),
    _same_org_fk(["run_id"], "runs", ["run_id"]),
    _same_org_fk(["root_run_id"], "runs", ["run_id"]),
    Index("ix_run_files_root_run_id", "root_run_id"),
    Index("ix_run_files_run_id", "run_id"),
    # Spec 064 (migration 0059): GC blob mồ côi, `storage:migrate-blobs`.
    Index("ix_run_files_org_id_digest", "org_id", "digest"),
)
# Spec 052 (migration 0042): lời gọi đã sinh ra file — args đã chuẩn hóa và `meta` (structuredContent đã cắt theo
# `FILE_META_MAX_CHARS`); `reused_from` = file gốc của dòng `reused`.
run_files.append_column(Column("args", JSONB()))
run_files.append_column(Column("meta", JSONB()))
run_files.append_column(Column("reused_from", Text))

# Container của provider cho một run dùng sandbox (một container mỗi run trong cây, xem Spec 024 §3 trong
# docs/implementation/platform-core.md). `attached`: `file_id` của run → id file trên provider đã gắn.
sandbox_containers = Table(
    "sandbox_containers", metadata,
    Column("container_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("root_run_id", Text, nullable=False),
    Column("run_id", Text, nullable=False),
    Column("backend", Text, nullable=False),
    Column("attached", JSONB(), nullable=False, server_default=text("'{}'::jsonb")),
    Column("status", Text, nullable=False),
    Column("deleted_at", TIMESTAMP(timezone=True)),
    _created(),
    _updated(),
    CheckConstraint(_in("status", SANDBOX_CONTAINER_STATUSES), name="status"),
    _same_org_fk(["run_id"], "runs", ["run_id"]),
    _same_org_fk(["root_run_id"], "runs", ["run_id"]),
    Index("ix_sandbox_containers_run_id", "run_id"),
    Index("ix_sandbox_containers_root_run_id", "root_run_id"),
)

# Một lần chạy code (`code_interpreter_call`): code đầy đủ, output, file đã gắn (id + digest), file sinh ra, thời
# lượng lượt model. Ghi cùng transaction với audit `sandbox.exec`; nguồn `sandbox:<call_id>` đọc lại từ đây.
sandbox_executions = Table(
    "sandbox_executions", metadata,
    Column("call_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("root_run_id", Text, nullable=False),
    Column("run_id", Text, nullable=False),
    Column("agent_id", Text, nullable=False),
    Column("container_id", Text, nullable=False),
    Column("backend", Text, nullable=False),
    Column("code", Text, nullable=False),
    Column("outputs", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    Column("files", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    Column("produced_files", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    Column("status", Text, nullable=False),
    Column("duration_ms", Integer, nullable=False),
    Column("content_hash", Text, nullable=False),
    _created(),
    _created_seq(),
    _same_org_fk(["run_id"], "runs", ["run_id"]),
    _same_org_fk(["root_run_id"], "runs", ["run_id"]),
    Index("ix_sandbox_executions_org_id_run_id", "org_id", "run_id"),
)

# Dòng hoạt động của run (Spec 025, migration 0025): mỗi dòng là một bước của một run trong cây — lượt model
# (`model_step`, kèm tóm tắt suy nghĩ của lượt nếu có), lời gọi tool (`tool_call`, args rút gọn, không có kết quả),
# lần chạy code (`sandbox_exec`), việc giao cho agent con (`delegation`). `step_id` tất định theo run + loại + khóa
# bước nên lượt worker chạy lại một node ghi đè đúng dòng đó. `version` tăng mỗi lần đổi (event outbox mang version).
# Tóm tắt suy nghĩ chỉ để người đọc run xem: không vào context model, không là nguồn/evidence.
RUN_STEP_KINDS = ("model_step", "tool_call", "sandbox_exec", "delegation")
RUN_STEP_STATUSES = ("running", "ok", "warning", "error", "denied", "waiting")
run_steps = Table(
    "run_steps", metadata,
    Column("step_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("root_run_id", Text, nullable=False),
    Column("run_id", Text, nullable=False),
    Column("agent_id", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("step_no", Integer),
    Column("status", Text, nullable=False),
    Column("outcome_kind", Text),
    Column("detail", JSONB(), nullable=False, server_default=text("'{}'::jsonb")),
    Column("reasoning_summary", Text),
    Column("started_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    Column("finished_at", TIMESTAMP(timezone=True)),
    Column("duration_ms", Integer),
    Column("version", Integer, nullable=False, server_default=text("1")),
    _created(),
    _updated(),
    _created_seq(),
    CheckConstraint(_in("kind", RUN_STEP_KINDS), name="kind"),
    CheckConstraint(_in("status", RUN_STEP_STATUSES), name="status"),
    CheckConstraint("duration_ms IS NULL OR duration_ms >= 0", name="duration_non_negative"),
    _same_org_fk(["run_id"], "runs", ["run_id"]),
    _same_org_fk(["root_run_id"], "runs", ["run_id"]),
    Index("ix_run_steps_root_run_id_created_seq", "root_run_id", "created_seq"),
)


# --- File tải lên hội thoại (Spec 026, migration 0026) ---

# `file` (migration 0057): file agent lưu không thuộc loại tải lên được (ví dụ `.docx` do code sinh ra).
CONVERSATION_FILE_KINDS = ("table", "text", "image", "file")
# Migration 0057 (Spec 031 §1): `user` = người tải lên (Spec 026); `agent` = agent chủ động lưu (`conversation_files`).
CONVERSATION_FILE_ORIGINS = ("user", "agent")

# File của một hội thoại: người dùng tải lên hoặc agent chủ động lưu. Thuộc hội thoại (dùng lại được trong chính hội
# thoại đó, không sang hội thoại khác), giữ lâu dài; xóa mềm (`deleted_at`, `deleted_by`). Nội dung nằm trong kho blob
# (Spec 064, khóa (org_id, sha256), `persistence.conversation_files.ConversationFileContent`); `content` chỉ còn byte của
# dòng cũ (trước migration 0059, chưa chạy `storage:migrate-blobs`).
# `table_meta`: số dòng/cột, tên cột, sheet và vài dòng đầu của bảng (CSV, XLSX). File agent (`origin = agent`): người
# tải lên (`uploader_ref`) là requester của run đã lưu; `agent_id`, `source_run_id`, `sources` (nguồn run đã dùng) ghi
# gốc. Ai dùng được: membership hội thoại; file agent còn theo câu trả lời của `source_run_id` đã chia sẻ chưa (Q20).
conversation_files = Table(
    "conversation_files", metadata,
    Column("file_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("conversation_id", Text, nullable=False),
    Column("uploader_ref", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("mime_type", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("size_bytes", BigInteger, nullable=False),
    Column("sha256", Text, nullable=False),
    Column("content", LargeBinary),
    Column("table_meta", JSONB()),
    _created(),
    Column("deleted_at", TIMESTAMP(timezone=True)),
    Column("deleted_by", Text),
    _created_seq(),
    Column("origin", Text, nullable=False, server_default=text("'user'")),
    Column("agent_id", Text),
    Column("source_run_id", Text),
    Column("sources", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    # Spec 169 (migration 0080): blob chữ rút từ PDF/DOCX + {format, pages, chars, truncated}.
    Column("text_sha256", Text),
    Column("text_meta", JSONB()),
    UniqueConstraint("org_id", "file_id"),
    CheckConstraint(_in("kind", CONVERSATION_FILE_KINDS), name="kind"),
    CheckConstraint("text_sha256 IS NULL OR text_sha256 ~ '^[0-9a-f]{64}$'", name="text_sha256"),
    CheckConstraint(_in("origin", CONVERSATION_FILE_ORIGINS), name="origin"),
    CheckConstraint("size_bytes >= 0", name="size_non_negative"),
    _same_org_fk(["conversation_id"], "conversations", ["conversation_id"]),
    Index("ix_conversation_files_org_id_conversation_id_created_seq", "org_id", "conversation_id", "created_seq"),
    Index("ix_conversation_files_org_id_sha256", "org_id", "sha256"),
)

# Thiết lập model của org (Spec 033, migration 0029): append-only, revision lớn nhất là hiện hành. Cột NULL = không ghi
# đè: env (CAI_MODEL_MAX_OUTPUT_TOKENS, CAI_RUN_MAX_MODEL_STEPS, CAI_RUN_TREE_MAX_MODEL_STEPS, CAI_REASONING_SUMMARY) hoặc
# model của từng agent. Run mới pin giá trị hiệu lực vào snapshot.
# Spec 121 (migration 0081): khóa API riêng của org gốc (BYOK) cho một provider model. Space dùng khóa của org gốc. Khóa
# mã hóa phong bì (`governance/crypto.py`, ngữ cảnh {cai:org, cai:purpose=provider-key:<provider>}); không lưu bản rõ.
# `key_last4` để hiển thị, `key_fingerprint` (12 ký tự hex đầu của SHA-256 khóa) làm id của mạch và bucket TPM.
# `status` = `invalid` khi provider từ chối khóa lúc chạy (admin thấy ở Cài đặt; worker không dùng khóa đó nữa).
org_provider_keys = Table(
    "org_provider_keys", metadata,
    Column("org_id", Text, primary_key=True),
    Column("provider", Text, primary_key=True),
    Column("ciphertext", LargeBinary, nullable=False),
    Column("wrapped_key", LargeBinary, nullable=False),
    Column("kms_key_id", Text, nullable=False),
    Column("key_last4", Text, nullable=False),
    Column("key_fingerprint", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("validated_at", TIMESTAMP(timezone=True), nullable=False),
    Column("last_error", Text),
    Column("updated_by", Text, nullable=False),
    _created(),
    _updated(),
    CheckConstraint(_in("provider", ("openai", "anthropic")), name="provider"),
    CheckConstraint(_in("status", ("active", "invalid")), name="status"),
    ForeignKeyConstraint(["org_id"], ["orgs.org_id"], ondelete="CASCADE"),
)


org_model_settings = Table(
    "org_model_settings", metadata,
    Column("org_id", Text, primary_key=True),
    Column("revision", Integer, primary_key=True),
    Column("max_output_tokens", Integer),
    Column("model_ref", Text),
    Column("max_model_steps", Integer),
    Column("tree_max_model_steps", Integer),
    Column("reasoning_summary", Text),
    Column("actor_id", Text, nullable=False),
    Column("idempotency_key", Text, nullable=False),
    Column("request_digest", Text, nullable=False),
    _created(),
    # Spec 036 (migration 0030): budget token của một run / cả cây và thời gian chạy của cây; NULL = env.
    Column("max_tokens", Integer),
    Column("tree_max_tokens", Integer),
    Column("tree_max_seconds", Integer),
    # Spec 054 §1 (migration 0044): admin org tắt chế độ duyệt `auto` cho cả org (request mới chạy `plan_first`).
    Column("auto_mode_disabled", Boolean, nullable=False, server_default=text("false")),
    UniqueConstraint("org_id", "actor_id", "idempotency_key"),
    CheckConstraint("max_tokens IS NULL OR max_tokens > 0", name="max_tokens_positive"),
    CheckConstraint("tree_max_tokens IS NULL OR tree_max_tokens > 0", name="tree_max_tokens_positive"),
    CheckConstraint("tree_max_seconds IS NULL OR tree_max_seconds > 0", name="tree_max_seconds_positive"),
    CheckConstraint("revision >= 1", name="revision_positive"),
    CheckConstraint("max_output_tokens IS NULL OR max_output_tokens > 0", name="max_output_tokens_positive"),
    CheckConstraint("max_model_steps IS NULL OR max_model_steps > 0", name="max_model_steps_positive"),
    CheckConstraint("tree_max_model_steps IS NULL OR tree_max_model_steps > 0", name="tree_max_model_steps_positive"),
    CheckConstraint("reasoning_summary IS NULL OR " + _in("reasoning_summary", ("off", "auto", "detailed")),
                    name="reasoning_summary"),
)

# --- Agent ghim của người dùng (Spec 040, migration 0032) ---

# Tối đa 5 agent / người; `position` 0..4 là thứ tự hiển thị. Lưu đè cả danh sách, không lịch sử.
agent_pins = Table(
    "agent_pins", metadata,
    Column("org_id", Text, primary_key=True),
    Column("principal_id", Text, primary_key=True),
    Column("agent_id", Text, primary_key=True),
    Column("position", Integer, nullable=False),
    _created(),
    CheckConstraint("position >= 0 AND position < 5", name="position_range"),
    UniqueConstraint("org_id", "principal_id", "position"),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
)

# Agent mỗi người ẩn khỏi nhóm "Agent & cuộc trò chuyện" của thanh bên (Spec 140 §6, AG-4; migration 0089). Không FK tới
# agent (agent sống trong Template version), như `agent_pins`.
agent_sidebar_hidden = Table(
    "agent_sidebar_hidden", metadata,
    Column("org_id", Text, primary_key=True),
    Column("principal_id", Text, primary_key=True),
    Column("agent_id", Text, primary_key=True),
    _created(),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
)

# Đã đọc tới đâu (Spec 140 §6, AC-3; migration 0089): `last_read_sequence` = `messages.sequence` lớn nhất người đó đã thấy
# trong hội thoại; tin của người khác sau mốc là chưa đọc. Không có dòng = chưa đọc gì (hội thoại cũ đã được backfill).
conversation_reads = Table(
    "conversation_reads", metadata,
    Column("org_id", Text, primary_key=True),
    Column("conversation_id", Text, primary_key=True),
    Column("principal_id", Text, primary_key=True),
    Column("last_read_sequence", BigInteger, nullable=False),
    Column("read_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("last_read_sequence >= 0", name="last_read_sequence_non_negative"),
    _same_org_fk(["conversation_id"], "conversations", ["conversation_id"]),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
)

# Spec 168 §4: thiết bị nhận web push của một người (Push API). `endpoint` là URL của dịch vụ push của trình duyệt (host
# trong danh sách cho phép); `p256dh`/`auth` là khóa công khai và bí mật xác thực của thiết bị để mã hóa payload (RFC 8291),
# không trả lại qua API. Một endpoint thuộc người đăng ký sau cùng trong org.
push_subscriptions = Table(
    "push_subscriptions", metadata,
    Column("subscription_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("principal_id", Text, nullable=False),
    Column("endpoint", Text, nullable=False),
    Column("p256dh", Text, nullable=False),
    Column("auth", Text, nullable=False),
    Column("label", Text, nullable=False, server_default=text("''")),
    _created(),
    Column("last_sent_at", TIMESTAMP(timezone=True)),
    Column("last_error", Text),
    UniqueConstraint("org_id", "endpoint"),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
)
Index("ix_push_subscriptions_org_id_principal_id", push_subscriptions.c.org_id, push_subscriptions.c.principal_id)

# Spec 168 §2: lần cuối một thiết bị (tab) của người dùng có cAI hiện và đang focus (heartbeat 60 giây); một dòng mỗi thiết
# bị, ghi đè; tab ẩn thì xóa dòng của nó. `device_id` là id ngẫu nhiên web tự sinh, không phải dấu vết thiết bị.
principal_presence = Table(
    "principal_presence", metadata,
    Column("org_id", Text, primary_key=True),
    Column("principal_id", Text, primary_key=True),
    Column("device_id", Text, primary_key=True),
    Column("seen_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
)

# Spec 168 §6 (AC-5): agent mà người dùng tắt thông báo ngoài app (push, email); chuông trong app vẫn có. Không FK tới agent
# vì agent sống trong Template version (như `agent_sidebar_hidden`).
agent_notification_mutes = Table(
    "agent_notification_mutes", metadata,
    Column("org_id", Text, primary_key=True),
    Column("principal_id", Text, primary_key=True),
    Column("agent_id", Text, primary_key=True),
    _created(),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
)

# Spec 168 §3: kết quả điều phối một thông báo ra kênh ngoài app; có dòng = kênh đó đã xét xong (gửi, bỏ qua có lý do,
# hoặc lỗi). Giữ 30 ngày.
notification_deliveries = Table(
    "notification_deliveries", metadata,
    Column("org_id", Text, primary_key=True),
    Column("notification_id", Text, primary_key=True),
    Column("channel", Text, primary_key=True),
    Column("status", Text, nullable=False),
    Column("reason", Text),
    _created(),
    CheckConstraint("channel IN ('push', 'email')", name="channel_known"),
    CheckConstraint("status IN ('sent', 'skipped', 'failed')", name="status_known"),
)

# Preference chung của người dùng (Spec 054 §1, migration 0044): một dòng mỗi người trong org; không có dòng = mặc định
# (`approval_mode = auto`). `version` tăng mỗi lần lưu (`expected_version`).
user_preferences = Table(
    "user_preferences", metadata,
    Column("org_id", Text, primary_key=True),
    Column("principal_id", Text, primary_key=True),
    Column("approval_mode", Text, nullable=False),
    Column("version", Integer, nullable=False, server_default=text("1")),
    _created(),
    _updated(),
    # Spec 057 Q14 (migration 0053): cho đồng nghiệp xem lúc rảnh/bận (chỉ khối bận) khi tìm giờ họp; mặc định bật.
    Column("calendar_freebusy_shared", Boolean, nullable=False, server_default=text("true")),
    # Spec 140 §5 (migration 0075): ngôn ngữ của người dùng (NULL = theo trình duyệt) cho email/thông báo, và preference
    # thông báo theo kênh × nhóm (`{}` = mặc định của platform, xem task_services/notification_preferences.py).
    Column("locale", Text),
    Column("notification_preferences", JSONB(), nullable=False, server_default=text("'{}'::jsonb")),
    # Spec 140 §8c (migration 0094, ST-3): múi giờ IANA của người dùng (NULL = theo trình duyệt / múi giờ của org).
    Column("timezone", Text),
    CheckConstraint(_in("approval_mode", APPROVAL_MODES), name="approval_mode"),
    CheckConstraint("locale IS NULL OR locale IN ('vi', 'en')", name="locale"),
    CheckConstraint("timezone IS NULL OR char_length(timezone) BETWEEN 1 AND 64", name="timezone"),
    CheckConstraint("version >= 1", name="version_positive"),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
)

# --- Đăng nhập bằng Google (Spec 057, migration 0053) ---

# Tài khoản Google của một người (Q2, Q3): admin nhập `email` (lowercase); lần đăng nhập đầu email đã xác minh khớp thì lưu
# `sub` của Google, từ đó khớp theo `sub`. Đổi email → xóa `sub`. Unique toàn cục theo `sub` và theo email: một tài khoản
# Google chỉ vào được một người (một org).
google_identities = Table(
    "google_identities", metadata,
    Column("org_id", Text, primary_key=True),
    Column("principal_id", Text, primary_key=True),
    Column("email", Text, nullable=False),
    Column("sub", Text),
    Column("linked_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_by", Text, nullable=False),
    Column("version", Integer, nullable=False, server_default=text("1")),
    _created(),
    _updated(),
    UniqueConstraint("email"),
    UniqueConstraint("sub"),
    CheckConstraint("email = lower(email)", name="email_lowercase"),
    CheckConstraint("version >= 1", name="version_positive"),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
)

# Yêu cầu sửa Template người gửi đã ẩn khỏi "Yêu cầu của tôi" (Spec 058 §12, migration 0056): cờ hiển thị theo người gửi,
# không đổi proposal/decision nên admin vẫn thấy đủ. Xóa dòng = bỏ ẩn.
template_change_dismissals = Table(
    "template_change_dismissals", metadata,
    Column("org_id", Text, primary_key=True),
    Column("proposal_id", Text, primary_key=True),
    Column("principal_id", Text, primary_key=True),
    _created(),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
)

# --- Ticket yêu cầu thay đổi (Spec 065, migration 0063) ---

TICKET_TYPES = ("wrong_answer", "new_capability", "access", "data", "other")
TICKET_STATUSES = ("open", "in_progress", "resolved", "rejected")
# `comment`: bình luận của người (có `via_agent_id` khi agent viết thay); `status`: dòng hệ thống khi đổi trạng thái;
# `resolution`: dòng hệ thống khi `template_update` áp thành công ("Đã xử lý ở Template vN").
TICKET_COMMENT_KINDS = ("comment", "status", "resolution")

# Bộ đếm số ticket theo org: số `T-n` cấp bằng upsert tăng `last_number` trong transaction tạo ticket.
ticket_counters = Table(
    "ticket_counters", metadata,
    Column("org_id", Text, primary_key=True),
    Column("last_number", Integer, nullable=False),
    CheckConstraint("last_number >= 1", name="last_number_positive"),
)

# Ticket: người dùng mô tả vấn đề/nhu cầu, admin quyết định thay đổi. `excerpt` = trích đoạn hội thoại người gửi chia sẻ lúc
# tạo (câu hỏi, câu trả lời, tên tool đã chạy); `source` = {conversation_id, run_id} chỉ để tham chiếu (không cấp quyền đọc).
tickets = Table(
    "tickets", metadata,
    Column("ticket_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("number", Integer, nullable=False),
    Column("title", Text, nullable=False),
    Column("type", Text, nullable=False),
    Column("description", Text, nullable=False),
    Column("area", Text),
    Column("excerpt", JSONB()),
    Column("source", JSONB()),
    Column("status", Text, nullable=False, server_default=text("'open'")),
    Column("created_by", Text, nullable=False),
    Column("resolved_version", Integer),
    # Spec 087 §9 (migration 0074): ticket tạo trong space lưu ở hàng đợi org cha; đây là org con gửi (NULL = org gốc).
    Column("source_org_id", Text),
    _created(),
    _updated(),
    _version(),
    UniqueConstraint("org_id", "ticket_id"),
    UniqueConstraint("org_id", "number"),
    Index("ix_tickets_org_id_source_org_id", "org_id", "source_org_id"),
    CheckConstraint("number >= 1", name="number_positive"),
    CheckConstraint(_in("type", TICKET_TYPES), name="type"),
    CheckConstraint(_in("status", TICKET_STATUSES), name="status"),
    _same_org_fk(["created_by"], "principals", ["principal_id"]),
)

# Luồng bình luận duy nhất giữa người gửi và người xử lý (kể cả dòng hệ thống đổi trạng thái / đã xử lý).
ticket_comments = Table(
    "ticket_comments", metadata,
    Column("comment_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("ticket_id", Text, nullable=False),
    Column("author_id", Text, nullable=False),
    Column("via_agent_id", Text),
    Column("kind", Text, nullable=False, server_default=text("'comment'")),
    Column("text", Text, nullable=False),
    _created(),
    _created_seq(),
    CheckConstraint(_in("kind", TICKET_COMMENT_KINDS), name="kind"),
    _same_org_fk(["ticket_id"], "tickets", ["ticket_id"]),
    _same_org_fk(["author_id"], "principals", ["principal_id"]),
    Index("ix_ticket_comments_org_ticket_seq", "org_id", "ticket_id", "created_seq"),
)

FEEDBACK_CATEGORIES = ("bug", "idea", "other")
FEEDBACK_MESSAGE_MAX = 4000

# Góp ý trong app (Spec 140 §7, migration 0078): lời nhắn người dùng gửi admin, kèm trang và phiên bản web lúc gửi. Như
# ticket (Spec 087 §9): góp ý gửi trong space lưu ở org gốc (`org_id`) và ghi space ở `source_org_id` (NULL = org gốc),
# để admin của org gốc đọc ở một chỗ. Không FK tới principals: người gửi trong space là principal của space.
feedback = Table(
    "feedback", metadata,
    Column("feedback_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("source_org_id", Text),
    Column("principal_id", Text, nullable=False),
    Column("category", Text, nullable=False),
    Column("message", Text, nullable=False),
    Column("page_path", Text),
    Column("app_version", Text),
    Column("user_agent", Text),
    _created(),
    _created_seq(),
    UniqueConstraint("org_id", "feedback_id"),
    Index("ix_feedback_org_id_created_seq", "org_id", "created_seq"),
    Index("ix_feedback_org_id_principal_id_created_at", "org_id", "principal_id", "created_at"),
    CheckConstraint(_in("category", FEEDBACK_CATEGORIES), name="category"),
    CheckConstraint(f"char_length(message) BETWEEN 1 AND {FEEDBACK_MESSAGE_MAX}", name="message_length"),
    CheckConstraint("page_path IS NULL OR char_length(page_path) <= 500", name="page_path_length"),
    CheckConstraint("app_version IS NULL OR char_length(app_version) <= 100", name="app_version_length"),
    CheckConstraint("user_agent IS NULL OR char_length(user_agent) <= 300", name="user_agent_length"),
)

SESSION_AUTH_METHODS = ("google",)

# Phiên đăng nhập cookie `cai_session` (Q9): chỉ lưu HMAC của token (khóa `CAI_SESSION_SECRET`), không lưu token.
# `revoked_at` khi đăng xuất, người dùng tự đăng xuất phiên (Spec 112 §3) hoặc admin gỡ liên kết Google của người đó.
# Spec 112 (migration 0083): `last_seen_at` cho hạn khi không dùng (ghi tối đa 5 phút một lần); `user_agent` (≤ 256 ký tự)
# và `ip_hint` (IPv4 /24, IPv6 /48) để người dùng nhận ra thiết bị ở trang Phiên đăng nhập.
user_sessions = Table(
    "user_sessions", metadata,
    Column("session_id", Text, primary_key=True),
    Column("token_hash", Text, nullable=False),
    Column("org_id", Text, nullable=False),
    Column("principal_id", Text, nullable=False),
    Column("auth_method", Text, nullable=False),
    _created(),
    Column("expires_at", TIMESTAMP(timezone=True), nullable=False),
    Column("revoked_at", TIMESTAMP(timezone=True)),
    Column("last_seen_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    Column("user_agent", Text),
    Column("ip_hint", Text),
    UniqueConstraint("token_hash"),
    CheckConstraint("user_agent IS NULL OR char_length(user_agent) <= 256", name="user_agent"),
    CheckConstraint("ip_hint IS NULL OR char_length(ip_hint) <= 64", name="ip_hint"),
    CheckConstraint(_in("auth_method", SESSION_AUTH_METHODS), name="auth_method"),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
    Index("ix_user_sessions_org_id_principal_id", "org_id", "principal_id"),
)

# Phiên của luồng đăng nhập Google (§1): `state` và `nonce` một lần, TTL 10 phút, chỉ lưu hash. Chưa có danh tính nên
# không có org_id; PKCE verifier suy ra từ state bằng HMAC với `CAI_SESSION_SECRET` (không lưu). `next_path` là đường dẫn
# tương đối của web để quay về sau khi đăng nhập.
google_signin_states = Table(
    "google_signin_states", metadata,
    Column("state_hash", Text, primary_key=True),
    Column("nonce_hash", Text, nullable=False),
    Column("next_path", Text, nullable=False),
    _created(),
    Column("expires_at", TIMESTAMP(timezone=True), nullable=False),
    Column("consumed_at", TIMESTAMP(timezone=True)),
)

# --- Bộ giới hạn TPM dùng chung (Spec 051 §5, migration 0040) ---

# Một token bucket cho mỗi (khóa API, model): `key_id` là ID cấu hình của khóa (tên biến môi trường), không lưu khóa hay
# hash của khóa. `capacity` = token/phút (NULL = chưa biết trần: không giới hạn), `available` = mức tại `refreshed_at`
# (đầy lại tuyến tính capacity/phút). Không có org_id: chưa chia phần theo org (Project Lead chốt 03/10/2026).
model_rate_buckets = Table(
    "model_rate_buckets", metadata,
    Column("key_id", Text, primary_key=True),
    Column("model", Text, primary_key=True),
    Column("capacity", BigInteger),
    Column("available", Double, nullable=False, server_default=text("0")),
    Column("refreshed_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    _updated(),
    CheckConstraint("capacity IS NULL OR capacity > 0", name="capacity_positive"),
)
# Người đang chờ chỗ: nhu cầu (token) + ưu tiên (0 = run gốc, 1 = run con) + thứ tự đến (`seq`). Đặt chỗ chỉ được cấp từ
# phần còn lại sau khi trừ nhu cầu của người chờ đứng trước; nhu cầu hết hạn khi người chờ biến mất (worker chết).
model_rate_waiters = Table(
    "model_rate_waiters", metadata,
    Column("key_id", Text, primary_key=True),
    Column("model", Text, primary_key=True),
    Column("holder", Text, primary_key=True),
    Column("tokens", BigInteger, nullable=False),
    Column("priority", Integer, nullable=False),
    Column("seq", BigInteger, Identity(), nullable=False),
    Column("expires_at", TIMESTAMP(timezone=True), nullable=False),
    CheckConstraint("tokens >= 0", name="tokens_non_negative"),
)

# --- Handle nguồn theo hội thoại (Spec 050, migration 0041) ---

# Mỗi nguồn `(source_id, source_version)` một handle `S<handle_no>` trong hội thoại; một dãy cho run gốc, run con và request
# sau. Chỉ nối thêm (không đánh số lại, không xóa); chỉ phục vụ view gửi model — `messages.source_refs`/`runs.output` vẫn
# mang `SourceRef` đủ nên audit không cần tra bảng này. Tên ràng buộc đặt tường minh (tên sinh tự động quá 63 ký tự).
conversation_source_handles = Table(
    "conversation_source_handles", metadata,
    Column("org_id", Text, primary_key=True),
    Column("conversation_id", Text, primary_key=True),
    Column("handle_no", Integer, primary_key=True),
    Column("source_id", Text, nullable=False),
    Column("source_version", Text, nullable=False),
    Column("source_ref", JSONB(), nullable=False),
    _created(),
    CheckConstraint("handle_no >= 1", name="handle_no_positive"),
    UniqueConstraint("org_id", "conversation_id", "source_id", "source_version",
                     name="uq_conversation_source_handles_source"),
    ForeignKeyConstraint(["org_id", "conversation_id"],
                         ["conversations.org_id", "conversations.conversation_id"],
                         name="fk_conversation_source_handles_conversation"),
)

# --- Tái dùng kết quả tool đọc trong một request (Spec 052 B2, migration 0042) ---

# Một dòng mỗi kết quả tool đọc tái dùng được trong cây run (một request) của một org: khóa = digest của (tool, manifest
# đã pin, origin server, args đã chuẩn hóa, phạm vi tài nguyên hiệu lực, subject); `data_version` do connector khai
# (không khai → không có dòng). `result` = ToolCallResult gốc (cùng source_id/content_hash); `file_id` = file gốc của
# `result: file`. Dọn khi cây run kết thúc (`purge_finished_memos`). Không qua request khác, không qua org khác.
tool_call_memos = Table(
    "tool_call_memos", metadata,
    Column("org_id", Text, primary_key=True),
    Column("root_run_id", Text, primary_key=True),
    Column("memo_key", Text, primary_key=True),
    Column("tool_id", Text, nullable=False),
    Column("call_id", Text, nullable=False),
    Column("data_version", Text, nullable=False),
    Column("result", JSONB(), nullable=False),
    Column("file_id", Text),
    _created(),
    _same_org_fk(["root_run_id"], "runs", ["run_id"]),
)

# --- Điều hướng và Dừng một run (Spec 055 §4 slice 2, migration 0047) ---

# Số chỉ dẫn (`msg:<run>:guidance:<n>`) đã gửi cho riêng run; graph áp chỉ dẫn mới ở lượt model kế tiếp.
runs.append_column(Column("guidance_revision", Integer, nullable=False, server_default=text("0")))
# Spec 066 §3 (migration 0064): số chỉ dẫn run đang chờ con đã thấy / đã được đánh thức để xử lý; nhỏ hơn
# `guidance_revision` khi `waiting_children` → đánh thức một lượt `guidance_waiting`.
runs.append_column(Column("guidance_seen_revision", Integer, nullable=False, server_default=text("0")))
# Cờ Dừng của run (và cây con của nó): dừng ở điểm an toàn kế tiếp, kết quả một phần `stopped_by_user`.
runs.append_column(Column("stop_requested_at", TIMESTAMP(timezone=True)))
# Tin gốc (của người khác) mà requester "Áp dụng" thành chỉ dẫn; NULL với tin khác.
messages.append_column(Column("source_message_id", Text))
# --- Tóm tắt hội thoại (Spec 055 §7 slice 5, migration 0050) ---

# Ngưỡng tóm tắt của org, % cửa sổ context của model (`configs/models.json` `context_window_tokens`) trên tổng input của
# một lượt: vượt mềm → job tóm tắt nền sau lượt; vượt cứng khi bản tóm tắt chưa đủ → lượt chờ tóm tắt.
org_model_settings.append_column(Column("compaction_soft_pct", Integer, nullable=False, server_default=text("50")))
org_model_settings.append_column(Column("compaction_hard_pct", Integer, nullable=False, server_default=text("75")))
org_model_settings.append_constraint(CheckConstraint(
    "compaction_soft_pct > 0 AND compaction_soft_pct < compaction_hard_pct AND compaction_hard_pct <= 100",
    name="compaction_thresholds"))
# Token vào provider báo cho lời gọi model đầu tiên của run (system + tools + thẻ outline + history + objective, đo thật);
# dùng ước lượng phần cố định của lượt kế tiếp. NULL = run chưa gọi model / model không báo usage.
run_usage.append_column(Column("first_input_tokens", BigInteger))

# Bản tóm tắt các lượt cũ của một (hội thoại, agent đích); append-only, `version` tăng mỗi lần tóm thêm (bản mới nhất có
# hiệu lực, bản cũ giữ để đối soát). Lượt có mọi message `sequence <= covers_through_sequence` đã được tóm; tin gốc vẫn
# nằm trong `messages` và audit. `lines`: `[{kind, text, source_refs, requester_ref, message_ids}]`, kiểm quyền từng dòng
# lúc đưa vào model. `turns_covered`: số lượt đã tóm (mốc "Đã tóm tắt N lượt trước").
conversation_summaries = Table(
    "conversation_summaries", metadata,
    Column("org_id", Text, primary_key=True),
    Column("conversation_id", Text, primary_key=True),
    Column("agent_id", Text, primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("covers_through_sequence", BigInteger, nullable=False),
    Column("turns_covered", Integer, nullable=False),
    Column("lines", JSONB(), nullable=False),
    Column("model", Text, nullable=False),
    _created(),
    CheckConstraint("version >= 1", name="version_positive"),
    CheckConstraint("turns_covered >= 1", name="turns_covered_positive"),
    ForeignKeyConstraint(["org_id", "conversation_id"],
                         ["conversations.org_id", "conversations.conversation_id"],
                         name="fk_conversation_summaries_conversation"),
)

SUMMARY_JOB_STATUSES = ("queued", "running", "failed")
# Hàng đợi tóm tắt nền: tối đa một job mỗi (hội thoại, agent đích). `running` có lease (worker chết → nhận lại khi hết
# hạn); lỗi tạm thời của provider → `queued` lại sau `next_attempt_at` theo lịch Spec 051; hết lịch hoặc lỗi xác định →
# `failed` (park: lượt sau dùng history đầy đủ tới giới hạn thật của model). Thành công → xóa dòng.
conversation_summary_jobs = Table(
    "conversation_summary_jobs", metadata,
    Column("org_id", Text, primary_key=True),
    Column("conversation_id", Text, primary_key=True),
    Column("agent_id", Text, primary_key=True),
    Column("status", Text, nullable=False, server_default=text("'queued'")),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("next_attempt_at", TIMESTAMP(timezone=True)),
    Column("lease_expires_at", TIMESTAMP(timezone=True)),
    Column("failure_code", Text),
    _created(),
    _updated(),
    CheckConstraint(_in("status", SUMMARY_JOB_STATUSES), name="status"),
    ForeignKeyConstraint(["org_id", "conversation_id"],
                         ["conversations.org_id", "conversations.conversation_id"],
                         name="fk_conversation_summary_jobs_conversation"),
)

# --- Memory bền của agent (F16, migration 0051) ---

# Kho file ảo `/memories` của một agent trong org (clone cơ chế memory của Claude): `path` chuẩn hóa
# bên dưới `/memories` (harness chuẩn hóa trước khi chạm store), `revision` tăng theo từng lần ghi
# (source `memory:<path>@<revision>`). ID nguồn của một revision không đổi nên citation cũ vẫn đọc được
# đúng nội dung revision đó qua `memory_file_revisions`.
# Spec 063 §3 (C6, migration 0062): `owner_id` = '' với kho chung của agent (`/memories/shared/…`), = principal_id của người
# với kho riêng của người đó (`/memories/user/…`).
memory_files = Table(
    "memory_files", metadata,
    Column("org_id", Text, primary_key=True),
    Column("agent_id", Text, primary_key=True),
    Column("owner_id", Text, primary_key=True, server_default=text("''")),
    Column("path", Text, primary_key=True),
    Column("revision", Integer, nullable=False),
    Column("content", Text, nullable=False),
    Column("content_sha256", Text, nullable=False),
    Column("size_bytes", Integer, nullable=False),
    _updated(),
    CheckConstraint("revision >= 1", name="memory_files_revision_positive"),
    CheckConstraint("size_bytes >= 0", name="memory_files_size_nonnegative"),
)

# Sổ lệnh append-only của kho memory: một dòng mỗi lần ghi (kể cả delete — content NULL). Nguồn sự thật
# cho "ai sửa gì, khi nào" ngoài audit authorization; `run_id` với lệnh do agent gọi trong run,
# `edited_by` với lệnh người sửa qua API. Không FK tới agent (agent sống trong Template version) và
# `run_id` được kiểm trùng org ở lớp service.
memory_file_revisions = Table(
    "memory_file_revisions", metadata,
    Column("org_id", Text, primary_key=True),
    Column("agent_id", Text, primary_key=True),
    Column("owner_id", Text, primary_key=True, server_default=text("''")),
    Column("path", Text, primary_key=True),
    Column("revision", Integer, primary_key=True),
    Column("operation", Text, nullable=False),
    Column("content", Text),
    Column("content_sha256", Text),
    Column("size_bytes", Integer),
    Column("run_id", Text),
    Column("edited_by", Text),
    _created(),
    CheckConstraint("revision >= 1", name="memory_file_revisions_revision_positive"),
    CheckConstraint("operation IN ('create', 'str_replace', 'insert', 'delete', 'rename')",
                    name="memory_file_revisions_operation"),
    _same_org_fk(["run_id"], "runs", ["run_id"]),
    Index("ix_memory_file_revisions_org_agent_created", "org_id", "agent_id", "created_at"),
)

# --- Artifact theo người (Spec 068, migration 0065; tên bảng theo Spec 084, migration 0068) ---

# Nguồn của version artifact cá nhân: hiện chỉ file `.artifact.html` do tool `artifact_render` lưu (Spec 068 Q2: bỏ đường
# soạn bằng một lượt model riêng). Version lưu trước Spec 084 (`widget_render`) đã chuyển ở migration 0069.
ARTIFACT_SOURCE_KINDS = ("artifact_render",)

# Artifact cá nhân (HTML agent dựng, người dùng lưu). `title` = tên người dùng tự đặt (NULL = tiêu đề của version hiện hành); `archived_at` =
# xoá mềm khỏi thư viện. Không có foreign key về hội thoại/file: xoá hội thoại (`dev:clear-chats`) không xoá artifact.
artifacts = Table(
    "artifacts", metadata,
    Column("org_id", Text, primary_key=True),
    Column("artifact_id", Text, primary_key=True),
    Column("owner_principal_id", Text, nullable=False),
    Column("current_version", Integer, nullable=False),
    Column("title", Text),
    Column("archived_at", TIMESTAMP(timezone=True)),
    _created(),
    _updated(),
    CheckConstraint("current_version >= 1", name="current_version_positive"),
    CheckConstraint("title IS NULL OR char_length(title) BETWEEN 1 AND 120", name="title_length"),
    _same_org_fk(["owner_principal_id"], "principals", ["principal_id"]),
    Index("ix_artifacts_org_owner", "org_id", "owner_principal_id"),
)

# Mỗi lần dựng lại là một version bất biến (migration 0065 thêm trigger chặn UPDATE/DELETE). Byte HTML (cả dòng đầu
# `<!--cai-artifact …-->`) ở kho blob theo (org, `html_sha256`) — `blob_references()` giữ blob này khi file nguồn bị xoá.
# Cột nguồn chỉ để truy nguồn, không foreign key.
artifact_versions = Table(
    "artifact_versions", metadata,
    Column("org_id", Text, primary_key=True),
    Column("artifact_id", Text, primary_key=True),
    Column("version", Integer, primary_key=True),
    Column("title", Text, nullable=False),
    Column("html_sha256", Text, nullable=False),
    Column("size_bytes", BigInteger, nullable=False),
    Column("source_kind", Text, nullable=False),
    Column("source_file_id", Text),
    Column("source_conversation_id", Text),
    Column("source_run_id", Text),
    Column("agent_id", Text),
    Column("prompt", Text),
    Column("created_by", Text, nullable=False),
    _created(),
    CheckConstraint("version >= 1", name="version_positive"),
    CheckConstraint("char_length(title) BETWEEN 1 AND 120", name="title_length"),
    CheckConstraint("size_bytes >= 0", name="size_nonnegative"),
    CheckConstraint(_in("source_kind", ARTIFACT_SOURCE_KINDS), name="source_kind"),
    _same_org_fk(["artifact_id"], "artifacts", ["artifact_id"]),
    _same_org_fk(["created_by"], "principals", ["principal_id"]),
)

# Bố cục của mỗi người: `items` = `[{"ref": "platform:…" | "user:<artifact_id>" | "template:<artifact_key>", "size": "s"|"m"|"l"}]`.
# Chưa có dòng = bố cục mặc định (platform + thẻ Template `default_in_workspace`). `version` chống ghi đè giữa hai tab.
workspace_layouts = Table(
    "workspace_layouts", metadata,
    Column("org_id", Text, primary_key=True),
    Column("principal_id", Text, primary_key=True),
    Column("items", JSONB(), nullable=False),
    Column("version", Integer, nullable=False),
    _updated(),
    CheckConstraint("version >= 1", name="version_positive"),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
)

# `state` thẻ gửi lên (`caiCard.saveState`) theo (người, ref). `artifact_version` = version của thẻ cá nhân hoặc sha256 của
# thẻ Template mà state thuộc về: dựng lại thẻ thì state cũ không còn dùng (Spec 068 Q1).
artifact_states = Table(
    "artifact_states", metadata,
    Column("org_id", Text, primary_key=True),
    Column("principal_id", Text, primary_key=True),
    Column("ref", Text, primary_key=True),
    Column("artifact_version", Text, nullable=False),
    Column("state", JSONB()),
    Column("version", Integer, nullable=False),
    _updated(),
    CheckConstraint("version >= 1", name="version_positive"),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
)

# Spec 068 §7 (migration 0067): công thức lấy số của version thẻ — `[{key, agent_id, tool_id, args}]`, NULL khi thẻ không có
# nguồn số liệu làm mới được. Bất biến như cả dòng version.
artifact_versions.append_column(Column("data_sources", JSONB()))

# Snapshot số liệu của thẻ theo người xem (cùng thẻ, người khác quyền khác thì số khác). `artifact_version` như
# `artifact_states` (dựng lại thẻ thì snapshot cũ bỏ); `data` theo `key`, `errors` = lỗi của lần làm mới gần nhất
# (`[{key, code, message}]`). Ghi đè mỗi lần; không foreign key về hội thoại.
artifact_data = Table(
    "artifact_data", metadata,
    Column("org_id", Text, primary_key=True),
    Column("principal_id", Text, primary_key=True),
    Column("ref", Text, primary_key=True),
    Column("artifact_version", Text, nullable=False),
    Column("data", JSONB(), nullable=False),
    Column("errors", JSONB(), nullable=False),
    Column("fetched_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
)

# Outbox email (Spec 102 §4, migration 0078): ghi cùng transaction với thay đổi nghiệp vụ, worker gửi và thử lại.
# `attempts` tăng mỗi lần claim và làm fencing token khi ghi kết quả; `locked_until` = lease của lần gửi đang chạy.
# Thân email xóa khi `sent`/`skipped`; dòng xong việc xóa sau 30 ngày (mailer.outbox.RETENTION).
email_outbox = Table(
    "email_outbox", metadata,
    Column("email_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("principal_id", Text),
    Column("template", Text, nullable=False),
    Column("locale", Text, nullable=False),
    Column("to_address", Text, nullable=False),
    Column("subject", Text, nullable=False),
    Column("body_text", Text),
    Column("body_html", Text),
    Column("dedupe_key", Text),
    Column("status", Text, nullable=False, server_default=text("'pending'")),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("next_attempt_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    Column("locked_until", TIMESTAMP(timezone=True)),
    Column("last_error", Text),
    Column("provider_message_id", Text),
    Column("finished_at", TIMESTAMP(timezone=True)),
    _created(),
    _updated(),
    CheckConstraint("status IN ('pending', 'sent', 'dead', 'skipped')", name="status"),
    CheckConstraint("locale IN ('vi', 'en')", name="locale"),
    CheckConstraint("attempts >= 0", name="attempts"),
    UniqueConstraint("org_id", "dedupe_key"),
)
Index("ix_email_outbox_due", email_outbox.c.next_attempt_at, postgresql_where=text("status = 'pending'"))
Index("ix_email_outbox_finished", email_outbox.c.status, email_outbox.c.finished_at,
      postgresql_where=text("status <> 'pending'"))
Index("ix_email_outbox_org_id_created_at", email_outbox.c.org_id, email_outbox.c.created_at)

# --- Giới hạn tần suất bền (Spec 112 §7, migration 0084) ---

# Bộ đếm cửa sổ cố định dùng chung mọi instance API; `bucket` là HMAC của "<tên giới hạn>:<khóa>" (không lưu IP thô).
# Không có cột org nên không thuộc RLS; dòng cũ hơn 2 ngày bị xóa khi ghi.
rate_limit_windows = Table(
    "rate_limit_windows", metadata,
    Column("bucket", Text, primary_key=True),
    Column("window_start", TIMESTAMP(timezone=True), primary_key=True),
    Column("hits", Integer, nullable=False),
    CheckConstraint("hits > 0", name="hits_positive"),
)
Index("ix_rate_limit_windows_window_start", rate_limit_windows.c.window_start)

# Spec 122 (migration 0086): sổ usage và chi phí model theo giờ. Một dòng cho mỗi (org, giờ UTC, provider, model, ai trả
# tiền, mục đích); `billing_org_id` là org gốc (tenant: space tính vào hạn mức của org gốc). `cost_micros` = micro-USD theo
# bảng giá lúc ghi (`configs/prices.json`), không tính lại khi đổi giá. `billing`: `platform` = khóa của nền tảng (tính vào
# hạn mức), `byok` = khóa riêng của org (chỉ đo). `unpriced_calls`: lời gọi model chưa có giá (chi phí 0).
# `org_id = '_platform'`: lời gọi không gán được org (owner vẫn thấy trong báo cáo).
model_usage_hourly = Table(
    "model_usage_hourly", metadata,
    Column("org_id", Text, primary_key=True),
    Column("hour", TIMESTAMP(timezone=True), primary_key=True),
    Column("provider", Text, primary_key=True),
    Column("model", Text, primary_key=True),
    Column("billing", Text, primary_key=True),
    Column("purpose", Text, primary_key=True),
    Column("billing_org_id", Text, nullable=False),
    Column("calls", Integer, nullable=False, server_default=text("0")),
    Column("unpriced_calls", Integer, nullable=False, server_default=text("0")),
    Column("input_tokens", BigInteger, nullable=False, server_default=text("0")),
    Column("cached_input_tokens", BigInteger, nullable=False, server_default=text("0")),
    Column("cache_write_tokens", BigInteger, nullable=False, server_default=text("0")),
    Column("output_tokens", BigInteger, nullable=False, server_default=text("0")),
    Column("cost_micros", BigInteger, nullable=False, server_default=text("0")),
    _updated(),
    CheckConstraint(_in("billing", ("platform", "byok")), name="billing"),
    Index("ix_model_usage_hourly_billing_org_hour", "billing_org_id", "hour"),
)

# Hạn mức chi tiêu tháng của org gốc do owner đặt (`npm run usage:cap`). Không có dòng = mặc định của deployment
# (`CAI_FREE_TIER_MONTHLY_CAP_USD`, 10). `unlimited` = không chặn (org trả tiền trước khi có billing).
org_usage_caps = Table(
    "org_usage_caps", metadata,
    Column("org_id", Text, primary_key=True),
    Column("monthly_cap_micros", BigInteger),
    Column("unlimited", Boolean, nullable=False, server_default=text("false")),
    Column("updated_by", Text, nullable=False),
    _updated(),
    CheckConstraint("unlimited OR (monthly_cap_micros IS NOT NULL AND monthly_cap_micros >= 0)", name="cap"),
    ForeignKeyConstraint(["org_id"], ["orgs.org_id"], ondelete="CASCADE"),
)

# Spec 122: chi phí của run (micro-USD, mọi lời gọi model của run) và phần trả bằng khóa nền tảng.
run_usage.append_column(Column("cost_micros", BigInteger, nullable=False, server_default=text("0")))
run_usage.append_column(Column("platform_cost_micros", BigInteger, nullable=False, server_default=text("0")))

# Spec 113 §2: bản xuất dữ liệu của cả tenant (org gốc + space), một dòng mỗi lần yêu cầu ở org gốc. Archive zip nằm trong
# kho blob của org gốc (`archive_digest`, trong `blob_references()` để GC không xóa khi còn hạn).
ORG_EXPORT_STATUSES = ("queued", "running", "ready", "failed", "expired")
org_exports = Table(
    "org_exports", metadata,
    Column("export_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("requested_by", Text, nullable=False),
    _created(),
    _created_seq(),
    Column("started_at", TIMESTAMP(timezone=True)),
    Column("finished_at", TIMESTAMP(timezone=True)),
    Column("lease_until", TIMESTAMP(timezone=True)),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("archive_digest", Text),
    Column("size_bytes", BigInteger),
    Column("expires_at", TIMESTAMP(timezone=True)),
    Column("error_code", Text),
    Column("manifest", JSONB()),
    CheckConstraint(_in("status", ORG_EXPORT_STATUSES), name="status"),
    CheckConstraint("attempts >= 0", name="attempts_non_negative"),
    Index("ix_org_exports_org_id_created_seq", "org_id", "created_seq"),
    Index("uq_org_exports_org_id_in_progress", "org_id", unique=True,
          postgresql_where=text("status IN ('queued', 'running')")),
    Index("ix_org_exports_status_created_seq", "status", "created_seq",
          postgresql_where=text("status IN ('queued', 'running', 'ready')")),
)

# --- Máy tính của agent (Spec 170–172, ADR 032, migration 0092) ---

COMPUTER_KINDS = ("browser", "desktop")
# `starting`: đang mở trên backend; `ready`: dùng được; `ending`: đang lưu hồ sơ rồi dừng (phiên mới của cùng khóa chờ,
# để không khôi phục hồ sơ cũ); `ended`: đã dừng; `failed`: không mở được hoặc mất giữa chừng (Spec 170 §2). Một khóa
# (org, agent, người, loại) có tối đa một phiên sống (`COMPUTER_LIVE_STATUSES`).
COMPUTER_SESSION_STATUSES = ("starting", "ready", "ending", "ended", "failed")
COMPUTER_LIVE_STATUSES = ("starting", "ready", "ending")
COMPUTER_CONTROLLERS = ("agent", "user")
COMPUTER_ACTION_CLASSES = ("read", "navigate", "interact", "consequential", "handoff", "blocked", "control")
# `pending`: hành động chờ người duyệt hoặc bước giao cho người (thẻ duyệt hiện ảnh của dòng này); duyệt xong thành
# `approved` (kết quả và ảnh sau hành động ghi vào cùng dòng) hoặc `denied`.
COMPUTER_ACTION_DECISIONS = ("allowed", "pending", "approved", "denied", "refused", "failed", "blocked")
COMPUTER_ACTORS = ("agent", "user", "platform")
COMPUTER_POLICY_MODES = ("allow_all", "allowlist")

# Phiên máy tính: token `sessiond` mã hoá (purpose `computer.session`), lease của run đang lái (`driver_run_id`,
# `driver_lease_until`), người đang điều khiển, giữ chờ người (`hold_until`), trang hiện tại cho UI. `blocked_hosts`: số
# request bị proxy chặn theo host (Spec 172 §5). `agent_note`: ghi chú platform cho kết quả tool kế tiếp của agent (người
# vừa trả quyền, phiên trước đã kết thúc), xoá khi đã báo.
computer_sessions = Table(
    "computer_sessions", metadata,
    Column("session_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("agent_id", Text, nullable=False),
    Column("principal_id", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("backend", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("endpoint", Text),
    Column("token_sealed", JSONB()),
    Column("external_id", Text),
    Column("external_profile_id", Text),
    Column("controller", Text, nullable=False, server_default=text("'agent'")),
    Column("controller_principal_id", Text),
    Column("control_since", TIMESTAMP(timezone=True)),
    Column("driver_run_id", Text),
    Column("driver_lease_until", TIMESTAMP(timezone=True)),
    Column("hold_until", TIMESTAMP(timezone=True)),
    Column("viewport_width", Integer, nullable=False),
    Column("viewport_height", Integer, nullable=False),
    Column("current_url", Text),
    Column("current_title", Text),
    # Tab đang dùng của agent (CDP target id): mỗi lời gọi tool dựng driver mới trên cùng phiên.
    Column("active_target_id", Text),
    Column("blocked_hosts", JSONB(), nullable=False, server_default=text("'{}'::jsonb")),
    Column("agent_note", Text),
    # Phiên trên máy của chính người dùng (Spec 173 §4): máy đã ghép và site được phép trong phiên (§6).
    Column("device_id", Text),
    Column("approved_sites", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    _created(),
    Column("last_active_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    Column("expires_at", TIMESTAMP(timezone=True), nullable=False),
    Column("ended_at", TIMESTAMP(timezone=True)),
    Column("end_reason", Text),
    _created_seq(),
    CheckConstraint(_in("kind", COMPUTER_KINDS), name="kind"),
    CheckConstraint(_in("status", COMPUTER_SESSION_STATUSES), name="status"),
    CheckConstraint(_in("controller", COMPUTER_CONTROLLERS), name="controller"),
    CheckConstraint("viewport_width > 0 AND viewport_height > 0", name="viewport_positive"),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
    _same_org_fk(["device_id"], "computer_devices", ["device_id"]),
    UniqueConstraint("org_id", "session_id"),
    Index("ix_computer_sessions_org_id_principal_id", "org_id", "principal_id"),
)
# Khóa phiên sống: phiên cloud theo (org, agent, người, loại); phiên trên máy người thêm máy (Spec 173 §4).
Index("uq_computer_sessions_live_key", computer_sessions.c.org_id, computer_sessions.c.agent_id,
      computer_sessions.c.principal_id, computer_sessions.c.kind, unique=True,
      postgresql_where=text("status IN ('starting', 'ready', 'ending') AND device_id IS NULL"))
Index("uq_computer_sessions_live_device_key", computer_sessions.c.org_id, computer_sessions.c.agent_id,
      computer_sessions.c.principal_id, computer_sessions.c.kind, computer_sessions.c.device_id, unique=True,
      postgresql_where=text("status IN ('starting', 'ready', 'ending') AND device_id IS NOT NULL"))
# Bộ quét (Spec 170 §2) và trần phiên sống (§2) đọc phiên chưa kết thúc.
Index("ix_computer_sessions_live", computer_sessions.c.status, computer_sessions.c.last_active_at,
      postgresql_where=text("status IN ('starting', 'ready', 'ending')"))

# Hồ sơ đã lưu theo khóa phiên: local = digest blob của tar.gz đã mã hoá (purpose `computer.profile`); AgentCore = id
# browser profile ở AWS (Spec 170 §4).
computer_profiles = Table(
    "computer_profiles", metadata,
    Column("org_id", Text, primary_key=True),
    Column("agent_id", Text, primary_key=True),
    Column("principal_id", Text, primary_key=True),
    Column("kind", Text, primary_key=True),
    Column("backend", Text, nullable=False),
    Column("digest", Text),
    Column("size_bytes", BigInteger, nullable=False, server_default=text("0")),
    Column("external_profile_id", Text),
    _updated(),
    CheckConstraint(_in("kind", COMPUTER_KINDS), name="kind"),
    CheckConstraint("size_bytes >= 0", name="size_non_negative"),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
    Index("ix_computer_profiles_org_id_digest", "org_id", "digest"),
)

# Trace hành động (Spec 172 §7): args đã che, lớp, quyết định, kết quả ngắn, trang, ảnh chụp sau hành động (blob của
# org). Tiếp quản chỉ một dòng `control` không ảnh. `run_id` NULL với hành động của người/platform ngoài run.
computer_actions = Table(
    "computer_actions", metadata,
    Column("action_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("session_id", Text, nullable=False),
    Column("run_id", Text),
    Column("agent_id", Text, nullable=False),
    Column("principal_id", Text, nullable=False),
    Column("call_id", Text),
    Column("member", Text, nullable=False),
    Column("args", JSONB(), nullable=False, server_default=text("'{}'::jsonb")),
    Column("classification", Text, nullable=False),
    Column("reason", Text),
    Column("decision", Text, nullable=False),
    Column("outcome", Text),
    Column("url", Text),
    Column("title", Text),
    Column("screenshot_digest", Text),
    # Ảnh trả cho model của lời gọi (screenshot/zoom/ảnh cuối lô desktop), tham chiếu `cimg:<action_id>` (Spec 170 §7).
    Column("image_digest", Text),
    # Nội dung đã trả model của lời gọi đọc (nguồn `browser:`/`computer:<action_id>`), cho source viewer của citation.
    Column("evidence_text", Text),
    Column("evidence_hash", Text),
    Column("actor", Text, nullable=False),
    Column("started_at", TIMESTAMP(timezone=True), nullable=False, server_default=func.now()),
    Column("duration_ms", Integer),
    _created_seq(),
    CheckConstraint(_in("classification", COMPUTER_ACTION_CLASSES), name="classification"),
    CheckConstraint(_in("decision", COMPUTER_ACTION_DECISIONS), name="decision"),
    CheckConstraint(_in("actor", COMPUTER_ACTORS), name="actor"),
    _same_org_fk(["session_id"], "computer_sessions", ["session_id"]),
    _same_org_fk(["run_id"], "runs", ["run_id"]),
    Index("ix_computer_actions_org_id_session_id_created_seq", "org_id", "session_id", "created_seq"),
    Index("ix_computer_actions_org_id_run_id", "org_id", "run_id"),
    Index("ix_computer_actions_org_id_screenshot_digest", "org_id", "screenshot_digest"),
    Index("ix_computer_actions_org_id_image_digest", "org_id", "image_digest"),
    Index("ix_computer_actions_started_at", "started_at"),
)

# Mật khẩu đã lưu (Spec 171 §4): chỉ dùng lại khi chính người đó chọn trong thẻ đăng nhập, cùng agent và cùng origin.
# `sealed` = envelope purpose `computer.login` của `{username, password}`; `username_hint` đã che.
computer_saved_logins = Table(
    "computer_saved_logins", metadata,
    Column("login_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("agent_id", Text, nullable=False),
    Column("principal_id", Text, nullable=False),
    Column("origin", Text, nullable=False),
    Column("username_hint", Text, nullable=False),
    Column("sealed", JSONB(), nullable=False),
    _created(),
    Column("last_used_at", TIMESTAMP(timezone=True)),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
    UniqueConstraint("org_id", "agent_id", "principal_id", "origin"),
)

# Chính sách mạng của org (Spec 172 §4). Chưa có dòng = `allow_all`, danh sách rỗng.
computer_policies = Table(
    "computer_policies", metadata,
    Column("org_id", Text, primary_key=True),
    Column("mode", Text, nullable=False),
    Column("allow", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    Column("deny", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    Column("ask", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    Column("updated_by", Text, nullable=False),
    _version(), _updated(),
    CheckConstraint(_in("mode", COMPUTER_POLICY_MODES), name="mode"),
)

# --- Máy tính của chính người dùng (Spec 173, ADR 033, migration 0098) ---

COMPUTER_DEVICE_STATUSES = ("active", "revoked")

# Máy đã ghép của một người trong org. Token máy chỉ lưu sha256; `relay_url`: địa chỉ nội bộ của instance API đang giữ
# kết nối của helper (worker nối đúng instance đó); `pending_forget`: id hồ sơ trình duyệt helper phải xoá khi nối lại.
computer_devices = Table(
    "computer_devices", metadata,
    Column("device_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("principal_id", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("platform", Text),
    Column("helper_version", Text),
    Column("token_hash", Text, nullable=False),
    Column("status", Text, nullable=False, server_default=text("'active'")),
    Column("relay_url", Text),
    Column("connected_at", TIMESTAMP(timezone=True)),
    Column("last_seen_at", TIMESTAMP(timezone=True)),
    Column("pending_forget", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    _created(),
    Column("revoked_at", TIMESTAMP(timezone=True)),
    Column("revoked_by", Text),
    CheckConstraint(_in("status", COMPUTER_DEVICE_STATUSES), name="status"),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
    UniqueConstraint("token_hash"),
    UniqueConstraint("org_id", "device_id"),
    Index("ix_computer_devices_org_id_principal_id", "org_id", "principal_id"),
)

# Mã ghép một lần (sha256), sống 10 phút; tạo mã mới xoá mã chưa dùng của cùng người (Spec 173 §2).
computer_device_pairings = Table(
    "computer_device_pairings", metadata,
    Column("pairing_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("principal_id", Text, nullable=False),
    Column("code_hash", Text, nullable=False),
    Column("expires_at", TIMESTAMP(timezone=True), nullable=False),
    Column("used_at", TIMESTAMP(timezone=True)),
    Column("device_id", Text),
    _created(),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
    UniqueConstraint("code_hash"),
    Index("ix_computer_device_pairings_org_id_principal_id", "org_id", "principal_id"),
)

# Site người cho phép luôn trên một máy (Spec 173 §6): host bỏ `www.`, khớp cả subdomain.
computer_device_sites = Table(
    "computer_device_sites", metadata,
    Column("org_id", Text, nullable=False),
    Column("device_id", Text, primary_key=True),
    Column("site", Text, primary_key=True),
    Column("created_by", Text, nullable=False),
    _created(),
    _same_org_fk(["device_id"], "computer_devices", ["device_id"]),
)

# Máy người chọn cho một hội thoại (Spec 173 §5); không có dòng = máy cloud.
computer_device_uses = Table(
    "computer_device_uses", metadata,
    Column("org_id", Text, primary_key=True),
    Column("conversation_id", Text, primary_key=True),
    Column("principal_id", Text, primary_key=True),
    Column("device_id", Text, nullable=False),
    _updated(),
    _same_org_fk(["conversation_id"], "conversations", ["conversation_id"]),
    _same_org_fk(["device_id"], "computer_devices", ["device_id"]),
    Index("ix_computer_device_uses_org_id_device_id", "org_id", "device_id"),
)

# Spec 113 §3: lịch xóa tổ chức (cả tenant) và bản ghi còn lại sau khi xóa. Không có khóa ngoại tới `orgs` nên không bị
# xóa theo; khi purge xong `requested_by`/`cancelled_by` bị đặt NULL (không còn id người). Trigger append-only của
# migration cho xóa dòng của một org chỉ khi org nằm trong `org_ids` của một dòng `purging` (`cai_purge_allows`).
ORG_DELETION_STATUSES = ("scheduled", "cancelled", "purging", "purged")
org_deletions = Table(
    "org_deletions", metadata,
    Column("deletion_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("org_ids", ARRAY(Text), nullable=False),
    Column("status", Text, nullable=False),
    Column("requested_by", Text),
    _created(),
    _created_seq(),
    Column("scheduled_for", TIMESTAMP(timezone=True), nullable=False),
    Column("cancelled_by", Text),
    Column("cancelled_at", TIMESTAMP(timezone=True)),
    Column("started_at", TIMESTAMP(timezone=True)),
    Column("lease_until", TIMESTAMP(timezone=True)),
    Column("attempts", Integer, nullable=False, server_default=text("0")),
    Column("purged_at", TIMESTAMP(timezone=True)),
    Column("error_code", Text),
    Column("summary", JSONB()),
    Column("connectors", JSONB()),
    Column("connectors_pending", Boolean, nullable=False, server_default=text("false")),
    Column("connectors_attempts", Integer, nullable=False, server_default=text("0")),
    Column("connectors_next_at", TIMESTAMP(timezone=True)),
    CheckConstraint(_in("status", ORG_DELETION_STATUSES), name="status"),
    CheckConstraint("attempts >= 0 AND connectors_attempts >= 0", name="attempts_non_negative"),
    Index("ix_org_deletions_org_id_created_seq", "org_id", "created_seq"),
    Index("uq_org_deletions_org_id_active", "org_id", unique=True,
          postgresql_where=text("status IN ('scheduled', 'purging')")),
    Index("ix_org_deletions_due", "scheduled_for", postgresql_where=text("status IN ('scheduled', 'purging')")),
    Index("ix_org_deletions_connectors_next_at", "connectors_next_at", postgresql_where=text("connectors_pending")),
)


# Spec 164 §1: đồng ý của một người cho agent dùng tài khoản riêng (binding `account: user`) của connector. `agent_id`
# null = mọi agent. `once`: gắn hội thoại, hết hạn `expires_at`, lượt đầu tiên của chính người đó dùng thì ghi `request_id`.
CONNECTOR_CONSENT_SCOPES = ("once", "always")
connector_consents = Table(
    "connector_consents", metadata,
    Column("consent_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("principal_id", Text, nullable=False),
    Column("connector_id", Text, nullable=False),
    Column("agent_id", Text),
    Column("scope", Text, nullable=False),
    Column("conversation_id", Text),
    Column("request_id", Text),
    Column("expires_at", TIMESTAMP(timezone=True)),
    _created(),
    CheckConstraint(_in("scope", CONNECTOR_CONSENT_SCOPES), name="scope"),
    CheckConstraint("scope <> 'once' OR (conversation_id IS NOT NULL AND agent_id IS NOT NULL AND expires_at IS NOT NULL)",
                    name="once_has_conversation"),
    _same_org_fk(["principal_id"], "principals", ["principal_id"]),
    Index("ix_connector_consents_org_id_principal_id", "org_id", "principal_id"),
    Index("uq_connector_consents_always", "org_id", "principal_id", "connector_id", text("coalesce(agent_id, '')"),
          unique=True, postgresql_where=text("scope = 'always'")),
)

# Spec 167 §1: quy tắc duyệt (Hỏi trước / Tự cho phép) của một thành viên (`owner_id`) hoặc của cả tổ chức (`owner_id`
# NULL). `text` là câu người dùng viết, bộ duyệt tự động đọc; `agent_id`/`action`/`connector_id` là phạm vi tùy chọn (khai
# thì phải khớp effect). `origin`: `settings` | `card` ("Luôn cho phép" trên thẻ duyệt) | `app_level` (mức theo ứng dụng,
# một dòng mỗi chủ × ứng dụng). Không FK tới agent vì agent sống trong Template version.
APPROVAL_RULE_BEHAVIORS = ("ask_first", "allow_auto")
APPROVAL_RULE_ORIGINS = ("settings", "card", "app_level")
approval_rules = Table(
    "approval_rules", metadata,
    Column("rule_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("owner_id", Text),
    Column("behavior", Text, nullable=False),
    Column("text", Text, nullable=False),
    Column("agent_id", Text),
    Column("action", Text),
    Column("connector_id", Text),
    Column("origin", Text, nullable=False),
    Column("created_by", Text, nullable=False),
    _created(),
    _updated(),
    Column("version", Integer, nullable=False, server_default=text("1")),
    CheckConstraint(_in("behavior", APPROVAL_RULE_BEHAVIORS), name="behavior"),
    CheckConstraint(_in("origin", APPROVAL_RULE_ORIGINS), name="origin"),
    CheckConstraint("char_length(text) BETWEEN 1 AND 300", name="text_length"),
    CheckConstraint("origin <> 'app_level' OR connector_id IS NOT NULL", name="app_level_has_connector"),
    _same_org_fk(["owner_id"], "principals", ["principal_id"]),
    Index("ix_approval_rules_org_id_owner_id", "org_id", "owner_id"),
    Index("uq_approval_rules_app_level", "org_id", text("coalesce(owner_id, '')"), "connector_id", unique=True,
          postgresql_where=text("origin = 'app_level'")),
)

# Spec 167 §7: thiết lập duyệt của tổ chức. Không có dòng = mặc định (thành viên được thêm quy tắc Tự cho phép).
org_approval_settings = Table(
    "org_approval_settings", metadata,
    Column("org_id", Text, primary_key=True),
    Column("members_can_allow", Boolean, nullable=False, server_default=text("true")),
    Column("version", Integer, nullable=False, server_default=text("1")),
    Column("updated_by", Text, nullable=False),
    _updated(),
)

# Spec 177 §3: thiết lập của tổ chức, chỉ ở org gốc (space đọc của org gốc). Cột NULL hoặc không có dòng = mặc định trong
# code (`runtime_config`); env không ghi đè. Giờ `HH:MM` (24 giờ), ngày làm việc ISO 1 = thứ Hai … 7 = Chủ nhật.
_CLOCK = "'^([01][0-9]|2[0-3]):[0-5][0-9]$'"
org_settings = Table(
    "org_settings", metadata,
    Column("org_id", Text, primary_key=True),
    Column("timezone", Text),
    Column("workday_start", Text),
    Column("workday_end", Text),
    Column("workdays", ARRAY(SmallInteger)),
    Column("approval_ttl_hours", Integer),
    Column("version", Integer, nullable=False, server_default=text("1")),
    Column("updated_by", Text, nullable=False),
    _updated(),
    CheckConstraint(f"workday_start ~ {_CLOCK}", name="workday_start_format"),
    CheckConstraint(f"workday_end ~ {_CLOCK}", name="workday_end_format"),
    CheckConstraint("workday_start < workday_end", name="workday_order"),
    CheckConstraint("cardinality(workdays) >= 1 AND workdays <@ ARRAY[1, 2, 3, 4, 5, 6, 7]::smallint[]",
                    name="workdays_range"),
    CheckConstraint("approval_ttl_hours BETWEEN 1 AND 168", name="approval_ttl_hours_range"),
)

# Spec 175 §2 (migration 0101): chế độ tài khoản admin của org gốc chọn cho connector có cả tài khoản cá nhân và của tổ
# chức. Không có dòng = `default_account_mode` của danh mục; space dùng chế độ của org gốc.
ACCOUNT_MODES = ("personal", "shared")
org_connector_modes = Table(
    "org_connector_modes", metadata,
    Column("org_id", Text, primary_key=True),
    Column("connector_id", Text, primary_key=True),
    Column("mode", Text, nullable=False),
    Column("version", Integer, nullable=False, server_default=text("1")),
    Column("updated_by", Text, nullable=False),
    _updated(),
    CheckConstraint(_in("mode", ACCOUNT_MODES), name="mode"),
)

# Spec 114 (AD-2): lời mời vào org gốc, qua email (`email`) hoặc bằng link (`email` NULL). Chỉ lưu SHA-256 của token;
# token nằm trong phần `#` của link nên không vào log nào. Hết hạn suy từ `expires_at` (không có job đổi trạng thái).
ORG_INVITE_STATUSES = ("pending", "accepted", "revoked")
org_invites = Table(
    "org_invites", metadata,
    Column("invite_id", Text, primary_key=True),
    Column("org_id", Text, nullable=False),
    Column("token_hash", Text, nullable=False),
    Column("email", Text),
    Column("role_ids", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    Column("space_org_id", Text),
    Column("space_role_ids", JSONB(), nullable=False, server_default=text("'[]'::jsonb")),
    Column("locale", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("created_by", Text, nullable=False),
    _created(),
    _created_seq(),
    Column("expires_at", TIMESTAMP(timezone=True), nullable=False),
    Column("email_id", Text),
    Column("accepted_at", TIMESTAMP(timezone=True)),
    Column("accepted_principal_id", Text),
    Column("revoked_at", TIMESTAMP(timezone=True)),
    Column("revoked_by", Text),
    UniqueConstraint("token_hash"),
    CheckConstraint(_in("status", ORG_INVITE_STATUSES), name="status"),
    CheckConstraint(_in("locale", ("vi", "en")), name="locale"),
    Index("ix_org_invites_org_id_created_seq", "org_id", "created_seq"),
    Index("uq_org_invites_org_id_email_pending", "org_id", "email", unique=True,
          postgresql_where=text("status = 'pending' AND email IS NOT NULL")),
)
