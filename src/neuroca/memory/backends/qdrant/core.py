"""Qdrant-powered vector storage backend."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence

from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

from .helpers import (
    build_client,
    require_client,
    run_client,
    ensure_collection,
    safe_delete_collection,
    retrieve_single,
    retrieve_many,
    scroll_collection,
    upsert_points,
    delete_points,
    count_points,
    query_points,
    memory_to_point,
    record_to_payload,
    coerce_memory_item,
    point_id,
)

from neuroca.memory.backends.base import BaseStorageBackend
from neuroca.memory.exceptions import StorageInitializationError, StorageOperationError
from neuroca.memory.interfaces.stats import StorageStats
from neuroca.memory.models.memory_item import MemoryItem
from neuroca.memory.models.search import (
    MemorySearchOptions,
    MemorySearchResult,
    MemorySearchResults,
)

from .filtering import attach_relevance, extract_nested_value, matches_filters

logger = logging.getLogger(__name__)



class QdrantVectorBackend(BaseStorageBackend):
    """Production-ready storage backend backed by a Qdrant collection."""

    def __init__(
        self,
        *,
        collection_name: str = "neuroca_memories",
        dimension: int = 768,
        distance: str = "cosine",
        recreate_collection: bool = False,
        client: Optional[QdrantClient] = None,
        **config: Any,
    ) -> None:
        """Configure the backend with collection metadata and connection details."""

        base_config: Dict[str, Any] = dict(config)
        base_config.setdefault("collection_name", collection_name)
        base_config.setdefault("dimension", dimension)
        base_config.setdefault("distance", distance)
        base_config.setdefault("recreate_collection", recreate_collection)
        super().__init__(base_config)

        self.collection_name = collection_name
        self.dimension = dimension
        self.distance = distance
        self.recreate_collection = recreate_collection
        self._client = client

    async def _initialize_backend(self) -> None:
        """Instantiate the Qdrant client and prepare the target collection."""

        if self._client is None:
            self._client = build_client(self.config)
        if self._client is None:
            raise StorageInitializationError("Qdrant client could not be created")
        if self.recreate_collection:
            await run_client(safe_delete_collection, require_client(self._client), self.collection_name)
        await run_client(ensure_collection, require_client(self._client), self.collection_name, self.dimension, self.distance)

    async def _shutdown_backend(self) -> None:
        """Release Qdrant resources."""

        client = self._client
        if client is None:
            return
        try:
            await run_client(client.close)
        finally:
            self._client = None

    async def _create_item(self, item_id: str, data: Dict[str, Any]) -> bool:
        """Insert *data* into Qdrant using the provided identifier."""

        memory_item = coerce_memory_item(item_id, data)
        await upsert_points(require_client(self._client), self.collection_name, [memory_to_point(memory_item, dimension=self.dimension)])
        return True

    async def _read_item(self, item_id: str) -> Optional[Dict[str, Any]]:
        """Return the stored payload for *item_id* if it exists."""

        record = await retrieve_single(require_client(self._client), self.collection_name, point_id(item_id))
        return record_to_payload(record) if record else None

    async def _update_item(self, item_id: str, data: Dict[str, Any]) -> bool:
        """Replace the stored payload for *item_id* with *data*."""

        payload = dict(data)
        if not payload.get("embedding"):
            record = await retrieve_single(require_client(self._client), self.collection_name, point_id(item_id))
            vector = getattr(record, "vector", None) if record else None
            if vector is None:
                raise StorageOperationError("Qdrant backend requires embeddings on memory items")
            payload["embedding"] = list(vector)
        memory_item = coerce_memory_item(item_id, payload)
        await upsert_points(require_client(self._client), self.collection_name, [memory_to_point(memory_item, dimension=self.dimension)])
        return True

    async def _delete_item(self, item_id: str) -> bool:
        """Remove the memory entry with identifier *item_id*."""

        await delete_points(require_client(self._client), self.collection_name, [point_id(item_id)])
        return True

    async def _item_exists(self, item_id: str) -> bool:
        """Return True when *item_id* is present in the collection."""

        return await retrieve_single(require_client(self._client), self.collection_name, point_id(item_id)) is not None

    async def _query_items(
        self,
        filters: Optional[Dict[str, Any]] = None,
        sort_by: Optional[str] = None,
        ascending: bool = True,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Return payloads matching *filters* with optional ordering."""

        records = await scroll_collection(require_client(self._client), self.collection_name)
        payloads: List[Dict[str, Any]] = []
        for record in records:
            payload = record_to_payload(record)
            if filters and not matches_filters(payload, filters):
                continue
            payloads.append(payload)

        if sort_by:
            payloads.sort(key=lambda entry: extract_nested_value(entry, sort_by), reverse=not ascending)
        if offset:
            payloads = payloads[offset:]
        if limit is not None:
            payloads = payloads[:limit]
        return payloads

    async def _count_items(self, filters: Optional[Dict[str, Any]] = None) -> int:
        """Return the number of stored payloads satisfying *filters*."""

        if not filters:
            return await count_points(require_client(self._client), self.collection_name, exact=True)
        matches = await self._query_items(filters=filters)
        return len(matches)

    async def _clear_all_items(self) -> bool:
        """Delete and recreate the configured collection."""

        await run_client(safe_delete_collection, require_client(self._client), self.collection_name)
        await run_client(ensure_collection, require_client(self._client), self.collection_name, self.dimension, self.distance)
        return True

    async def _batch_create_items(self, items: Dict[str, Dict[str, Any]]) -> Dict[str, bool]:
        """Insert *items* in a single Qdrant upsert operation."""

        points = [memory_to_point(coerce_memory_item(item_id, data), dimension=self.dimension) for item_id, data in items.items()]
        await upsert_points(require_client(self._client), self.collection_name, points)
        return {item_id: True for item_id in items}

    async def _batch_read_items(self, item_ids: List[str]) -> Dict[str, Optional[Dict[str, Any]]]:
        """Return payloads for all requested *item_ids*."""

        records = await retrieve_many(
            require_client(self._client),
            self.collection_name,
            [point_id(item_id) for item_id in item_ids],
        )
        mapped: Dict[str, Optional[Dict[str, Any]]] = {str(item_id): None for item_id in item_ids}
        for record in records or []:
            payload = record_to_payload(record)
            key = str(payload.get("id", record.id))
            if key in mapped:
                mapped[key] = payload
        return mapped

    async def _batch_delete_items(self, item_ids: List[str]) -> Dict[str, bool]:
        """Remove multiple *item_ids* from the collection."""

        await delete_points(require_client(self._client), self.collection_name, [point_id(item_id) for item_id in item_ids])
        return {item_id: True for item_id in item_ids}

    async def _get_backend_stats(self) -> Dict[str, Any]:
        """Return lightweight statistics about the underlying collection."""

        count_val = await count_points(require_client(self._client), self.collection_name, exact=True)
        stats = StorageStats(
            backend_type="qdrant",
            item_count=int(count_val),
            storage_size_bytes=0,
            metadata_size_bytes=0,
            additional_info={
                "collection_name": self.collection_name,
                "vector_dimension": self.dimension,
                "distance": self.distance,
            },
        )
        return stats.to_dict()

    async def similarity_search(
        self,
        *,
        embedding: Sequence[float],
        filters: Optional[Dict[str, Any]] = None,
        limit: int = 10,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """Return the best matches for *embedding* applying optional *filters*."""

        if not embedding:
            raise StorageOperationError("Embedding must be provided for Qdrant search")

        fetch = limit + offset
        points = await query_points(
            require_client(self._client),
            self.collection_name,
            query=embedding,
            limit=max(fetch, limit),
            with_payload=True,
            with_vectors=True,
        )

        payloads: List[Dict[str, Any]] = []
        for point in points:
            payload = record_to_payload(point)
            if filters and not matches_filters(payload, filters):
                continue
            metadata = payload.setdefault("metadata", {})
            attach_relevance(metadata, getattr(point, "score", None))
            payloads.append(payload)

        if offset:
            payloads = payloads[offset:]
        if limit:
            payloads = payloads[:limit]
        return payloads

    async def store(self, memory_item: MemoryItem) -> str:
        """Persist *memory_item* and return its identifier."""

        await self.create(memory_item.id, memory_item.model_dump(mode="json"))
        return memory_item.id

    async def retrieve(self, memory_id: str) -> Optional[MemoryItem]:
        """Return a `MemoryItem` for *memory_id* if it exists."""

        data = await self.read(memory_id)
        return MemoryItem.model_validate(data) if data else None

    async def update(self, memory_item: MemoryItem) -> bool:  # type: ignore[override]
        """Update *memory_item* in-place within the Qdrant collection."""

        return await BaseStorageBackend.update(
            self,
            memory_item.id,
            memory_item.model_dump(mode="json"),
        )

    async def delete(self, memory_id: str) -> bool:  # type: ignore[override]
        """Delete the memory entry identified by *memory_id*."""

        return await BaseStorageBackend.delete(self, memory_id)

    async def batch_store(self, memory_items: List[MemoryItem]) -> List[str]:
        """Store *memory_items* and return the identifiers that were created."""

        created = await self._batch_create_items({item.id: item.model_dump(mode="json") for item in memory_items})
        return [item_id for item_id, success in created.items() if success]

    async def search(
        self,
        query: str,
        filter: Optional[MemorySearchOptions] = None,
        limit: int = 10,
        offset: int = 0,
        query_embedding: Optional[List[float]] = None,
    ) -> MemorySearchResults:
        """
        Vector similarity search returning standardized MemorySearchResults.

        Requires:
            - query_embedding: embedding to query the vector index with.
        Notes:
            - 'query' is accepted for interface uniformity and included in results but
              not used by the Qdrant vector search itself.
            - 'filter' (MemorySearchOptions) is projected to metadata filters only.
        """
        if not query_embedding:
            raise StorageOperationError("Query embedding is required for Qdrant search")

        # Project MemorySearchOptions to a plain dict for metadata filtering
        filter_dict: Optional[Dict[str, Any]] = filter.metadata_filters if filter else None

        # Execute similarity search with pagination
        payloads = await self.similarity_search(
            embedding=query_embedding,
            filters=filter_dict,
            limit=limit,
            offset=offset,
        )

        # Normalize options for the result payload
        options = filter or MemorySearchOptions(
            query=query,
            embedding=list(query_embedding),
            limit=limit,
            offset=offset,
        )

        # Wrap payloads into MemorySearchResult entries
        results: List[MemorySearchResult] = []
        for index, payload in enumerate(payloads, start=1):
            try:
                memory = MemoryItem.model_validate(payload)
            except Exception:
                # Skip entries that cannot be coerced into a MemoryItem
                continue

            # Extract relevance and tier from model or fallback to raw payload metadata
            meta_obj = getattr(memory, "metadata", None)
            relevance_val = getattr(meta_obj, "relevance", None) if meta_obj is not None else None
            tier_val = getattr(meta_obj, "tier", None) if meta_obj is not None else None
            if relevance_val is None and isinstance(payload, dict):
                relevance_val = (payload.get("metadata") or {}).get("relevance")
            if tier_val is None and isinstance(payload, dict):
                tier_val = (payload.get("metadata") or {}).get("tier")

            results.append(
                MemorySearchResult(
                    memory=memory,
                    relevance=float(relevance_val) if relevance_val is not None else 1.0,
                    tier=str(tier_val or "ltm"),
                    rank=index,
                    similarity=float(relevance_val) if relevance_val is not None else None,
                )
            )

        # Total count reflects metadata-filtered population (not similarity cut)
        total_count = await self._count_items(filter_dict)

        return MemorySearchResults(
            results=results,
            total_count=total_count,
            query=query,
            options=options,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------













