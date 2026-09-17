from harness.coordination.smoke import build_smoke_graph


def test_langgraph_runs_without_sharing_request_state():
    graph = build_smoke_graph()
    first = graph.invoke({"request_id": "first", "status": "pending"})
    second = graph.invoke({"request_id": "second", "status": "pending"})
    assert first == {"request_id": "first", "status": "ready"}
    assert second == {"request_id": "second", "status": "ready"}
