"""Public exports for the neuroca.architecture package.

Purpose:
    Provide a stable, discoverable import surface for the high-level
    NeuroCognitiveArchitecture facade and its associated data models.
    This package is the primary Python SDK entrypoint for interacting
    with Neuroca's cognitive architecture as a library.

External dependencies:
    - Internally depends on neuroca.architecture.neuro_cognitive_architecture
      for the concrete implementations of the facade and option/result
      dataclasses.
    - Does not depend directly on HTTP frameworks, CLI tooling, or
      external services; it is purely an import/alias layer.

Fallback semantics:
    - If downstream code requires custom wiring or configuration beyond
      what NeuroCognitiveArchitecture.from_env() will eventually
      support, it can construct instances via
      NeuroCognitiveArchitecture.from_components() instead.
    - This module itself has no runtime fallbacks; import errors will
      surface normally if the underlying implementation module is
      unavailable.

Timeout strategy:
    - No timeouts are configured or enforced in this module. All timeout
      and retry behavior is delegated to the underlying integration and
      provider layers used by NeuroCognitiveArchitecture.
"""

from __future__ import annotations

from .neuro_cognitive_architecture import (
    NeuroCognitiveArchitecture,
    ProcessOptions,
    ProcessResult,
)

__all__ = [
    "NeuroCognitiveArchitecture",
    "ProcessOptions",
    "ProcessResult",
]