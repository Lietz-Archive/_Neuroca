"""Helpers for Qdrant backend: client ops and mapping utilities."""
from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any, Dict, List, Optional, Sequence

from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

from neuroca.memory.exceptions import StorageInitializationError, StorageOperationError
from neuroca.memory.models.memory_item import MemoryItem

logger = logging.getLogger(__name__)

__all__ = [
    "point_id",
    "build_client",
    "require_client",
    "run_client",
    "ensure_collection",
    "safe_delete_collection",
    "retrieve_single",
    "retrieve_many",
    "scroll_collection",
    "upsert_points",
    "delete_points",
    "count_points",
    "query_points",
    "build_payload",
    "record_to_payload",
    "memory_to_point",
    "coerce_memory_item",
]


def point_id(memory_id: str) -> str:
    """Return a deterministic UUID5 for the given memory_id."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, memory_id))


def build_client(config: Dict[str, Any]) -> Optional[QdrantClient]:
    """Construct a QdrantClient from config. Falls back to in-memory when unset."""
    options = {
        "url": config.get("url"),
        "host": config.get("host"),
        "port": config.get("port"),
        "grpc_port": config.get("grpc_port"),
        "api_key": config.get("api_key"),
        "prefer_grpc": config.get("prefer_grpc"),
        "timeout": config.get("timeout"),
        "path": config.get("path"),
        "location": config.get("location"),
    }
    filtered = {k: v for k, v in options.items() if v is not None}
    if not filtered:
        filtered["location"] = ":memory:"
    return QdrantClient(**filtered)


def require_client(client: Optional[QdrantClient]) -> QdrantClient:
    """Return client or raise if not initialised."""
    if client is None:
        raise StorageInitializationError("Qdrant client not initialised")
    return client


async def run_client(func, *args: Any, **kwargs: Any):
    """Execute a client call in a worker thread."""
    return await asyncio.to_thread(func, *args, **kwargs)


def _distance_enum(distance: str) -> qmodels.Distance:
    mapping = {
        "cosine": qmodels.Distance.COSINE,
        "dot": qmodels.Distance.DOT,
        "manhattan": qmodels.Distance.MANHATTAN,
        "euclid": qmodels.Distance.EUCLID,
    }
    return mapping.get((distance or "").lower(), qmodels.Distance.COSINE)


def ensure_collection(client: QdrantClient, collection_name: str, dimension: int, distance: str) -> None:
    """Create the collection when missing with the configured vector params."""
    if client.collection_exists(collection_name):
        return
    vector_params = qmodels.VectorParams(size=dimension, distance=_distance_enum(distance))
    client.create_collection(collection_name=collection_name, vectors_config=vector_params)


def safe_delete_collection(client: QdrantClient, collection_name: str) -> None:
    """Drop the collection if it exists, logging any error."""
    try:
        if client.collection_exists(collection_name):
            client.delete_collection(collection_name)
    except Exception as exc:  # pragma: no cover - defensive logging
        logger.warning("Failed to drop collection %s: %s", collection_name, exc)


async def retrieve_single(client: QdrantClient, collection_name: str, point: str):
    """Retrieve a single record by Qdrant point id string."""
    records = await run_client(
        client.retrieve,
        collection_name=collection_name,
        ids=[point],
        with_payload=True,
        with_vectors=True,
    )
    if not records:
        return None
    return records[0]


async def retrieve_many(client: QdrantClient, collection_name: str, points: List[str]):
    """Retrieve many records by Qdrant point ids, preserving order in response mapping."""
    return await run_client(
        client.retrieve,
        collection_name=collection_name,
        ids=points,
        with_payload=True,
        with_vectors=True,
    )


async def scroll_collection(client: QdrantClient, collection_name: str, *, limit: int = 256) -> List[Any]:
    """Return all records in the collection via scroll pagination."""
    offset = None
    records: List[Any] = []
    while True:
        batch, offset = await run_client(
            client.scroll,
            collection_name=collection_name,
            limit=limit,
            with_payload=True,
            with_vectors=True,
            offset=offset,
        )
        records.extend(batch or [])
        if offset is None:
            break
    return records


async def upsert_points(client: QdrantClient, collection_name: str, points: Sequence[qmodels.PointStruct]) -> None:
    """Upsert provided points into collection."""
    if not points:
        return
    await run_client(
        client.upsert,
        collection_name=collection_name,
        points=list(points),
    )


async def delete_points(client: QdrantClient, collection_name: str, point_ids: Sequence[str]) -> None:
    """Delete points by ids."""
    if not point_ids:
        return
    selector = qmodels.PointIdsList(points=list(point_ids))
    await run_client(
        client.delete,
        collection_name=collection_name,
        points_selector=selector,
    )


async def count_points(client: QdrantClient, collection_name: str, *, exact: bool = True) -> int:
    """Return number of stored points in the collection."""
    response = await run_client(
        client.count,
        collection_name=collection_name,
        exact=exact,
    )
    return int(getattr(response, "count", 0))


async def query_points(
    client: QdrantClient,
    collection_name: str,
    *,
    query: Sequence[float],
    limit: int,
    with_payload: bool = True,
    with_vectors: bool = True,
):
    """Query vector index and return raw qdrant points."""
    response = await run_client(
        client.query_points,
        collection_name=collection_name,
        query=list(query),
        limit=limit,
        with_payload=with_payload,
        with_vectors=with_vectors,
    )
    return getattr(response, "points", response) or []


def build_payload(memory_item: MemoryItem) -> Dict[str, Any]:
    """Return a serialisable payload for provided memory item."""
    payload = memory_item.model_dump(mode="json")
    metadata = payload.get("metadata", {}) or {}
    metadata.setdefault("tier", memory_item.metadata.tier)
    payload["metadata"] = metadata
    return payload


def record_to_payload(record: Any) -> Dict[str, Any]:
    """Transform qdrant record into plain dictionary payload."""
    payload = dict(getattr(record, "payload", {}) or {})
    if "embedding" not in payload and getattr(record, "vector", None) is not None:
        payload["embedding"] = list(record.vector)
    if "id" not in payload:
        payload["id"] = str(getattr(record, "id", ""))
    return payload


def memory_to_point(memory_item: MemoryItem, *, dimension: int) -> qmodels.PointStruct:
    """Convert MemoryItem into qdrant PointStruct enforcing dimension constraints."""
    if not memory_item.embedding:
        raise StorageOperationError("Qdrant backend requires embeddings on memory items")
    if len(memory_item.embedding) != dimension:
        raise StorageOperationError(
            "Embedding dimension mismatch: expected "
            f"{dimension}, received {len(memory_item.embedding)}"
        )
    return qmodels.PointStruct(
        id=point_id(memory_item.id),
        vector=list(memory_item.embedding),
        payload=build_payload(memory_item),
    )


def coerce_memory_item(item_id: str, data: Dict[str, Any]) -> MemoryItem:
    """Return validated MemoryItem merged with explicit item_id when provided."""
    memory_item = MemoryItem.model_validate(data)
    memory_item.id = item_id or memory_item.id
    if not memory_item.embedding:
        raise StorageOperationError("Qdrant backend requires embeddings on memory items")
    return memory_item