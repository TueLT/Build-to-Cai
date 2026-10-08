"""Đường dẫn Template và people file chỉ dùng cho test.

`templates/` của repo chỉ chứa Template thật (`green_sm_fleet`). Các Template mẫu `_sample`, `_sample_b`,
`_sample_debate`, `_sample_files`, `_sample_sandbox` là fixture của test platform (cô lập hai org, tool MCP fixture,
tranh luận, file đính kèm, sandbox…) và nằm ở `backend/tests/fixtures/templates/`; người tổng hợp của chúng ở
`backend/tests/fixtures/people/people.yaml`. Không chứa người thật.
"""

from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURE_TEMPLATES = FIXTURES / "templates"
FIXTURE_PEOPLE = FIXTURES / "people" / "people.yaml"
