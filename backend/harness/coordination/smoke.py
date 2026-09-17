"""Smoke graph để kiểm tra LangGraph local; không phải harness nghiệp vụ."""

from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph


class SmokeState(TypedDict):
    request_id: str
    status: Literal["pending", "ready"]


def mark_ready(state: SmokeState) -> dict[str, str]:
    return {"status": "ready"}


def build_smoke_graph():
    builder = StateGraph(SmokeState)
    builder.add_node("mark_ready", mark_ready)
    builder.add_edge(START, "mark_ready")
    builder.add_edge("mark_ready", END)
    return builder.compile()
