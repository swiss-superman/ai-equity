"""Tool-call accounting: which sub-agent ran, and with what arguments."""

from src.services import tool_collector as tc


def test_records_are_scoped_to_the_collection():
    token = tc.start_collection()
    tc.record("search_filings", {"query": "revenue"})
    records = tc.stop_collection(token)

    assert records == [{"name": "search_filings", "args": {"query": "revenue"}}]
    assert not tc.collecting()


def test_record_outside_a_collection_is_a_noop():
    tc.reset()
    tc.record("search_filings", {})

    assert tc.collecting() is False


def test_route_uses_the_task_subagent_type():
    records = [{"name": "task", "args": {"subagent_type": "company-analysis"}}]

    assert tc.route_from(records) == "company-analysis"


def test_route_is_direct_without_a_task_call():
    assert tc.route_from([{"name": "resolve_company", "args": {}}]) == "direct"
    assert tc.route_from([]) == "direct"


def test_route_tolerates_a_task_without_a_subagent_type():
    assert tc.route_from([{"name": "task", "args": {}}]) == "task"


def test_large_arguments_are_truncated():
    record = {"text": "x" * 2000, "nested": {"items": list(range(50))}}

    sanitised = tc._sanitise(record)

    assert len(sanitised["text"]) <= 501
    assert len(sanitised["nested"]["items"]) <= 10


def test_callback_records_the_tool_start():
    handler = tc.ToolCallbackHandler()
    token = tc.start_collection()
    try:
        handler.on_tool_start(
            {"name": "search_filings"},
            inputs={"company_id": "abc", "year": 2026},
        )
        records = tc.stop_collection(token)
    finally:
        tc.reset()

    assert records == [
        {
            "name": "search_filings",
            "args": {"company_id": "abc", "year": 2026},
        }
    ]


def test_callback_records_a_tool_error():
    handler = tc.ToolCallbackHandler()
    token = tc.start_collection()
    try:
        handler.on_tool_error(RuntimeError("qdrant down"))
        records = tc.stop_collection(token)
    finally:
        tc.reset()

    assert records[0]["name"] == "tool_error"
    assert "qdrant down" in records[0]["args"]["error"]
