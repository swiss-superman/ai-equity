"""Guard against duplicate method definitions in EmbeddingGenerator."""

import inspect

from src.etl.embedding_generator import EmbeddingGenerator


def test_generate_document_embeddings_defined_once():
    source = inspect.getsource(EmbeddingGenerator)
    assert source.count("def generate_document_embeddings") == 1
