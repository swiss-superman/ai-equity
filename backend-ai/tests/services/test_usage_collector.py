"""Token accounting must see every model call in a turn, not just the last one."""

import uuid

from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from src.services import usage_collector as uc


def _response(token_usage=None, model="gpt-4o-mini", usage_metadata=None):
    message = AIMessage(content="ok", usage_metadata=usage_metadata)
    return LLMResult(
        generations=[[ChatGeneration(message=message)]],
        llm_output=(
            {"token_usage": token_usage, "model_name": model}
            if token_usage
            else {}
        ),
    )


def _end(handler, response):
    run_id = uuid.uuid4()
    handler.on_chat_model_start({}, [], run_id=run_id)
    handler.on_llm_end(response, run_id=run_id)


def test_records_are_scoped_to_the_collection():
    token = uc.start_collection()
    uc.record({"total_tokens": 1})
    assert uc.stop_collection(token) == [{"total_tokens": 1}]
    assert not uc.collecting()


def test_record_outside_a_collection_is_a_noop():
    uc.reset()

    uc.record({"total_tokens": 1})

    assert uc.collecting() is False


def test_handler_reads_llm_output_token_usage():
    handler = uc.UsageCallbackHandler()
    token = uc.start_collection()
    try:
        _end(
            handler,
            _response(
                {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
            ),
        )
        records = uc.stop_collection(token)
    finally:
        uc.reset()

    assert len(records) == 1
    assert records[0]["model"] == "gpt-4o-mini"
    assert records[0]["input_tokens"] == 10
    assert records[0]["output_tokens"] == 5
    assert records[0]["total_tokens"] == 15
    assert records[0]["latency_ms"] >= 0


def test_handler_reads_message_usage_metadata():
    handler = uc.UsageCallbackHandler()
    token = uc.start_collection()
    try:
        _end(
            handler,
            _response(
                usage_metadata={
                    "input_tokens": 7,
                    "output_tokens": 3,
                    "total_tokens": 10,
                }
            ),
        )
        records = uc.stop_collection(token)
    finally:
        uc.reset()

    assert records[0]["total_tokens"] == 10
    assert records[0]["input_tokens"] == 7


def test_handler_ignores_a_call_without_usage():
    handler = uc.UsageCallbackHandler()
    token = uc.start_collection()
    try:
        _end(handler, _response())
        records = uc.stop_collection(token)
    finally:
        uc.reset()

    assert records == []


def test_summarise_totals_every_call():
    records = [
        {"model": "gpt-4o-mini", "input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
        {"model": "gpt-4o-mini", "input_tokens": 20, "output_tokens": 10, "total_tokens": 30},
    ]

    summary = uc.summarise(records)

    assert summary["llm_calls"] == 2
    assert summary["input_tokens"] == 30
    assert summary["output_tokens"] == 15
    assert summary["total_tokens"] == 45
    assert summary["models"] == ["gpt-4o-mini"]
    assert summary["calls"] == records
