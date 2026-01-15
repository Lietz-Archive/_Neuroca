# Liminal Space – Assumptions, Intuition, and Tone

## 1. Implicit Assumptions

- **[Assumption] Architecture over speed.**  
  The user prefers adherence to the repository’s architecture standards (`AGENTS.md`, `ARCHITECTURE_RULES.md`) over rapid, ad-hoc experimentation. This steered the session toward reusing `LLMIntegrationManager`, `OllamaAdapter`, and `MemoryManager` rather than introducing new, parallel integration code.

- **[Assumption] Ollama as primary demo backend.**  
  While the integration stack supports multiple providers (OpenAI, Anthropic, Vertex, etc.), the demo’s primary target is a local Ollama daemon and a model like `gemma3:4b`. The design favors configurations and defaults that make this path trivial (`default_provider: ollama`, `default_model: gemma3:4b`).

- **[Assumption] API-centric demo.**  
  The demo is expected to run through the existing FastAPI application (`neuroca.api.main`) rather than a standalone script or CLI-only flow. This is inferred from the project’s deployment docs and the presence of `src/neuroca/api/routes/llm.py` as an Ollama-first HTTP surface.

- **[Assumption] Single source of truth for providers.**  
  Provider-specific behaviors and HTTP protocols should live only in the adapter layer (`OllamaAdapter` and peers). New features must not re-encode these behaviors at the API or script level.

- **[Assumption] Session identity is stable and UI-controlled.**  
  Future work can rely on the UI to generate or propagate a `session_id` so that API controllers and the memory layer can use it consistently for scoping.

## 2. Intuitive Leaps and Design Moves

- **Creating ChatSessionService as an application-layer abstraction.**  
  The choice to introduce a `ChatSessionService` that composes `LLMIntegrationManager` and `MemoryManager` was not mandated by the existing code but emerged from observing repeated patterns:
  - `/llm` routes doing inline wiring of managers and then making a single call to `LLMIntegrationManager.query`.  
  - `scripts/test_memory_with_llm.py` acting as a higher-level orchestration of memory and LLM behavior.  
  The service is a natural convergence of these patterns into a testable, reusable unit.

- **Treating config/local-llm.example.yaml as canonical for the demo.**  
  The repository already uses `config/local-llm.example.yaml` to define a local-LLM profile. The session inferred that this file should be used as the canonical configuration shape for the demo as well, rather than introducing a chat-specific config. This reduces cognitive load and keeps all “local LLM” concerns in one place.

- **Using /llm as a baseline instead of inventing /chat in isolation.**  
  The existing `/llm/query` and `/llm/stream` endpoints already satisfy most of the functional requirements:
  - They talk to Ollama via `LLMIntegrationManager`.  
  - They can be toggled to include memory context.  
  - Streaming is already implemented with meta events for memory.  
  From this, the session inferred that the correct approach is to extend or wrap these routes, rather than build an entirely separate `/chat` implementation that re-implements the same concepts.

## 3. Tonal Mapping of the Session

- **Tone:** Analytical, architectural, and standards-driven.  
  The session was not concerned with rapid prototyping or empirical testing. It aimed for:
  - Conceptual clarity.  
  - Alignment with existing ADRs and docs.  
  - Minimizing long-term architectural debt.

- **Emotion/Frustration:** Low.  
  There were no strong error conditions or conflicting docs encountered. The main sources of uncertainty are legitimate design choices, not confusion or broken code, which kept the frustration level effectively near zero.

- **Intent:**  
  The underlying aim was to leave behind a high-fidelity mental model that a future agent can act on without re-deriving all of the context. This drove the emphasis on a structured handoff package and the explicit callout of open decisions.

## 4. The Unsaid but Guiding Direction

- **Demo as reference architecture.**  
  The demo is implicitly expected to serve as a reference for how to correctly plug a new chat-like application into Neuroca’s memory and LLM infrastructure. This is why the approach focuses on:
  - Respecting the memory tiers and their APIs.  
  - Going through `LLMIntegrationManager` rather than bypassing it.  
  - Keeping controllers thin and introducing a service abstraction.

- **Experience over exhaustiveness.**  
  The primary experiential goal is for a user to *feel* Neuroca’s memory—by seeing which memories are retrieved and how they change across turns—rather than exposing every internal mechanism or metric. This is driving the emergent shape of the UI:
  - A clean chat transcript pane.  
  - A compact memory panel showing tier source, relevance, and snippet of content.  
  - Simple stats rather than exhaustive, low-level debug information.

- **Incremental integration depth.**  
  There is an implicit strategy to start with the simpler `_retrieve_relevant_memories` integration path for a working prototype and then deepen the memory behavior (e.g., using prompt-context APIs, fast tiers) as a second stage. This balances demonstrability and fidelity without stalling on over-design.

These liminal insights are not encoded directly in the implementation yet, but they explain why certain design paths were favored and should inform future trade-offs.