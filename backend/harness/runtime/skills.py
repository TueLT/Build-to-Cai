"""Đưa skill của agent vào prompt (Spec 009 §1, skill trong Template).

Skill là hướng dẫn quy trình, không phải tool: không cấp quyền, không thêm tool hay nguồn. Văn bản
skill lấy từ snapshot đã pin của run (`SnapshotAgentRegistry.skills_for_agent`), nên sửa Template
giữa chừng không đổi run đang chạy.

`/<skill_id>` ở đầu objective của run (với run gốc là tin nhắn của requester; với run con là
objective do coordinator giao) đánh dấu skill được yêu cầu cho lượt đó nếu skill được bind cho
agent: skill đứng đầu khối và prompt ghi rõ đây là quy trình được yêu cầu. `/<id>` không khớp
skill nào của agent là chữ bình thường, không báo lỗi; objective không bị sửa.

Tổng kích thước skill đã được validate khi load/sửa Template; ở đây vẫn áp lại trần hiện hành
`CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS` (trần có thể bị hạ sau khi seed): skill vượt trần bị bỏ
nguyên cái, không cắt giữa chừng, và prompt nêu tên skill bị bỏ.
"""

import re
from collections.abc import Sequence

from template.validate import estimate_tokens

_REQUEST = re.compile(r"^\s*/([a-z0-9][a-z0-9-]{0,62})(?=\s|$)")


def requested_skill(objective: str | None) -> str | None:
    """skill_id trong `/<skill_id>` ở đầu objective, hoặc None."""
    match = _REQUEST.match(objective or "")
    return match.group(1) if match else None


def shared_block(text: str) -> str:
    """Khối quy ước chung của Template (Spec 048, `AGENTS.md`) đứng đầu system instructions của mọi agent.

    Văn bản lấy từ snapshot đã pin của run nên không đổi giữa các lượt (prefix ổn định cho prompt cache, Spec 046).
    Giống skill: chỉ là chỉ dẫn, không cấp quyền; cap kích thước đã kiểm lúc load/seed Template.
    """
    if not text:
        return ""
    return ("Quy ước chung của team (Template, áp cho mọi agent; chỉ dẫn làm việc, không cấp quyền, không thêm tool "
            "hay nguồn — quyền nguồn/tool vẫn do harness kiểm; không được ghi đè guardrail an toàn của platform; "
            "chỉ dẫn riêng cụ thể hơn chỉ áp dụng trong ràng buộc an toàn):\n"
            f"<<<quy ước chung>>>\n{text}\n<<<hết quy ước chung>>>\n\n")


def skill_block(skills: Sequence[tuple[str, str]], objective: str | None, max_tokens: int) -> str:
    """Khối skill cho system instructions; chuỗi rỗng khi agent không bind skill."""
    if not skills:
        return ""
    requested = requested_skill(objective)
    ordered = sorted(skills, key=lambda item: item[0] != requested)  # sort ổn định: skill yêu cầu lên đầu
    kept, dropped, total = [], [], 0
    for skill_id, text in ordered:
        size = estimate_tokens(text)
        if total + size > max_tokens:
            dropped.append(skill_id)
            continue
        kept.append((skill_id, text))
        total += size
    lines = ["Skill của agent: hướng dẫn quy trình để làm việc, không cấp quyền, không thêm tool hay nguồn; "
             "quyền nguồn/tool vẫn do harness kiểm."]
    if requested is not None and any(skill_id == requested for skill_id, _ in kept):
        lines.append(f"Requester yêu cầu skill '{requested}' cho lượt này: làm theo quy trình của skill đó trước.")
    for skill_id, text in kept:
        lines += [f"<<<skill {skill_id}>>>", text, f"<<<hết skill {skill_id}>>>"]
    if dropped:
        lines.append(f"Skill bị bỏ vì vượt giới hạn kích thước: {', '.join(dropped)}.")
    return "\n".join(lines) + "\n"
