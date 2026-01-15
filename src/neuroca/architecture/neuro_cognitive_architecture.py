"""High-level NeuroCognitiveArchitecture facade and process API.

Purpose:
    Provide a small, ergonomic, and configurable facade around Neuroca's
    existing memory and LLM integration subsystems. This module exposes
    a single high-level entrypoint, NeuroCognitiveArchitecture, with a
    `process` method and a small set of convenience helpers that
    orchestrate:

    - Optional user/assistant turn storage via the MemoryManager.
    - LLM calls via LLMIntegrationManager.
    - Optional health/goals context when corresponding managers exist.

External dependencies:
    - neuroca.integration.manager.LLMIntegrationManager
    - neuroca.memory.interfaces.memory_manager.MemoryManagerInterface
    - neuroca.core.health.dynamics.HealthDynamicsManager (optional)
    - neuroca.core.cognitive_control.goal_manager.GoalManager (optional)

    This module does not depend on HTTP frameworks or CLI layers; it is
    intentionally framework-agnostic so it can be used from scripts,
    REPL sessions, notebooks, or service layers.

Fallback semantics:
    - Construction is typically performed via NeuroCognitiveArchitecture.from_env(),
      which will be implemented to use the existing configuration stack
      (Pydantic Settings + YAML under config/) with sensible defaults
      for local-LLM/Ollama usage.
    - If configuration or specific managers are unavailable, callers may
      instead use NeuroCognitiveArchitecture.from_components() to supply
      pre-built manager instances explicitly.

Timeout strategy:
    - This facade does not introduce new timeout logic. All outbound
      network and provider interactions must honor the timeouts and
      retry policies configured in LLMIntegrationManager and its
      adapters (which are expected to use get_timeout_config() and
      operation_timeout() where appropriate).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Mapping, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from neuroca.integration.manager import LLMIntegrationManager
    from neuroca.memory.interfaces.memory_manager import MemoryManagerInterface
    from neuroca.core.health.dynamics import HealthDynamicsManager
    from neuroca.core.cognitive_control.goal_manager import GoalManager
else:  # pragma: no cover - runtime-only fallbacks for optional imports
    LLMIntegrationManager = Any  # type: ignore[assignment,misc]
    MemoryManagerInterface = Any  # type: ignore[assignment,misc]
    HealthDynamicsManager = Any  # type: ignore[assignment,misc]
    GoalManager = Any  # type: ignore[assignment,misc]


@dataclass(slots=True)
class ProcessOptions:
    """Options controlling a single NeuroCognitiveArchitecture process call.

    Summary:
        Encapsulates the per-call knobs for NeuroCognitiveArchitecture.process,
        including routing to specific providers/models, enabling or disabling
        memory/health/goals integration, and attaching user metadata.

    Parameters:
        session_id:
            Optional logical conversation identifier. When set and memory
            integration is enabled, this value is expected to be attached as
            metadata to user and assistant events so downstream tooling can
            group related interactions.
        use_memory:
            When True, and when a MemoryManager is available, the facade will
            attempt to store user and assistant turns and request memory-aware
            LLM behavior via the integration manager.
        use_health:
            When True, and when a HealthDynamicsManager is available, the
            facade will request health-aware LLM behavior. In v1 this is a
            pass-through flag to the integration manager only.
        use_goals:
            When True, and when a GoalManager is available, the facade will
            request goal-directed LLM behavior. In v1 this is a pass-through
            flag to the integration manager only.
        provider:
            Optional provider name override (for example "ollama", "openai").
            When None, the integration manager's default provider is used.
        model:
            Optional model identifier override. When None, the integration
            manager's default model selection applies.
        max_tokens:
            Optional per-call limit on the number of completion tokens the
            provider should generate. When None, provider-config defaults
            apply.
        temperature:
            Optional temperature override for sampling-based generation. When
            None, provider-config defaults apply.
        user_context:
            Optional mapping of arbitrary metadata (for example user id, tags,
            or UI-specific attributes). When present, this may be forwarded to
            both memory writes and the integration manager's additional context.

    Returns:
        This class only holds configuration values; it is not responsible for
        any side effects.

    Failure modes:
        Construction of this dataclass should not fail under normal usage. Type
        errors would only be raised if callers supply fundamentally invalid
        argument types (for example, a non-mapping user_context).
    """

    session_id: Optional[str] = None
    use_memory: bool = True
    use_health: bool = False
    use_goals: bool = False
    provider: Optional[str] = None
    model: Optional[str] = None
    max_tokens: Optional[int] = None
    temperature: Optional[float] = None
    user_context: Optional[Mapping[str, Any]] = None


@dataclass(slots=True)
class ProcessResult:
    """Structured result from a NeuroCognitiveArchitecture.process call.

    Summary:
        Wraps the primary assistant reply text along with the underlying
        LLMIntegrationManager response object and an optional memory snapshot.

    Parameters:
        text:
            The assistant message that should be surfaced to the caller or UI.
        llm_response:
            The raw response object returned by LLMIntegrationManager.query.
            This is intentionally typed as Any here to avoid coupling this
            module to a specific response class name or version.
        memory_snapshot:
            Optional structure describing selected aspects of the memory
            system after the call (for example tier-level counts). In v1 this
            field may legitimately be None or a very small dictionary.

    Returns:
        A ProcessResult instance bundling both ergonomic and advanced views of
        a single process invocation result.

    Failure modes:
        This dataclass is purely structural; failure modes arise from the
        underlying managers that produce the values, not from construction.
    """

    text: str
    llm_response: Any
    memory_snapshot: Optional[Any] = None


async def _record_turn(
    manager: "MemoryManagerInterface",
    *,
    text: str,
    role: str,
    options: ProcessOptions,
    provider: Optional[str] = None,
    model: Optional[str] = None,
) -> None:
    """Store a single conversational turn in memory.

    Summary:
        Records either the user or assistant message in the configured
        memory manager. This helper centralizes metadata construction so
        caller code in process() can remain small and focused.
    """
    if manager is None:
        return
    if not text:
        return

    metadata: dict[str, Any] = {"role": role}
    if options.session_id is not None:
        metadata["session_id"] = options.session_id
    if options.user_context is not None:
        metadata["user_context"] = dict(options.user_context)
    if provider is not None:
        metadata["provider"] = provider
    if model is not None:
        metadata["model"] = model

    try:
        await manager.add_memory(
            content=text,
            metadata=metadata,
        )
    except Exception:  # noqa: BLE001
        return


def _extract_llm_integration_raw(settings: Any) -> dict[str, Any]:
    """Return the LLM_INTEGRATION section from Settings.model_dump or an empty dict.

    Summary:
        Isolates interaction with the Settings object so that
        NeuroCognitiveArchitecture.from_env can remain small and focused on
        wiring decisions rather than error handling around configuration
        export.
    """
    try:
        data = settings.model_dump(mode="python")
    except Exception:  # noqa: BLE001
        return {}
    section = data.get("LLM_INTEGRATION") or {}
    if isinstance(section, dict):
        return section
    return {}


def _should_use_settings_llm_config(raw_cfg: dict[str, Any]) -> bool:
    """Decide whether a Settings-derived LLM config should be used as-is.

    Summary:
        Treats a "pure default" OpenAI configuration without an API key or
        base URL as effectively unconfigured so that local-LLM (Ollama)
        configuration can be used instead. Explicit or customized settings,
        including non-OpenAI providers or any credentials/base URL, are
        always honored.

    Returns:
        True when raw_cfg represents an explicit LLM configuration that
        should be translated directly into an integration manager config;
        False when callers should fall back to the shared local-LLM loader.
    """
    if not raw_cfg:
        return False

    provider = str(raw_cfg.get("PROVIDER", "openai")).lower()
    api_key = raw_cfg.get("API_KEY")
    base_url = raw_cfg.get("API_BASE_URL")

    # Any non-OpenAI provider or explicit credentials/base URL is treated
    # as an intentional configuration that must be honored.
    if provider and provider != "openai":
        return True
    if api_key is not None or base_url is not None:
        return True

    # If environment variables explicitly mention LLM provider details,
    # prefer the Settings configuration even without an API key so that
    # misconfiguration is surfaced rather than silently redirected.
    import os

    explicit_env_keys = (
        "NCA_LLM_PROVIDER",
        "NCA_LLM_API_KEY",
        "NCA_LLM_MODEL",
        "NCA_LLM_API_BASE_URL",
    )
    if any(os.getenv(name) for name in explicit_env_keys):
        return True

    # At this point we are looking at the default OpenAI-without-key case.
    # Treat it as "no explicit remote config" so that from_env can fall
    # back to the shared local-LLM (Ollama) configuration.
    return False


def _build_llm_config_from_raw(raw_cfg: dict[str, Any]) -> dict[str, Any]:
    """Translate Settings LLM_INTEGRATION into LLMIntegrationManager config.

    Summary:
        Converts the Pydantic Settings representation into the dictionary
        structure expected by LLMIntegrationManager, including mapping any
        SecretStr API keys into plain strings.
    """
    provider = str(raw_cfg.get("PROVIDER", "openai")).lower()
    model = str(raw_cfg.get("MODEL", "gpt-4"))
    provider_cfg: dict[str, Any] = {}

    api_key = raw_cfg.get("API_KEY")
    base_url = raw_cfg.get("API_BASE_URL")

    if api_key is not None:
        try:
            from pydantic import SecretStr

            if isinstance(api_key, SecretStr):
                provider_cfg["api_key"] = api_key.get_secret_value()
            else:
                provider_cfg["api_key"] = str(api_key)
        except Exception:  # noqa: BLE001
            provider_cfg["api_key"] = str(api_key)

    if base_url is not None:
        provider_cfg["base_url"] = str(base_url)
    if model:
        provider_cfg["default_model"] = model

    return {
        "default_provider": provider,
        "default_model": model,
        "providers": {provider: provider_cfg},
    }


class NeuroCognitiveArchitecture:
    """High-level facade that orchestrates LLM and memory managers.

    Summary:
        Provides a small, stable interface for application code and scripts to
        interact with Neuroca's cognitive subsystems. This facade is designed
        to be configured via environment and YAML configuration through the
        existing config stack, or directly via from_components().

    Parameters:
        memory_manager:
            Optional MemoryManagerInterface implementation. When provided and
            use_memory is enabled in ProcessOptions, this will be used to
            persist user and assistant events and to support memory-augmented
            LLM behavior.
        llm_manager:
            LLMIntegrationManager instance responsible for all outbound LLM
            calls and prompt enhancement (including memory, health, and goals).
        health_manager:
            Optional HealthDynamicsManager instance. When present and when
            requested via ProcessOptions, this is expected to influence LLM
            behavior via the integration manager.
        goal_manager:
            Optional GoalManager instance. When present and when requested via
            ProcessOptions, this is expected to supply goal-related context to
            the integration manager.

    Side effects:
        This class itself does not perform I/O on construction. Side effects
        occur during process() calls when the underlying managers persist
        memory or perform network requests.
    """

    def __init__(
        self,
        memory_manager: Optional[MemoryManagerInterface],
        llm_manager: LLMIntegrationManager,
        health_manager: Optional[HealthDynamicsManager] = None,
        goal_manager: Optional[GoalManager] = None,
    ) -> None:
        """Initialize the NeuroCognitiveArchitecture facade.

        Parameters:
            memory_manager:
                Optional memory manager implementation for storing and
                retrieving conversational context.
            llm_manager:
                Integration manager that performs all LLM requests.
            health_manager:
                Optional health manager used by the integration layer.
            goal_manager:
                Optional goal manager used by the integration layer.

        Raises:
            ValueError:
                If llm_manager is None, since a functional facade requires an
                integration manager instance.
        """
        if llm_manager is None:
            raise ValueError("llm_manager must be provided to construct NCA")

        self._memory_manager: Optional[MemoryManagerInterface] = memory_manager
        self._llm_manager: LLMIntegrationManager = llm_manager
        self._health_manager: Optional[HealthDynamicsManager] = health_manager
        self._goal_manager: Optional[GoalManager] = goal_manager
        self._memory_initialized: bool = False
        self._memory_init_lock: asyncio.Lock | None = None

    @classmethod
    def from_components(
        cls,
        memory_manager: Optional[MemoryManagerInterface],
        llm_manager: LLMIntegrationManager,
        health_manager: Optional[HealthDynamicsManager] = None,
        goal_manager: Optional[GoalManager] = None,
    ) -> NeuroCognitiveArchitecture:
        """Construct a facade directly from pre-built manager components.

        Summary:
            Convenience constructor primarily intended for tests and advanced
            embedding scenarios where callers manage configuration and manager
            lifecycles themselves.

        Parameters:
            memory_manager:
                Optional memory manager instance or None.
            llm_manager:
                Pre-initialized LLMIntegrationManager.
            health_manager:
                Optional health manager instance.
            goal_manager:
                Optional goal manager instance.

        Returns:
            A NeuroCognitiveArchitecture instance wrapping the supplied
            components.

        Failure modes:
            Propagates any validation performed by the __init__ method (for
            example, if llm_manager is None).
        """
        return cls(
            memory_manager=memory_manager,
            llm_manager=llm_manager,
            health_manager=health_manager,
            goal_manager=goal_manager,
        )

    @classmethod
    def from_env(cls) -> NeuroCognitiveArchitecture:
        """Construct a facade using the process environment and repo config.

        Summary:
            Primary entrypoint for most consumers:

                from neuroca.architecture import NeuroCognitiveArchitecture
                nca = NeuroCognitiveArchitecture.from_env()

            This constructor:
            - Derives LLM configuration from the Pydantic Settings
              LLM_INTEGRATION section when it represents an explicit,
              non-default configuration (for example a non-OpenAI provider
              or any API key/base URL).
            - Otherwise falls back to repo-local YAML (for example
              local-llm.yaml) that follows the same shape as the /llm routes
              defaults, or to an inline Ollama default.
            - Constructs a MemoryManager via the memory factory when possible.
            - Constructs a LLMIntegrationManager wired to those components.

        Returns:
            A fully-initialized NeuroCognitiveArchitecture instance configured
            according to the active environment and YAML configuration.

        Raises:
            RuntimeError:
                If the LLM integration manager cannot be imported.
        """
        from neuroca.config.settings import CONFIG_DIR, get_settings
        from neuroca.memory.factory import create_memory_system

        try:
            from neuroca.integration.manager import LLMIntegrationManager as _LLM
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(
                "LLMIntegrationManager is required to construct NCA",
            ) from exc

        settings = get_settings()
        raw_cfg = _extract_llm_integration_raw(settings)
        use_settings_cfg = _should_use_settings_llm_config(raw_cfg)

        if use_settings_cfg:
            llm_config = _build_llm_config_from_raw(raw_cfg)
        else:
            from neuroca.integration.config.local_llm_loader import (
                load_local_llm_config,
            )

            llm_config = load_local_llm_config(CONFIG_DIR)

        memory_manager = None
        try:
            memory_manager = create_memory_system()
        except Exception:  # noqa: BLE001
            memory_manager = None

        llm_manager = _LLM(
            config=llm_config,
            memory_manager=memory_manager,
            health_manager=None,
            goal_manager=None,
        )
        return cls.from_components(
            memory_manager=memory_manager,
            llm_manager=llm_manager,
            health_manager=None,
            goal_manager=None,
        )

    async def _ensure_memory_initialized(self) -> None:
        """Lazily initialize the attached memory manager on first use.

        Summary:
            Invokes MemoryManager.initialize() the first time a process()
            call is executed while a memory manager is attached. Initialization
            is bound to the caller's event loop rather than being performed
            during from_env(), which avoids creating background tasks on a
            short-lived loop.
        """
        manager = self._memory_manager
        if manager is None:
            return

        if self._memory_init_lock is None:
            self._memory_init_lock = asyncio.Lock()

        async with self._memory_init_lock:
            if self._memory_initialized:
                return

            initialize = getattr(manager, "initialize", None)
            if not callable(initialize):
                self._memory_initialized = True
                return

            await initialize()
            self._memory_initialized = True

    async def process(
        self,
        text: str,
        options: Optional[ProcessOptions] = None,
    ) -> ProcessResult:
        """High-level processing entrypoint for a single user message.

        Summary:
            Orchestrates memory writes, LLM invocation, and optional memory
            snapshot capture by delegating to the configured managers. This
            method is intentionally a thin orchestration layer over existing
            subsystems.

        Parameters:
            text:
                User input text to be processed.
            options:
                Optional ProcessOptions instance controlling this call. When
                None, a default options object will be created internally.

        Returns:
            ProcessResult containing the assistant reply text, the underlying
            LLM response object, and an optional memory snapshot.
        """
        effective_options = options or ProcessOptions()

        use_memory = bool(self._memory_manager) and effective_options.use_memory

        if self._memory_manager is not None:
            await self._ensure_memory_initialized()

        if use_memory and self._memory_manager is not None:
            await _record_turn(
                self._memory_manager,
                text=text,
                role="user",
                options=effective_options,
            )

        additional_context: dict[str, Any] = {}
        if effective_options.session_id is not None:
            additional_context["session_id"] = effective_options.session_id
        if effective_options.user_context is not None:
            additional_context["user_context"] = dict(effective_options.user_context)

        llm_response = await self._llm_manager.query(
            prompt=text,
            provider=effective_options.provider,
            model=effective_options.model,
            memory_context=use_memory,
            health_aware=bool(self._health_manager) and effective_options.use_health,
            goal_directed=bool(self._goal_manager) and effective_options.use_goals,
            max_tokens=effective_options.max_tokens,
            temperature=effective_options.temperature,
            additional_context=additional_context or None,
        )

        reply_text = getattr(llm_response, "content", "")
        if isinstance(reply_text, list):
            reply_text = "".join(str(part) for part in reply_text)
        elif reply_text is None:
            reply_text = ""
        else:
            reply_text = str(reply_text)

        memory_snapshot: Optional[Any] = None
        if use_memory and self._memory_manager is not None:
            if reply_text:
                await _record_turn(
                    self._memory_manager,
                    text=reply_text,
                    role="assistant",
                    options=effective_options,
                    provider=getattr(llm_response, "provider", None),
                    model=getattr(llm_response, "model", None),
                )
            try:
                memory_snapshot = await self._memory_manager.get_system_stats()
            except Exception:  # noqa: BLE001
                memory_snapshot = None

        return ProcessResult(
            text=reply_text,
            llm_response=llm_response,
            memory_snapshot=memory_snapshot,
        )

    async def process_basic(self, text: str) -> ProcessResult:
        """Process a message using LLM only, without memory, health, or goals.

        Summary:
            Convenience wrapper around process() that disables memory, health,
            and goal integration. Intended for simple, stateless use cases or
            quick experiments where conversational context is not required.

        Parameters:
            text:
                User input text to send to the LLM without memory or other
                cognitive augmentations.

        Returns:
            ProcessResult as produced by process() once implemented.

        Raises:
            NotImplementedError:
                Propagated from process() until its implementation is provided.
        """
        options = ProcessOptions(
            session_id=None,
            use_memory=False,
            use_health=False,
            use_goals=False,
        )
        return await self.process(text=text, options=options)

    async def process_with_memory(
        self,
        text: str,
        session_id: str,
    ) -> ProcessResult:
        """Process a message with memory integration enabled.

        Summary:
            Convenience wrapper around process() that enables memory while
            leaving health and goals disabled. This matches the common chat
            use case where conversational context should be preserved and
            retrieved across turns.

        Parameters:
            text:
                User input text to be processed with memory context.
            session_id:
                Logical conversation identifier used to label memory events and
                group related turns.

        Returns:
            ProcessResult as produced by process() once implemented.

        Raises:
            NotImplementedError:
                Propagated from process() until its implementation is provided.
        """
        options = ProcessOptions(
            session_id=session_id,
            use_memory=True,
            use_health=False,
            use_goals=False,
        )
        return await self.process(text=text, options=options)

    async def process_full(
        self,
        text: str,
        session_id: str,
    ) -> ProcessResult:
        """Process a message with memory, health, and goals all enabled.

        Summary:
            Convenience wrapper around process() that enables all available
            cognitive modules (memory, health, goals). Actual behavior depends
            on which managers are present in this facade instance and how the
            integration manager uses them.

        Parameters:
            text:
                User input text to be processed with the full cognitive stack.
            session_id:
                Logical conversation identifier used to label memory events and
                group related turns.

        Returns:
            ProcessResult as produced by process() once implemented.

        Raises:
            NotImplementedError:
                Propagated from process() until its implementation is provided.
        """
        options = ProcessOptions(
            session_id=session_id,
            use_memory=True,
            use_health=True,
            use_goals=True,
        )
        return await self.process(text=text, options=options)


__all__ = [
    "ProcessOptions",
    "ProcessResult",
    "NeuroCognitiveArchitecture",
]