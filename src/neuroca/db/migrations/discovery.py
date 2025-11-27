"""Migration discovery utilities.

Purpose:
    Centralize migration file discovery logic so that the manager remains
    under the 500-LOC architectural constraint while preserving behavior.

Public API:
    - MIGRATION_VERSION_PATTERN: Regex used to parse migration filenames.
    - discover_migrations(migrations_dir: Path) -> dict[int, Migration]

Timeout/Retries:
    Filesystem access only; no explicit retries handled here.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Dict

from .migration import Migration

logger = logging.getLogger(__name__)

# Filenames must look like: VYYYYMMDDHHMMSS__name.py
MIGRATION_VERSION_PATTERN = r"^V(\d{14})__.*\.py$"


def discover_migrations(migrations_dir: Path) -> Dict[int, Migration]:
    """Discover migration scripts in migrations_dir and return a mapping by version.

    Parameters:
        migrations_dir: Directory containing migration modules matching V*__*.py

    Returns:
        dict[int, Migration]: Mapping of version -> Migration

    Raises:
        None explicitly. Errors are logged and an empty mapping is returned on non-existent dir.
    """
    migrations: Dict[int, Migration] = {}

    try:
        pattern = re.compile(MIGRATION_VERSION_PATTERN)

        if not migrations_dir.exists():
            logger.warning("Migrations directory %s does not exist", migrations_dir)
            return migrations

        for file_path in migrations_dir.glob("V*__*.py"):
            match = pattern.match(file_path.name)
            if not match:
                continue

            version = int(match[1])
            name = file_path.stem.split("__", 1)[1]

            if version in migrations:
                logger.warning("Duplicate migration version %s found at %s", version, file_path)
                continue

            migrations[version] = Migration(version, name, file_path)
            logger.debug("Discovered migration V%s__%s", version, name)

        logger.info("Discovered %d migration(s)", len(migrations))
        return migrations

    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to discover migrations: %s", exc)
        return {}