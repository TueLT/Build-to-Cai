"""Sinh `docs/deployment/environment.md` từ registry biến môi trường (Spec 177 §2).

    uv run --directory backend python -m scripts.env_docs

`tests/unit/test_env_registry.py` kiểm file khớp registry: sửa `env_registry.py` thì chạy lại lệnh này.
"""

from __future__ import annotations

from pathlib import Path

from env_registry import ENV_VARS, REMOVED, EnvVar

OUTPUT = Path(__file__).resolve().parents[2] / "docs" / "deployment" / "environment.md"

INTRO = """# Biến môi trường của deployment

<!-- Sinh từ backend/env_registry.py bằng `uv run --directory backend python -m scripts.env_docs`; không sửa tay. -->

Theo [Spec 177](../specs/177-config-out-of-env.md): environment chỉ giữ cấu hình khác nhau giữa các deployment (chỗ ở,
secret, tích hợp nào bật). `.env.example` liệt kê đúng các biến ở mục "Biến của deployment" dưới đây.

- **Thiết lập của tổ chức** (múi giờ, giờ làm việc, ngày làm việc, hạn duyệt) nằm trong app ở Cài đặt › Tổ chức, mỗi tổ
  chức một giá trị; env không ghi đè.
- **Giới hạn của deployment** có mặc định trong code; đặt biến để ghi đè rồi khởi động lại API và worker.
- **Thông số tinh chỉnh** (polling, retry, trần context…) là mặc định trong code, giống nhau ở mọi deployment; danh sách và
  giá trị ở `backend/env_registry.py`. Env ghi đè chỉ để test hoặc xử lý sự cố.
- Biến đã bỏ còn đặt thì API và worker ghi một cảnh báo lúc khởi động và bỏ qua giá trị.
"""


def _cell(value: str | None) -> str:
    return (value or "").replace("|", "\\|")


def _groups(kind: str) -> dict[str, list[tuple[str, EnvVar]]]:
    groups: dict[str, list[tuple[str, EnvVar]]] = {}
    for name, var in ENV_VARS.items():
        if var.kind == kind:
            groups.setdefault(var.group, []).append((name, var))
    return groups


def render() -> str:
    lines = [INTRO, "## Biến của deployment", ""]
    for group, items in _groups("deployment").items():
        lines += [f"### {group}", "", "| Biến | Bắt buộc | Secret | Mặc định | Ý nghĩa |", "|---|---|---|---|---|"]
        lines += [f"| `{name}` | {'có' if var.required else ''} | {'có' if var.secret else ''} | {_cell(var.default)} | "
                  f"{_cell(var.note)} |" for name, var in items]
        lines.append("")
    lines += ["## Giới hạn của deployment", ""]
    for group, items in _groups("limit").items():
        lines += [f"### {group}", "", "| Biến | Mặc định | Ý nghĩa |", "|---|---|---|"]
        lines += [f"| `{name}` | {_cell(var.default) or '(trống)'} | {_cell(var.note)} |" for name, var in items]
        lines.append("")
    lines += ["## Biến đã bỏ", "", "| Biến | Thay bằng |", "|---|---|"]
    lines += [f"| `{name}` | {_cell(target)} |" for name, target in REMOVED.items()]
    return "\n".join(lines) + "\n"


def main() -> None:
    OUTPUT.write_text(render(), encoding="utf-8")
    print(f"đã ghi {OUTPUT}")


if __name__ == "__main__":
    main()
