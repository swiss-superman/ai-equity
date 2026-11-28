"""Chat turn config and the context line handed to the orchestrator."""

import uuid

from src.config import get_settings
from src.domains.chat.service import ChatService, _agent_config


def test_config_carries_the_session_thread_id():
    session_id = uuid.uuid4()

    config = _agent_config(session_id)

    assert config["configurable"]["thread_id"] == str(session_id)


def test_config_sets_the_configured_recursion_limit():
    config = _agent_config(uuid.uuid4())

    assert config["recursion_limit"] == get_settings().agent_recursion_limit


def test_config_carries_the_usage_callbacks():
    handler = object()

    config = _agent_config(uuid.uuid4(), callbacks=[handler])

    assert config["callbacks"] == [handler]


def test_config_has_no_callbacks_key_when_none_are_given():
    config = _agent_config(uuid.uuid4())

    assert "callbacks" not in config


def test_context_states_that_there_is_no_upload():
    message = ChatService._build_user_message(
        query="What was revenue growth?",
        user_id=uuid.uuid4(),
        expertise_level="intermediate",
        upload_id=None,
    )

    assert "upload_id=none" in message
    assert "expertise_level=intermediate" in message


def test_context_carries_the_upload_id_when_present():
    upload_id = uuid.uuid4()

    message = ChatService._build_user_message(
        query="Summarise this deck",
        user_id=uuid.uuid4(),
        expertise_level="expert",
        upload_id=upload_id,
    )

    assert f"upload_id={upload_id}" in message
    assert "upload_id=none" not in message
