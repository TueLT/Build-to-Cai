"""Đường dẫn Template và people file chỉ dùng cho test.

`templates/` của repo chỉ chứa Template thật (`green_sm_fleet`). Các Template mẫu `_sample`, `_sample_b`,
`_sample_debate`, `_sample_files`, `_sample_sandbox` là fixture của test platform (cô lập hai org, tool MCP fixture,
tranh luận, file đính kèm, sandbox…) và nằm ở `backend/tests/fixtures/templates/`; người tổng hợp của chúng ở
`backend/tests/fixtures/people/people.yaml`. Không chứa người thật.
"""

from pathlib import Path

import yaml

from template import loader
from template.model import Template

REPO = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURE_TEMPLATES = FIXTURES / "templates"
FIXTURE_PEOPLE = FIXTURES / "people" / "people.yaml"

# Spec 087: thư mục Template là định nghĩa (không có `org_id`); org nhận lúc dựng. Mỗi Template fixture (và Template
# thật) dựng cho đúng org mà `template:seed-fixtures` / `npm run dev:all` seed nó vào; bản export hoặc biến thể trong
# tmp_path giữ `template_id` nên dùng cùng org. Template lạ (test lỗi YAML…) dựng cho `org-test`.
FIXTURE_ORGS = {
    "_sample": "org-sample",
    "_sample_b": "org-sample-b",
    "_sample_debate": "org-sample-debate",
    "_sample_files": "org-sample-files",
    "_sample_sandbox": "org-sample-sandbox",
    "green_sm_fleet": "org-green-sm",
}


# Giá trị slot mà org của Template dùng khi seed (Spec 087 §11): green_sm_fleet khai thư mục Drive là slot, org gốc
# org-green-sm điền `env:GSM_DRIVE_*` từ file slot của dev local.
FIXTURE_SLOTS = {"green_sm_fleet": REPO / "configs" / "environments" / "local" / "slots-green-sm.yaml"}


def _template_id(directory: Path) -> str:
    try:
        data = yaml.safe_load((Path(directory) / "template.yaml").read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        data = None
    return str(data.get("template_id") or "") if isinstance(data, dict) else ""


def fixture_org(directory: Path) -> str:
    return FIXTURE_ORGS.get(_template_id(directory), "org-test")


def fixture_slots(directory: Path) -> dict[str, str]:
    path = FIXTURE_SLOTS.get(_template_id(directory))
    return yaml.safe_load(path.read_text(encoding="utf-8")) if path is not None else {}


def load_template_dir(directory: Path, *, org_id: str | None = None, **kwargs) -> Template:
    """`template.loader.load_template_dir`, mặc định dựng cho org của fixture (`fixture_org`) với giá trị slot của org đó
    (`fixture_slots`)."""
    kwargs.setdefault("slot_values", fixture_slots(directory))
    return loader.load_template_dir(directory, org_id=org_id or fixture_org(directory), **kwargs)
