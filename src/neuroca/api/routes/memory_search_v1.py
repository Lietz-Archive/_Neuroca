"""Versioned FastAPI routes for memory search/count/stats (v1).

Contract:
- POST /v1/memory/search -> MemorySearchResults
- POST /v1/memory/count  -> int
- GET  /v1/memory/stats  -> dict (tier/system stats)

These endpoints adapt the MemoryService/MemoryManager interfaces to the
uniform backend feature contract defined in neuroca.memory.models.search.
"""

from __future__ import annotations

import logging
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status

# Reuse authentication and service providers from v1 memory routes
# to keep security and DI consistent.
from neuroca.api.routes.memory_v1 import (  # noqa: F401
    authenticate_request,
    get_memory_service,
)
from neuroca.memory.service import MemoryService, User
from neuroca.memory.models.search import (
    MemorySearchOptions,
    MemorySearchResult,
    MemorySearchResults,
)
from neuroca.memory.models.memory_item import MemoryItem

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/v1/memory",
    tags=["memory"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "Unauthorized"},
        status.HTTP_403_FORBIDDEN: {"description": "Forbidden"},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"description": "Internal server error"},
    },
)


def _owner_filter_for(current_user: User) -> dict[str, Any] | None:
    """Return a metadata-based owner filter for non-admin callers."""
    is_admin = bool(getattr(current_user, "is_admin", False))
    user_id = getattr(current_user, "id", None)
    if is_admin or not user_id:
        return None
    ident = str(user_id).strip()
    if not ident:
        return None
    return {"metadata.user_id": ident}


async def _ensure_initialized(svc: MemoryService) -> None:
    # Internal helper to ensure the memory manager is ready
    if hasattr(svc, "_ensure_initialized"):
        await svc._ensure_initialized()  # type: ignore[attr-defined]


def _page_slice(data: List[Any], offset: int, limit: int) -> List[Any]:
    start = max(0, offset or 0)
    end = start + (limit or 10)
    return data[start:end]


def _extract_tiers(options: MemorySearchOptions) -> Optional[List[str]]:
    # Normalize tier list from options; supports None
    return options.tiers if options.tiers else None


def _extract_tags(options: MemorySearchOptions) -> Optional[List[str]]:
    return options.tags if options.tags else None


def _derive_tier_from_item(item: Any, default: str = "stm") -> str:
    # Robust extraction from MemoryItem, dict, or generic object
    try:
        from neuroca.memory.models.memory_item import MemoryItem as _MI  # local to avoid cycles
    except Exception:
        _MI = None  # type: ignore[assignment]
    if _MI is not None and isinstance(item, _MI):
        tier = getattr(getattr(item, "metadata", None), "tier", None)
        if isinstance(tier, str) and tier.strip():
            return tier
        return default

    metadata = None
    if isinstance(item, dict):
        metadata = item.get("metadata") or {}
    else:
        metadata = getattr(item, "metadata", None)
        if hasattr(metadata, "model_dump"):
            metadata = metadata.model_dump()
        elif hasattr(metadata, "dict"):
            metadata = metadata.dict()

    if isinstance(metadata, dict):
        tier = metadata.get("tier")
        if isinstance(tier, str) and tier.strip():
            return tier
    return default


def _to_memory_item(item: Any) -> MemoryItem:
    """
    Coerce a raw search item (dict/object) into a MemoryItem to satisfy the
    uniform contract (MemorySearchResult.memory: MemoryItem).
    """
    if isinstance(item, MemoryItem):
        return item

    if isinstance(item, dict):
        # Construct content if missing by lifting common top-level fields
        content = item.get("content")
        if content is None:
            content_payload: dict[str, Any] = {}
            for k in ("text", "summary", "json_data", "raw_content"):
                if k in item and item[k] is not None:
                    content_payload[k] = item[k]
            if not content_payload:
                # Fallback: preserve unknown shape as raw_content
                content_payload["raw_content"] = str(
                    {k: v for k, v in item.items() if k not in ("metadata",)}
                )
            content = content_payload

        metadata = item.get("metadata") or {}

        mi_dict: dict[str, Any] = {
            "content": content,
            "metadata": metadata,
        }
        # Optional fields if available
        if item.get("id"):
            mi_dict["id"] = item["id"]
        if "summary" in item:
            mi_dict["summary"] = item["summary"]
        if "embedding" in item:
            mi_dict["embedding"] = item["embedding"]

        return MemoryItem(**mi_dict)

    # Unknown type -> wrap stringified payload
    return MemoryItem(content={"raw_content": str(item)})


def _to_results(
    raw: List[Any],
    options: MemorySearchOptions,
    total_count: int,
) -> MemorySearchResults:
    # Map raw results to MemorySearchResult objects with minimal ranking fields
    results: List[MemorySearchResult] = []
    base_rank = (options.offset or 0) + 1
    for idx, item in enumerate(raw):
        mem = _to_memory_item(item)
        results.append(
            MemorySearchResult(
                memory=mem,
                tier=_derive_tier_from_item(mem),
                relevance=1.0,
                rank=base_rank + idx,
            )
        )
    return MemorySearchResults(
        results=results,
        total_count=total_count,
        query=options.query,
        options=options,
        execution_time_ms=None,  # could be populated via timing wrapper if desired
    )


@router.post(
    "/search",
    response_model=MemorySearchResults,
    summary="Search memories (uniform contract)",
    response_model_exclude_unset=True,
)
async def search_memories(
    options: MemorySearchOptions,
    current_user: User = Depends(authenticate_request),
    memory_service: MemoryService = Depends(get_memory_service),
) -> MemorySearchResults:
    """
    Perform a memory search according to MemorySearchOptions and return
    a standardized MemorySearchResults payload.
    """
    try:
        await _ensure_initialized(memory_service)

        # Build scope for the requestor; leverage service internal helper
        if hasattr(memory_service, "_build_scope"):
            scope = memory_service._build_scope(  # type: ignore[attr-defined]
                user=current_user,
                roles=getattr(current_user, "roles", []),
                allow_admin=getattr(current_user, "is_admin", False),
            )
        else:  # Fallback: no scoping available
            scope = None

        # Combine metadata filters: enforce owner scoping for non-admins
        metadata_filters = dict(options.metadata_filters or {})
        owner_filter = _owner_filter_for(current_user)
        if owner_filter:
            metadata_filters.update(owner_filter)

        # Pull raw results with an expanded limit to emulate offset slicing if the
        # manager does not support offset natively.
        tiers = _extract_tiers(options)
        tags = _extract_tags(options)

        # Request up to offset+limit results, then slice
        fetch_limit = (options.offset or 0) + (options.limit or 10)

        raw_page = await memory_service.memory_manager.search_memories(  # type: ignore[attr-defined]
            query=options.query,
            embedding=options.embedding,
            tags=tags,
            metadata_filters=metadata_filters or None,
            limit=fetch_limit,
            min_relevance=options.min_relevance,
            tiers=tiers,
            scope=scope,
        )

        # Count total by rerunning with a larger cap (best-effort fallback).
        # Backends with native count should eventually surface that via service.
        total_raw = await memory_service.memory_manager.search_memories(  # type: ignore[attr-defined]
            query=options.query,
            embedding=options.embedding,
            tags=tags,
            metadata_filters=metadata_filters or None,
            limit=1_000_000,
            min_relevance=options.min_relevance,
            tiers=tiers,
            scope=scope,
        )
        total_count = len(total_raw)

        # Apply offset window on the first fetch to avoid returning too many
        window = _page_slice(raw_page, options.offset or 0, options.limit or 10)

        return _to_results(window, options, total_count)

    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("Error performing memory search")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to perform search: {exc}",
        ) from exc


@router.post(
    "/count",
    response_model=int,
    summary="Count memories matching search options",
)
async def count_memories(
    options: MemorySearchOptions,
    current_user: User = Depends(authenticate_request),
    memory_service: MemoryService = Depends(get_memory_service),
) -> int:
    """
    Return the total number of memories matching the provided search options.
    """
    try:
        await _ensure_initialized(memory_service)

        if hasattr(memory_service, "_build_scope"):
            scope = memory_service._build_scope(  # type: ignore[attr-defined]
                user=current_user,
                roles=getattr(current_user, "roles", []),
                allow_admin=getattr(current_user, "is_admin", False),
            )
        else:
            scope = None

        metadata_filters = dict(options.metadata_filters or {})
        owner_filter = _owner_filter_for(current_user)
        if owner_filter:
            metadata_filters.update(owner_filter)

        tiers = _extract_tiers(options)
        tags = _extract_tags(options)

        all_matches = await memory_service.memory_manager.search_memories(  # type: ignore[attr-defined]
            query=options.query,
            embedding=options.embedding,
            tags=tags,
            metadata_filters=metadata_filters or None,
            limit=1_000_000,
            min_relevance=options.min_relevance,
            tiers=tiers,
            scope=scope,
        )
        return len(all_matches)

    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("Error counting memories")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to count memories: {exc}",
        ) from exc


@router.get(
    "/stats",
    response_model=dict,
    summary="Get system/tier statistics",
)
async def get_stats(
    current_user: User = Depends(authenticate_request),
    memory_service: MemoryService = Depends(get_memory_service),
) -> dict:
    """
    Return system and tier statistics. This call does not currently apply
    MemorySearchOptions filters and is intended as an operational summary.
    """
    try:
        await _ensure_initialized(memory_service)
        # Existing service returns global/system stats; can be extended later to
        # include user-scoped stats if needed.
        return await memory_service.get_memory_stats(user_id=getattr(current_user, "id", None))
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("Error getting memory stats")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch stats: {exc}",
        ) from exc


__all__ = ["router"]