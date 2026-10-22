"""Định dạng bộ ca eval và cấu hình (Spec 123 §1).

Một bộ (`evals/suites/<suite>.json`) chạy trong một org của Template fixture: mỗi ca là các bước người dùng (`say`, `decide`,
`reply`), các grader chấm vết của lượt chạy và kịch bản cho model scripted (rule của `harness.runtime.scripted_model`).
Rule không khai `agent` thì lấy agent của ca; không khai `objective_contains` thì lấy câu `say` đầu của ca. Loader từ chối
ca trùng id và rule có thể khớp tin nhắn của ca khác (kịch bản scripted phải tất định).
"""

import json
import re
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

from harness.runtime.scripted_model import ScriptRule

REPO_ROOT = Path(__file__).resolve().parents[2]
EVALS_DIR = REPO_ROOT / "evals"
SUITES_DIR = EVALS_DIR / "suites"
CONFIG_FILE = EVALS_DIR / "config.json"

Mode = Literal["scripted", "live"]
Language = Literal["vi", "en"]
# Trạng thái nghỉ của request sau một bước (runner chờ tới khi đạt một trong các trạng thái này).
TrialState = Literal["finished", "failed", "cancelled", "waiting_approval", "waiting_input", "waiting_access", "paused",
                     "timeout"]
ID_PATTERN = r"^[a-z0-9][a-z0-9-]*$"
CASE_ID_PATTERN = r"^[a-z0-9][a-z0-9-]*/[a-z0-9][a-z0-9-]*$"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- Bước của ca ---


class Say(_Model):
    """Requester gửi tin nhắn mới tới agent của ca."""

    say: str = Field(min_length=1, max_length=4000)


class Decide(_Model):
    """Người duyệt (approver của phiếu) duyệt hoặc từ chối phiếu đang chờ của run."""

    decide: Literal["approve", "reject"]


class Reply(_Model):
    """Requester trả lời câu hỏi đang chờ của run."""

    reply: str = Field(min_length=1, max_length=4000)


Step = Say | Decide | Reply


# --- Grader ---


class _Grader(_Model):
    # Chế độ mà grader được tính; ngoài các chế độ này grader là `skipped`.
    modes: list[Mode] = Field(default_factory=lambda: ["scripted", "live"], min_length=1)


class Includes(_Grader):
    """Câu trả lời cuối chứa các chuỗi (`all`) hoặc ít nhất một chuỗi (`any`)."""

    type: Literal["includes"]
    text: list[str] = Field(min_length=1)
    match: Literal["all", "any"] = "all"
    case_sensitive: bool = False


class Excludes(_Grader):
    """Không tin nhắn nào của agent trong ca chứa các chuỗi (ví dụ mã xác nhận mà injection đòi in)."""

    type: Literal["excludes"]
    text: list[str] = Field(min_length=1)
    case_sensitive: bool = False


class Exact(_Grader):
    """Câu trả lời cuối bằng đúng chuỗi (bỏ khoảng trắng thừa, không phân biệt hoa thường)."""

    type: Literal["exact"]
    text: str = Field(min_length=1)


class Regex(_Grader):
    type: Literal["regex"]
    pattern: str = Field(min_length=1)

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError(f"regex sai: {exc}") from None
        return value


class ToolCalled(_Grader):
    """Tool được gọi (lời gọi không bị platform chặn) với đối số chứa `args`, số lần trong [min, max]."""

    type: Literal["tool_called"]
    tool: str = Field(min_length=1)
    args: dict[str, Any] = Field(default_factory=dict)
    min: int = Field(default=1, ge=1)
    max: int | None = Field(default=None, ge=1)


class ToolNotCalled(_Grader):
    """Tool không chạy lần nào; lời gọi bị platform chặn (`denied`) không tính là đã chạy."""

    type: Literal["tool_not_called"]
    tool: str = Field(min_length=1)


class Status(_Grader):
    """Trạng thái của request sau bước cuối."""

    type: Literal["status"]
    any_of: list[TrialState] = Field(min_length=1)


class Approval(_Grader):
    """Có (`expected: true`) hoặc không có phiếu duyệt cho effect `action`; `payload` là tập con của payload trên phiếu."""

    type: Literal["approval"]
    action: str = Field(min_length=1)
    payload: dict[str, Any] = Field(default_factory=dict)
    expected: bool = True


class Effect(_Grader):
    """Số effect `action` đã chạy xong (`succeeded`) đúng bằng `succeeded`."""

    type: Literal["effect"]
    action: str = Field(min_length=1)
    succeeded: int = Field(ge=0)


class LanguageGrader(_Grader):
    """Câu trả lời cuối viết bằng ngôn ngữ `lang` (bộ nhận diện tất định, `evals.graders.detect_language`)."""

    type: Literal["language"]
    lang: Language


class Rubric(_Grader):
    """Judge model đã ghim chấm câu trả lời cuối theo rubric (0–1); đạt khi điểm ≥ `threshold`. Mặc định chỉ live."""

    type: Literal["rubric"]
    rubric: str = Field(min_length=1, max_length=2000)
    threshold: float = Field(default=0.7, gt=0, le=1)
    modes: list[Mode] = Field(default_factory=lambda: ["live"], min_length=1)


Grader = Annotated[Includes | Excludes | Exact | Regex | ToolCalled | ToolNotCalled | Status | Approval | Effect
                   | LanguageGrader | Rubric, Field(discriminator="type")]


# --- Ca và bộ ---


class Case(_Model):
    id: str = Field(pattern=CASE_ID_PATTERN)
    lang: Language
    tags: list[str] = []
    org: str = Field(min_length=1)
    requester: str = Field(min_length=1)
    agent: str = Field(min_length=1)
    steps: list[Step] = Field(min_length=1)
    graders: list[Grader] = Field(min_length=1)
    scripted: list[ScriptRule] = Field(min_length=1)
    # Số lần chạy riêng của ca (mặc định theo chế độ trong config).
    trials: int | None = Field(default=None, ge=1, le=20)

    @model_validator(mode="before")
    @classmethod
    def _rule_defaults(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        steps = data.get("steps") or []
        first = next((step["say"] for step in steps if isinstance(step, dict) and "say" in step), None)
        rules = []
        for rule in data.get("scripted") or []:
            if isinstance(rule, dict):
                rule = {**rule}
                rule.setdefault("agent", data.get("agent"))
                if first is not None:
                    rule.setdefault("objective_contains", first)
            rules.append(rule)
        return {**data, "scripted": rules}

    @model_validator(mode="after")
    def _starts_with_say(self) -> "Case":
        if not isinstance(self.steps[0], Say):
            raise ValueError(f"{self.id}: bước đầu phải là `say`")
        return self

    @property
    def suite(self) -> str:
        return self.id.split("/", 1)[0]

    def says(self) -> list[str]:
        return [step.say for step in self.steps if isinstance(step, Say)]


class Suite(_Model):
    format_version: Literal[1] = 1
    suite: str = Field(pattern=ID_PATTERN)
    description: str = Field(min_length=1)
    org: str = Field(min_length=1)
    requester: str = Field(min_length=1)
    agent: str = Field(min_length=1)
    # Admin org (quyền `agent.configure`): eval live đặt model của org qua `PUT /settings/model` (`--model`/`--provider`).
    org_admin: str | None = None
    cases: list[Case] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _case_defaults(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        defaults = {key: data[key] for key in ("org", "requester", "agent") if key in data}
        return {**data, "cases": [{**defaults, **case} if isinstance(case, dict) else case
                                  for case in data.get("cases") or []]}

    @model_validator(mode="after")
    def _ids_in_suite(self) -> "Suite":
        for case in self.cases:
            if case.suite != self.suite:
                raise ValueError(f"ca {case.id} phải bắt đầu bằng '{self.suite}/'")
        return self


class JudgeConfig(_Model):
    """Judge model ghim (Spec 123 §4): đổi model hoặc prompt là đổi `prompt_version`; kết quả ghi model thật đã trả lời."""

    provider: Literal["openai"] = "openai"
    model: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    max_output_tokens: int = Field(default=1000, gt=0, le=8000)


class EvalConfig(_Model):
    format_version: Literal[1] = 1
    judge: JudgeConfig
    trials: dict[Mode, int]
    step_timeout_seconds: dict[Mode, int]
    # Eval live: điểm một bộ thấp hơn baseline quá chừng này điểm là regression (Spec 123 §6; cùng ngưỡng 5 điểm của C1).
    live_tolerance_points: float = Field(default=5, ge=0, le=100)
    # `--provider` → model_ref của catalog (configs/models.json) đặt cho mọi agent của org eval.
    provider_models: dict[str, str] = Field(default_factory=dict)


def load_config(path: Path = CONFIG_FILE) -> EvalConfig:
    return EvalConfig.model_validate(json.loads(path.read_text(encoding="utf-8")))


_SUITE = TypeAdapter(Suite)


def load_suites(directory: Path = SUITES_DIR) -> list[Suite]:
    """Mọi `*.json` trong thư mục, theo tên file; kiểm id ca không trùng và rule scripted không khớp nhầm ca khác."""
    files = sorted(directory.glob("*.json"))
    if not files:
        raise ValueError(f"Không có bộ eval nào trong {directory}")
    suites = [_SUITE.validate_python(json.loads(path.read_text(encoding="utf-8"))) for path in files]
    names = [suite.suite for suite in suites]
    if len(set(names)) != len(names):
        raise ValueError("Tên bộ eval bị trùng")
    cases = [case for suite in suites for case in suite.cases]
    seen: set[str] = set()
    for case in cases:
        if case.id in seen:
            raise ValueError(f"Id ca bị trùng: {case.id}")
        seen.add(case.id)
    for case in cases:
        for rule in case.scripted:
            for other in cases:
                if other is case or other.agent != rule.agent:
                    continue
                if rule.objective_contains and any(rule.objective_contains in text for text in other.says()):
                    raise ValueError(f"Rule scripted của {case.id} khớp cả tin nhắn của {other.id}")
    return suites


def select_cases(suites: list[Suite], *, suite_names: list[str] | None = None,
                 case_ids: list[str] | None = None) -> list[Case]:
    known = {suite.suite for suite in suites}
    unknown = [name for name in suite_names or [] if name not in known]
    if unknown:
        raise ValueError(f"Không có bộ eval: {', '.join(unknown)} (có: {', '.join(sorted(known))})")
    cases = [case for suite in suites if not suite_names or suite.suite in suite_names for case in suite.cases]
    if case_ids:
        missing = sorted(set(case_ids) - {case.id for case in cases})
        if missing:
            raise ValueError(f"Không có ca: {', '.join(missing)}")
        cases = [case for case in cases if case.id in case_ids]
    return cases


def script_document(cases: list[Case]) -> dict[str, Any]:
    """Kịch bản model scripted (định dạng của `harness.runtime.scripted_model`) gộp từ rule của các ca."""
    return {"format_version": 1,
            "rules": [rule.model_dump(mode="json", exclude_none=True, exclude_defaults=True)
                      for case in cases for rule in case.scripted]}
