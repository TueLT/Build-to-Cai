"""Đưa org demo về trạng thái sạch để chạy lại kịch bản từ đầu (chỉ `CAI_ENV=local|test`).

Với mỗi org được chọn (mặc định: `org-green-sm`, các space con của nó, `org-new`), làm lần lượt:
1. Hội thoại: như `npm run dev:clear-chats -- --org <org> --drop-conversations` — tin nhắn, run, việc giao, đề xuất/duyệt/
   effect, task, file, thông báo; hội thoại riêng bị xóa khỏi thanh bên (phòng và hội thoại của routine được giữ).
2. Dữ liệu người dùng tạo khi demo, không gắn với hội thoại nên `dev:clear-chats` không chạm tới:
   - ticket và bình luận (Spec 065), đếm số ticket về 0;
   - artifact đã lưu/ghim, state và dữ liệu làm mới của artifact, bố cục workspace (Spec 068, 084);
   - memory của agent (`memory_files`, `memory_file_revisions`). Bỏ qua bằng `--keep-memory`.
3. Template: như `npm run dev:reset-template` — xóa version sau bản gốc (sửa qua trợ lý quản trị/màn Template), xóa ticket
   sửa Template. Bản gốc mặc định = version mới nhất do CLI tạo (`template-cli` seed, `org-cli` tạo org, `reset-template`);
   org chưa có version nào như vậy (space mở từ UI) giữ version 1. Ghi đè bằng `--base` (chỉ khi chọn đúng một org).

Giữ lại: org, người, role, routine, nhật ký audit. Đồng hồ mô phỏng của DB đội xe không thuộc DB này: `npm run dev:reset-test`
đóng băng lại nó ở mốc demo.

Mặc định chỉ in số dòng (dry run); thêm `--yes` để thực hiện. Từ chối khi còn run đang chạy (dừng worker hoặc `--force`).
    npm run dev:reset-demo                               # dry run, org mặc định
    npm run dev:reset-demo -- --yes
    npm run dev:reset-demo -- --org org-new --base 1 --yes
"""

import argparse
import sys

from sqlalchemy import select

from persistence.blobs import BlobGarbageCollector
from persistence.db import create_admin_engine_from_env
from persistence.schema import metadata
from runtime_config import deployment_environment
from scripts import clear_conversations, reset_template_tests
from scripts.clear_conversations import ALLOWED_ENVIRONMENTS, _add_rows, _close
from scripts.reset_template_tests import _delete
from persistence.tenancy import system_entry

DEFAULT_ROOT_ORGS = ("org-green-sm", "org-new")
# Version do CLI tạo là bản gốc; version do người tạo trên UI (trợ lý quản trị, màn Template) là thay đổi khi test.
BASE_CREATORS = ("template-cli", "org-cli", "reset-template")
# Bảng theo org mà `dev:clear-chats` không chạm tới (không có foreign key về hội thoại).
USER_DATA_TABLES = ("tickets", "artifacts", "artifact_states", "artifact_data", "workspace_layouts")
MEMORY_TABLES = ("memory_files", "memory_file_revisions")


def default_orgs(conn) -> list[str]:
    """Org gốc mặc định có trong DB và mọi space con của chúng."""
    orgs = metadata.tables["orgs"]
    roots = list(conn.execute(select(orgs.c.org_id).where(orgs.c.org_id.in_(DEFAULT_ROOT_ORGS))).scalars())
    children = list(conn.execute(select(orgs.c.org_id).where(orgs.c.parent_org_id.in_(roots))
                                 .order_by(orgs.c.org_id)).scalars())
    return roots + children


def base_version(conn, org_id: str) -> int | None:
    versions = metadata.tables["template_versions"]
    rows = conn.execute(select(versions.c.version, versions.c.created_by).where(versions.c.org_id == org_id)
                        .order_by(versions.c.version)).all()
    if not rows:
        return None
    seeded = [version for version, creator in rows if creator in BASE_CREATORS]
    return seeded[-1] if seeded else rows[0][0]


def template_changed(engine, org_id: str, base: int) -> bool:
    """Org có version sau `base` hoặc còn ticket sửa Template (run `platform:template-change`)."""
    versions, current, runs = (metadata.tables[n] for n in ("template_versions", "template_current", "runs"))
    with engine.connect() as conn:
        now = conn.execute(select(current.c.version).where(current.c.org_id == org_id)).scalar_one_or_none()
        later = conn.execute(select(versions.c.version).where(
            versions.c.org_id == org_id, versions.c.version > base).limit(1)).first()
        tickets = conn.execute(select(runs.c.run_id).where(
            runs.c.org_id == org_id, runs.c.agent_id == reset_template_tests.PLATFORM_AGENT_ID).limit(1)).first()
    return now != base or later is not None or tickets is not None


def clear_user_data(engine, org_id: str, *, keep_memory: bool, yes: bool) -> None:
    tables = USER_DATA_TABLES + (() if keep_memory else MEMORY_TABLES)
    with engine.begin() as conn:
        selected: dict[str, dict] = {}
        for name in tables:
            table = metadata.tables[name]
            _add_rows(conn, selected, table, table.c.org_id == org_id)
        _close(conn, selected)  # bình luận ticket, version artifact… theo foreign key
        counters = metadata.tables["ticket_counters"]
        _add_rows(conn, selected, counters, counters.c.org_id == org_id)
        digests = {row["html_sha256"] for row in selected.get("artifact_versions", {}).values() if row.get("html_sha256")}
        if not any(selected.values()):
            print("  (không có)")
            return
        _delete(conn, selected, yes=yes)
        if not yes:
            conn.rollback()
    if yes and digests:
        print(f"  đã xóa {BlobGarbageCollector(engine).collect(org_id, digests)} blob HTML artifact")


@system_entry("cli: dọn dữ liệu demo của các org được chọn")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Đưa org demo về trạng thái sạch (chỉ local/test).")
    parser.add_argument("--org", action="append", help=f"org (lặp lại được; mặc định {', '.join(DEFAULT_ROOT_ORGS)} "
                                                        "và các space con)")
    parser.add_argument("--base", type=int, help="version Template giữ lại (chỉ khi chọn đúng một --org)")
    parser.add_argument("--keep-memory", action="store_true", help="giữ memory của agent")
    parser.add_argument("--keep-template", action="store_true", help="không đưa Template về bản gốc")
    parser.add_argument("--yes", action="store_true", help="thực hiện thật (mặc định chỉ in số dòng)")
    parser.add_argument("--force", action="store_true", help="xóa cả khi còn run đang chạy/chờ")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    environment = deployment_environment()
    if environment not in ALLOWED_ENVIRONMENTS:
        print(f"Từ chối: CAI_ENV={environment!r}; script chỉ chạy ở {', '.join(ALLOWED_ENVIRONMENTS)}.", file=sys.stderr)
        return 2
    if args.base is not None and len(args.org or []) != 1:
        print("--base chỉ dùng khi chọn đúng một --org.", file=sys.stderr)
        return 2

    engine = create_admin_engine_from_env()
    with engine.connect() as conn:
        orgs = args.org or default_orgs(conn)
        bases = {org: args.base if args.base is not None else base_version(conn, org) for org in orgs}
    if not orgs:
        print("Không có org nào để dọn.")
        return 1
    print(f"{'THỰC HIỆN' if args.yes else 'Dry run — thêm --yes để thực hiện'}: {', '.join(orgs)}")

    for org in orgs:
        print(f"\n=== {org}")
        print("[1/3] Hội thoại, run, task, đề xuất, thông báo")
        code = clear_conversations.main(["--org", org, "--drop-conversations"]
                                        + (["--yes"] if args.yes else []) + (["--force"] if args.force else []))
        if code not in (0, 1):  # 1 = org không có hội thoại nào
            return code
        print("[2/3] Ticket, artifact đã lưu, workspace" + ("" if args.keep_memory else ", memory của agent"))
        clear_user_data(engine, org, keep_memory=args.keep_memory, yes=args.yes)
        if args.keep_template:
            continue
        if bases[org] is None:
            print("[3/3] Template: org chưa có Template, bỏ qua")
            continue
        if not template_changed(engine, org, bases[org]):
            # Không gọi reset-template: nó đồng bộ lại principal agent theo base và bật lại agent mà platform cố ý tắt
            # (vd trợ lý quản trị ở space không có người giám sát).
            print(f"[3/3] Template: đang ở version {bases[org]}, không có ticket sửa Template, bỏ qua")
            continue
        print(f"[3/3] Template về version {bases[org]}")
        code = reset_template_tests.main(["--org", org, "--base", str(bases[org])] + (["--yes"] if args.yes else []))
        if code != 0:
            return code
    if args.yes:
        print("\nXong. Tải lại trang web (F5) và đăng nhập lại.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
