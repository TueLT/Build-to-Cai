"""Số liệu làm mới được của artifact (Spec 068 §7): đọc JSON từ kết quả tool và kiểm nguồn của `artifact_render data`.

Thẻ hiện số **lấy thẳng từ kết quả tool**, không phải số model gõ lại. Lúc dựng thẻ (`artifact_render` có `data`), mỗi
`source_id` (`mcp:<tool_id>:<call_id>`) phải là một lời gọi tool connector trong cây run của lượt:

- `status: ok`, không bị cắt, có `args` (Spec 050);
- tool đọc gọi trực tiếp của **agent đã gọi nó** và kết quả vào context (không phải tool ghi, không `result: file`) — kiểm
  bằng `source_problem` của gateway;
- nội dung kết quả parse được thành JSON object/array, tối đa `ARTIFACT_SOURCE_MAX_CHARS` mỗi nguồn và
  `ARTIFACT_DATA_MAX_CHARS` cho cả thẻ.

Sai một điều kiện → `ArtifactDataProblem` (câu trả model sửa). Cùng bộ luật đọc JSON dùng cho "Làm mới" ở
`task_services.artifact_refresh` (nguồn lỗi theo `code`). Module thuần: không DB, không quyền.

Thẻ Template (`artifact_render artifact_key`, Spec 068 §8.1): `TemplateCard` là khung dựng sẵn của Template run đã pin; `data` phải
đủ đúng các `key` nguồn của thẻ và mỗi lời gọi phải đúng tool + agent thẻ khai (`resolve_artifact_data(card=…)`).
"""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple

from domain.sources import parse_mcp_source_id
from harness.runtime.types import (
    ARTIFACT_DATA_MAX_CHARS, ARTIFACT_SOURCE_MAX_CHARS, ToolCallResult, ArtifactDataRef,
)


class ArtifactDataProblem(ValueError):
    """Nguồn số liệu của thẻ không dùng được; `str(...)` là câu để model sửa."""


@dataclass(frozen=True)
class SourceCall:
    """Một lời gọi tool connector trong cây run: kết quả và agent của run đã gọi nó (nơi tool được bind)."""

    source_id: str
    tool_id: str
    agent_id: str
    result: ToolCallResult

    @property
    def excerpt(self) -> str | None:
        item = next((item for item in self.result.evidence if item.source_ref.source_id == self.source_id), None)
        return item.excerpt if item is not None else None


class CardSource(NamedTuple):
    """Nguồn số liệu thẻ Template khai (`sources[]` của thẻ): khoá trong `caiCard.data`, agent gọi tool, tool đọc."""

    key: str
    agent_id: str
    tool_id: str


@dataclass(frozen=True)
class TemplateCard:
    """Thẻ Template của run đã pin mà requester thấy được theo `roles` (Spec 068 §8.1): `html` là phần HTML của file thẻ
    (sau dòng đầu), chép nguyên vào file thẻ của hội thoại; `sources` là công thức lấy số thẻ khai."""

    artifact_key: str
    title: str
    html: str
    sources: tuple[CardSource, ...]


@dataclass(frozen=True)
class ArtifactDataContext:
    """Phần `artifact_render` cần biết ngoài query: kết quả tool của chính run (chưa có ở DB) và gate "tool đọc gọi trực
    tiếp được" của gateway connector (None = agent không bind tool connector nào)."""

    own_results: Sequence[Mapping[str, Any]] = ()
    source_problem: Callable[[str, str], str | None] | None = None


def collect_calls(own_results: Sequence[Mapping[str, Any]], own_agent_id: str,
                  tree_calls: Sequence[tuple[str, Mapping[str, Any]]] = ()) -> dict[str, SourceCall]:
    """`source_id` → lời gọi, từ kết quả tool của chính run (`own_agent_id`) và của run con (`tree_calls`: agent đã gọi +
    kết quả, `assignments.result` — mỗi lời gọi một mục, đã quy về run sâu nhất). Kết quả tái dùng (`reused_from_call`)
    chỉ dùng khi không còn bản gốc."""
    calls: dict[str, SourceCall] = {}
    reused: dict[str, SourceCall] = {}
    for agent_id, raw in [*((own_agent_id, item) for item in own_results), *tree_calls]:
        try:
            result = ToolCallResult.model_validate(raw)
        except ValueError:
            continue
        for item in result.evidence:
            source_id = item.source_ref.source_id
            parsed = parse_mcp_source_id(source_id)
            if parsed is None or parsed[0] != result.tool_id:
                continue
            call = SourceCall(source_id=source_id, tool_id=result.tool_id, agent_id=agent_id, result=result)
            (reused if result.reused_from_call else calls).setdefault(source_id, call)
    return {**reused, **calls}


def json_text_problem(text: str | None) -> tuple[Any, str | None]:
    """Nội dung kết quả → (giá trị JSON, None) hoặc (None, mã lỗi): `not_json` (rỗng, không parse được, hoặc không phải
    object/array) và `too_large` (quá `ARTIFACT_SOURCE_MAX_CHARS` ký tự khi serialize gọn)."""
    if not text or not text.strip():
        return None, "not_json"
    try:
        value = json.loads(text)
    except ValueError:
        return None, "not_json"
    if not isinstance(value, (dict, list)):
        return None, "not_json"
    return value, ("too_large" if serialized_chars(value) > ARTIFACT_SOURCE_MAX_CHARS else None)


def serialized_chars(value: Any) -> int:
    """Độ dài JSON gọn (giữ Unicode) của số liệu — cùng cách tính cho mỗi nguồn và cho cả `data`."""
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


_JSON_PROBLEMS = {
    "not_json": "kết quả không phải JSON object/array (chỉ tool chỉ số trả JSON mới làm nguồn số liệu)",
    "too_large": f"kết quả quá {ARTIFACT_SOURCE_MAX_CHARS} ký tự",
}


def resolve_artifact_data(refs: Sequence[ArtifactDataRef], calls: Mapping[str, SourceCall], *,
                        source_problem: Callable[[str, str], str | None] | None,
                        card: Sequence[CardSource] | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """`artifact_render data` → (`sources` cho header: `[{key, agent_id, tool_id, args}]`, `data`: `{key: JSON}`).

    Kiểm từng nguồn theo thứ tự khai; sai một điều kiện → `ArtifactDataProblem` nêu nguồn nào và vì sao (không lưu file).
    `card` (thẻ Template, §8.1): tập `key` của `data` phải đúng bằng tập `key` thẻ khai, mỗi lời gọi đúng `tool_id` và đúng
    agent thẻ khai; `sources`/`data` trả theo thứ tự thẻ khai, `args` vẫn là của lời gọi thật."""
    declared = {item.key: item for item in card} if card is not None else None
    if declared is not None:
        given = {ref.key for ref in refs}
        missing, extra = sorted(set(declared) - given), sorted(given - set(declared))
        if missing or extra:
            raise ArtifactDataProblem("data không khớp nguồn của thẻ: " + "; ".join(filter(None, (
                f"thiếu key {', '.join(missing)}" if missing else "",
                f"thừa key {', '.join(extra)}" if extra else "",
            ))) + f" (thẻ khai đúng các key: {', '.join(declared)})")
    sources: list[dict[str, Any]] = []
    data: dict[str, Any] = {}
    total = 0
    for ref in refs:
        label = f"data[{ref.key}] ({ref.source_id})"
        call = calls.get(ref.source_id)
        if call is None:
            raise ArtifactDataProblem(f"{label}: không phải kết quả tool nào trong yêu cầu này (cây run của lượt); chỉ nhận "
                                    "source_id mcp:<tool_id>:<call_id> bạn đã thấy ở kết quả tool trong lượt này")
        if declared is not None:
            want = declared[ref.key]
            if call.tool_id != want.tool_id:
                raise ArtifactDataProblem(f"{label}: thẻ khai nguồn '{ref.key}' là kết quả của tool '{want.tool_id}', "
                                        f"không phải '{call.tool_id}'")
            if call.agent_id != want.agent_id:
                raise ArtifactDataProblem(f"{label}: thẻ khai nguồn '{ref.key}' là kết quả tool do agent '{want.agent_id}' "
                                        f"gọi, không phải agent '{call.agent_id}'")
        result = call.result
        if result.status != "ok":
            raise ArtifactDataProblem(f"{label}: lời gọi tool không thành công (status {result.status})")
        if result.truncated:
            raise ArtifactDataProblem(f"{label}: kết quả tool bị cắt, không đủ làm số liệu — gọi lại với phạm vi hẹp hơn")
        if result.args is None:
            raise ArtifactDataProblem(f"{label}: lời gọi không có args đã lưu nên không làm mới được")
        problem = source_problem(call.agent_id, call.tool_id) if source_problem is not None else (
            "agent không bind tool connector nào")
        if problem:
            raise ArtifactDataProblem(f"{label}: {problem}")
        value, code = json_text_problem(call.excerpt)
        if code is not None:
            raise ArtifactDataProblem(f"{label}: {_JSON_PROBLEMS[code]}")
        total += serialized_chars(value)
        if total > ARTIFACT_DATA_MAX_CHARS:
            raise ArtifactDataProblem(f"{label}: tổng số liệu của thẻ vượt {ARTIFACT_DATA_MAX_CHARS} ký tự — bớt nguồn")
        sources.append({"key": ref.key, "agent_id": call.agent_id, "tool_id": call.tool_id, "args": dict(result.args)})
        data[ref.key] = value
    if declared is not None:
        order = {key: index for index, key in enumerate(declared)}
        sources.sort(key=lambda item: order[item["key"]])
        data = {key: data[key] for key in declared}
    return sources, data
