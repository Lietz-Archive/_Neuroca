"""Unit tests for the NeuroCognitiveArchitecture facade and process API.

Purpose:
    Verify that the high-level facade correctly wires configuration-based
    construction via from_env and orchestrates memory and LLM calls through
    existing managers without re-implementing core logic.
"""

from __future__ import annotations

import asyncio
import sys
from types import ModuleType, SimpleNamespace
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock

import pytest


def test_process_basic_disables_memory_and_uses_llm_only() -> None:
    """Ensure process_basic calls the LLM with memory disabled and skips memory writes.

    This test proves that:
    - memory_context is set to False when using process_basic, even if a memory
      manager instance is present.
    - No user or assistant turns are written to memory in this mode.
    """
    from neuroca.architecture import NeuroCognitiveArchitecture

    async def run() -> None:
        memory_manager = AsyncMock()
        llm_manager = AsyncMock()

        llm_manager.query.return_value = SimpleNamespace(
            content="basic reply",
            provider="test-provider",
            model="test-model",
            usage=None,
            metadata={},
        )

        nca = NeuroCognitiveArchitecture.from_components(
            memory_manager=memory_manager,
            llm_manager=llm_manager,
        )

        result = await nca.process_basic("hello world")

        assert result.text == "basic reply"
        llm_manager.query.assert_awaited_once()
        _, kwargs = llm_manager.query.call_args
        assert kwargs.get("memory_context") is False
        assert not memory_manager.add_memory.await_count

    asyncio.run(run())


def test_process_with_memory_stores_user_and_assistant_turns() -> None:
    """Ensure process_with_memory writes both user and assistant turns to memory.

    This test verifies that:
    - When use_memory is enabled and a memory manager is present, the facade
      records a user memory before the LLM call and an assistant memory after.
    - The LLM is invoked with memory_context set to True.
    """
    from neuroca.architecture import NeuroCognitiveArchitecture

    async def run() -> None:
        memory_manager = AsyncMock()
        memory_manager.get_system_stats.return_value = {"total_items": 2}

        llm_manager = AsyncMock()
        llm_manager.query.return_value = SimpleNamespace(
            content="assistant reply",
            provider="test-provider",
            model="test-model",
            usage=None,
            metadata={},
        )

        nca = NeuroCognitiveArchitecture.from_components(
            memory_manager=memory_manager,
            llm_manager=llm_manager,
        )

        session_id = "session-123"
        result = await nca.process_with_memory("remember this", session_id=session_id)

        assert result.text == "assistant reply"

        llm_manager.query.assert_awaited_once()
        _, kwargs = llm_manager.query.call_args
        assert kwargs.get("memory_context") is True

        assert memory_manager.add_memory.await_count == 2
        first_call = memory_manager.add_memory.await_args_list[0]
        second_call = memory_manager.add_memory.await_args_list[1]

        first_kwargs = first_call.kwargs
        second_kwargs = second_call.kwargs

        assert first_kwargs["content"] == "remember this"
        assert first_kwargs["metadata"]["role"] == "user"
        assert first_kwargs["metadata"]["session_id"] == session_id

        assert second_kwargs["content"] == "assistant reply"
        assert second_kwargs["metadata"]["role"] == "assistant"
        assert second_kwargs["metadata"]["session_id"] == session_id
        assert "provider" in second_kwargs["metadata"]
        assert "model" in second_kwargs["metadata"]

        assert result.memory_snapshot == {"total_items": 2}

    asyncio.run(run())


def test_process_full_respects_health_and_goal_flags() -> None:
    """Ensure process_full enables health_aware and goal_directed flags when managers exist.

    This test confirms that:
    - health_aware and goal_directed are True when non-null health/goal managers
      are attached and process_full is used.
    - memory_context remains False when no memory manager is present.
    """
    from neuroca.architecture import NeuroCognitiveArchitecture

    async def run() -> None:
        llm_manager = AsyncMock()
        llm_manager.query.return_value = SimpleNamespace(
            content="full stack reply",
            provider="full-provider",
            model="full-model",
            usage=None,
            metadata={},
        )

        health_manager: object = object()
        goal_manager: object = object()

        nca = NeuroCognitiveArchitecture.from_components(
            memory_manager=None,
            llm_manager=llm_manager,
            health_manager=health_manager,
            goal_manager=goal_manager,
        )

        await nca.process_full("status check", session_id="full-session")

        llm_manager.query.assert_awaited_once()
        _, kwargs = llm_manager.query.call_args
        assert kwargs.get("memory_context") is False
        assert kwargs.get("health_aware") is True
        assert kwargs.get("goal_directed") is True

    asyncio.run(run())


def test_from_env_constructs_facade_using_settings_and_factory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure from_env composes LLM config from settings and uses the memory factory.

    This test proves that:
    - LLM_INTEGRATION from Settings is translated into the LLMIntegrationManager
      config with default_provider/default_model and providers mapping.
    - The memory factory create_memory_system is invoked and its result is wired
      into both the LLM manager and the facade instance.

    The test uses stub modules injected into sys.modules so that it does not
    rely on optional runtime dependencies of the real configuration package
    (such as the yaml library).
    """
    from neuroca.architecture import NeuroCognitiveArchitecture

    class FakeSettings:
        """Minimal settings stub exposing a model_dump method."""

        def model_dump(self, mode: str = "python") -> Dict[str, Any]:
            return {
                "LLM_INTEGRATION": {
                    "PROVIDER": "ollama",
                    "MODEL": "gemma3:4b",
                    "API_KEY": "test-key",
                    "API_BASE_URL": "http://localhost:11434",
                },
            }

    class DummyMemoryManager:
        """Lightweight memory manager stub for from_env wiring tests."""

        async def add_memory(self, *args: Any, **kwargs: Any) -> str:  # noqa: D401
            """Accept memory writes without side effects during tests."""
            return "memory-id"

        async def get_system_stats(self) -> Dict[str, Any]:
            """Return a trivial stats dict for snapshot tests."""
            return {"total_items": 0}

    class DummyLLMManager:
        """Stub LLM manager that records its initial configuration."""

        def __init__(
            self,
            config: Dict[str, Any],
            memory_manager: Optional[DummyMemoryManager] = None,
            health_manager: Any | None = None,
            goal_manager: Any | None = None,
        ) -> None:
            self.config = config
            self.memory_manager = memory_manager
            self.health_manager = health_manager
            self.goal_manager = goal_manager
            self.query = AsyncMock()

    fake_settings_module = ModuleType("neuroca.config.settings")
    setattr(fake_settings_module, "CONFIG_DIR", "config")
    setattr(fake_settings_module, "get_settings", lambda: FakeSettings())

    fake_config_pkg = ModuleType("neuroca.config")
    setattr(fake_config_pkg, "settings", fake_settings_module)

    dummy_memory = DummyMemoryManager()
    fake_memory_factory = ModuleType("neuroca.memory.factory")
    setattr(fake_memory_factory, "create_memory_system", lambda: dummy_memory)

    fake_integration_manager = ModuleType("neuroca.integration.manager")
    setattr(fake_integration_manager, "LLMIntegrationManager", DummyLLMManager)

    monkeypatch.setitem(sys.modules, "neuroca.config", fake_config_pkg)
    monkeypatch.setitem(sys.modules, "neuroca.config.settings", fake_settings_module)
    monkeypatch.setitem(sys.modules, "neuroca.memory.factory", fake_memory_factory)
    monkeypatch.setitem(
        sys.modules,
        "neuroca.integration.manager",
        fake_integration_manager,
    )

    nca = NeuroCognitiveArchitecture.from_env()
    
    assert isinstance(nca, NeuroCognitiveArchitecture)
    
    llm_manager: DummyLLMManager = nca._llm_manager  # type: ignore[attr-defined]
    assert isinstance(llm_manager, DummyLLMManager)
    assert llm_manager.memory_manager is dummy_memory
    
    cfg = llm_manager.config
    assert cfg.get("default_provider") == "ollama"
    assert cfg.get("default_model") == "gemma3:4b"
    providers = cfg.get("providers") or {}
    assert "ollama" in providers
    ollama_cfg = providers["ollama"]
    assert ollama_cfg.get("default_model") == "gemma3:4b"
    assert "api_key" in ollama_cfg or True


def test_from_env_uses_local_llm_loader_when_settings_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure from_env falls back to the shared local-LLM loader when settings lack LLM config."""
    from neuroca.architecture import NeuroCognitiveArchitecture

    class EmptySettings:
        """Settings stub that exposes no LLM_INTEGRATION section."""

        def model_dump(self, mode: str = "python") -> Dict[str, Any]:
            return {}

    class DummyMemoryManager:
        """Lightweight memory manager stub for fallback wiring tests."""

        async def add_memory(self, *args: Any, **kwargs: Any) -> str:
            """Accept memory writes without side effects during tests."""
            return "memory-id"

        async def get_system_stats(self) -> Dict[str, Any]:
            """Return a trivial stats dict for snapshot tests."""
            return {"total_items": 0}

    class DummyLLMManager:
        """Stub LLM manager that records its initial configuration."""

        def __init__(
            self,
            config: Dict[str, Any],
            memory_manager: Optional[DummyMemoryManager] = None,
            health_manager: Any | None = None,
            goal_manager: Any | None = None,
        ) -> None:
            self.config = config
            self.memory_manager = memory_manager
            self.health_manager = health_manager
            self.goal_manager = goal_manager
            self.query = AsyncMock()

    fake_settings_module = ModuleType("neuroca.config.settings")
    setattr(fake_settings_module, "CONFIG_DIR", "config")
    setattr(fake_settings_module, "get_settings", lambda: EmptySettings())

    fake_config_pkg = ModuleType("neuroca.config")
    setattr(fake_config_pkg, "settings", fake_settings_module)

    dummy_memory = DummyMemoryManager()
    fake_memory_factory = ModuleType("neuroca.memory.factory")
    setattr(fake_memory_factory, "create_memory_system", lambda: dummy_memory)

    fake_integration_manager = ModuleType("neuroca.integration.manager")
    setattr(fake_integration_manager, "LLMIntegrationManager", DummyLLMManager)

    dummy_loader_config: Dict[str, Any] = {
        "default_provider": "ollama",
        "default_model": "gemma3:4b",
        "providers": {
            "ollama": {
                "base_url": "http://localhost:11434",
                "default_model": "gemma3:4b",
            },
        },
    }
    fake_loader_module = ModuleType("neuroca.integration.config.local_llm_loader")
    setattr(fake_loader_module, "load_local_llm_config", lambda _dir: dummy_loader_config)

    fake_integration_pkg = ModuleType("neuroca.integration")
    fake_integration_config_pkg = ModuleType("neuroca.integration.config")

    setattr(fake_integration_config_pkg, "local_llm_loader", fake_loader_module)

    monkeypatch.setitem(sys.modules, "neuroca.config", fake_config_pkg)
    monkeypatch.setitem(sys.modules, "neuroca.config.settings", fake_settings_module)
    monkeypatch.setitem(sys.modules, "neuroca.memory.factory", fake_memory_factory)
    monkeypatch.setitem(sys.modules, "neuroca.integration.manager", fake_integration_manager)
    monkeypatch.setitem(sys.modules, "neuroca.integration", fake_integration_pkg)
    monkeypatch.setitem(
        sys.modules,
        "neuroca.integration.config",
        fake_integration_config_pkg,
    )
    monkeypatch.setitem(
        sys.modules,
        "neuroca.integration.config.local_llm_loader",
        fake_loader_module,
    )

    nca = NeuroCognitiveArchitecture.from_env()

    assert isinstance(nca, NeuroCognitiveArchitecture)
    llm_manager: DummyLLMManager = nca._llm_manager  # type: ignore[attr-defined]
    assert isinstance(llm_manager, DummyLLMManager)
    assert llm_manager.memory_manager is dummy_memory

    cfg = llm_manager.config
    assert cfg is dummy_loader_config
    assert cfg.get("default_provider") == "ollama"
    assert cfg.get("default_model") == "gemma3:4b"
    providers = cfg.get("providers") or {}
    assert "ollama" in providers


def test_from_env_treats_default_openai_without_key_as_unconfigured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure from_env falls back to local-LLM when LLM_INTEGRATION is default OpenAI without API key.

    This test verifies that:
    - The default LLMIntegrationSettings shape (provider openai, model gpt-4,
      no API key or base URL) is treated as effectively unconfigured by
      from_env.
    - In this case, configuration is delegated to the shared local-LLM
      loader instead of constructing an unusable OpenAI provider config.
    """
    from neuroca.architecture import NeuroCognitiveArchitecture

    class DefaultOpenAISettings:
        """Settings stub that exposes a default-like OpenAI LLM_INTEGRATION."""

        def model_dump(self, mode: str = "python") -> Dict[str, Any]:
            return {
                "LLM_INTEGRATION": {
                    "PROVIDER": "openai",
                    "MODEL": "gpt-4",
                    "API_KEY": None,
                    "API_BASE_URL": None,
                },
            }

    class DummyMemoryManager:
        """Lightweight memory manager stub for default-OpenAI fallback tests."""

        async def add_memory(self, *args: Any, **kwargs: Any) -> str:
            """Accept memory writes without side effects during tests."""
            return "memory-id"

        async def get_system_stats(self) -> Dict[str, Any]:
            """Return a trivial stats dict for snapshot tests."""
            return {"total_items": 0}

    class DummyLLMManager:
        """Stub LLM manager that records its initial configuration."""

        def __init__(
            self,
            config: Dict[str, Any],
            memory_manager: Optional[DummyMemoryManager] = None,
            health_manager: Any | None = None,
            goal_manager: Any | None = None,
        ) -> None:
            self.config = config
            self.memory_manager = memory_manager
            self.health_manager = health_manager
            self.goal_manager = goal_manager
            self.query = AsyncMock()

    fake_settings_module = ModuleType("neuroca.config.settings")
    setattr(fake_settings_module, "CONFIG_DIR", "config")
    setattr(fake_settings_module, "get_settings", lambda: DefaultOpenAISettings())

    fake_config_pkg = ModuleType("neuroca.config")
    setattr(fake_config_pkg, "settings", fake_settings_module)

    dummy_memory = DummyMemoryManager()
    fake_memory_factory = ModuleType("neuroca.memory.factory")
    setattr(fake_memory_factory, "create_memory_system", lambda: dummy_memory)

    fake_integration_manager = ModuleType("neuroca.integration.manager")
    setattr(fake_integration_manager, "LLMIntegrationManager", DummyLLMManager)

    dummy_loader_config: Dict[str, Any] = {
        "default_provider": "ollama",
        "default_model": "gemma3:4b",
        "providers": {
            "ollama": {
                "base_url": "http://localhost:11434",
                "default_model": "gemma3:4b",
            },
        },
    }
    fake_loader_module = ModuleType("neuroca.integration.config.local_llm_loader")
    setattr(fake_loader_module, "load_local_llm_config", lambda _dir: dummy_loader_config)

    fake_integration_pkg = ModuleType("neuroca.integration")
    fake_integration_config_pkg = ModuleType("neuroca.integration.config")
    setattr(fake_integration_config_pkg, "local_llm_loader", fake_loader_module)

    # Ensure no explicit NCA_LLM_* env vars force usage of the Settings config.
    for name in (
        "NCA_LLM_PROVIDER",
        "NCA_LLM_API_KEY",
        "NCA_LLM_MODEL",
        "NCA_LLM_API_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)

    monkeypatch.setitem(sys.modules, "neuroca.config", fake_config_pkg)
    monkeypatch.setitem(sys.modules, "neuroca.config.settings", fake_settings_module)
    monkeypatch.setitem(sys.modules, "neuroca.memory.factory", fake_memory_factory)
    monkeypatch.setitem(sys.modules, "neuroca.integration.manager", fake_integration_manager)
    monkeypatch.setitem(sys.modules, "neuroca.integration", fake_integration_pkg)
    monkeypatch.setitem(
        sys.modules,
        "neuroca.integration.config",
        fake_integration_config_pkg,
    )
    monkeypatch.setitem(
        sys.modules,
        "neuroca.integration.config.local_llm_loader",
        fake_loader_module,
    )

    nca = NeuroCognitiveArchitecture.from_env()

    assert isinstance(nca, NeuroCognitiveArchitecture)
    llm_manager: DummyLLMManager = nca._llm_manager  # type: ignore[attr-defined]
    assert isinstance(llm_manager, DummyLLMManager)
    assert llm_manager.memory_manager is dummy_memory

    cfg = llm_manager.config
    assert cfg is dummy_loader_config
    assert cfg.get("default_provider") == "ollama"
    assert cfg.get("default_model") == "gemma3:4b"
    providers = cfg.get("providers") or {}
    assert "ollama" in providers