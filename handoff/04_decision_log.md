# Decision Log – Neuroca × Ollama Local Memory Chat (Current Session)

## 1. Adopt Existing LLM Integration Stack

- **Decision**  
  Use the existing LLM integration stack centered on [`python.class LLMIntegrationManager()`](src/neuroca/integration/manager.py:41) and [`python.class OllamaAdapter()`](src/neuroca/integration/adapters/ollama.py:62) as the only access path to Ollama in the demo.

- **Rationale**  
  - Aligns with existing ADRs and the integration design described in [`docs/guides/local-llm-quickstart.md`](docs/guides/local-llm-quickstart.md:1).  
  - Keeps a single source of truth for provider configuration and HTTP protocol handling.  
  - Respects the adapter abstraction and avoids custom, ad-hoc HTTP clients scattered across routes or scripts.

- **Status**  
  Accepted.

---

## 2. MemoryManager as Authoritative Memory Entry Point

- **Decision**  
  Treat `MemoryManager` and its associated tiers as the authoritative application-facing API for memory, superseding the older `MemorySystem` façade in [`python.module neuroca.memory`](src/neuroca/memory/__init__.py:1) for new work.

- **Rationale**  
  - Matches the current memory-system refactoring design and directory layout documented in `docs/pages/architecture` and [`src/neuroca/memory/README.md`](src/neuroca/memory/README.md:1).  
  - Aligns with example clients such as [`sandbox/working_nca_client.py`](sandbox/working_nca_client.py:1) and [`scripts/test_memory_with_llm.py`](scripts/test_memory_with_llm.py:1), which use `MemoryManager` rather than the legacy façade.

- **Status**  
  Accepted.

---

## 3. Configuration Model for Local Ollama

- **Decision**  
  Base the demo’s configuration model for Ollama on [`config/local-llm.example.yaml`](config/local-llm.example.yaml:1), with inline defaults from [`python.function _default_config()`](src/neuroca/api/routes/llm.py:102) used as a fallback when no external YAML is present.

- **Rationale**  
  - Ensures consistency between CLI usage (documented in [`docs/guides/local-llm-quickstart.md`](docs/guides/local-llm-quickstart.md:21)), benchmarks, and the API layer.  
  - Provides a simple, documented path for users to customize `default_provider`, `default_model`, and `providers.ollama.base_url`, while preserving a working baseline requiring zero configuration for local demos.  
  - Avoids inventing a new, parallel configuration schema just for the chat harness.

- **Status**  
  Accepted. A shared loader function is planned but not yet implemented.

---

## 4. Keep HTTP Controllers Thin and Introduce an Application Service

- **Decision**  
  Keep FastAPI route handlers—including `/llm` and any future `/chat` endpoints—thin, delegating orchestration to an application-layer service (planned `ChatSessionService`) that composes `MemoryManager` and `LLMIntegrationManager`.

- **Rationale**  
  - Directly aligns with layering rules in [`ARCHITECTURE_RULES.md`](ARCHITECTURE_RULES.md), which forbid business logic in controllers.  
  - Enables testing of the chat logic independently of HTTP concerns, making it easier to exercise and validate the full cognitive pipeline in unit and integration tests.  
  - Allows multiple entrypoints (API, CLI, possibly notebooks) to reuse the same service abstraction.

- **Status**  
  Accepted.

---

## 5. Use Existing /llm Routes as a Baseline for the Chat Harness

- **Decision**  
  Treat the existing `/llm` routes in [`python.module neuroca.api.routes.llm`](src/neuroca/api/routes/llm.py:1)—namely [`python.function query_llm()`](src/neuroca/api/routes/llm.py:170) and [`python.function stream_llm()`](src/neuroca/api/routes/llm.py:321)—as the baseline HTTP surface for LLM interaction, and design the chat harness and UI to either build on or wrap these endpoints.

- **Rationale**  
  - `/llm/query` already exposes a JSON-based prompt interface with tunable `memory_context`, `health_aware`, and `goal_directed` flags.  
  - `/llm/stream` already implements an Ollama-first SSE streaming loop with a `meta` event that surfaces memory hits and previews via [`python.method LLMIntegrationManager._retrieve_relevant_memories()`](src/neuroca/integration/manager.py:417).  
  - Reusing these endpoints avoids duplicating configuration and streaming logic while still allowing a higher-level `/chat` abstraction to be layered on top if desired.

- **Status**  
  Accepted as a baseline. Exact reuse vs wrapping strategy remains open (see below).

---

## Rejected Options

### A. Direct Ollama Python Client or Raw HTTP Calls in New Code

- **Rejected Option**  
  Call the `ollama` Python package or Ollama’s HTTP endpoints directly from new route handlers or ad-hoc scripts for the demo, bypassing `LLMIntegrationManager` and `OllamaAdapter`.

- **Reason for Rejection**  
  - Would fragment provider logic and configuration across the codebase, violating the adapter-based integration approach.  
  - Increases risk of differing behavior between CLI, tests, and the demo harness.  
  - Conflicts with ADR-003-style guidance on centralizing provider-specific integration.

---

### B. Standalone Chat Harness Based Solely on CLI or Legacy Script

- **Rejected Option**  
  Build the Neuroca × Ollama chat demo entirely around a CLI entrypoint or the legacy helper script [`run_local_ollama.py`](run_local_ollama.py:1), without integrating into the existing API surface.

- **Reason for Rejection**  
  - Makes it harder to attach a web UI and to integrate with the existing FastAPI app (`neuroca.api.main`).  
  - Weakens the architectural story around the modular monolith; a dedicated chat service accessed via the same API layer is more in line with current patterns.  
  - Reduces reuse of the existing monitoring, health, and deployment machinery already wired into the API stack.

---

## Open Decisions

### 1. API Surface: Reuse /llm, Add /chat, or Hybrid

- **Open Question**  
  Should the memory-aware chat API:

  1. Reuse `/llm/query` and `/llm/stream` directly, possibly adding separate memory-inspection endpoints under `/llm/memory`,  
  2. Introduce a dedicated `/chat` router with endpoints like `/chat` and `/chat/memory/{session_id}`, or  
  3. Use a hybrid approach in which `/chat` wraps `/llm` calls and returns a richer envelope that includes chat reply, memory context, and stats?

- **Considerations**  
  - Reuse minimizes duplication and leverages existing implementations.  
  - A dedicated `/chat` router provides a clearer, demo-focused API contract.  
  - A hybrid approach may provide the best of both worlds: `/llm` stays as a low-level LLM API, while `/chat` becomes the opinionated, memory-aware interface.

- **Current Leaning**  
  Hybrid, but uncommitted. This must be explicitly decided at the start of the implementation phase.

---

### 2. Depth of Memory Integration in the First Iteration

- **Open Question**  
  For the initial demo, should the harness:

  - Rely primarily on [`python.method LLMIntegrationManager._retrieve_relevant_memories()`](src/neuroca/integration/manager.py:417) and the existing templating path for memory integration, or  
  - Immediately integrate the more advanced `MemoryManager` context-update and prompt-context APIs (as used in `scripts/test_memory_with_llm.py`) to better surface STM/MTM/LTM dynamics?

- **Considerations**  
  - The `_retrieve_relevant_memories` path is already wired into the manager and has tests.  
  - The more advanced path will better demonstrate consolidation and decay but requires additional design and wiring.

- **Current Leaning**  
  Start with the existing `_retrieve_relevant_memories` integration to get a stable demo running quickly, then iterate toward deeper memory behaviors once the basic harness is validated.

---

### 3. Session Scoping Between HTTP Layer and Memory System

- **Open Question**  
  How should `session_id` be propagated and used across:

  - The HTTP layer (`SESSIONS` map in `src/neuroca/api/routes/llm.py`),  
  - The in-memory transcript used for prompt composition, and  
  - The `MemoryManager` storage and retrieval layer (tags, metadata, or named contexts)?

- **Considerations**  
  - Consistent scoping will make it easier to build `/chat/memory/{session_id}`-style endpoints and tests.  
  - The solution must be compatible with the existing memory tests and any existing use of tags/metadata in `MemoryManager`.

- **Current Leaning**  
  Use a shared `session_id` field in memory metadata and unify HTTP-level session IDs with memory-level tags, but details remain to be designed.

---

These decisions and open questions are intended to prevent regression into rejected paths and to give future implementers a clear, standards-aligned frame for moving into the coding phase of the Neuroca × Ollama Local Memory Chat demo.