from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List

import pytest
from fastapi import FastAPI, HTTPException, status
from fastapi.testclient import TestClient

from neuroca.api.routes import chat


class _StubChatService:
    def __init__(self) -> None:
        self.calls: List[Dict[str, Any]] = []
        self.should_fail = False

    async def process_turn(
        self,
        *,
        text: str,
        session_id: str,
        provider: str | None,
        model: str | None,
        max_tokens: int | None,
        temperature: float | None,
        use_memory: bool,
        use_health: bool,
        use_goals: bool,
        user_context: Dict[str, Any] | None,
    ) -> Dict[str, Any]:
        self.calls.append(
            {
                "text": text,
                "session_id": session_id,
                "provider": provider,
                "model": model,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "use_memory": use_memory,
                "use_health": use_health,
                "use_goals": use_goals,
                "user_context": user_context,
            }
        )
        if self.should_fail:
            raise RuntimeError("boom")

        return {
            "content": "stub-reply",
            "session_id": session_id,
            "provider": provider or "stub-provider",
            "model": model or "stub-model",
            "elapsed_time": 0.42,
            "memory_context": {"tiers": {"episodic": 1}},
            "metadata": {"source": "stub"},
        }


def _build_test_client(stub: _StubChatService) -> TestClient:
    app = FastAPI()

    async def _get_stub_service() -> _StubChatService:
        return stub

    # Patch the internal helper to return our stub service instance
    chat._get_chat_service = _get_stub_service  # type: ignore[assignment]

    app.include_router(chat.router, prefix="/api")
    return TestClient(app)


def test_chat_turn_successful(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _StubChatService()
    client = _build_test_client(stub)

    body = {
        "message": "hello",
        "session_id": "sess-1",
        "provider": "ollama",
        "model": "gemma3:4b",
        "max_tokens": 128,
        "temperature": 0.2,
        "use_memory": True,
        "use_health": False,
        "use_goals": False,
        "user_context": {"user_id": "u-1"},
    }

    response = client.post("/api/chat", json=body)
    assert response.status_code == status.HTTP_200_OK
    payload = response.json()

    assert payload["content"] == "stub-reply"
    assert payload["session_id"] == "sess-1"
    assert payload["provider"] == "ollama"
    assert payload["model"] == "gemma3:4b"
    assert payload["elapsed_time"] == 0.42
    assert payload["memory_context"] == {"tiers": {"episodic": 1}}
    assert payload["metadata"] == {"source": "stub"}

    assert stub.calls, "Chat service should have been invoked."
    call = stub.calls[0]
    assert call["text"] == "hello"
    assert call["session_id"] == "sess-1"
    assert call["provider"] == "ollama"
    assert call["model"] == "gemma3:4b"
    assert call["max_tokens"] == 128
    assert call["temperature"] == 0.2
    assert call["use_memory"] is True
    assert call["use_health"] is False
    assert call["use_goals"] is False
    assert call["user_context"] == {"user_id": "u-1"}


def test_chat_turn_service_failure_returns_502(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _StubChatService()
    stub.should_fail = True
    client = _build_test_client(stub)

    response = client.post(
        "/api/chat",
        json={"message": "fail", "session_id": "sess-err"},
    )

    assert response.status_code == status.HTTP_502_BAD_GATEWAY
    detail = response.json()["detail"]
    assert "Chat processing failed" in detail
    assert stub.calls, "Chat service should have been invoked even on failure."


def test_chat_turn_service_unavailable_returns_503(monkeypatch: pytest.MonkeyPatch) -> None:
    app = FastAPI()

    async def _raise_unavailable() -> SimpleNamespace:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="unavailable",
        )

    chat._get_chat_service = _raise_unavailable  # type: ignore[assignment]

    app.include_router(chat.router, prefix="/api")
    client = TestClient(app)

    response = client.post(
        "/api/chat",
        json={"message": "hello", "session_id": "sess-unavail"},
    )

    assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert response.json()["detail"] == "unavailable"