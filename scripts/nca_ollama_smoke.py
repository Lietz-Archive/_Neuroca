#!/usr/bin/env python3
"""Neuroca NCA × Ollama smoke script.

This module provides a minimal, non-interactive smoke test for the
NeuroCognitiveArchitecture (NCA) facade when configured for local
or remote LLM providers (Ollama by default via environment and YAML).

Purpose:
- Construct a single NeuroCognitiveArchitecture instance via
  ``NeuroCognitiveArchitecture.from_env``.
- Execute one memory-enabled turn using ``process_with_memory`` with
  a fixed ``session_id``.
- Print the reply text and a compact memory snapshot, if available.

External dependencies:
- Relies on the configured LLM provider stack used by NCA
  (for example, local Ollama via the integration config loader).
- No direct HTTP or CLI tooling is invoked in this module; all I/O
  is delegated to the existing integration and memory layers.

Fallback semantics:
- Any exceptions raised during construction or processing are allowed
  to propagate out of ``main`` after being logged to stdout. This
  keeps failure modes visible to the caller while avoiding silent
  hangs.

Timeout strategy:
- This module does not impose additional timeouts. All timeout and
  retry behavior is handled by the underlying LLM integration stack
  (for example, adapter-level timeouts and settings-derived limits).
  Callers that need stricter runtime control should wrap the
  ``main`` coroutine in an appropriate timeout mechanism.
"""

from __future__ import annotations

import asyncio
from typing import Any

from neuroca.architecture import NeuroCognitiveArchitecture


async def run_smoke() -> None:
    """Run a single NCA interaction with memory and print the results.

    This coroutine:

    - Constructs a NeuroCognitiveArchitecture instance using
      ``NeuroCognitiveArchitecture.from_env`` so that configuration
      is derived from environment variables and YAML (including the
      shared local-LLM loader).
    - Sends a short, fixed prompt via ``process_with_memory`` with a
      constant ``session_id`` to exercise memory-aware behavior.
    - Prints the original prompt, the model's reply text, and, when
      available, a compact summary of the memory snapshot.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The function prints results to stdout and does not return a
        value.

    Raises
    ------
    Exception
        Any exception from ``NeuroCognitiveArchitecture.from_env`` or
        ``process_with_memory`` is propagated to the caller so that
        failures are visible to test harnesses or shell callers.

    Side Effects
    ------------
    - Writes human-readable output to stdout describing the prompt,
      reply, and memory snapshot.

    Timeout and Retry
    -----------------
    - This function does not implement explicit timeouts or retries.
      All timeout and retry behavior is delegated to the underlying
      LLM and memory integration stack configured by NCA.
    """
    nca = NeuroCognitiveArchitecture.from_env()

    prompt = "Say hello from Neuroca via the NCA facade with memory enabled."
    session_id = "nca-ollama-smoke"

    result = await nca.process_with_memory(prompt, session_id=session_id)

    print("=== Neuroca NCA × Ollama Smoke Test ===")
    print(f"Prompt: {prompt}")
    print("Reply:")
    print(result.text)

    snapshot: Any = getattr(result, "memory_snapshot", None)
    if snapshot:
        print("\nMemory snapshot (compact view):")
        tiers: Any = snapshot.get("tiers") if isinstance(snapshot, dict) else None
        if isinstance(tiers, dict):
            for tier_name, tier_info in tiers.items():
                print(f"- {tier_name}: {tier_info}")
        else:
            # Fallback: print raw snapshot representation
            print(snapshot)


async def main() -> None:
    """CLI entrypoint for the NCA Ollama smoke test.

    This coroutine wraps :func:`run_smoke` to provide a simple command-line
    entrypoint. It logs any exceptions to stdout before re-raising them so
    that calling shells or test harnesses can observe failure details.

    Parameters
    ----------
    None

    Returns
    -------
    None
        The function coordinates the smoke test and does not return a
        value.

    Raises
    ------
    Exception
        Any exception from :func:`run_smoke` is re-raised after being
        logged to stdout.

    Side Effects
    ------------
    - Writes status messages and any error details to stdout.

    Timeout and Retry
    -----------------
    - This function does not add any additional timeout or retry logic
      beyond what is provided by the underlying integration stack.
    """
    try:
        await run_smoke()
    except Exception as exc:  # pragma: no cover - error path is best-effort logging
        print(f"[ERROR] NCA Ollama smoke test failed: {exc}")
        raise


if __name__ == "__main__":
    asyncio.run(main())