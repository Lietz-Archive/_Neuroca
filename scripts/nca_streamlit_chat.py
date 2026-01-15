"""Neuroca Streamlit chat UI backed by NeuroCognitiveArchitecture.

This module provides a minimal, ChatGPT-style chat interface using Streamlit's
`st.chat_message` and `st.chat_input` primitives. It is intended as a
lightweight, zero-JavaScript way to exercise the Neuroca NCA facade and local
LLM (for example, Ollama) from a browser.

External dependencies:
- Python package `streamlit` must be installed in the active virtual
  environment (for example via `pip install streamlit` into the same venv as
  Neuroca).
- The Neuroca configuration stack (environment variables and YAML under
  `config/`) must be set up so that
  [`python.class NeuroCognitiveArchitecture`](src/neuroca/architecture/neuro_cognitive_architecture.py:159)
  and its [`python.method from_env`](src/neuroca/architecture/neuro_cognitive_architecture.py:305)
  can construct a working facade (LLM + memory).

Fallback semantics and timeout strategy:
- This UI is intentionally thin and does not introduce additional fallback
  layers beyond whatever the underlying NCA and integration managers already
  implement. Any provider-level retries, timeouts, or circuit-breaking are
  delegated to those components.
- Calls into the async NCA API are executed via `asyncio.run` on each user
  message submission. If an error is raised, a short diagnostic message is
  rendered in the assistant pane and the exception is logged to the Streamlit
  server logs; the UI itself remains responsive.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import List, TypedDict

import streamlit as st

from neuroca.architecture import NeuroCognitiveArchitecture


_EVENT_LOOP: asyncio.AbstractEventLoop | None = None


class ChatMessage(TypedDict):
    """Typed representation of a single chat message for session_state.

    Attributes:
        role: The participant role, either ``"user"`` or ``"assistant"`` for
            this simple UI.
        content: The plain-text content of the message as rendered in the chat
            transcript.
    """

    role: str
    content: str


def _ensure_nca_instance() -> NeuroCognitiveArchitecture:
    """Ensure a singleton NeuroCognitiveArchitecture instance in session state.

    Returns:
        A cached instance of :class:`NeuroCognitiveArchitecture` stored under
        ``st.session_state["nca"]``.

    Failure modes:
        Any exception raised by
        [`python.method NeuroCognitiveArchitecture.from_env`](src/neuroca/architecture/neuro_cognitive_architecture.py:305)
        will be propagated to the caller. The Streamlit app should surface this
        as a user-visible error message.

    Notes:
        The facade is constructed once per Streamlit session to avoid
        reinitializing configuration and managers on each user message.
    """
    if "nca" not in st.session_state:
        st.session_state.nca = NeuroCognitiveArchitecture.from_env()
    return st.session_state.nca  # type: ignore[no-any-return]


def _ensure_session_id() -> str:
    """Ensure a stable session identifier for memory correlation.

    Returns:
        A string session identifier stored under
        ``st.session_state["session_id"]``. This identifier is generated once
        per Streamlit browser session and reused for all turns so that the
        underlying memory manager can associate events with a single
        conversation.

    Notes:
        The identifier is generated as a random UUID4 hex string. If you wish
        to coordinate sessions across multiple clients, replace this with a
        user-provided or externally managed key.
    """
    if "session_id" not in st.session_state:
        st.session_state.session_id = f"streamlit-chat-{uuid.uuid4().hex}"
    return st.session_state.session_id  # type: ignore[no-any-return]


def _ensure_history() -> List[ChatMessage]:
    """Ensure the in-memory chat history structure in session state.

    Returns:
        A list-like object stored under ``st.session_state["messages"]``. Each
        entry is a :class:`ChatMessage` mapping with keys ``"role"`` and
        ``"content"``.
    """
    if "messages" not in st.session_state:
        st.session_state.messages = []  # type: ignore[assignment]
    return st.session_state.messages  # type: ignore[no-any-return]


async def _call_nca(
    prompt: str,
    session_id: str,
) -> str:
    """Invoke NeuroCognitiveArchitecture for a single chat turn.

    Parameters:
        prompt:
            The user-supplied message text to send to the NCA facade.
        session_id:
            The conversation identifier to use for memory correlation. All
            turns within a single browser session share this identifier.

    Returns:
        The assistant reply text extracted from the NCA result. If the facade
        returns a rich result object or mapping, this helper attempts to access
        a ``text`` attribute first and otherwise falls back to a
        ``"content"`` mapping key.

    Failure modes:
        Any exception raised by the underlying NCA call is propagated to the
        synchronous wrapper and should be caught by the Streamlit UI layer,
        which can surface a concise error message.

    Notes:
        This helper currently uses the convenience method
        [`python.method NeuroCognitiveArchitecture.process_with_memory`](src/neuroca/architecture/neuro_cognitive_architecture.py:448)
        so that both user and assistant turns are persisted automatically.
        Health and goal flags are left at their defaults for this UI.
    """
    nca = _ensure_nca_instance()
    result = await nca.process_with_memory(prompt, session_id=session_id)

    # Support both dataclass-style (`result.text`) and mapping-style results.
    if hasattr(result, "text"):
        return str(getattr(result, "text"))
    if isinstance(result, dict) and "content" in result:
        return str(result["content"])
    return str(result)


def _get_event_loop() -> asyncio.AbstractEventLoop:
    """Return a process-local event loop for NCA operations.

    Summary:
        Maintains a single asyncio event loop for the lifetime of the
        Streamlit process so that long-lived components such as the
        LLMIntegrationManager and memory manager do not attempt to reuse
        resources bound to a closed loop across chat turns.
    """
    global _EVENT_LOOP
    if _EVENT_LOOP is None or _EVENT_LOOP.is_closed():
        _EVENT_LOOP = asyncio.new_event_loop()
    return _EVENT_LOOP


def _run_nca_sync(prompt: str, session_id: str) -> str:
    """Synchronous wrapper around the async NCA call for Streamlit.

    Parameters:
        prompt:
            The user message text to send to the NCA facade.
        session_id:
            Stable conversation identifier for memory correlation.

    Returns:
        The assistant reply text produced by :func:`_call_nca`.

    Notes:
        Streamlit scripts are synchronous by design. This wrapper reuses
        a single asyncio event loop for all chat turns in the current
        process to avoid reusing adapters and memory managers across
        closed loops. In environments where a dedicated loop cannot be
        reused, it falls back to ``asyncio.run``.
    """
    try:
        loop = _get_event_loop()
        return loop.run_until_complete(_call_nca(prompt=prompt, session_id=session_id))
    except RuntimeError:
        return asyncio.run(_call_nca(prompt=prompt, session_id=session_id))


def main() -> None:
    """Entry point for the Streamlit chat UI.

    Behavior:
        - Renders a simple ChatGPT-style interface using ``st.chat_message``
          and ``st.chat_input``.
        - Maintains a local history of messages in ``st.session_state`` for
          display purposes.
        - Uses a single NCA facade instance per session (constructed via
          ``NeuroCognitiveArchitecture.from_env()``) and a single
          conversation-level ``session_id`` to drive memory context.
        - On each user submission, calls :func:`_run_nca_sync` to obtain an
          assistant reply and appends it to the visible transcript.

    Side effects:
        - Persists user and assistant turns into the configured Neuroca memory
          system when memory is enabled in the underlying NCA facade.
        - Logs any exceptions raised during NCA invocation to the Streamlit
          backend logs and surfaces a concise error message to the user.

    Usage:
        Run from the repository root in an activated virtual environment:

        .. code-block:: bash

            streamlit run scripts/nca_streamlit_chat.py

        Ensure that your environment and YAML configuration are set so that
        ``NeuroCognitiveArchitecture.from_env()`` can resolve a local LLM
        provider (for example, Ollama) and the desired model.
    """
    st.title("Neuroca × Ollama – NCA Chat")

    # Ensure core session state structures.
    session_id = _ensure_session_id()
    messages = _ensure_history()

    # Replay existing history.
    for message in messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    # Accept new user input.
    prompt = st.chat_input("Send a message to Neuroca")
    if not prompt:
        return

    # Record and render the user message.
    messages.append(ChatMessage(role="user", content=prompt))
    with st.chat_message("user"):
        st.markdown(prompt)

    # Invoke NCA and render the assistant reply.
    try:
        reply_text = _run_nca_sync(prompt=prompt, session_id=session_id)
    except Exception as exc:  # noqa: BLE001
        error_message = f"Error while calling NCA: {exc}"
        with st.chat_message("assistant"):
            st.markdown(error_message)
        messages.append(ChatMessage(role="assistant", content=error_message))
        return

    with st.chat_message("assistant"):
        st.markdown(reply_text)

    messages.append(ChatMessage(role="assistant", content=reply_text))


if __name__ == "__main__":
    main()