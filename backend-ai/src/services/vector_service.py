"""Vector search service (Qdrant)."""

import logging
from typing import Any, Dict, List, Optional
from uuid import UUID

from src.config import get_settings
from src.llm import get_embeddings, get_embedding_dim
from src.services.lexical_rerank import rerank

logger = logging.getLogger(__name__)


class RetrievalError(RuntimeError):
    """Raised when retrieval fails and silent degradation is not acceptable."""


def normalise_filing_types(values: list[str]) -> list[str]:
    """Map tool-supplied filing types onto the stored payload vocabulary.

    Payloads store ``annual_report``; the tool description and the model both
    like ``Annual_Report``. Qdrant matching is exact, so the casing has to be
    normalised before the filter is built.
    """
    normalised: list[str] = []
    for value in values:
        if not value:
            continue
        cleaned = str(value).strip().lower().replace(" ", "_").replace("-", "_")
        if cleaned and cleaned not in normalised:
            normalised.append(cleaned)
    return normalised


class VectorService:
    """Service for semantic search over filings and user uploads."""

    def __init__(self):
        self.settings = get_settings()
        self._client = None

    @property
    def _fail_loudly(self) -> bool:
        """Experiment runs must never mistake a broken embedder for 'no results'."""
        return self.settings.app_env == "experiment"

    def _handle_retrieval_error(self, operation: str, exc: Exception) -> List[Dict[str, Any]]:
        logger.error("Vector retrieval failed during %s: %s", operation, exc, exc_info=True)
        if self._fail_loudly:
            raise RetrievalError(f"{operation} failed: {exc}") from exc
        return []

    def _get_client(self):
        """Lazy-init Qdrant client."""
        if self._client is None:
            try:
                from qdrant_client import QdrantClient

                self._client = QdrantClient(
                    url=self.settings.qdrant_url,
                    api_key=self.settings.qdrant_api_key,
                )
            except Exception as e:
                logger.error("Could not create Qdrant client: %s", e, exc_info=True)
                if self._fail_loudly:
                    raise RetrievalError(f"Qdrant client init failed: {e}") from e
                return None
        return self._client

    def search_company_filings(
        self,
        company_id: UUID,
        query: str,
        filing_types: Optional[List[str]] = None,
        limit: int = 5,
        year: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Semantic search over company filings.

        ``year`` is the fiscal year stored in the payload (FY2025 -> 2025).
        Two annual reports of the same company otherwise match equally well on
        a topic and the top-k mixes both periods; filtering keeps the answer
        tied to the year the question named.
        """
        client = self._get_client()
        if not client:
            return []

        try:
            # Generate embedding (would use OpenAI in production)
            query_embedding = self._embed_text(query)

            from qdrant_client.models import (
                FieldCondition,
                Filter,
                MatchAny,
                MatchValue,
            )

            conditions = [
                FieldCondition(
                    key="company_id",
                    match=MatchValue(value=str(company_id)),
                )
            ]
            if filing_types:
                # qdrant-client >= 1.15 removed `any` from MatchValue; the
                # multi-value matcher is MatchAny. Passing MatchValue(any=...)
                # raises a pydantic ValidationError, which used to be swallowed
                # and returned as "no results".
                wanted = normalise_filing_types(filing_types)
                if wanted:
                    conditions.append(
                        FieldCondition(
                            key="filing_type",
                            match=MatchAny(any=wanted),
                        )
                    )
            if year is not None:
                conditions.append(
                    FieldCondition(key="year", match=MatchValue(value=int(year)))
                )

            # Dense recall first, lexical ranking second. The gold statement
            # page is often inside the top 50 and outside the top 10; BM25 over
            # that pool fixes the order without a reindex or a second embedding
            # call. The floor keeps the pool usable when the caller asks for 5.
            candidate_limit = min(100, max(50, limit * 5))
            response = client.query_points(
                collection_name="company_filings",
                query=query_embedding,
                query_filter=Filter(must=conditions) if conditions else None,
                limit=candidate_limit,
                with_payload=True,
            )
            results = response.points

            hits = [
                {
                    "text": hit.payload.get("text", ""),
                    "score": hit.score,
                    "filing_id": hit.payload.get("filing_id"),
                    "filing_type": hit.payload.get("filing_type"),
                    "filing_date": hit.payload.get("filing_date"),
                    "company": hit.payload.get("company"),
                    "ticker": hit.payload.get("ticker"),
                    "section": hit.payload.get("section"),
                    "page_number": hit.payload.get("page_number"),
                    "page_end": hit.payload.get("page_end"),
                    "year": hit.payload.get("year"),
                    "chunk_id": hit.payload.get("chunk_id"),
                }
                for hit in results
            ]
            return rerank(query, hits, limit)
        except Exception as e:
            return self._handle_retrieval_error("search_company_filings", e)

    def search_user_upload(
        self,
        user_id: UUID,
        upload_id: UUID,
        query: str,
        limit: int = 10,
    ) -> List[Dict[str, Any]]:
        """Search within user-uploaded document."""
        client = self._get_client()
        if not client:
            return []

        try:
            query_embedding = self._embed_text(query)

            from qdrant_client.models import Filter, FieldCondition, MatchValue

            response = client.query_points(
                collection_name="user_uploads",
                query=query_embedding,
                query_filter=Filter(
                    must=[
                        FieldCondition(
                            key="user_id",
                            match=MatchValue(value=str(user_id)),
                        ),
                        FieldCondition(
                            key="upload_id",
                            match=MatchValue(value=str(upload_id)),
                        ),
                    ]
                ),
                limit=limit,
                with_payload=True,
            )
            results = response.points

            return [
                {
                    "text": hit.payload.get("text", ""),
                    "score": hit.score,
                    "page_number": hit.payload.get("page_number"),
                    "slide_title": hit.payload.get("slide_title", ""),
                }
                for hit in results
            ]
        except Exception as e:
            return self._handle_retrieval_error("search_user_upload", e)

    def thematic_search(
        self,
        query: str,
        limit: int = 15,
        min_score: float = 0.5,
    ) -> List[Dict[str, Any]]:
        """Global semantic search across all companies for thematic discovery."""
        client = self._get_client()
        if not client:
            return []

        try:
            query_embedding = self._embed_text(query)

            # Search across all filings without company_id filter
            response = client.query_points(
                collection_name="company_filings",
                query=query_embedding,
                limit=limit,
                with_payload=True,
                score_threshold=min_score,
            )
            results = response.points

            # Aggregate by company to find top matching companies
            company_matches = {}
            for hit in results:
                cid = hit.payload.get("company_id")
                if not cid:
                    continue
                    
                if cid not in company_matches:
                    company_matches[cid] = {
                        "company_id": cid,
                        "company_name": hit.payload.get("company", "Unknown"),
                        "max_score": hit.score,
                        "match_count": 1,
                        "evidence": [hit.payload.get("text", "")]
                    }
                else:
                    company_matches[cid]["match_count"] += 1
                    if hit.score > company_matches[cid]["max_score"]:
                        company_matches[cid]["max_score"] = hit.score
                    # Keep up to 3 evidence snippets per company
                    if len(company_matches[cid]["evidence"]) < 3:
                        company_matches[cid]["evidence"].append(hit.payload.get("text", ""))

            # Sort companies by max score
            sorted_companies = sorted(
                list(company_matches.values()), 
                key=lambda x: x["max_score"], 
                reverse=True
            )
            return sorted_companies
            
        except Exception as e:
            return self._handle_retrieval_error("thematic_search", e)

    def health_check(self) -> Dict[str, Any]:
        """Embed a probe string and report whether the provider is usable."""
        vector = self._embed_text("retrieval health probe")
        norm = sum(value * value for value in vector) ** 0.5
        return {"ok": norm > 0.0, "dim": len(vector), "norm": norm}

    def _embed_text(self, text: str) -> List[float]:
        """Generate embedding using configured provider (Ollama nomic-embed-text / OpenAI)."""
        try:
            embeddings = get_embeddings()
            vector = embeddings.embed_query(text)
        except Exception as e:
            logger.error("Embedding generation failed: %s", e, exc_info=True)
            if self._fail_loudly:
                raise RetrievalError(f"Embedding generation failed: {e}") from e
            return [0.0] * get_embedding_dim()

        if not vector or not any(value != 0.0 for value in vector):
            message = "Embedding provider returned an empty or all-zero vector"
            logger.error(message)
            if self._fail_loudly:
                raise RetrievalError(message)
        return vector
