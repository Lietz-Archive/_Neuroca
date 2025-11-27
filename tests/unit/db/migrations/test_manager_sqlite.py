import sqlite3
from pathlib import Path
import textwrap
import time

import pytest

from neuroca.db.migrations.manager import MigrationManager, create_migration


def _write_migration_file(dir_path: Path, version: str, name: str, upgrade_sql: list[str], downgrade_sql: list[str]) -> Path:
    """
    Create a migration file with simple SQL statements for upgrade/downgrade.

    The statements are executed using the DB-API cursor for broad compatibility.
    """
    file_path = dir_path / f"V{version}__{name}.py"

    def _sql_list_literal(sql_list: list[str]) -> str:
        lines = []
        for s in sql_list:
            escaped = s.replace("\\", "\\\\").replace("\"", "\\\"")
            lines.append(f'    "{escaped}",')
        return "\n".join(lines)

    content = f'''"""Migration script: {name}."""

from __future__ import annotations
from typing import Any

def _exec_all(conn: Any, statements: list[str]) -> None:
    # Use DB-API cursor; commit at the end for sqlite and others
    cur = conn.cursor()
    try:
        for sql in statements:
            cur.execute(sql)
        if hasattr(conn, "commit"):
            conn.commit()
    finally:
        cur.close()

def upgrade(connection: Any) -> None:
    statements = [
{_sql_list_literal(upgrade_sql)}
    ]
    _exec_all(connection, statements)

def downgrade(connection: Any) -> None:
    statements = [
{_sql_list_literal(downgrade_sql)}
    ]
    _exec_all(connection, statements)
'''
    file_path.write_text(content, encoding="utf-8")
    return file_path


def _next_versions(n: int) -> list[str]:
    """
    Generate n increasing 14-digit timestamp versions as strings.
    """
    base = int(time.strftime("%Y%m%d%H%M%S"))
    return [str(base + i) for i in range(n)]


@pytest.fixture
def sqlite_conn():
    # In-memory sqlite3 connection; supports context manager semantics
    conn = sqlite3.connect(":memory:")
    try:
        yield conn
    finally:
        conn.close()


def test_migrate_full_and_rollback_steps(tmp_path: Path, sqlite_conn):
    versions = _next_versions(2)
    v1, v2 = versions[0], versions[1]

    # Migration 1: create table test_items
    _write_migration_file(
        tmp_path,
        v1,
        "create_test_items",
        upgrade_sql=[
            "CREATE TABLE IF NOT EXISTS test_items (id INTEGER PRIMARY KEY, name TEXT)"
        ],
        downgrade_sql=[
            "DROP TABLE IF EXISTS test_items"
        ]
    )

    # Migration 2: create table logs
    _write_migration_file(
        tmp_path,
        v2,
        "create_logs",
        upgrade_sql=[
            "CREATE TABLE IF NOT EXISTS logs (id INTEGER PRIMARY KEY, msg TEXT)"
        ],
        downgrade_sql=[
            "DROP TABLE IF EXISTS logs"
        ]
    )

    # Manager over sqlite connection and temp migrations dir
    mgr = MigrationManager(sqlite_conn, migrations_dir=tmp_path)

    # Initially no migrations applied
    assert mgr.get_current_version() == 0

    # Apply all
    mgr.migrate()
    # Verify tables exist
    cur = sqlite_conn.cursor()
    try:
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='test_items'")
        assert cur.fetchone() is not None
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='logs'")
        assert cur.fetchone() is not None
    finally:
        cur.close()

    # Current version equals v2
    assert mgr.get_current_version() == int(v2)

    # Rollback last step (logs)
    mgr.rollback(steps=1)

    cur = sqlite_conn.cursor()
    try:
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='test_items'")
        assert cur.fetchone() is not None
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='logs'")
        assert cur.fetchone() is None
    finally:
        cur.close()

    # Current version equals v1
    assert mgr.get_current_version() == int(v1)

    # Rollback to zero
    mgr.rollback(target_version=0)

    cur = sqlite_conn.cursor()
    try:
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='test_items'")
        assert cur.fetchone() is None
    finally:
        cur.close()

    assert mgr.get_current_version() == 0


def test_migrate_to_target_version(tmp_path: Path, sqlite_conn):
    v1, v2 = _next_versions(2)

    _write_migration_file(
        tmp_path,
        v1,
        "create_test_items",
        upgrade_sql=[
            "CREATE TABLE IF NOT EXISTS test_items (id INTEGER PRIMARY KEY, name TEXT)"
        ],
        downgrade_sql=[
            "DROP TABLE IF EXISTS test_items"
        ]
    )

    _write_migration_file(
        tmp_path,
        v2,
        "create_logs",
        upgrade_sql=[
            "CREATE TABLE IF NOT EXISTS logs (id INTEGER PRIMARY KEY, msg TEXT)"
        ],
        downgrade_sql=[
            "DROP TABLE IF EXISTS logs"
        ]
    )

    mgr = MigrationManager(sqlite_conn, migrations_dir=tmp_path)

    # Apply only first
    mgr.migrate(target_version=int(v1))

    cur = sqlite_conn.cursor()
    try:
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='test_items'")
        assert cur.fetchone() is not None
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='logs'")
        assert cur.fetchone() is None
    finally:
        cur.close()

    assert mgr.get_current_version() == int(v1)

    # Now apply rest
    mgr.migrate()
    cur = sqlite_conn.cursor()
    try:
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='logs'")
        assert cur.fetchone() is not None
    finally:
        cur.close()
    assert mgr.get_current_version() == int(v2)


def test_create_migration_template(tmp_path: Path):
    # Ensure helper creates a skeleton file with both stubs
    path = create_migration("AddFooBar", migrations_dir=tmp_path)
    content = path.read_text(encoding="utf-8")

    assert "def upgrade(connection" in content
    assert "def downgrade(connection" in content
    # Filename format VYYYYMMDDHHMMSS__add_foo_bar.py
    assert path.name.startswith("V")
    assert "__add_foo_bar.py" in path.name