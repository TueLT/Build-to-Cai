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
Export ghi định nghĩa org đang ghim.

People file lấy từ `--people`, không có thì từ env CAI_PEOPLE_FILE (môi trường thật để file ngoài
git); demo local là `configs/environments/local/people-green-sm.yaml`. Đường dẫn tương đối tính theo thư mục
gọi lệnh (npm đặt INIT_CWD vì `uv --directory` đổi cwd sang backend/).
"""

import argparse
import os
import sys
from pathlib import Path

from persistence.db import create_engine_from_env
from template.errors import Issue, TemplateError
from template.definition import PROBE_ORG, probe_values
from template.loader import load_definition_dir, read_yaml
from template.people import bind_people, load_people_file
from template.store import (
    NoCurrentTemplate, PrincipalConflict, TemplateAlreadySeeded, TemplateManagedByParent, TemplateStore,
)
from template.validate import template_warnings

PEOPLE_FILE_ENV = "CAI_PEOPLE_FILE"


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


def _seed(args) -> int:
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
        stored = TemplateStore(engine).export(args.org, _path(args.directory))
    finally:
        engine.dispose()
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
    seed.add_argument("--actor", default="template-cli", help="ghi vào template_versions.created_by")
    validate = commands.add_parser("validate", help="validate thư mục (kể cả discover tool MCP), không ghi DB")
    validate.add_argument("directory")
    export = commands.add_parser("export", help="ghi định nghĩa org đang ghim ra thư mục rỗng")
    export.add_argument("--org", required=True)
    export.add_argument("directory")
    args = parser.parse_args(argv)
    try:
        return {"seed": _seed, "validate": _validate, "export": _export}[args.command](args)
    except TemplateError as exc:
        print(f"Template không hợp lệ:\n{exc}", file=sys.stderr)
    except (TemplateAlreadySeeded, PrincipalConflict, NoCurrentTemplate, TemplateManagedByParent,
            FileExistsError) as exc:
        print(str(exc), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
