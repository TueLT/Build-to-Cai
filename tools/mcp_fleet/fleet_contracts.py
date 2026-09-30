"""Phong bì chung của mọi contract (spec v3 §6.1) và giới hạn kích thước output.

Mỗi tool trả MỘT JSON có đủ `contract, status, data_as_of, quality_flag, rule_version, limitations, errors, evidence,
truncated` + `dataset` (`source`, `version`; chế độ drive thêm `fetched_at`). Dataset đang dùng bản cũ vì Drive chưa làm
mới được (`stale_note`) → ghi chú đó đứng đầu `limitations` và `quality_flag` tối thiểu là `stale`. JSON gọn (không thụt lề) và tối đa `MAX_CHARS` ký tự — dưới trần 8.000 của platform
(`CAI_MCP_MAX_OUTPUT_CHARS`) để platform không bao giờ cắt giữa JSON. Vượt trần thì cắt dần các danh sách được
khai là "cắt được", đặt `truncated = true` và gợi ý bộ lọc.
"""

import json
from typing import Any

MAX_CHARS = 7500
STATUSES = ("OK", "PARTIAL", "NEEDS_INPUT", "FAILED")
QUALITY_ORDER = ("ok", "partial_missing", "stale", "inconsistent")  # tăng dần mức nghiêm trọng
MAX_EVIDENCE = 6


def dumps(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=False)


def worst_quality(flags: list[str]) -> str:
    present = [flag for flag in flags if flag in QUALITY_ORDER]
    return max(present, key=QUALITY_ORDER.index) if present else "ok"


def dataset_ref(dataset: Any) -> dict[str, Any] | None:
    if dataset is None:
        return None
    ref = {"source": dataset.source, "version": dataset.version}
    fetched_at = getattr(dataset, "fetched_at", None)
    return ref | ({"fetched_at": fetched_at} if fetched_at else {})


def evidence_ref(source_file: str, record_id: str, observed_at: str | None) -> dict[str, Any]:
    return {"source_file": source_file, "record_id": record_id, "observed_at": observed_at}


def envelope(contract: str, *, status: str, data_as_of: str | None, quality_flag: str, rule_version: str,
             dataset: Any, limitations: list[str] | None = None, errors: list[dict[str, Any]] | None = None,
             evidence: list[dict[str, Any]] | None = None, body: dict[str, Any] | None = None) -> dict[str, Any]:
    if status not in STATUSES:
        raise ValueError(f"status không hợp lệ: {status}")
    stale_note = getattr(dataset, "stale_note", None)
    if stale_note:
        quality_flag = worst_quality([quality_flag, "stale"])
        limitations = [stale_note, *(limitations or [])]
    payload: dict[str, Any] = {
        "contract": contract, "status": status, "data_as_of": data_as_of, "quality_flag": quality_flag,
        "rule_version": rule_version, "dataset": dataset_ref(dataset),
        "limitations": list(dict.fromkeys(limitations or [])), "errors": list(errors or []),
        "evidence": list(evidence or [])[:MAX_EVIDENCE], "truncated": False,
    }
    payload.update(body or {})
    return payload


def _paths(payload: dict[str, Any], trim_paths: list[str]) -> list[tuple[Any, str]]:
    """Container + key của từng đường dẫn cắt được (`a.b`, `a[].b` = mọi phần tử của list a)."""
    found: list[tuple[Any, str]] = []

    def walk(node: Any, parts: list[str]) -> None:
        head, rest = parts[0], parts[1:]
        if head.endswith("[]"):
            items = node.get(head[:-2]) if isinstance(node, dict) else None
            for item in items or []:
                walk(item, rest)
            return
        if not rest:
            if isinstance(node, dict) and isinstance(node.get(head), list):
                found.append((node, head))
            return
        if isinstance(node, dict) and head in node:
            walk(node[head], rest)

    for path in trim_paths:
        walk(payload, path.split("."))
    return found


def finalize(payload: dict[str, Any], trim_paths: list[str] | None = None, hint: str = "") -> str:
    """Serialize ≤ MAX_CHARS: cắt dần các list trong `trim_paths` (theo thứ tự khai), rồi evidence/limitations."""
    text = dumps(payload)
    if len(text) <= MAX_CHARS:
        return text
    payload["truncated"] = True
    note = "Kết quả đã cắt để giữ dưới 8.000 ký tự" + (f"; {hint}" if hint else "")
    payload["limitations"] = [note, *payload["limitations"]]
    targets = _paths(payload, list(trim_paths or [])) + [(payload, "evidence")]
    for _ in range(40):
        text = dumps(payload)
        if len(text) <= MAX_CHARS:
            return text
        progressed = False
        for container, key in targets:
            items = container[key]
            if len(items) > 1:
                container[key] = items[: max(1, len(items) // 2)]
                progressed = True
                text = dumps(payload)
                if len(text) <= MAX_CHARS:
                    return text
        if not progressed:
            break
    for container, key in targets:
        container[key] = []
    payload["limitations"] = payload["limitations"][:5]
    text = dumps(payload)
    if len(text) > MAX_CHARS:  # phòng thủ: không bao giờ trả JSON vượt trần
        keep = {key: payload[key] for key in ("contract", "status", "data_as_of", "quality_flag", "rule_version",
                                              "dataset", "errors", "truncated")}
        keep["status"] = "PARTIAL" if payload["status"] == "OK" else payload["status"]
        keep["limitations"] = [note, "nội dung quá lớn kể cả sau khi cắt; thu hẹp phạm vi"]
        keep["evidence"] = []
        text = dumps(keep)
    return text
