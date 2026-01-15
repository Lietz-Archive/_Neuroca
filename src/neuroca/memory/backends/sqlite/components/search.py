"""
SQLite Search Operations Component

This module provides a class for handling search operations on memory items
in the SQLite database, including filtering, sorting, and pagination.
"""

import json
import logging
import sqlite3
from datetime import datetime, timezone
from typing import Any, List, Optional, Tuple

from neuroca.memory.models.memory_item import MemoryItem
from neuroca.memory.models.search import MemorySearchOptions as SearchFilter, MemorySearchResult as SearchResult, MemorySearchResults as SearchResults

logger = logging.getLogger(__name__)


class SQLiteSearch:
    """
    Handles search operations for memory items in SQLite database.
    
    This class provides methods for searching memory items in the SQLite database
    based on content, tags, metadata, and other criteria.
    """
    
    def __init__(self, connection_manager):
        """
        Initialize the search operations handler.
        
        Args:
            connection_manager: SQLiteConnection instance to manage database connections
        """
        self.connection_manager = connection_manager
    
    def search(
        self,
        query: str,
        filter: Optional[SearchFilter] = None,
        limit: int = 10,
        offset: int = 0
    ) -> SearchResults:
        """
        Search for memory items based on query and filter criteria.
        
        Args:
            query: Search query string
            filter: Optional filter conditions
            limit: Maximum number of results to return
            offset: Number of results to skip (for pagination)
            
        Returns:
            SearchResults: Search results containing memory items and metadata
        """
        # Get a connection for the current thread
        conn = self.connection_manager.get_connection()
        
        # Normalise the requested limit against MemorySearchOptions constraints
        normalized_limit = limit if limit is not None else 10
        if normalized_limit > 100:
            normalized_limit = 100

        # Build the query
        sql_query, params = self._build_search_query(query, filter, normalized_limit, offset)
        
        # Execute the query
        rows = conn.execute(sql_query, params).fetchall()
        
        # Count total results (without pagination)
        count_query, count_params = self._build_count_query(query, filter)
        total_count = conn.execute(count_query, count_params).fetchone()[0]
        
        # Convert rows to memory items
        results = self._convert_rows_to_results(rows)
        
        # Build options compatible with MemorySearchOptions
        options_data = filter.dict() if filter is not None else {}
        options_data.setdefault("query", query)
        options_data.setdefault("limit", normalized_limit)
        options_data.setdefault("offset", offset or 0)
        options = SearchFilter(**options_data)
        
        # Create search results in the canonical shape
        search_results = SearchResults(
            results=results,
            total_count=total_count,
            query=query,
            options=options,
        )
        # Backwards-compatible pagination-style metadata for legacy callers
        effective_offset = offset or 0
        search_results.total_results = total_count
        search_results.page = (
            effective_offset // normalized_limit + 1 if normalized_limit > 0 else 1
        )
        search_results.page_size = normalized_limit
        search_results.total_pages = (
            (total_count + normalized_limit - 1) // normalized_limit
            if normalized_limit > 0
            else 1
        )
        
        logger.debug(f"Search for '{query}' returned {len(results)} results")
        return search_results
    
    def count(self, filter: Optional[SearchFilter] = None) -> int:
        """
        Count memory items matching the given filter.
        
        Args:
            filter: Optional filter conditions
            
        Returns:
            int: Count of matching memory items
        """
        # Get a connection for the current thread
        conn = self.connection_manager.get_connection()
        
        # Build the count query
        count_query, count_params = self._build_count_query("", filter)
        
        # Execute the query
        count = conn.execute(count_query, count_params).fetchone()[0]
        
        logger.debug(f"Count returned {count} memories")
        return count
    
    def _build_search_query(
        self,
        query: str,
        filter: Optional[SearchFilter],
        limit: int,
        offset: int
    ) -> Tuple[str, List]:
        """
        Build SQL query for searching memory items.
        
        Args:
            query: Search query string
            filter: Optional filter conditions
            limit: Maximum number of results to return
            offset: Number of results to skip
            
        Returns:
            Tuple[str, List]: SQL query string and parameters
        """
        # Base query
        sql_query = """
            SELECT DISTINCT m.id, m.content, m.summary, m.created_at,
                   m.last_accessed, m.last_modified, mm.metadata_json
            FROM memory_items m
            LEFT JOIN memory_metadata mm ON m.id = mm.memory_id
            LEFT JOIN memory_tags mt ON m.id = mt.memory_id
        """
        
        # Add WHERE clause if needed
        where_clauses = []
        params = []
        
        # Add search query if provided
        if query:
            where_clauses.append("""
                (m.content LIKE ? OR m.summary LIKE ? OR mt.tag LIKE ?)
            """)
            search_term = f"%{query}%"
            params.extend([search_term, search_term, search_term])
        
        # Add filters if provided
        if filter:
            self._add_filter_clauses(filter, where_clauses, params)
        
        # Add WHERE clause if any conditions are present
        if where_clauses:
            sql_query += " WHERE " + " AND ".join(where_clauses)
        
        # Add order by
        sql_query += " ORDER BY m.created_at DESC"
        
        # Add pagination
        sql_query += " LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        
        return sql_query, params
    
    def _build_count_query(
        self,
        query: str,
        filter: Optional[SearchFilter]
    ) -> Tuple[str, List]:
        """
        Build SQL query for counting memory items.
        
        Args:
            query: Search query string
            filter: Optional filter conditions
            
        Returns:
            Tuple[str, List]: SQL query string and parameters
        """
        # Base query
        count_query = """
            SELECT COUNT(DISTINCT m.id)
            FROM memory_items m
            LEFT JOIN memory_metadata mm ON m.id = mm.memory_id
            LEFT JOIN memory_tags mt ON m.id = mt.memory_id
        """
        
        # Add WHERE clause if needed
        where_clauses = []
        params = []
        
        # Add search query if provided
        if query:
            where_clauses.append("""
                (m.content LIKE ? OR m.summary LIKE ? OR mt.tag LIKE ?)
            """)
            search_term = f"%{query}%"
            params.extend([search_term, search_term, search_term])
        
        # Add filters if provided
        if filter:
            self._add_filter_clauses(filter, where_clauses, params)
        
        # Add WHERE clause if any conditions are present
        if where_clauses:
            count_query += " WHERE " + " AND ".join(where_clauses)
        
        return count_query, params
    
    def _add_filter_clauses(
        self,
        filter: SearchFilter,
        where_clauses: List[str],
        params: List
    ) -> None:
        """
        Add filter clauses to the WHERE clause.
        
        Args:
            filter: Filter conditions
            where_clauses: List of WHERE clause conditions
            params: List of query parameters
        """
        if filter.min_importance is not None:
            where_clauses.append("""
                (json_extract(mm.metadata_json, '$.importance') >= ?)
            """)
            params.append(filter.min_importance)
        
        max_importance = getattr(filter, "max_importance", None)
        if max_importance is not None:
            where_clauses.append("""
                (json_extract(mm.metadata_json, '$.importance') <= ?)
            """)
            params.append(max_importance)
        
        statuses = getattr(filter, "status", None)
        if statuses:
            if isinstance(statuses, str):
                status_values = [statuses]
            else:
                status_values = list(statuses)
            placeholders = ", ".join(["?"] * len(status_values))
            where_clauses.append(
                f"(json_extract(mm.metadata_json, '$.status') IN ({placeholders}))"
            )
            params.extend(status_values)
        
        if filter.tags:
            placeholders = ", ".join(["?"] * len(filter.tags))
            where_clauses.append(f"""
                m.id IN (
                    SELECT memory_id FROM memory_tags
                    WHERE tag IN ({placeholders})
                    GROUP BY memory_id
                    HAVING COUNT(DISTINCT tag) = ?
                )
            """)
            params.extend(filter.tags)
            params.append(len(filter.tags))
        
        if filter.created_after:
            where_clauses.append("m.created_at >= ?")
            params.append(self._normalise_timestamp(filter.created_after))

        if filter.created_before:
            where_clauses.append("m.created_at <= ?")
            params.append(self._normalise_timestamp(filter.created_before))

        if filter.accessed_after:
            where_clauses.append("m.last_accessed >= ?")
            params.append(self._normalise_timestamp(filter.accessed_after))

        if filter.accessed_before:
            where_clauses.append("m.last_accessed <= ?")
            params.append(self._normalise_timestamp(filter.accessed_before))
    
    def _convert_rows_to_results(self, rows: List[sqlite3.Row]) -> List[SearchResult]:
        """
        Convert SQL rows to search results.
        
        Args:
            rows: SQL result rows
            
        Returns:
            List[SearchResult]: List of search results
        """
        results = []
        
        for row in rows:
            metadata = {}
            if row[6]:  # metadata_json
                metadata = json.loads(row[6])
                tags_field = metadata.get("tags")
                if isinstance(tags_field, list):
                    metadata["tags"] = {str(tag): True for tag in tags_field}

            content_value = row[1]
            if isinstance(content_value, str):
                content_payload: dict[str, Any] = {"text": content_value}
            else:
                content_payload = content_value

            memory_item = MemoryItem(
                id=row[0],
                content=content_payload,
                summary=row[2],
                metadata=metadata
            )
            
            # For simplicity, use a constant relevance score; callers can
            # re-rank results if needed.
            score = 1.0
            tier_label = "ltm"
            
            results.append(
                SearchResult(
                    memory=memory_item,
                    relevance=score,
                    tier=tier_label,
                )
            )

        return results

    @staticmethod
    def _normalise_timestamp(value: Any) -> Any:
        """Convert datetime filters to timezone-aware ISO strings."""

        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc).isoformat()
        return value
        
    def filter_items(
        self,
        filters: Optional[dict] = None,
        sort_by: Optional[str] = None,
        ascending: bool = True,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> List[dict]:
        """
        Filter memory items based on specified criteria.
        
        Args:
            filters: Dict of field-value pairs to filter by
            sort_by: Field to sort results by
            ascending: Sort order
            limit: Maximum number of results
            offset: Number of results to skip
            
        Returns:
            List of items matching the filter criteria
        """
        # Convert the generic filters to SearchFilter if provided
        search_filter = None
        if filters:
            filter_args = {}
            
            # Map common filter fields
            if "importance" in filters:
                filter_args["min_importance"] = filters["importance"]
                
            if "status" in filters:
                filter_args["status"] = filters["status"]
                
            if "tags" in filters:
                filter_args["tags"] = filters["tags"] if isinstance(filters["tags"], list) else [filters["tags"]]
                
            # Add time-based filters if present
            if "created_after" in filters:
                filter_args["created_after"] = filters["created_after"]
                
            if "created_before" in filters:
                filter_args["created_before"] = filters["created_before"]
                
            # Create SearchFilter object
            search_filter = SearchFilter(**filter_args)
        
        # Perform search with empty query string (just filtering)
        results = self.search(
            query="",
            filter=search_filter,
            limit=limit or 100,  # Default limit
            offset=offset or 0
        )
        
        # Convert results to dict format
        items = []
        for result in results.results:
            # Create dict with id
            item_dict = {"_id": result.memory.id}
            
            # Add basic memory item fields
            item_dict.update(result.memory.model_dump())
            
            items.append(item_dict)
            
        return items
