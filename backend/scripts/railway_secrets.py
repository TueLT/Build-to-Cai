"""Đặt secret của cAI trên Railway (Spec 105 §5) từ máy owner, bằng Railway CLI đã `railway link` vào project.

    uv run --directory backend python -m scripts.railway_secrets [--service api] [--rotate NAME] [--redeploy]

Danh sách nằm ở .railway/secrets.json (service giữ secret → tên biến → cách có giá trị); mọi biến của deployment ở
docs/deployment/environment.md (Spec 177). Với mỗi biến service chưa có:
`generate` thì sinh ngẫu nhiên (hex32, fernet, base64-32), `provide` thì hỏi owner (không hiện ký tự gõ; `optional` để
trống thì bỏ qua). Biến đã có giữ nguyên, trừ khi nêu ở `--rotate`. Giá trị đi qua stdin của
`railway variable set --stdin --skip-deploys`, không nằm trong tham số dòng lệnh, file hay log; script chỉ in tên biến.

Không xoay vòng được bằng script: `CAI_LOCAL_ENVELOPE_KEY` (đổi là mất khóa của dữ liệu đã mã hóa; xoay bằng
`CAI_LOCAL_ENVELOPE_KEY_PREVIOUS`, docs/deployment/railway/README.md) và `*_STORE_KEY` (token connector đã lưu không mở
được, mọi tài khoản phải kết nối lại).

`--redeploy`: đặt xong thì `railway redeploy` các service backend để process đọc giá trị mới (Railway chỉ áp biến khi
deploy).
"""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import secrets
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from cryptography.fernet import Fernet

REPO = Path(__file__).resolve().parents[2]
SECRETS_FILE = REPO / ".railway" / "secrets.json"
GENERATORS: dict[str, Callable[[], str]] = {
    "hex32": lambda: secrets.token_hex(32),
    "fernet": lambda: Fernet.generate_key().decode(),
    "base64-32": lambda: base64.b64encode(os.urandom(32)).decode(),
}
# Đổi là mất dữ liệu đã mã hóa bằng khóa cũ.
DATA_KEYS = ("CAI_LOCAL_ENVELOPE_KEY",)
DATA_KEY_SUFFIX = "_STORE_KEY"
# db-admin trước (đổi mật khẩu role và migrate), rồi các service dùng secret.
REDEPLOY_ORDER = ("db-admin", "api", "worker", "mcp-google", "mcp-meta", "mcp-tiktok", "mcp-google-marketing", "mcp-web")

Runner = Callable[[list[str], str | None], str]


class SecretsError(RuntimeError):
    """Lỗi cấu hình hoặc của Railway CLI; thông điệp không chứa giá trị secret."""


@dataclass
class Report:
    set_names: dict[str, list[str]] = field(default_factory=dict)
    kept: dict[str, list[str]] = field(default_factory=dict)
    skipped: dict[str, list[str]] = field(default_factory=dict)

    def add(self, bucket: dict[str, list[str]], service: str, name: str) -> None:
        bucket.setdefault(service, []).append(name)


def load_spec(path: Path = SECRETS_FILE) -> dict[str, dict[str, dict[str, str]]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    spec = {service: names for service, names in raw.items() if not service.startswith("$")}
    for service, names in spec.items():
        for name, entry in names.items():
            if entry.get("generate") not in (None, *GENERATORS) or ("generate" in entry) == ("provide" in entry):
                raise SecretsError(f"{path.name}: {service}.{name} cần đúng một trong generate ({', '.join(GENERATORS)}) "
                                   "hoặc provide")
            if entry.get("provide") not in (None, "required", "optional"):
                raise SecretsError(f"{path.name}: {service}.{name}: provide phải là required hoặc optional")
    return spec


def is_data_key(name: str) -> bool:
    return name in DATA_KEYS or name.endswith(DATA_KEY_SUFFIX)


def railway_runner(binary: str = "railway") -> Runner:
    def run(args: list[str], stdin: str | None) -> str:
        try:
            result = subprocess.run([binary, *args], input=stdin, capture_output=True, text=True, cwd=REPO,
                                    timeout=120, check=False)
        except FileNotFoundError:
            raise SecretsError(f"không tìm thấy `{binary}`: cài Railway CLI rồi `railway link` trong thư mục repo") from None
        if result.returncode != 0:
            # stderr của CLI không chứa giá trị (giá trị chỉ đi qua stdin); vẫn chỉ in dòng cuối.
            last = (result.stderr.strip().splitlines() or ["không có thông báo"])[-1]
            raise SecretsError(f"`railway {' '.join(args[:2])}` lỗi: {last}")
        return result.stdout
    return run


def existing_names(run: Runner, service: str) -> set[str]:
    """Tên biến service đang có (`railway variable list --json`); bỏ giá trị ngay khi đọc."""
    output = run(["variable", "list", "--service", service, "--json"], None)
    try:
        data = json.loads(output or "{}")
    except json.JSONDecodeError:
        raise SecretsError(f"`railway variable list` của {service} không trả JSON (CLI quá cũ?)") from None
    if isinstance(data, dict):
        return {str(key) for key in data}
    if isinstance(data, list):
        return {str(item.get("name") or item.get("key")) for item in data if isinstance(item, dict)}
    raise SecretsError(f"`railway variable list` của {service}: định dạng lạ")


def ask(prompt: Callable[[str], str], service: str, name: str, entry: dict[str, str]) -> str | None:
    required = entry["provide"] == "required"
    label = f"{service} · {name}{'' if required else ' (tùy chọn, Enter để bỏ qua)'}"
    if entry.get("help"):
        label += f" — {entry['help']}"
    while True:
        value = prompt(f"{label}: ").strip()
        if value or not required:
            return value or None
        print(f"  {name} là bắt buộc.", file=sys.stderr)


def apply(spec: dict[str, dict[str, dict[str, str]]], run: Runner, prompt: Callable[[str], str], *,
          services: list[str] | None = None, rotate: frozenset[str] = frozenset()) -> Report:
    unknown = set(services or ()) - set(spec)
    if unknown:
        raise SecretsError(f"service không có trong secrets.json: {', '.join(sorted(unknown))}")
    known = {name for names in spec.values() for name in names}
    if rotate - known:
        raise SecretsError(f"biến không có trong secrets.json: {', '.join(sorted(rotate - known))}")
    locked = sorted(name for name in rotate if is_data_key(name))
    if locked:
        raise SecretsError(f"không xoay vòng {', '.join(locked)} bằng script này (mất dữ liệu đã mã hóa); xem "
                           "docs/deployment/railway/README.md")
    report = Report()
    for service in services or list(spec):
        present = existing_names(run, service)
        for name, entry in spec[service].items():
            if name in present and name not in rotate:
                report.add(report.kept, service, name)
                continue
            value = GENERATORS[entry["generate"]]() if "generate" in entry else ask(prompt, service, name, entry)
            if value is None:
                report.add(report.skipped, service, name)
                continue
            run(["variable", "set", "--service", service, name, "--stdin", "--skip-deploys"], value)
            report.add(report.set_names, service, name)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Đặt secret của cAI trên Railway (Spec 105 §5).")
    parser.add_argument("--service", action="append", help="chỉ service này (lặp lại được)")
    parser.add_argument("--rotate", action="append", default=[], help="sinh/nhập lại biến này dù đã có")
    parser.add_argument("--redeploy", action="store_true", help="redeploy các service backend sau khi đặt")
    parser.add_argument("--railway", default="railway", help="đường dẫn Railway CLI")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    run = railway_runner(args.railway)
    try:
        report = apply(load_spec(), run, getpass.getpass, services=args.service, rotate=frozenset(args.rotate))
    except SecretsError as error:
        print(f"railway-secrets: {error}", file=sys.stderr)
        return 1
    for title, bucket in (("đã đặt", report.set_names), ("giữ nguyên", report.kept), ("bỏ qua", report.skipped)):
        for service, names in bucket.items():
            print(f"{service}: {title} {', '.join(names)}")
    if args.redeploy and report.set_names:
        for service in REDEPLOY_ORDER:
            try:
                run(["redeploy", "--service", service, "--yes"], None)
                print(f"{service}: đã yêu cầu redeploy")
            except SecretsError as error:
                print(f"railway-secrets: {error}", file=sys.stderr)
                return 1
    elif report.set_names:
        print("Railway chỉ áp biến khi deploy: chạy lại với --redeploy, hoặc Deploy trong dashboard.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
