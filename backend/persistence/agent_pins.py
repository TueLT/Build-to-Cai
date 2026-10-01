"""Agent ghim của người dùng (Spec 040): đọc/ghi bảng `agent_pins` theo `(org_id, principal_id)`."""
from sqlalchemy import delete, insert, select

from persistence.schema import agent_pins, principals


def pinned_agent_ids(conn, org_id: str, principal_id: str) -> list[str]:
    """Agent đã ghim theo thứ tự hiển thị (position tăng dần)."""
    rows = conn.execute(select(agent_pins.c.agent_id)
                        .where(agent_pins.c.org_id == org_id, agent_pins.c.principal_id == principal_id)
                        .order_by(agent_pins.c.position)).all()
    return [row.agent_id for row in rows]


def replace_pins(conn, org_id: str, principal_id: str, agent_ids: list[str]) -> None:
    """Lưu đè cả danh sách (caller đã kiểm tối đa 5, không trùng, quyền từng agent).

    Khóa dòng principal trước để hai lần lưu đồng thời của cùng người chạy nối tiếp (không đụng unique `position`).
    """
    conn.execute(select(principals.c.principal_id)
                 .where(principals.c.org_id == org_id, principals.c.principal_id == principal_id)
                 .with_for_update())
    conn.execute(delete(agent_pins).where(agent_pins.c.org_id == org_id, agent_pins.c.principal_id == principal_id))
    if agent_ids:
        conn.execute(insert(agent_pins), [
            {"org_id": org_id, "principal_id": principal_id, "agent_id": agent_id, "position": index}
            for index, agent_id in enumerate(agent_ids)
        ])
