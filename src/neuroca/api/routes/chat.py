"""Chat API routes built on the NeuroCognitiveArchitecture facade.

Purpose:
    Expose a simple HTTP endpoint for stateful chat that is backed by the
    NeuroCognitiveArchitecture facade and ChatSessionService. This allows
    callers to use the same LLM + memory wiring as the Python facade while
    interacting over HTTP.

External dependencies:
    - HTTP: FastAPI must mount this router under the desired API prefix
      (typically /api/chat via neuroca.api.routes.register_routes).
    - CLI: None. This module is not intended to be invoked directly from CLI.

Fallback semantics:
    - If ChatSessionService cannot be initialized from the environment, the
      endpoint returns HTTP 503 Service Unavailable and logs the root cause.
    - If downstream processing fails (LLM, memory, or NCA facade), the
      endpoint returns HTTP 502 Bad Gateway and logs the exception.

Timeout strategy:
    - This module does not define its own timeouts. It delegates timeout and
      retry behaviour to the underlying NeuroCognitiveArchitecture facade and
      integration layer, which are responsible for enforcing get_timeout_config
      and operation_timeout policies where applicable.
"""

from __future__ import annotations

import inspect
import logging
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from neuroca.application.chat_session_service import ChatSessionService

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/chat",
    tags=["Chat"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "Unauthorized"},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"description": "Internal Server Error"},
    },
)

__all__ = ["router"]


class ChatRequest(BaseModel):
    """Request model for a single chat turn.

    This model captures the user message, session identifier, and optional
    overrides for provider/model and generation parameters. The flags for
    memory, health, and goals control which subsystems the NCA facade will
    engage during processing.

    Parameters
    ----------
    message:
        The user message text to process.
    session_id:
        Identifier for the chat session. This is used for memory scoping and
        conversational continuity.
    provider:
        Optional override for the LLM provider. If None, the facade default
        from configuration is used.
    model:
        Optional override for the model name. If None, the provider default
        from configuration is used.
    max_tokens:
        Optional limit for the number of completion tokens. If None, the
        underlying configuration default is used.
    temperature:
        Optional sampling temperature. If None, the configuration default is
        used.
    use_memory:
        Whether to enable memory-aware processing (read/write) for this turn.
    use_health:
        Whether to enable health-aware modulation for this turn if a health
        manager is available.
    use_goals:
        Whether to enable goal-directed modulation for this turn if a goal
        manager is available.
    user_context:
        Optional arbitrary metadata associated with the user or request. This
        is forwarded to the NCA facade as part of ProcessOptions.user_context.
    """

    message: str = Field(
        ...,
        description="User message text to process.",
        examples=["Remember that my favorite metric is CEG."],
    )
    session_id: str = Field(
        ...,
        description="Chat session identifier used for memory scoping.",
        examples=["demo-session-1"],
    )
    provider: Optional[str] = Field(
        None,
        description="Optional LLM provider override; None uses facade default.",
        examples=["ollama"],
    )
    model: Optional[str] = Field(
        None,
        description="Optional model override; None uses provider default.",
        examples=["gemma3:4b"],
    )
    max_tokens: Optional[int] = Field(
        None,
        ge=1,
        le=4096,
        description="Maximum completion tokens; None uses configured default.",
    )
    temperature: Optional[float] = Field(
        None,
        ge=0.0,
        le=2.0,
        description="Sampling temperature; None uses configured default.",
    )
    use_memory: bool = Field(
        True,
        description="Enable long-term memory integration for this turn.",
    )
    use_health: bool = Field(
        False,
        description="Enable health-aware modulation for this turn.",
    )
    use_goals: bool = Field(
        False,
        description="Enable goal-directed modulation for this turn.",
    )
    user_context: Optional[dict[str, Any]] = Field(
        None,
        description=(
            "Optional metadata (user id, tags, experiment ids, etc.) forwarded "
            "to the NCA facade as additional context."
        ),
    )

    class Config:
        """Pydantic configuration for ChatRequest."""

        schema_extra = {
            "example": {
                "message": "Remember that my favorite metric is CEG.",
                "session_id": "demo-session-1",
                "provider": "ollama",
                "model": "gemma3:4b",
                "max_tokens": 256,
                "temperature": 0.2,
                "use_memory": True,
                "use_health": False,
                "use_goals": False,
                "user_context": {"user_id": "user-123", "tags": ["demo", "ceg"]},
            }
        }


class ChatResponse(BaseModel):
    """Response model for a single chat turn.

    This model is a thin, HTTP-safe projection of the result produced by
    ChatSessionService.process_turn and the underlying NCA facade.

    Parameters
    ----------
    content:
        Assistant reply text for the processed message.
    session_id:
        The session identifier associated with this turn.
    provider:
        The effective provider used for the LLM call, if known.
    model:
        The effective model used for the LLM call, if known.
    elapsed_time:
        Optional elapsed time for the end-to-end call in seconds.
    memory_context:
        Optional summary of memory state or memory hits relevant to the turn,
        represented as a JSON-serializable dict.
    metadata:
        Optional additional metadata returned by the NCA facade or integration
        layer (e.g., usage statistics, routing decisions).
    """

    content: str = Field(
        ...,
        description="Assistant reply text.",
    )
    session_id: str = Field(
        ...,
        description="Chat session identifier for this turn.",
    )
    provider: Optional[str] = Field(
        None,
        description="Effective LLM provider used for this turn.",
    )
    model: Optional[str] = Field(
        None,
        description="Effective model used for this turn.",
    )
    elapsed_time: Optional[float] = Field(
        None,
        description="Elapsed time for processing the request (seconds).",
    )
    memory_context: Optional[dict[str, Any]] = Field(
        None,
        description="Optional memory snapshot or memory hit summary.",
    )
    metadata: Optional[dict[str, Any]] = Field(
        None,
        description="Optional metadata from the NCA facade or LLM integration.",
    )

    class Config:
        """Pydantic configuration for ChatResponse."""

        schema_extra = {
            "example": {
                "content": "Got it. I will remember that your favorite metric is CEG.",
                "session_id": "demo-session-1",
                "provider": "ollama",
                "model": "gemma3:4b",
                "elapsed_time": 0.42,
                "memory_context": {
                    "tiers": {"episodic": 12, "semantic": 4},
                    "recent_preview": ["Remember that my favorite metric is CEG."],
                },
                "metadata": {"source": "NeuroCognitiveArchitecture.process"},
            }
        }


_chat_service: Optional[ChatSessionService]

try:
    _chat_service = ChatSessionService.from_env()
    logger.info("Initialized ChatSessionService for /chat route from environment configuration.")
except Exception:
    # Defer failure to request time so that service startup is not blocked.
    logger.exception(
        "Failed to initialize ChatSessionService at import time; "
        "will retry on first /chat request."
    )
    _chat_service = None


def _get_chat_service() -> ChatSessionService:
    """Return a ChatSessionService instance, initializing it lazily if needed.

    This helper ensures that environment/configuration errors are surfaced as
    HTTP 503 responses at request time rather than preventing the API from
    starting. It also centralizes logging for initialization failures.

    Returns
    -------
    ChatSessionService
        A ready-to-use chat session service instance backed by the NCA facade.

    Raises
    ------
    HTTPException
        If the service cannot be initialized due to configuration or runtime
        errors. The exception uses HTTP 503 Service Unavailable and includes a
        brief description of the underlying cause without exposing secrets.

    Side Effects
    ------------
    - Logs initialization successes and failures.
    - Caches the initialized service in a module-level variable for reuse.

    Timeout / Retry Notes
    ---------------------
    This function performs only lightweight, in-process initialization and
    delegates any network calls and timeouts to the underlying facade and
    integration components.
    """
    global _chat_service  # noqa: PLW0603 - single cached instance for the process

    if _chat_service is not None:
        return _chat_service

    try:
        _chat_service = ChatSessionService.from_env()
        logger.info("Lazily initialized ChatSessionService for /chat route.")
        return _chat_service
    except Exception as exc:  # pragma: no cover - exercised via HTTP tests
        logger.exception("Unable to initialize ChatSessionService for /chat route")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Chat service unavailable: {exc}",
        ) from exc


@router.post(
    "",
    summary="Process a chat turn via the NeuroCognitiveArchitecture facade",
    response_model=ChatResponse,
)
async def chat_turn(body: ChatRequest) -> ChatResponse:
    """Process a single chat turn using the NCA facade and memory system.

    The request is translated into ProcessOptions and delegated to the
    ChatSessionService, which orchestrates the underlying NCA facade. The
    response is then shaped into a stable JSON envelope suitable for HTTP
    clients and UIs.

    Parameters
    ----------
    body:
        The chat request payload containing the user message, session id, and
        optional configuration overrides.

    Returns
    -------
    ChatResponse
        Structured response containing the assistant reply, effective provider
        and model, optional timing, memory context, and metadata.

    Raises
    ------
    HTTPException
        - 503 if the ChatSessionService cannot be initialized.
        - 502 if downstream processing via the NCA facade fails.

    Side Effects
    ------------
    - Logs initialization and processing failures.
    - May result in memory reads/writes, depending on use_memory flag and
      facade configuration.

    Timeout / Retry Notes
    ---------------------
    This endpoint does not implement its own timeouts. It delegates timeout and
    retry behaviour to the underlying NCA facade and provider integrations.
    """
    try:
        service_candidate = _get_chat_service()
        if inspect.isawaitable(service_candidate):
            service = await service_candidate  # type: ignore[assignment]
        else:
            service = service_candidate
    except HTTPException:
        # Allow HTTPException from _get_chat_service (e.g., 503) to propagate.
        raise
    except Exception as exc:
        logger.exception("Chat service initialization failed for /chat route")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Chat service unavailable: {exc}",
        ) from exc

    try:
        result = await service.process_turn(
            text=body.message,
            session_id=body.session_id,
            provider=body.provider,
            model=body.model,
            max_tokens=body.max_tokens,
            temperature=body.temperature,
            use_memory=body.use_memory,
            use_health=body.use_health,
            use_goals=body.use_goals,
            user_context=body.user_context,
        )
    except Exception as exc:
        logger.exception("Chat processing failed via NCA facade")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Chat processing failed: {exc}",
        ) from exc

    return ChatResponse(
        content=str(result.get("content", "")),
        session_id=str(result.get("session_id", body.session_id)),
        provider=result.get("provider"),
        model=result.get("model"),
        elapsed_time=result.get("elapsed_time"),
        memory_context=result.get("memory_context"),
        metadata=result.get("metadata"),
    )