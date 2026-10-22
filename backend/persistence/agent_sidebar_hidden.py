"""Agent ẩn khỏi thanh bên (Spec 140 §6, AG-4): đọc/ghi bảng `agent_sidebar_hidden` theo `(org_id, principal_id)`."""
from sqlalchemy import delete, insert, select

from persistence.schema import agent_sidebar_hidden, principals


def hidden_agent_ids(conn, org_id: str, principal_id: str) -> list[str]:
    """Agent đã ẩn, theo thứ tự ẩn (cũ trước)."""
    rows = conn.execute(select(agent_sidebar_hidden.c.agent_id).where(
        agent_sidebar_hidden.c.org_id == org_id, agent_sidebar_hidden.c.principal_id == principal_id,
    ).order_by(agent_sidebar_hidden.c.created_at, agent_sidebar_hidden.c.agent_id)).all()
    return [row.agent_id for row in rows]


def replace_hidden(conn, org_id: str, principal_id: str, agent_ids: list[str]) -> None:
    """Lưu đè cả danh sách (caller đã kiểm tối đa, không trùng). Agent còn trong danh sách giữ thời điểm ẩn cũ.

    Khóa dòng principal trước để hai lần lưu đồng thời của cùng người chạy nối tiếp.
    """
    conn.execute(select(principals.c.principal_id)
                 .where(principals.c.org_id == org_id, principals.c.principal_id == principal_id)
                 .with_for_update())
    conn.execute(delete(agent_sidebar_hidden).where(
        agent_sidebar_hidden.c.org_id == org_id, agent_sidebar_hidden.c.principal_id == principal_id,
        agent_sidebar_hidden.c.agent_id.not_in(agent_ids)))
    kept = set(hidden_agent_ids(conn, org_id, principal_id))
    added = [agent_id for agent_id in agent_ids if agent_id not in kept]
    if added:
        conn.execute(insert(agent_sidebar_hidden), [
            {"org_id": org_id, "principal_id": principal_id, "agent_id": agent_id} for agent_id in added])
