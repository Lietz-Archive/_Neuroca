"""Chat session application service built on the NeuroCognitiveArchitecture facade.

Purpose
-------
Provide an application-layer service for handling chat turns using the
NeuroCognitiveArchitecture facade. This keeps HTTP controllers thin and
centralizes chat-specific orchestration logic while delegating all LLM and
memory behavior to existing subsystems.

External Dependencies
---------------------
- NeuroCognitiveArchitecture (facade over:
  - LLMIntegrationManager
  - MemoryManagerInterface)

This module does not perform direct HTTP or subprocess operations; all such
effects occur inside the integration layer and facade.

Fallback Semantics
------------------
All error handling and fallback behavior (for example, provider failover or
memory retrieval fallbacks) are implemented by the facade and underlying
integration code. This service does not introduce new fallbacks.

Timeout Strategy
----------------
Timeouts for LLM provider calls are configured and enforced by the integration
stack (for example, via get_timeout_config and operation_timeout). This module
does not define new timeout values or policies.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from neuroca.architecture.neuro_cognitive_architecture import (
    NeuroCognitiveArchitecture,
    ProcessOptions,
)


def _normalize_memory_snapshot(snapshot: Any) -> Optional[Dict[str, Any]]:
    """Normalize a raw memory snapshot into a chat-friendly dictionary.

    Summary
    -------
    Accepts the memory snapshot produced by the NeuroCognitiveArchitecture
    facade (which may be a dict, Pydantic model, or arbitrary object) and
    converts it into a JSON-serializable dict suitable for API responses.

    Parameters
    ----------
    snapshot:
        Raw snapshot object, or None if no snapshot is available.

    Returns
    -------
    Optional[dict[str, Any]]
        Normalized snapshot dictionary, or None when there is no usable
        snapshot.

    Failure Modes
    -------------
    - If the snapshot cannot be serialized via model_dump or is not a dict,
      the function returns a minimal wrapper {"value": snapshot} instead of
      raising.

    Side Effects
    ------------
    - None. This function is pure and only transforms the input object.

    Timeout / Retry Notes
    ---------------------
    - No timeouts or retries are used here. Any network timeouts are handled
      in the integration and facade layers.
    """
    if snapshot is None:
        return None
    if isinstance(snapshot, dict):
        return snapshot

    # Best-effort Pydantic-style serialization
    try:
        if hasattr(snapshot, "model_dump"):
            data = snapshot.model_dump()  # type: ignore[assignment]
            if isinstance(data, dict):
                return data
            return {"value": data}
    except Exception:
        # Fall through to the generic wrapper below
        pass

    return {"value": snapshot}


class ChatSessionService:
    """Application-layer service for memory-aware chat turns.

    Summary
    -------
    Composes a NeuroCognitiveArchitecture instance and exposes a simple
    chat-oriented method (process_turn) that can be called by HTTP
    controllers or other clients. It does not implement new memory or LLM
    logic; all cognitive behavior is delegated to the facade.

    Parameters
    ----------
    nca:
        Configured NeuroCognitiveArchitecture instance, typically created via
        NeuroCognitiveArchitecture.from_env() so that environment variables
        and YAML configuration are respected.

    Side Effects
    ------------
    - Construction has no side effects beyond storing the facade instance.
      Runtime side effects (memory writes, LLM calls) occur when process_turn
      is invoked.

    Timeout / Retry Notes
    ---------------------
    - This class does not introduce additional timeouts or retries; it relies
      on the facade and provider adapters for such behavior.
    """

    def __init__(self, nca: NeuroCognitiveArchitecture) -> None:
        """Initialize the chat session service.

        Parameters
        ----------
        nca:
            Configured NeuroCognitiveArchitecture facade used to process chat
            turns and integrate memory, health, and goals where available.

        Raises
        ------
        TypeError
            If nca is not a NeuroCognitiveArchitecture instance.

        Side Effects
        ------------
        - Stores a reference to the provided facade. No I/O is performed.

        Timeout / Retry Notes
        ---------------------
        - No timeouts or retries are involved in construction.
        """
        if not isinstance(nca, NeuroCognitiveArchitecture):
            msg = "nca must be a NeuroCognitiveArchitecture instance"
            raise TypeError(msg)
        self._nca = nca

    @classmethod
    def from_env(cls) -> "ChatSessionService":
        """Create a ChatSessionService using NeuroCognitiveArchitecture.from_env().

        Summary
        -------
        Delegates configuration resolution (environment variables, YAML, and
        defaults) to the NCA facade and returns a service instance suitable
        for reuse across multiple chat turns.

        Returns
        -------
        ChatSessionService
            New service instance backed by a configured NCA facade.

        Raises
        ------
        Exception
            Propagates any exception raised by
            NeuroCognitiveArchitecture.from_env().

        Side Effects
        ------------
        - May cause configuration loading and manager initialization within
          the NCA facade (for example, reading YAML files, setting up memory).

        Timeout / Retry Notes
        ---------------------
        - Any timeouts or retries involved in configuration are handled by
          the integration stack and facade, not by this constructor.
        """
        nca = NeuroCognitiveArchitecture.from_env()
        return cls(nca=nca)

    async def process_turn(
        self,
        *,
        text: str,
        session_id: str,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        user_context: Optional[Dict[str, Any]] = None,
        use_memory: bool = True,
        use_health: bool = False,
        use_goals: bool = False,
    ) -> Dict[str, Any]:
        """Process a single chat turn via the NeuroCognitiveArchitecture facade.

        Summary
        -------
        Takes a user message and chat configuration, forwards them to the NCA
        facade (which in turn drives LLM and memory behavior), and returns a
        normalized result dictionary suitable for JSON responses.

        Parameters
        ----------
        text:
            User message content for this chat turn.
        session_id:
            Stable session identifier used for scoping memory and metadata.
        provider:
            Optional provider override for this request (for example, "ollama").
        model:
            Optional model override for this request (for example, "gemma3:4b").
        max_tokens:
            Optional maximum number of tokens to generate.
        temperature:
            Optional sampling temperature for generation.
        user_context:
            Optional dictionary of additional metadata (for example, user id,
            tags, or UI context) to associate with this turn.
        use_memory:
            Whether to enable memory integration for this turn.
        use_health:
            Whether to enable health-aware context for this turn.
        use_goals:
            Whether to enable goal-directed context for this turn.

        Returns
        -------
        dict[str, Any]
            Dictionary containing, at minimum:
            - "content": str – assistant reply text.
            - "session_id": str – originating session id.
            - "provider": Optional[str] – resolved provider name, if available.
            - "model": Optional[str] – resolved model name, if available.
            - "elapsed_time": Optional[float] – elapsed time in seconds, if
              provided by the facade.
            - "memory_context": Optional[dict[str, Any]] – normalized memory
              snapshot, or None if not available.
            - "metadata": Optional[dict[str, Any]] – additional metadata from
              the facade, if present.

        Raises
        ------
        Exception
            Propagates exceptions raised by the underlying facade or provider
            adapters (for example, network or provider failures).

        Side Effects
        ------------
        - May trigger memory writes for user and assistant turns via the
          NeuroCognitiveArchitecture facade.
        - May trigger network I/O to LLM providers via the integration stack.

        Timeout / Retry Notes
        ---------------------
        - This method does not introduce new timeout or retry policies. All
          such behavior is governed by the facade and provider adapters using
          their configured timeout and retry settings.
        """
        ctx: Dict[str, Any] = dict(user_context or {})
        # Ensure session_id is always present in the context metadata.
        ctx.setdefault("session_id", session_id)

        options = ProcessOptions(
            session_id=session_id,
            use_memory=use_memory,
            use_health=use_health,
            use_goals=use_goals,
            provider=provider,
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            user_context=ctx,
        )

        result = await self._nca.process(text=text, options=options)

        reply_text = (
            getattr(result, "text", None)
            or getattr(result, "content", None)
            or ""
        )
        raw = getattr(result, "raw_response", None)
        provider_out = getattr(raw, "provider", None) or getattr(
            result,
            "provider",
            None,
        )
        model_out = getattr(raw, "model", None) or getattr(result, "model", None)
        elapsed = getattr(result, "elapsed_time", None)
        metadata = getattr(result, "metadata", None)
        snapshot = _normalize_memory_snapshot(
            getattr(result, "memory_snapshot", None),
        )

        return {
            "content": reply_text,
            "session_id": session_id,
            "provider": provider_out,
            "model": model_out,
            "elapsed_time": elapsed,
            "memory_context": snapshot,
            "metadata": metadata,
        }