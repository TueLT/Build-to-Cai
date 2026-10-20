"""Lệnh seed/export Template (Spec 009 §1).

Từ root: `npm run template:seed -- <dir> --org <org_id> [--people <file>] [--slots <file>]
[--force-new-version | --skip-existing]`, `npm run template:validate -- <dir>` (không ghi DB) và
`npm run template:export -- --org <org_id> <dir>` (cần CAI_DATABASE_URL trong .env). Seed và validate discover
manifest tool MCP (Spec 012 §3) nên MCP server của binding `mcp` phải truy cập được.
Seed xong thì thử nạp corpus nguồn Drive (`workspace_drive`, Spec 032) qua MCP server Google; chưa đọc được thì corpus
`pending` (seed vẫn thành công), làm mới sau ở trang Kết nối.
`npm run template:seed-fixtures` seed Template fixture test `_sample` + `_sample_b` (backend/tests/fixtures) với people
file fixture, bỏ qua org đã có Template (`--skip-existing`: DB là nguồn sự thật, không ghi đè bản đã sửa qua editor).
Trực tiếp: `uv run --directory backend python -m template.cli seed ...`.

Spec 087: thư mục là định nghĩa (định dạng 3, không có `org_id`); seed dựng định nghĩa cho `--org` với giá trị slot từ
`--slots` (file YAML `tên_slot: giá trị`, bắt buộc khi Template khai slot bắt buộc) và ghi cả định nghĩa lẫn bản dựng.
Export ghi định nghĩa org đang ghim (`--template <id>`: định nghĩa org sở hữu mà không dùng). `--definition-only` thêm
định nghĩa cho org gốc sở hữu mà không dùng (Template để mở space, sửa ở màn Template bằng bộ chọn Template): không ghim,
không dựng, không cần `--people`/`--slots`.

Spec 089: `npm run org:create -- --org <org_id> --name "<tên>" --admin <principal_id> --admin-name "<tên admin>"
[--admin-email <email>] [--template <dir>] [--skip-existing]` tạo org mới từ Template khởi đầu (`templates/starter`): thay
`template_id` (org bỏ tiền tố `org-`) và `name` (khi có `--name`), seed cho org với admin là người duy nhất (role `org-admin`), và liên kết
email Google của admin (cắt vòng "cần admin để liên kết admin"). Thay cho `--admin*` có thể đưa `--people <file>` (người của
org trong file, phải có người giữ `org-admin`; dev local dùng `people-new-org.yaml`). Org đã có Template → lỗi
(`--skip-existing`: exit 0, không bao giờ seed lại để giữ Template admin đã dựng).

Spec 087 §11 (sửa 19/10/2026): org gốc chỉ chạy Template quản trị, Template làm việc là định nghĩa cho space.
`--replace-template <template_id>`: org đang chạy đúng Template đó (vd org-green-sm chạy `green_sm_fleet` trước thay đổi này)
thì chuyển sang Template khởi đầu bằng một version mới; Template cũ ở lại làm định nghĩa org sở hữu (mở/nâng space từ nó),
agent của nó tắt ở org gốc, dữ liệu không bị xóa. Org đang chạy Template khác → như `--skip-existing`/lỗi ở trên.

People file lấy từ `--people`, không có thì từ env CAI_PEOPLE_FILE (môi trường thật để file ngoài
git); demo local là `configs/environments/local/people-green-sm.yaml`. Đường dẫn tương đối tính theo thư mục
gọi lệnh (npm đặt INIT_CWD vì `uv --directory` đổi cwd sang backend/).
"""

import argparse
import dataclasses
import os
import sys
from pathlib import Path

from sqlalchemy import insert, select

from persistence.audit import append_audit
from persistence.db import create_engine_from_env
from persistence.google_identities import normalize_email
from persistence.schema import google_identities, orgs
from template.errors import Issue, TemplateError
from template.definition import PROBE_ORG, probe_values
from template.loader import load_definition_dir, read_yaml
from template.people import PeopleFile, Person, bind_people, load_people_file
from template.repository import current_pin
from template.store import (
    NoCurrentTemplate, PrincipalConflict, TemplateAlreadySeeded, TemplateInUse, TemplateManagedByParent, TemplateStore,
)
from template.validate import template_warnings

PEOPLE_FILE_ENV = "CAI_PEOPLE_FILE"
# Spec 089: Template khởi đầu của org mới (tài sản của deployment) và role quản trị nó phải khai.
STARTER_DIR = Path(__file__).resolve().parents[2] / "templates" / "starter"
ADMIN_ROLE = "org-admin"
ORG_PREFIX = "org-"


def _path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else Path(os.environ.get("INIT_CWD", os.getcwd())) / path


def _slot_values(value: str | None) -> dict[str, str]:
    if not value:
        return {}
    path = _path(value)
    data, issues = read_yaml(path, path.name)
    if issues:
        raise TemplateError(issues)
    if not isinstance(data, dict) or not all(isinstance(key, str) for key in data):
        raise TemplateError([Issue(path.name, "", "cần mapping tên_slot: giá trị")])
    return data


def _print_warnings(template) -> None:
    """Cảnh báo không chặn (Spec 039: binding chỉ khác phạm vi, phạm vi agent thừa)."""
    for issue in template_warnings(template):
        print(f"Cảnh báo: {issue}")


def _seed_definition(args) -> int:
    """Spec 087 §5: thêm định nghĩa org gốc sở hữu nhưng không dùng (Template cho space); không cần people/slot."""
    definition = load_definition_dir(_path(args.directory))
    template = definition.render(args.org, probe_values(definition.slots))
    _print_warnings(template)
    engine = create_engine_from_env()
    try:
        result = TemplateStore(engine).add_definition(template, definition, created_by=args.actor)
    finally:
        engine.dispose()
    if result.created:
        print(f"Đã thêm định nghĩa {result.template_id} v{result.version} cho org {result.org_id} (org không dùng; "
              f"mở space từ nó ở tab Spaces), digest {result.digest}")
    else:
        print(f"Định nghĩa {result.template_id} không đổi (v{result.version}), không ghi gì")
    return 0


def _seed(args) -> int:
    if args.definition_only:
        return _seed_definition(args)
    people_arg = args.people or os.environ.get(PEOPLE_FILE_ENV)
    if not people_arg:
        print(f"Cần --people hoặc {PEOPLE_FILE_ENV} để gắn người vào role", file=sys.stderr)
        return 1
    definition = load_definition_dir(_path(args.directory))
    slot_values = _slot_values(args.slots)
    template = definition.render(args.org, slot_values)
    _print_warnings(template)
    people_path = _path(people_arg)
    profiles = bind_people(load_people_file(people_path), template, label=people_path.name)
    engine = create_engine_from_env()
    try:
        result = TemplateStore(engine).seed(
            template, profiles, created_by=args.actor, force_new_version=args.force_new_version,
            definition=definition, slot_values=slot_values,
        )
        print(f"Đã seed {result.template_id} vào org {result.org_id}: version {result.version}, "
              f"{result.members} member, digest {result.digest}")
        _load_drive_corpora(engine, template, actor=args.actor)
    except TemplateAlreadySeeded as exc:
        if not args.skip_existing:
            raise
        print(f"Bỏ qua {template.template_id}: {exc}")
        return 0
    finally:
        engine.dispose()
    return 0


def _load_drive_corpora(engine, template, *, actor: str) -> None:
    """Spec 032 §1: thử nạp corpus nguồn Drive ngay sau seed; lỗi (org chưa kết nối Google, thiếu biến thư mục…) không
    làm seed thất bại — corpus ở trạng thái `pending`, admin kết nối Google rồi làm mới ở trang Kết nối."""
    from knowledge.drive_corpus import HINTS, refresh_all
    from task_services.corpora import embedder_from_env

    for summary in refresh_all(engine, template, actor=actor, embedder=embedder_from_env()):
        if summary["ok"]:
            print(f"  corpus {summary['corpus_id']}: đã nạp {summary['documents']} tài liệu ({summary['snapshot_id']})")
        else:
            hint = HINTS.get(summary.get("error_code") or "", "")
            print(f"  corpus {summary['corpus_id']}: pending ({summary.get('error_code')}) {hint}".rstrip())


class OrgCreateError(RuntimeError):
    """Không tạo được org (Spec 089): org đã có Template, email đã thuộc người khác, Template thiếu role quản trị."""


def _create_org(args) -> int:
    """Tạo org mới từ Template khởi đầu (Spec 089 §2); seed như `template:seed`, rồi liên kết email Google của admin."""
    definition = load_definition_dir(_path(args.template) if args.template else STARTER_DIR)
    template_id = args.org.removeprefix(ORG_PREFIX) or args.org
    definition = dataclasses.replace(
        definition, content={**definition.content, "template_id": template_id, **({"name": args.name} if args.name else {})})
    template = definition.render(args.org)
    if ADMIN_ROLE not in {role.role_id for role in template.roles}:
        raise OrgCreateError(f"Template {args.template or STARTER_DIR} không khai role {ADMIN_ROLE}")
    if args.people:
        people_path = _path(args.people)
        people, label = load_people_file(people_path), people_path.name
        if not any(p.org_id == args.org and ADMIN_ROLE in p.role_ids for p in people.people):
            raise OrgCreateError(f"{label} không có người nào của {args.org} giữ role {ADMIN_ROLE}")
    elif args.admin and args.admin_name:
        people = PeopleFile(people=(Person(principal_id=args.admin, display_name=args.admin_name, org_id=args.org,
                                           role_ids=(ADMIN_ROLE,)),))
        label = "--admin"
    else:
        raise OrgCreateError("Cần --admin và --admin-name (admin đầu tiên), hoặc --people")
    profiles = bind_people(people, template, label=label)
    if args.admin_email and not args.admin:
        raise OrgCreateError("--admin-email đi cùng --admin")
    email = normalize_email(args.admin_email) if args.admin_email else None
    engine = create_engine_from_env()
    try:
        with engine.connect() as conn:
            pin = current_pin(conn, args.org)
            running = conn.execute(select(orgs.c.template_id).where(orgs.c.org_id == args.org)).scalar_one_or_none()
            owner = None if email is None else conn.execute(
                select(google_identities.c.org_id, google_identities.c.principal_id)
                .where(google_identities.c.email == email)).one_or_none()
        replacing = pin is not None and args.replace_template is not None and running == args.replace_template
        if pin is not None and not replacing:
            if args.skip_existing:
                print(f"Bỏ qua org {args.org}: đã có Template (version {pin.version})")
                return 0
            raise OrgCreateError(f"Org {args.org} đã có Template (version {pin.version}); không tạo lại")
        if owner is not None:
            raise OrgCreateError(f"Email {email} đã được gán cho {owner.principal_id} (org {owner.org_id})")
        # Spec 087 §7: principals có khóa (principal_id, org_id), nên nhiều org dùng chung id agent của Template này.
        result = TemplateStore(engine).seed(template, profiles, created_by=args.actor, definition=definition,
                                            slot_values={}, force_new_version=replacing)
        if replacing:
            print(f"Đã chuyển org {result.org_id} sang Template quản trị {template_id} (version {result.version}); "
                  f"{args.replace_template} ở lại làm định nghĩa của org, mở/nâng space từ nó ở tab Spaces")
            return 0
        if email is not None:
            with engine.begin() as conn:
                conn.execute(insert(google_identities).values(
                    org_id=args.org, principal_id=args.admin, email=email, updated_by=args.actor))
                append_audit(conn, org_id=args.org, actor_id=args.actor, event="identity.google_linked",
                             resource_type="identity", resource_id=args.admin, decision="allow",
                             reason_code="email_set")
        admins = [p.principal_id for p in people.people if p.org_id == args.org and ADMIN_ROLE in p.role_ids]
        print(f"Đã tạo org {result.org_id} từ Template {template_id}: version {result.version}, admin {', '.join(admins)}"
              + (f" (Google {email})" if email else ""))
    finally:
        engine.dispose()
    return 0


def _validate(args) -> int:
    definition = load_definition_dir(_path(args.directory))
    template = definition.render(PROBE_ORG, probe_values(definition.slots))
    _print_warnings(template)
    manifests = ", ".join(f"{m.tool_id} → {m.remote_tool} @ {m.server_origin}" for m in template.tool_manifests)
    slots = ", ".join(f"{name} ({slot.type}{'' if slot.required else ', tùy chọn'})"
                      for name, slot in definition.slots.items())
    print(f"Template {template.template_id} hợp lệ, digest định nghĩa {definition.digest}"
          + (f"; slot: {slots}" if slots else "") + (f"; manifest tool MCP: {manifests}" if manifests else ""))
    return 0


def _export(args) -> int:
    engine = create_engine_from_env()
    try:
        stored = TemplateStore(engine).export(args.org, _path(args.directory), args.template)
    finally:
        engine.dispose()
    if args.template and args.template != stored.template.template_id:
        print(f"Đã export định nghĩa {args.template} (version mới nhất) của org {stored.org_id} ra {args.directory}")
    else:
        print(f"Đã export org {stored.org_id} version {stored.version} (digest {stored.digest}) ra {args.directory}")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="cai-template")
    commands = parser.add_subparsers(dest="command", required=True)
    seed = commands.add_parser("seed", help="validate rồi ghi Template thành version mới")
    seed.add_argument("directory")
    seed.add_argument("--org", required=True)
    seed.add_argument("--people")
    seed.add_argument("--slots", help="file YAML giá trị slot của org (Spec 087)")
    mode = seed.add_mutually_exclusive_group()
    mode.add_argument("--force-new-version", action="store_true")
    mode.add_argument("--skip-existing", action="store_true",
                      help="org đã có Template thì bỏ qua (exit 0), không tạo version mới")
    mode.add_argument("--definition-only", action="store_true",
                      help="chỉ thêm định nghĩa cho org gốc sở hữu mà không dùng (Template cho space, Spec 087 §5)")
    seed.add_argument("--actor", default="template-cli", help="ghi vào template_versions.created_by")
    create = commands.add_parser("create-org", help="tạo org mới từ Template khởi đầu, kèm admin đầu tiên (Spec 089)")
    create.add_argument("--org", required=True)
    create.add_argument("--name", help="tên hiển thị của org (name của Template; mặc định giữ tên của Template khởi đầu)")
    create.add_argument("--admin", help="principal_id của admin đầu tiên (role org-admin)")
    create.add_argument("--admin-name", help="tên hiển thị của admin đầu tiên")
    create.add_argument("--admin-email", help="email Google của admin (để đăng nhập Google được ngay)")
    create.add_argument("--people", help="people file thay cho --admin/--admin-name (người của org, có người giữ org-admin)")
    create.add_argument("--template", help=f"thư mục định nghĩa Template khởi đầu (mặc định templates/{STARTER_DIR.name})")
    create.add_argument("--skip-existing", action="store_true", help="org đã có Template thì bỏ qua (exit 0)")
    create.add_argument("--replace-template", metavar="TEMPLATE_ID",
                        help="org đang chạy đúng Template này thì chuyển sang Template khởi đầu; Template cũ ở lại làm "
                             "định nghĩa cho space (Spec 087 §11)")
    create.add_argument("--actor", default="org-cli", help="ghi vào created_by và audit")
    validate = commands.add_parser("validate", help="validate thư mục (kể cả discover tool MCP), không ghi DB")
    validate.add_argument("directory")
    export = commands.add_parser("export", help="ghi định nghĩa org đang ghim ra thư mục rỗng")
    export.add_argument("--org", required=True)
    export.add_argument("--template", help="Template org sở hữu mà không dùng (mặc định Template org đang ghim)")
    export.add_argument("directory")
    args = parser.parse_args(argv)
    try:
        return {"seed": _seed, "create-org": _create_org, "validate": _validate, "export": _export}[args.command](args)
    except TemplateError as exc:
        print(f"Template không hợp lệ:\n{exc}", file=sys.stderr)
    except (TemplateAlreadySeeded, PrincipalConflict, NoCurrentTemplate, TemplateManagedByParent, TemplateInUse,
            FileExistsError, OrgCreateError) as exc:
        print(str(exc), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
