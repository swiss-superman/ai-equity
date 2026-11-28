"""Embedding generation for document chunks using the configured provider."""

import logging
from typing import Any, Callable, Dict, List, Optional

from src.config import get_settings

logger = logging.getLogger(__name__)


class EmbeddingGenerationError(RuntimeError):
    """A filing cannot be embedded completely.

    Silence used to be the failure mode: a provider error returned ``[]``, the
    chunks were loaded without vectors, and the filing looked indexed while
    being unretrievable. Indexing must stop instead.
    """


class EmbeddingGenerator:
    """Generate embeddings for document chunks."""

    def __init__(
        self,
        model_name: Optional[str] = None,
        expected_dim: Optional[int] = None,
        batch_size: int = 64,
    ):
        settings = get_settings()
        self.model_name = model_name or settings.embedding_model
        self.expected_dim = expected_dim or settings.embedding_dim
        self.batch_size = max(1, batch_size)
        logger.info(
            "Embedding model: %s (%d-d, %d per batch)",
            self.model_name,
            self.expected_dim,
            self.batch_size,
        )

    def generate_embeddings(
        self, texts: List[str], progress: Optional[Callable[[int, int], None]] = None
    ) -> List[List[float]]:
        """Return one vector per text, or ``[]`` if the provider failed.

        Texts are sent in batches. A single request for a 1,600-chunk annual
        report blocks for minutes with no output and no partial result; a
        batch failure is still all-or-nothing, but it fails sooner and the
        caller can retry the filing.
        """
        if not texts:
            return []
        try:
            from src.llm import get_embeddings

            embedder = get_embeddings()
            vectors: List[List[float]] = []
            for start in range(0, len(texts), self.batch_size):
                batch = texts[start:start + self.batch_size]
                vectors.extend(embedder.embed_documents(batch))
                if progress is not None:
                    progress(min(start + len(batch), len(texts)), len(texts))
            return vectors
        except Exception as e:
            logger.error("Error generating embeddings: %s", e, exc_info=True)
            return []

    def generate_document_embeddings(
        self,
        chunks: List[Dict[str, Any]],
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> List[Dict[str, Any]]:
        """Attach an embedding to every chunk, or raise.

        Partial results are not returned: a chunk without a vector is a chunk
        that can never be retrieved, and a dimension mismatch means the Qdrant
        collection was built with a different model.
        """
        if not chunks:
            return chunks

        texts = [chunk["text"] for chunk in chunks]
        if progress is None:
            embeddings = self.generate_embeddings(texts)
        else:
            embeddings = self.generate_embeddings(texts, progress=progress)

        if len(embeddings) != len(texts):
            raise EmbeddingGenerationError(
                f"{self.model_name} returned {len(embeddings)} vectors for "
                f"{len(texts)} chunks."
            )

        for index, (chunk, vector) in enumerate(zip(chunks, embeddings)):
            if not vector:
                raise EmbeddingGenerationError(
                    f"{self.model_name} returned an empty vector for chunk "
                    f"{index}."
                )
            if len(vector) != self.expected_dim:
                raise EmbeddingGenerationError(
                    f"Chunk {index} has a {len(vector)}-d vector but "
                    f"EMBEDDING_DIM={self.expected_dim}. Recreate the Qdrant "
                    "collection when the embedding model changes; a collection "
                    "cannot mix dimensions."
                )
            chunk["embedding"] = vector

        return chunks
