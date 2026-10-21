"""Mở space khai trong file (Spec 087 §11, chỉ `CAI_ENV=local|test|demo`).

Chạy (từ root):
    npm run space:open -- configs/environments/local/spaces-green-sm.yaml [--skip-existing]

File YAML:
    parent: org gốc (org cha của các space)
    actor: người giữ `space.manage` ở org gốc; space mở dưới quyền người này, audit như khi bấm ở tab Spaces
    spaces:
      - name: tên space (id space = `<parent>-<tên không dấu>`)
        template_id: Template org gốc sở hữu
        version: version định nghĩa (bỏ trống = mới nhất)
        slots: file giá trị slot `tên_slot: giá trị` (đường dẫn tính theo file này), như `template:seed --slots`
        members: [{member_id, role_ids}]  # người của org gốc, không gồm người quản lý space

Mỗi space mở bằng đúng `SpaceServices.open` của `POST /admin/spaces` (kiểm `space.manage` ở org gốc, chỉ người của org
gốc, agent thiếu người giám sát thì tắt), rồi thử làm mới corpus Drive như seed (chưa đọc được Drive → corpus `pending`,
mở space vẫn thành công). Space cùng tên đã có dưới org gốc → lỗi; `--skip-existing` bỏ qua (dev:all: không bao giờ mở
lại hay ghi đè space admin đã sửa ở tab Spaces). Space ghim version định nghĩa lúc mở: Template của org gốc đổi sau đó thì
space giữ version cũ tới khi admin bấm "Nâng lên vN".

`--upgrade` (cùng `--skip-existing`): space đã có mà ghim version cũ hơn version mới nhất của định nghĩa thì nâng lên version
đó bằng đúng `SpaceServices.update` của nút "Nâng lên vN" (giữ người, giá trị slot). dev:all chỉ truyền khi vừa seed version
định nghĩa mới từ thư mục Template (Spec 087 §11, 19/10/2026: org gốc không chạy Template làm việc, chỉ space chạy).
"""

import argparse
import os
import sys
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from api.errors import ApiError
from api.schemas.spaces import OpenSpaceCommand, SpaceMemberInput, UpdateSpaceCommand
from persistence.db import create_admin_engine_from_env
from persistence.schema import orgs, template_current
from task_services.org_context import acting_in_org
from task_services.platform import Conflict, Denied, NotFound, PlatformServices
from task_services.spaces import SpaceServices
from template.errors import Issue, TemplateError
from template.loader import read_yaml
from template.repository import policy_repository
from template.store import latest_definition
from persistence.tenancy import system_entry


class SpaceEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    template_id: str
    version: int | None = Field(default=None, ge=1)
    slots: str | None = None
    members: list[SpaceMemberInput] = Field(default_factory=list)


class SpacesFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parent: str
    actor: str
    spaces: list[SpaceEntry]


def _path(value: str, base: Path | None = None) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return (base or Path(os.environ.get("INIT_CWD", os.getcwd()))) / path


def _yaml(path: Path):
    data, issues = read_yaml(path, path.name)
    if issues:
        raise TemplateError(issues)
    return data


def load_spaces_file(path: Path) -> tuple[SpacesFile, dict[str, dict[str, str]]]:
    """File space + giá trị slot của từng space (theo tên)."""
    try:
        spec = SpacesFile.model_validate(_yaml(path))
    except ValidationError as exc:
        raise TemplateError([Issue(path.name, "", str(exc))]) from exc
    slots: dict[str, dict[str, str]] = {}
    for entry in spec.spaces:
        values = _yaml(_path(entry.slots, path.parent)) if entry.slots else {}
        if not isinstance(values, dict) or not all(isinstance(key, str) for key in values):
            raise TemplateError([Issue(entry.slots or path.name, "", "cần mapping tên_slot: giá trị")])
        slots[entry.name] = values
    return spec, slots


def _upgrade(engine, services: SpaceServices, spec: SpacesFile, org_id: str) -> int | None:
    """Nâng space đã có lên version mới nhất của định nghĩa (nút "Nâng lên vN"); None khi đã ở version đó."""
    with engine.connect() as conn:
        pinned = conn.execute(select(orgs.c.template_id, orgs.c.template_version, template_current.c.version)
                              .join(template_current, template_current.c.org_id == orgs.c.org_id)
                              .where(orgs.c.org_id == org_id)).one()
        latest = latest_definition(conn, spec.parent, pinned.template_id)
    if latest is None or pinned.template_version >= latest.version:
        return None
    body = UpdateSpaceCommand(version=latest.version, expected_template_version=pinned.version)
    with acting_in_org(spec.parent):
        services.update(spec.actor, org_id, body, idempotency_key=f"space-file:{org_id}:upgrade:{latest.version}")
    return latest.version


def open_spaces(engine, spec: SpacesFile, slots: dict[str, dict[str, str]], *, skip_existing: bool,
                refresh: bool = True, upgrade: bool = False) -> list[str]:
    """Mở từng space chưa có; trả id các space vừa mở. `upgrade`: space đã có thì nâng lên version định nghĩa mới nhất."""
    services = SpaceServices(PlatformServices(engine, policies=policy_repository(engine)))
    opened = []
    for entry in spec.spaces:
        with engine.connect() as conn:
            existing = conn.execute(select(orgs.c.org_id).where(
                orgs.c.parent_org_id == spec.parent, orgs.c.name == entry.name)).scalar_one_or_none()
        if existing is not None:
            if not skip_existing:
                raise Conflict(f"Org {spec.parent} đã có space '{entry.name}' ({existing}); không mở lại")
            version = _upgrade(engine, services, spec, existing) if upgrade else None
            print(f"Đã nâng space '{entry.name}' ({existing}) lên v{version}" if version is not None
                  else f"Bỏ qua space '{entry.name}': đã có ({existing})")
            continue
        body = OpenSpaceCommand(name=entry.name, template_id=entry.template_id, version=entry.version,
                                slot_values=slots[entry.name], members=entry.members)
        with acting_in_org(spec.parent):
            receipt = services.open(spec.actor, body, idempotency_key=f"space-file:{spec.parent}:{entry.name}")
        off = receipt["disabled_agents"]
        print(f"Đã mở space {receipt['org_id']} ('{entry.name}') từ {entry.template_id}: version "
              f"{receipt['template_version']}" + (f"; agent tắt (thiếu người giám sát): {', '.join(off)}" if off else ""))
        opened.append(receipt["org_id"])
        if refresh:
            with acting_in_org(spec.parent):
                result = services.refresh_corpora(spec.actor, receipt["org_id"])
            for item in result["items"]:
                state = (f"đã nạp {item['documents']} tài liệu" if item["ok"]
                         else f"pending ({item['error_code']}) {item['hint'] or ''}".rstrip())
                print(f"  corpus {item['corpus_id']}: {state}")
    return opened


@system_entry("cli: mở space theo file của người vận hành")
def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="open-spaces", description="Mở space khai trong file (Spec 087 §11)")
    parser.add_argument("file")
    parser.add_argument("--skip-existing", action="store_true", help="space cùng tên đã có thì bỏ qua (exit 0)")
    parser.add_argument("--upgrade", action="store_true",
                        help="với --skip-existing: space đã có thì nâng lên version định nghĩa mới nhất")
    args = parser.parse_args(argv)
    try:
        spec, slots = load_spaces_file(_path(args.file))
    except TemplateError as exc:
        print(f"File space không hợp lệ:\n{exc}", file=sys.stderr)
        return 1
    engine = create_admin_engine_from_env()
    try:
        open_spaces(engine, spec, slots, skip_existing=args.skip_existing, upgrade=args.upgrade)
    except ApiError as exc:
        print(f"Không mở được space: {exc.code}: {exc.message}", file=sys.stderr)
        return 1
    except (Conflict, Denied, NotFound) as exc:
        print(f"Không mở được space: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
