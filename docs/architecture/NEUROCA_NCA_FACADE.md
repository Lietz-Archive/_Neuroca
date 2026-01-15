# NeuroCognitiveArchitecture Facade and `process` API

## Overview

The NeuroCognitiveArchitecture (NCA) facade provides a small, ergonomic entrypoint for working with Neuroca’s cognitive subsystems (LLM + memory, with optional health/goals) from scripts, services, or interactive environments.

The facade is implemented in:

- [`neuroca.architecture.neuro_cognitive_architecture`](src/neuroca/architecture/neuro_cognitive_architecture.py:1)
  - [`class NeuroCognitiveArchitecture`](src/neuroca/architecture/neuro_cognitive_architecture.py:159)
  - [`class ProcessOptions`](src/neuroca/architecture/neuro_cognitive_architecture.py:59)
  - [`class ProcessResult`](src/neuroca/architecture/neuro_cognitive_architecture.py:125)

It is exported for consumers via:

- [`neuroca.architecture`](src/neuroca/architecture/__init__.py:1)
- [`neuroca`](src/neuroca/__init__.py:1)

The facade is strictly a **wiring/orchestration layer** over existing subsystems:

- Memory: [`MemoryManagerInterface`](src/neuroca/memory/interfaces/memory_manager.py:70)
- LLM integration: [`LLMIntegrationManager`](src/neuroca/integration/manager.py:1)

It does **not** reimplement memory tiers, retrieval logic, prompt templates, or provider-specific behavior.

---

## Primary API Surface

### Construction

The recommended way to construct an NCA instance is from the environment and config:

```python
from neuroca.architecture import NeuroCognitiveArchitecture

nca = NeuroCognitiveArchitecture.from_env()
```

Key constructor variants:

- [`NeuroCognitiveArchitecture.from_env`](src/neuroca/architecture/neuro_cognitive_architecture.py:410)
- [`NeuroCognitiveArchitecture.from_components`](src/neuroca/architecture/neuro_cognitive_architecture.py:371)
- [`NeuroCognitiveArchitecture.__init__`](src/neuroca/architecture/neuro_cognitive_architecture.py:337)

#### `from_env()`

[`NeuroCognitiveArchitecture.from_env`](src/neuroca/architecture/neuro_cognitive_architecture.py:410) uses the existing configuration stack:

1. Reads Pydantic settings via [`get_settings`](src/neuroca/config/settings.py:502):
   - Uses the `LLM_INTEGRATION` section (same shape used by [`api.routes.integration`](src/neuroca/api/routes/integration.py:93)).
2. Decides whether the `LLM_INTEGRATION` section represents an **explicit** LLM configuration via [`python.function _should_use_settings_llm_config()`](src/neuroca/architecture/neuro_cognitive_architecture.py:217):
   - Any non-`openai` provider or any `API_KEY` / `API_BASE_URL` is treated as explicit and must be honored.
   - Explicit `NCA_LLM_*` environment variables (for example `NCA_LLM_PROVIDER`, `NCA_LLM_API_KEY`) also force usage of the settings-derived configuration.
   - The pure default `openai` / `gpt-4` configuration with no API key or base URL **does not** count as explicit and is treated as “unconfigured” for facade purposes.
3. When the settings-derived config is explicit:
   - Builds an integration config dict via [`python.function _build_llm_config_from_raw()`](src/neuroca/architecture/neuro_cognitive_architecture.py:266) with:
     - `default_provider`, `default_model`
     - `providers[provider]` containing `api_key`, `base_url`, and `default_model` when present.
4. Otherwise (including the pure default OpenAI-without-key case), delegates to the shared local-LLM loader:
   - [`python.function load_local_llm_config()`](src/neuroca/integration/config/local_llm_loader.py:93), which:
     - Looks for user-local [`filename config/local-llm.yaml`](config/local-llm.example.yaml:1) and example [`filename config/local-llm.example.yaml`](config/local-llm.example.yaml:1) using the same dict shape as [`python.function _default_config()`](src/neuroca/api/routes/llm.py:102).
     - Falls back to an inline Ollama configuration built by [`python.function build_inline_local_ollama_default()`](src/neuroca/integration/config/local_llm_loader.py:66) that targets `http://127.0.0.1:11434` with `gemma3:4b`.
5. Constructs a memory system via:
   - [`create_memory_system`](src/neuroca/memory/factory.py:1)
6. Wires a new [`LLMIntegrationManager`](src/neuroca/integration/manager.py:1) using:
   - Derived `default_provider` and `default_model`
   - Provider-specific configuration (API key, base URL, default model)
   - The constructed memory manager instance
7. Returns a [`NeuroCognitiveArchitecture`](src/neuroca/architecture/neuro_cognitive_architecture.py:304) that owns these managers.

If configuration is incomplete or only the default OpenAI-without-key config is present, `from_env` prefers safe fallbacks (local Ollama via the shared loader) rather than introducing a parallel configuration mechanism.

#### `from_components(...)`

[`NeuroCognitiveArchitecture.from_components`](src/neuroca/architecture/neuro_cognitive_architecture.py:225) allows advanced callers to supply pre-built managers:

```python
from neuroca.architecture import NeuroCognitiveArchitecture

nca = NeuroCognitiveArchitecture.from_components(
    memory_manager=custom_memory_manager,
    llm_manager=custom_llm_manager,
    health_manager=optional_health_manager,
    goal_manager=optional_goal_manager,
)
```

This is primarily useful for:

- Tests
- Custom orchestration environments
- Situations where you already manage the lifecycle of memory and LLM managers

---

### ProcessOptions

Per-call behavior is controlled by [`ProcessOptions`](src/neuroca/architecture/neuro_cognitive_architecture.py:59), which is a small dataclass with defaults for all fields.

Fields:

- `session_id: str | None`
- `use_memory: bool = True`
- `use_health: bool = False`
- `use_goals: bool = False`
- `provider: str | None`
- `model: str | None`
- `max_tokens: int | None`
- `temperature: float | None`
- `user_context: Mapping[str, Any] | None`

Semantics:

- `session_id`
  - Logical conversation identifier.
  - When memory is enabled and a manager is present, it is attached to memory metadata so downstream tools can group turns.
- `use_memory`
  - When `True` **and** a memory manager exists:
    - The facade writes user and assistant turns via [`_record_turn`](src/neuroca/architecture/neuro_cognitive_architecture.py:159).
    - `memory_context=True` is passed to [`LLMIntegrationManager.query`](src/neuroca/integration/manager.py:153).
- `use_health` / `use_goals`
  - When `True` and corresponding managers exist, the facade sets:
    - `health_aware=True`
    - `goal_directed=True`
  - Actual behavior is implemented by [`LLMIntegrationManager`](src/neuroca/integration/manager.py:1) and related subsystems.
- `provider` / `model`
  - Optional overrides; when omitted, the LLM config’s defaults are used.
- `max_tokens` / `temperature`
  - Optional per-call generation controls; forwarded directly to [`LLMIntegrationManager.query`](src/neuroca/integration/manager.py:153).
- `user_context`
  - Arbitrary metadata (e.g. user id, tags, UI context).
  - Forwarded to:
    - Memory metadata (if memory is enabled).
    - `additional_context` in LLM calls.

---

### ProcessResult

[`ProcessResult`](src/neuroca/architecture/neuro_cognitive_architecture.py:125) encapsulates the outcome of a single `process` call:

- `text: str`
  - Primary assistant reply (string suitable for display or logging).
- `llm_response: Any`
  - The raw response object from [`LLMIntegrationManager.query`](src/neuroca/integration/manager.py:153).
- `memory_snapshot: Any | None`
  - Optional structure describing memory system state after the call.
  - v1 uses [`get_system_stats`](src/neuroca/memory/interfaces/memory_manager.py:471) only when:
    - A memory manager is present, and
    - `use_memory=True`.

Future work may enrich this with more detailed, query-scoped information. For now, this field may be `None`.

---

## Core `process(...)` Flow

The primary orchestration entrypoint is:

- [`NeuroCognitiveArchitecture.process`](src/neuroca/architecture/neuro_cognitive_architecture.py:386)

Signature:

```python
result = await nca.process(text="...", options=ProcessOptions(...))
```

High-level flow:

1. **Options resolution**
   - If `options` is `None`, a default [`ProcessOptions`](src/neuroca/architecture/neuro_cognitive_architecture.py:59) is created.

2. **Determine memory usage**
   - `use_memory = bool(self._memory_manager) and options.use_memory`.

3. **Pre-call user memory write (optional)**
   - If `use_memory` is `True`:
     - [`_record_turn`](src/neuroca/architecture/neuro_cognitive_architecture.py:159) is invoked with:
       - `text` (user message)
       - `role="user"`
       - Metadata including `session_id` and `user_context` when present

4. **LLM call via LLMIntegrationManager**
   - Calls [`LLMIntegrationManager.query`](src/neuroca/integration/manager.py:153) with:
     - `prompt=text`
     - `provider=options.provider`
     - `model=options.model`
     - `memory_context=use_memory`
     - `health_aware = bool(self._health_manager) and options.use_health`
     - `goal_directed = bool(self._goal_manager) and options.use_goals`
     - `max_tokens=options.max_tokens`
     - `temperature=options.temperature`
     - `additional_context` containing:
       - `session_id` (if present)
       - `user_context` (if present, as a plain dict)

5. **Extract reply text**
   - Attempts to derive a string from `llm_response.content`.
   - Handles simple list/`None` cases defensively.

6. **Post-call assistant memory write (optional)**
   - If `use_memory` is `True` and `reply_text` is non-empty:
     - [`_record_turn`](src/neuroca/architecture/neuro_cognitive_architecture.py:159) is invoked with:
       - `text=reply_text`
       - `role="assistant"`
       - `provider` / `model` from the `llm_response` when present

7. **Memory snapshot (optional)**
   - If `use_memory` is `True`:
     - Attempts to call [`get_system_stats`](src/neuroca/memory/interfaces/memory_manager.py:471) for a simple snapshot.
     - Failures are swallowed to avoid breaking the main user flow.

8. **Return ProcessResult**
   - Constructs and returns a [`ProcessResult`](src/neuroca/architecture/neuro_cognitive_architecture.py:125) with:
     - `text`
     - `llm_response`
     - `memory_snapshot` (or `None`)

---

## Convenience Helpers

The facade provides a trio of simplified entrypoints that build [`ProcessOptions`](src/neuroca/architecture/neuro_cognitive_architecture.py:59) and delegate to `process`.

### `process_basic`

- [`NeuroCognitiveArchitecture.process_basic`](src/neuroca/architecture/neuro_cognitive_architecture.py:420)

Behavior:

- Disables memory, health, and goals.
- Suitable for stateless, one-off calls.

Example:

```python
from neuroca.architecture import NeuroCognitiveArchitecture

nca = NeuroCognitiveArchitecture.from_env()
result = await nca.process_basic("Summarize the main idea of the Neuroca project.")
print(result.text)
```

### `process_with_memory`

- [`NeuroCognitiveArchitecture.process_with_memory`](src/neuroca/architecture/neuro_cognitive_architecture.py:448)

Behavior:

- Enables memory (`use_memory=True`), but keeps health/goals disabled.
- Requires `session_id` for conversation grouping.

Example:

```python
from neuroca.architecture import NeuroCognitiveArchitecture

nca = NeuroCognitiveArchitecture.from_env()

conversation_id = "demo-session-1"
result = await nca.process_with_memory(
    "Remember that my favorite evaluation metric is CEG.",
    session_id=conversation_id,
)
print(result.text)
```

Subsequent calls with the same `session_id` will be able to leverage prior context via the existing memory + LLM integration mechanisms.

### `process_full`

- [`NeuroCognitiveArchitecture.process_full`](src/neuroca/architecture/neuro_cognitive_architecture.py:483)

Behavior:

- Enables:
  - Memory (`use_memory=True`)
  - Health (`use_health=True`)
  - Goals (`use_goals=True`)
- Actual influence on behavior depends on whether health/goal managers are present and how [`LLMIntegrationManager`](src/neuroca/integration/manager.py:1) uses them.

Example:

```python
from neuroca.architecture import NeuroCognitiveArchitecture

nca = NeuroCognitiveArchitecture.from_env()

conversation_id = "full-stack-session"
result = await nca.process_full(
    "Given my long-term goals, what should I focus on this week?",
    session_id=conversation_id,
)
print(result.text)
```

---

## Relationship to Existing APIs

The NCA facade is designed to sit above — and eventually unify usage of — existing API and CLI pathways.

Relevant existing entrypoints:

- HTTP routes:
  - [`/api/llm`](src/neuroca/api/routes/llm.py:1)
  - [`/api/integration`](src/neuroca/api/routes/integration.py:93)
- CLI:
  - [`get_managers`](src/neuroca/cli/commands/llm.py:298)
  - CLI commands for editing and running LLM configs

Current state:

- The routes and CLI currently wire [`LLMIntegrationManager`](src/neuroca/integration/manager.py:1) and memory managers directly.
- The NCA facade is **not yet** the universal backend for these routes, but future refactoring can:

  - Replace ad hoc wiring with `NeuroCognitiveArchitecture.from_env`.
  - Have route handlers delegate to the facade `process` methods, keeping controllers thin.

Non-goals for this phase:

- Rewriting the HTTP or CLI layers.
- Introducing a parallel configuration hierarchy (e.g. “NCAConfig”) separate from existing settings/YAML.

---

## Configuration Behavior

### Sources of Configuration

`from_env` uses **existing** sources of truth:

1. Pydantic settings:
   - [`Settings`](src/neuroca/config/settings.py:1)
   - `LLM_INTEGRATION` section

2. YAML config:
   - Files under `config/` such as:
     - [`local-llm.example.yaml`](config/local-llm.example.yaml:1)
     - `local-llm.yaml` (user-local variant, if present)

3. Memory configuration:
   - The memory system and backends are driven by existing settings and YAMLs consumed by:
     - [`create_memory_system`](src/neuroca/memory/factory.py:1)

### LLM Integration Mapping

The facade maps settings to `LLMIntegrationManager` configuration in the same conceptual shape as other integration code:

- `default_provider`
- `default_model`
- `providers[provider_name]`:
  - `api_key`
  - `base_url`
  - `default_model`
  - other provider-specific knobs as needed

This is consistent with how:

- [`api.routes.integration`](src/neuroca/api/routes/integration.py:93) reads `LLM_INTEGRATION`.
- [`api.routes.llm`](src/neuroca/api/routes/llm.py:102) constructs the default local-LLM config.
- [`cli.commands.llm.get_managers`](src/neuroca/cli/commands/llm.py:298) wires configs into managers.

---

## Testing

Initial unit tests for the NCA facade live at:

- [`tests/unit/architecture/test_neuro_cognitive_architecture.py`](tests/unit/architecture/test_neuro_cognitive_architecture.py:1)

They cover:

- `process_basic`:
  - Invokes the LLM manager with `memory_context=False`.
  - Does **not** write user or assistant turns to memory.
- `process_with_memory`:
  - Invokes the LLM manager with `memory_context=True`.
  - Writes both user and assistant messages to memory with correct metadata (`role`, `session_id`, provider/model).
  - Captures a simple `memory_snapshot` from `get_system_stats`.
- `process_full`:
  - Ensures `health_aware=True` and `goal_directed=True` when health/goal managers are attached.
  - Keeps `memory_context=False` when no memory manager exists.
- `from_env`:
  - Confirms config mapping and wiring by stubbing:
    - [`get_settings`](src/neuroca/config/settings.py:1)
    - [`create_memory_system`](src/neuroca/memory/factory.py:1)
    - [`LLMIntegrationManager`](src/neuroca/integration/manager.py:1)
  - Avoids importing optional dependencies from `neuroca.config` in unit scope by injecting stub modules via `sys.modules`.

These tests validate orchestration and wiring behavior without involving real network calls or storage backends.

---

## Usage Patterns and Recommendations

### When to Use NCA Directly

Use the facade directly when:

- You are writing:
  - Scripts
  - Notebooks
  - Service or worker code
- You want:
  - An idiomatic, library-style API to Neuroca’s cognitive stack
  - Automatic wiring of LLM + memory from config
  - Minimal boilerplate to enable/disable memory

Example pattern:

```python
from neuroca.architecture import NeuroCognitiveArchitecture

nca = NeuroCognitiveArchitecture.from_env()
session_id = "user-123"

# Stateless call
basic = await nca.process_basic("Explain the core idea of the memory manager.")

# Stateful conversation
turn1 = await nca.process_with_memory(
    "Remember that my favorite metric is CEG.",
    session_id=session_id,
)
turn2 = await nca.process_with_memory(
    "What metric did I say was my favorite?",
    session_id=session_id,
)
```

### When to Use Routes/CLI Instead

Use existing HTTP routes or CLI commands when:

- You need:
  - HTTP-accessible APIs / remote clients
  - Existing operational tooling around the API server
- You are:
  - Integrating Neuroca into a system already built around those interfaces

In those cases, the NCA facade is still useful conceptually and may become the internal implementation of those routes in future iterations.

---

## Future Extensions (Non-Goals for This Phase)

The following are deliberate non-goals for the current phase, but natural future evolutions:

- Make HTTP `/llm` routes and CLI code delegate to `NeuroCognitiveArchitecture` internally, unifying orchestration logic.
- Provide richer, query-scoped `memory_snapshot` content in [`ProcessResult`](src/neuroca/architecture/neuro_cognitive_architecture.py:125):
  - For example, recent memories, important items, or tier-specific views.
- Introduce higher-level “mode” helpers:
  - e.g. `process_with_goals`, `process_health_aware` as thin wrappers.
- Add more detailed integration tests binding the facade to real managers and live configuration.

For now, the facade is intentionally minimal: a single, high-level `process` entrypoint with clear, test-backed behavior that relies on the existing engines for cognitive heavy lifting.