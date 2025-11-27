"""
SQLite Connection Management Component

This module provides a class for managing SQLite database connections.
"""

import asyncio
import logging
import os
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Callable, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar('T')


def _adapt_datetime(value: datetime) -> str:
    """Convert ``datetime`` instances to timezone-aware ISO strings."""

    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _parse_timestamp(value: bytes) -> datetime:
    """Parse persisted ISO timestamps into aware ``datetime`` objects."""

    text = value.decode("utf-8") if isinstance(value, (bytes, bytearray)) else str(value)
    if "T" not in text and " " in text:
        text = text.replace(" ", "T", 1)
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


sqlite3.register_adapter(datetime, _adapt_datetime)
sqlite3.register_converter("timestamp", _parse_timestamp)
sqlite3.register_converter("timestamptz", _parse_timestamp)
sqlite3.register_converter("datetime", _parse_timestamp)


class SQLiteConnection:
    """
    Manages SQLite database connections with async support and locking.
    
    This class provides a connection pool for SQLite database operations
    with support for asynchronous execution and thread safety.
    """
    
    def __init__(
        self,
        db_path: str,
        connection_timeout: float = 30.0
    ):
        """
        Initialize the SQLite connection manager.
        
        Args:
            db_path: Path to the SQLite database file
            connection_timeout: Connection timeout in seconds
        """
        self.connection_timeout = connection_timeout
        self._lock = asyncio.Lock()
        self._thread_local = threading.local()
        # Use a shared in-memory database so all per-thread connections see the same schema
        self._use_uri = False
        if db_path == ":memory:":
            # Shared in-memory database across multiple connections
            self.db_path = "file:neuroca_shared?mode=memory&cache=shared"
            self._use_uri = True
        else:
            self.db_path = db_path
            # Treat SQLite URI-style targets ("file:...") as requiring uri=True so that
            # shared in-memory databases like "file:neuroca_mtm_shared?mode=memory&cache=shared"
            # work across thread-local connections.
            if isinstance(self.db_path, str) and self.db_path.startswith("file:"):
                self._use_uri = True
    
    def _ensure_connection(self) -> None:
        """
        Ensure a database connection exists for the current thread.
        
        Creates a new connection if one doesn't exist for this thread.
        """
        # Check if we have a connection for this thread
        if not hasattr(self._thread_local, "conn") or self._thread_local.conn is None:
            # Ensure directory exists for file-based databases
            if self.db_path != ":memory:" and os.path.dirname(self.db_path):
                os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
            
            # Create connection with desired settings
            self._thread_local.conn = sqlite3.connect(
                self.db_path,
                timeout=self.connection_timeout,
                isolation_level=None,  # autocommit mode
                detect_types=sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES,
                uri=self._use_uri,
            )
            self._thread_local.conn.row_factory = sqlite3.Row
            
            logger.debug(f"Created new SQLite connection to {self.db_path} for thread {threading.get_ident()}")
    
    async def execute_async(self, func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """
        Execute a database operation asynchronously.
        
        Args:
            func: The function to execute
            *args: Positional arguments for the function
            **kwargs: Keyword arguments for the function
            
        Returns:
            T: Result of the function
        """
        # Run the database operation in an executor
        # Each executor gets its own thread and thus its own connection
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            lambda: self._execute_with_connection(func, *args, **kwargs)
        )
    
    def _execute_with_connection(self, func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """
        Execute a function with a guaranteed connection.
        
        Args:
            func: The function to execute
            *args: Positional arguments for the function
            **kwargs: Keyword arguments for the function
            
        Returns:
            T: Result of the function
        """
        self._ensure_connection()
        return func(*args, **kwargs)
    
    async def close(self) -> None:
        """
        Close the SQLite connection for the current thread.
        """
        if hasattr(self._thread_local, "conn") and self._thread_local.conn is not None:
            self._thread_local.conn.close()
            self._thread_local.conn = None
            logger.debug(f"Closed SQLite connection to {self.db_path} for thread {threading.get_ident()}")
    
    def get_connection(self) -> sqlite3.Connection:
        """
        Get the SQLite connection for the current thread.
        
        Returns:
            sqlite3.Connection: The SQLite connection for the current thread
            
        Raises:
            ValueError: If no connection exists
        """
        self._ensure_connection()
        if not hasattr(self._thread_local, "conn") or self._thread_local.conn is None:
            raise ValueError("Failed to create SQLite connection")
        return self._thread_local.conn
