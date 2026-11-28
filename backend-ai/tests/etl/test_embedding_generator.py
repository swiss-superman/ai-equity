"""Embedding generation must fail loudly, not return chunks without vectors."""

import inspect

import pytest

from src.etl.embedding_generator import (
    EmbeddingGenerationError,
    EmbeddingGenerator,
)


def _generator(monkeypatch, vectors):
    generator = EmbeddingGenerator(model_name="fake", expected_dim=4)
    monkeypatch.setattr(generator, "generate_embeddings", lambda _texts: vectors)
    return generator


def _chunks(count=2):
    return [{"text": f"chunk {index}"} for index in range(count)]


def test_generate_document_embeddings_defined_once():
    source = inspect.getsource(EmbeddingGenerator)
    assert source.count("def generate_document_embeddings") == 1


def test_embeddings_are_attached_to_every_chunk(monkeypatch):
    chunks = _chunks(2)
    generator = _generator(monkeypatch, [[0.1] * 4, [0.2] * 4])

    result = generator.generate_document_embeddings(chunks)

    assert [chunk["embedding"] for chunk in result] == [[0.1] * 4, [0.2] * 4]


def test_a_short_result_raises(monkeypatch):
    generator = _generator(monkeypatch, [[0.1] * 4])

    with pytest.raises(EmbeddingGenerationError, match="1 vectors for 2 chunks"):
        generator.generate_document_embeddings(_chunks(2))


def test_a_wrong_dimension_raises_and_says_to_recreate(monkeypatch):
    generator = _generator(monkeypatch, [[0.1] * 8, [0.2] * 8])

    with pytest.raises(EmbeddingGenerationError, match="Recreate the Qdrant"):
        generator.generate_document_embeddings(_chunks(2))


def test_an_empty_vector_raises(monkeypatch):
    generator = _generator(monkeypatch, [[], [0.2] * 4])

    with pytest.raises(EmbeddingGenerationError, match="empty vector"):
        generator.generate_document_embeddings(_chunks(2))


def test_no_chunks_is_a_noop(monkeypatch):
    generator = _generator(monkeypatch, [])

    assert generator.generate_document_embeddings([]) == []


def test_a_provider_error_is_logged_and_returns_empty(monkeypatch):
    generator = EmbeddingGenerator(model_name="fake", expected_dim=4)

    def _broken():
        raise RuntimeError("provider down")

    monkeypatch.setattr("src.llm.get_embeddings", _broken)

    assert generator.generate_embeddings(["text"]) == []


def test_texts_are_sent_in_batches(monkeypatch):
    """A 1,600-chunk filing must not be one blocking request."""
    sizes = []

    class _Embedder:
        def embed_documents(self, texts):
            sizes.append(len(texts))
            return [[0.1] * 4 for _ in texts]

    monkeypatch.setattr("src.llm.get_embeddings", lambda: _Embedder())
    generator = EmbeddingGenerator(
        model_name="fake", expected_dim=4, batch_size=2
    )

    vectors = generator.generate_embeddings(["a", "b", "c", "d", "e"])

    assert sizes == [2, 2, 1]
    assert len(vectors) == 5


def test_progress_reports_the_running_total(monkeypatch):
    class _Embedder:
        def embed_documents(self, texts):
            return [[0.1] * 4 for _ in texts]

    monkeypatch.setattr("src.llm.get_embeddings", lambda: _Embedder())
    generator = EmbeddingGenerator(
        model_name="fake", expected_dim=4, batch_size=2
    )
    seen = []

    generator.generate_embeddings(
        ["a", "b", "c"], progress=lambda done, total: seen.append((done, total))
    )

    assert seen == [(2, 3), (3, 3)]
