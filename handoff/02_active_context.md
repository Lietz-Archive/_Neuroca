# Active Context and Session Snapshot

## 0) Inputs (Session Fill Sheet)

- **Current Session Scope:** Architecture  
- **Primary Domain:** Software Eng  
- **Session Duration/Depth:** Deep Dive  
- **Critical Entities:** Neuroca × Ollama Local Memory Chat, LLMIntegrationManager, OllamaAdapter, MemoryManager, /llm FastAPI router  
- **Urgency Level:** Medium  
- **Next Action Owner:** AI (future Code-mode implementer)

## 1) Current Focus

The current focus is designing a minimal but robust architecture for a memory-aware chat harness that:

1. Uses the existing LLM integration stack (`LLMIntegrationManager` plus `OllamaAdapter`) as the sole access path to Ollama.
2. Integrates Neuroca’s multi-tier memory system (`MemoryManager` and tiers) so that each chat turn:
   - Stores user input and assistant replies into STM/MTM/LTM with appropriate metadata (including session identifiers).
   - Retrieves relevant memories to enrich prompts.
   - Surfaces the subset of memory that influenced the response back to the client in a compact, inspectable form.
3. Builds on the existing `/llm` routes in `src/neuroca/api/routes/llm.py` or a thin new `/chat` router, while keeping HTTP handlers thin and delegating orchestration to an application-level service (planned `ChatSessionService`).

## 2) Hot Paths

### 2.1 Configuration Path for Local Ollama

- Canonical config shape is defined in `config/local-llm.example.yaml`:
  - `default_provider: ollama`
  - `default_model: gemma3:4b`
  - `providers.ollama.base_url: http://localhost:11434`
  - Timeouts, retries, and generation defaults.
- The `/llm` FastAPI routes use `_default_config` in `src/neuroca/api/routes/llm.py` to create an inline config if no external YAML is present.
- A shared config loader is planned so both CLI and API flows can reuse the same configuration file when available, falling back to the inline default otherwise.

### 2.2 Memory Integration Path

- `LLMIntegrationManager` already integrates with memory through:
  - `memory_manager` constructor parameter.
  - `_enhance_prompt` calling `_retrieve_relevant_memories` when `memory_context=True`.
- `_retrieve_relevant_memories` currently:
  - Calls `memory_manager.retrieve` (per tier) and normalizes items into `{content, source, relevance}`.
  - Sorts by relevance and returns the list to `_enhance_prompt`.
- For a richer demo that mirrors the design in `scripts/test_memory_with_llm.py`, the planned `ChatSessionService` may:
  - Store user messages and assistant replies with structured metadata (`session_id`, timestamps, roles).
  - Call higher-level `MemoryManager` APIs (e.g., update-context and prompt-context utilities) before invoking LLMIntegrationManager.

### 2.3 HTTP API Surface

- Existing LLM endpoints in `src/neuroca/api/routes/llm.py`:
  - `POST /llm/query` – JSON-based single-shot query with optional memory, health, and goals.
  - `GET /llm/stream` – SSE-based streaming endpoint with:
    - Initial `meta` event containing memory hits and previews.
    - `token` events for streamed content.
    - `end` event with elapsed time.
- The Neuroca × Ollama demo will either:
  - Reuse and extend these endpoints directly, or
  - Add a new `/chat` router that wraps them and exposes a more chat-oriented envelope including memory context and stats.

## 3) Immediate Blockers and Open Questions

### 3.1 API Surface Choice (Open)

- **Question:** For the demo, should we:
  - Reuse `/llm/query` and `/llm/stream` as-is, adding only client-side logic and optional supplementary endpoints, or
  - Introduce a dedicated `/chat` router, or
  - Implement a hybrid approach where `/chat` wraps `/llm` with a richer response envelope?

- **Impact:** This decision shapes:
  - Route structure and DTO design.
  - Client contracts (what URLs the UI calls and what JSON it expects).
  - How strongly the demo is coupled to the existing `/llm` interface versus a more explicit chat abstraction.

### 3.2 Depth of Memory Integration (Open)

- **Current State:** Memory integration inside `LLMIntegrationManager` is based on `_retrieve_relevant_memories` plus templating.
- **Question:** For the first demo, is it sufficient to:
  - Use `_retrieve_relevant_memories` for prompt enrichment and memory previews, or
  - Should we immediately integrate with more advanced `MemoryManager` APIs (e.g., a dedicated prompt-context mechanism that explicitly builds working memory from STM/MTM/LTM each turn)?

- **Risk:** Overcomplicating the initial harness may delay a working demo; under-integrating may undersell the memory system’s capabilities.

### 3.3 Session Scoping Strategy (Open)

- The `/llm` routes already track session-local transcript state via the `SESSIONS` dictionary keyed by `session_id`.
- The memory system needs a consistent way to:
  - Tag stored items with `session_id` (and possibly user identity).
  - Query or filter memories per session when building context.
- The alignment between:
  - HTTP-level `session_id`,
  - In-memory `SESSIONS` transcript,
  - MemoryManager’s internal scoping (tags, metadata, or namespaces)
  remains to be specified.

### 3.4 UI Contract Level of Detail (Open)

- The exact JSON shape for memory data returned to the UI has not yet been finalized.
- Design needs to decide:
  - Whether `/chat` (or `/llm/query`) should include a `memory_context` field alongside `content`, containing a list of `{tier, relevance, content, source}`.
  - How a `/chat/memory` or `/llm/memory` endpoint should summarize:
    - Recent working-memory items.
    - Tier counts and key metrics.
    - Possibly last maintenance or consolidation status.

## 4) Summary for Next Agent

- The architecture is **anchored** on:
  - `LLMIntegrationManager` and `OllamaAdapter` for all LLM calls.
  - `MemoryManager` for all memory-tier operations.
- The system already has:
  - A local-LLM configuration shape (`config/local-llm.example.yaml`).
  - FastAPI LLM endpoints (`/llm/query` and `/llm/stream`).
- The key **next decisions** are:
  1. Choosing the API exposure pattern (reuse `/llm` vs add `/chat` vs hybrid).
  2. Determining how deep the first iteration of memory integration should go beyond `_retrieve_relevant_memories`.
  3. Finalizing the response and snapshot contracts that the UI will consume for rendering the memory panel.

Once those decisions are made, implementation should start with a `ChatSessionService` abstraction and a minimal but concrete HTTP and UI contract.