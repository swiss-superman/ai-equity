"""Regression tests for the deepagents 0.7 backend configuration.

deepagents 0.7 removed backend factories: ``create_deep_agent(backend=...)``
now requires a ``BackendProtocol`` instance. Passing ``make_backend`` itself
raised:

    backend must be an initialized backend instance. Backend factories were
    removed in deepagents 0.7
"""

from deepagents.backends import CompositeBackend

from src.agents.memory import SKILLS_DIR, get_memory_config


def test_backend_is_an_instance_not_a_factory():
    config = get_memory_config()
    assert isinstance(config["backend"], CompositeBackend)


def test_seeded_skills_are_readable_through_the_backend():
    backend = get_memory_config()["backend"]
    skill = next(
        path
        for path in sorted(SKILLS_DIR.iterdir())
        if path.is_dir() and (path / "SKILL.md").exists()
    )

    result = backend.read(f"/skills/{skill.name}/SKILL.md")

    assert result.error is None
    assert (result.file_data or {}).get("content")


def test_memories_round_trip():
    backend = get_memory_config()["backend"]

    assert backend.write("/memories/test-note.md", "hello memory").error is None
    result = backend.read("/memories/test-note.md")

    assert result.error is None
    assert result.file_data["content"] == "hello memory"
