"""Load task for inserting processed document chunks into Qdrant vector database."""

import logging
import uuid
from typing import List, Dict, Any

from src.config import get_settings

logger = logging.getLogger(__name__)

class ETLLoadTask:
    """Load task to store processed document chunks into vector database."""
    
    COLLECTION_NAME = "company_filings"

    # Field -> Qdrant schema. These are the filters the retrieval layer uses;
    # without an index Qdrant still filters, but slowly and with a full scan.
    PAYLOAD_INDEXES = {
        "company_id": "keyword",
        "company": "keyword",
        "filing_id": "keyword",
        "filing_type": "keyword",
        "section": "keyword",
        "year": "integer",
        "page_number": "integer",
        "has_red_flag": "bool",
    }
    
    def __init__(self):
        self.settings = get_settings()
        self._qdrant = None
        
    def _get_qdrant(self):
        if self._qdrant is None:
            from qdrant_client import QdrantClient
            self._qdrant = QdrantClient(
                url=self.settings.qdrant_url,
                api_key=self.settings.qdrant_api_key,
            )
        return self._qdrant
        
    def _ensure_collection(self, vector_size: int = 768) -> None:
        """Ensure the collection and its payload indexes exist."""
        client = self._get_qdrant()
        from qdrant_client.models import Distance, VectorParams
        
        collections = [c.name for c in client.get_collections().collections]
        if self.COLLECTION_NAME not in collections:
            logger.info(f"Creating Qdrant collection: {self.COLLECTION_NAME}")
            client.create_collection(
                collection_name=self.COLLECTION_NAME,
                vectors_config=VectorParams(
                    size=vector_size,
                    distance=Distance.COSINE,
                ),
            )

        self._ensure_payload_indexes(client)

    def _ensure_payload_indexes(self, client) -> None:
        """Create payload indexes, tolerating ones that already exist."""
        from qdrant_client.models import PayloadSchemaType

        schema_map = {
            "keyword": PayloadSchemaType.KEYWORD,
            "integer": PayloadSchemaType.INTEGER,
            "bool": PayloadSchemaType.BOOL,
        }

        for field_name, kind in self.PAYLOAD_INDEXES.items():
            try:
                client.create_payload_index(
                    collection_name=self.COLLECTION_NAME,
                    field_name=field_name,
                    field_schema=schema_map[kind],
                )
            except Exception as e:
                # Already-exists is expected on every run after the first.
                logger.debug(
                    "Payload index %s not created: %s", field_name, e
                )
            
    def _point_id(self, chunk: Dict[str, Any], index: int) -> str:
        """Return a stable Qdrant point id for a chunk.

        Re-indexing the same filing must overwrite points, not duplicate them.
        """
        source = (
            chunk.get("filing_id")
            or chunk.get("document_id")
            or chunk.get("company_id")
            or "unknown"
        )
        # chunk_id is a hash of the chunk text, so two identical chunks in one
        # filing would collide. start_position keeps them distinct while
        # staying stable across re-indexing.
        chunk_key = chunk.get("chunk_id") or f"index-{index}"
        position = chunk.get("start_position", index)
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{source}:{chunk_key}:{position}"))

    def load_chunks(self, chunks: List[Dict[str, Any]]) -> int:
        """Load embedded chunks into Qdrant."""
        if not chunks:
            return 0
            
        # Determine vector size from first chunk that has an embedding
        vector_size = 768 # Default for nomic-embed-text
        for chunk in chunks:
            if 'embedding' in chunk and chunk['embedding']:
                vector_size = len(chunk['embedding'])
                break
                
        self._ensure_collection(vector_size=vector_size)
        
        from qdrant_client.models import PointStruct
        points = []
        skipped = 0

        for index, chunk in enumerate(chunks):
            if 'embedding' not in chunk or not chunk['embedding']:
                skipped += 1
                continue

            payload = {k: v for k, v in chunk.items() if k != 'embedding'}

            points.append(
                PointStruct(
                    id=self._point_id(chunk, index),
                    vector=chunk['embedding'],
                    payload=payload
                )
            )

        if skipped:
            logger.warning("Skipped %d chunk(s) without embeddings", skipped)
            
        if not points:
            return 0
            
        client = self._get_qdrant()
        batch_size = 64
        
        try:
            for i in range(0, len(points), batch_size):
                client.upsert(
                    collection_name=self.COLLECTION_NAME,
                    points=points[i : i + batch_size],
                )
            logger.info(f"Loaded {len(points)} chunks into Qdrant collection {self.COLLECTION_NAME}")
            return len(points)
        except Exception as e:
            logger.error(f"Error loading chunks into Qdrant: {e}")
            raise
