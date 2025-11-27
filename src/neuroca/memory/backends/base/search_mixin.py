"""
Uniform search mixin providing a default search() implementation for storage backends.

This keeps BaseStorageBackend under the 500-LOC limit by extracting non-core logic.
The mixin assumes 'self' implements CoreOperations.query and may have 'tier_name'.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from neuroca.memory.backends.base.operations import CoreOperations
from neuroca.memory.models.memory_item import MemoryItem
from neuroca.memory.models.search import (
    MemorySearchOptions,
    MemorySearchResult,
    MemorySearchResults,
)

logger = logging.getLogger(__name__)


class UniformSearchMixin:
    """
    Provides a default text-centric search() implementation for non-vector backends.

    Backends with specialized search (e.g., vector/Qdrant) should override search().
    """

    async def search(
        self,
        query: str,
        filter: Optional[MemorySearchOptions] = None,
        limit: int = 10,
        offset: int = 0,
        query_embedding: Optional[List[float]] = None,  # reserved for vector backends
    ) -> MemorySearchResults:
        """
        Default uniform search implementation.

        Behavior:
        - Applies metadata filters via CoreOperations.query().
        - If a text query is provided and no vector-specific handler exists here,
          performs a simple lexical match on content/summary/tags fields.
        - Paginates using limit/offset.
        - Wraps results as MemorySearchResult entries.
        """
        # 'query_embedding' is unused in this default implementation
        del query_embedding

        # Build a dict-based filter for the CoreOperations.query() path
        filter_dict: Optional[Dict[str, Any]] = None
        if isinstance(filter, MemorySearchOptions):
            # Prefer explicit metadata filters if provided
            filter_dict = dict(filter.metadata_filters or {})
            # Some common filter facets we can project into metadata filters
            if filter.tags:
                filter_dict["metadata.tags"] = filter.tags
            if filter.tiers:
                filter_dict["metadata.tier"] = filter.tiers
            if filter.status:
                filter_dict["metadata.status"] = filter.status

        # Pull candidate set (no pagination at this stage to allow lexical filtering)
        candidates: List[Dict[str, Any]] = await CoreOperations.query(
            self,
            filters=filter_dict,
            sort_by=None,
            ascending=True,
            limit=None,
            offset=None,
        )

        # Simple lexical filter if query string is provided
        def _extract_text(entry: Dict[str, Any]) -> str:
            content = entry.get("content", {})
            text = ""
            if isinstance(content, dict):
                text = str(content.get("text") or content.get("summary") or "")
            else:
                text = str(content)
            # Also look into tags/summary if present
            meta = entry.get("metadata", {})
            if not text and isinstance(meta, dict):
                text = str(meta.get("summary") or "")
            return text.lower()

        if query:
            q = query.lower()
            candidates = [
                e for e in candidates
                if (q in _extract_text(e)) or (q in str(e.get("summary", "")).lower())
            ]

        total_count = len(candidates)

        # Pagination
        start = max(0, int(offset or 0))
        end = start + max(1, int(limit or 10))
        page_slice = candidates[start:end]

        # Wrap results in MemorySearchResult
        results: List[MemorySearchResult] = []
        for idx, entry in enumerate(page_slice, start=1):
            try:
                memory = MemoryItem.model_validate(entry) if isinstance(entry, dict) else entry
            except Exception:
                # If this entry cannot be coerced into a MemoryItem, skip it
                continue
            results.append(
                MemorySearchResult(
                    memory=memory,
                    relevance=1.0,
                    tier=getattr(self, "tier_name", "generic"),
                    rank=idx,
                )
            )

        # Prepare options for the result
        options = filter if isinstance(filter, MemorySearchOptions) else MemorySearchOptions(
            query=query,
            limit=limit,
            offset=offset,
        )

        return MemorySearchResults(
            results=results,
            total_count=total_count,
            query=query,
            options=options,
        )