"""Local LLM (Ollama) configuration loader for the integration layer.

Purpose:
    Provide a shared utility for loading the canonical local-LLM configuration
    used by the NCA facade and other integration surfaces. The loader preserves
    the configuration shape used by existing local-LLM examples and API routes.

External dependencies:
    - yaml: for reading repo-local YAML configuration files.

Fallback semantics:
    1. Attempt to load config/local-llm.yaml.
    2. If missing or empty, attempt to load config/local-llm.example.yaml.
    3. If both are missing or invalid, return an inline default configuration
       targeting a local Ollama daemon at http://127.0.0.1:11434 with the
       gemma3:4b model.

Timeout strategy:
    This module only performs filesystem I/O. Network timeouts are handled by
    LLMIntegrationManager and its adapters.
"""

from __future__ import annotations

import logging
import pathlib
from typing import Any, Dict

import yaml

logger = logging.getLogger(__name__)


def _load_yaml_file(path: pathlib.Path) -> Dict[str, Any]:
    """Return mapping contents from a YAML file, or an empty dict on failure.

    Parameters:
        path:
            Absolute or relative path to the YAML configuration file.

    Returns:
        A dictionary parsed from the YAML file when successful; otherwise an
        empty dictionary.

    Failure modes:
        Any I/O or parsing errors are logged at debug level and result in an
        empty dictionary so callers can fall back to safer defaults.
    """
    if not path.exists():
        return {}

    try:
        with path.open("r", encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
    except Exception:  # noqa: BLE001
        logger.debug("Failed to load local LLM config from %s", path, exc_info=True)
        return {}

    if isinstance(data, dict):
        return data

    logger.warning("Ignoring non-dict YAML content in local LLM config: %s", path)
    return {}


def build_inline_local_ollama_default() -> Dict[str, Any]:
    """Return an inline default config targeting a local Ollama daemon.

    Returns:
        A configuration dictionary compatible with LLMIntegrationManager that
        assumes a local Ollama instance exposing gemma3:4b on 127.0.0.1:11434.

    Notes:
        This mirrors the minimal in-process defaults used by the /llm routes
        for simple local runs and avoids requiring any external YAML.
    """
    return {
        "default_provider": "ollama",
        "default_model": "gemma3:4b",
        "providers": {
            "ollama": {
                "base_url": "http://127.0.0.1:11434",
                "default_model": "gemma3:4b",
                "request_timeout": 60,
                "max_retries": 2,
            },
        },
        "prompt_template_dirs": [],
        "store_interactions": False,
    }


def load_local_llm_config(config_dir: pathlib.Path) -> Dict[str, Any]:
    """Load local-LLM configuration from YAML with an inline fallback.

    Parameters:
        config_dir:
            Directory where local-llm.yaml and local-llm.example.yaml are
            expected to reside (typically neuroca.config.settings.CONFIG_DIR).

    Returns:
        A configuration dictionary suitable for constructing an
        LLMIntegrationManager instance.

    Resolution order:
        1. config/local-llm.yaml
        2. config/local-llm.example.yaml
        3. Inline Ollama default from build_inline_local_ollama_default()

    Failure modes:
        Any file-system or YAML parsing errors are treated as non-fatal and
        result in the inline default configuration being returned.
    """
    for name in ("local-llm.yaml", "local-llm.example.yaml"):
        cfg_path = config_dir / name
        config = _load_yaml_file(cfg_path)
        if config:
            return config

    return build_inline_local_ollama_default()


__all__ = [
    "load_local_llm_config",
    "build_inline_local_ollama_default",
]