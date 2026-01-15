from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

import neuroca.application.chat_session_service as svc_mod
from neuroca.application.chat_session_service import ChatSessionService


@pytest.mark.asyncio
async def test_process_turn_builds_options_and_shapes_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify process_turn builds ProcessOptions correctly and returns normalized data.

    This test stubs the NeuroCognitiveArchitecture facade and ProcessOptions so that
    we can inspect how ChatSessionService.process_turn wires arguments into the
    facade call and how it normalizes the returned result into a dictionary.
    """
    class _StubOptions:
        def __init__(self, **kwargs: Any) -> None:
            self.kwargs = kwargs

    class _StubFacade:
        def __init__(self) -> None:
            self.calls: List[Dict[str, Any]] = []

        async def process(self, text: str, options: Any) -> Any:
            self.calls.append({"text": text, "options": options})
            return SimpleNamespace(
                text="assistant reply",
                provider="stub-provider",
                model="stub-model",
                elapsed_time=0.5,
                metadata={"foo": "bar"},
                memory_snapshot={"tiers": {"episodic": 1}},
                raw_response=None,
            )

    monkeypatch.setattr(svc_mod, "NeuroCognitiveArchitecture", _StubFacade)
    monkeypatch.setattr(svc_mod, "ProcessOptions", _StubOptions)

    facade = _StubFacade()
    service = ChatSessionService(facade)

    result = await service.process_turn(
        text="hello",
        session_id="sess-1",
        provider="ollama",
        model="gemma3:4b",
        max_tokens=128,
        temperature=0.2,
        use_memory=True,
        use_health=False,
        use_goals=False,
        user_context={"user_id": "u-1"},
    )

    # Validate facade invocation
    assert facade.calls, "Facade.process should be called exactly once."
    call = facade.calls[0]
    assert call["text"] == "hello"
    options = call["options"]
    assert isinstance(options, _StubOptions)

    captured = options.kwargs
    assert captured["session_id"] == "sess-1"
    assert captured["use_memory"] is True
    assert captured["use_health"] is False
    assert captured["use_goals"] is False
    assert captured["provider"] == "ollama"
    assert captured["model"] == "gemma3:4b"
    assert captured["max_tokens"] == 128
    assert captured["temperature"] == 0.2
    assert "user_context" in captured
    assert captured["user_context"]["user_id"] == "u-1"
    # ChatSessionService should inject session_id into user_context
    assert captured["user_context"]["session_id"] == "sess-1"

    # Validate normalized result shape
    assert result["content"] == "assistant reply"
    assert result["session_id"] == "sess-1"
    assert result["provider"] == "stub-provider"
    assert result["model"] == "stub-model"
    assert result["elapsed_time"] == 0.5
    assert result["metadata"] == {"foo": "bar"}
    assert result["memory_context"] == {"tiers": {"episodic": 1}}


def test_from_env_uses_facade_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify ChatSessionService.from_env delegates to the facade's from_env constructor.

    This test stubs NeuroCognitiveArchitecture in the chat_session_service module so
    that from_env returns a stub facade instance. It then verifies that the service
    is constructed successfully and retains the facade instance.
    """
    created: List[object] = []

    class _StubFacade:
        def __init__(self) -> None:
            self.created_via_from_env = False

        @classmethod
        def from_env(cls) -> "_StubFacade":
            instance = cls()
            instance.created_via_from_env = True
            created.append(instance)
            return instance

        async def process(self, text: str, options: Any) -> Any:
            return SimpleNamespace(text="ok", provider="p", model="m")

    monkeypatch.setattr(svc_mod, "NeuroCognitiveArchitecture", _StubFacade)

    service = ChatSessionService.from_env()

    assert isinstance(service, ChatSessionService)
    assert created, "from_env on the facade should have been called."
    # Accessing the protected attribute here is acceptable in tests
    facade_instance = service._nca  # type: ignore[attr-defined]
    assert isinstance(facade_instance, _StubFacade)
    assert facade_instance.created_via_from_env is True