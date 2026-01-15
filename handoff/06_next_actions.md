# Next Actions – Priority and Action Matrix

## 1) Action Matrix

| Priority | Task                                                                 | Owner                     | Difficulty (1–5) | Confidence in Approach (%) |
|----------|----------------------------------------------------------------------|---------------------------|------------------|----------------------------|
| P1       | Finalize chat API surface choice (/llm reuse vs /chat vs hybrid)    | Architect                 | 2                | 80                         |
| P1       | Define ChatSessionService interface and DTOs                         | Architect → Code          | 3                | 85                         |
| P1       | Implement shared local-LLM config loader reusing config/local-llm.example.yaml shape | Code          | 2                | 90                         |
| P2       | Implement ChatSessionService using MemoryManager and LLMIntegrationManager | Code               | 3                | 80                         |
| P2       | Add chat endpoints (e.g., /chat and optional /chat/memory) with thin handlers | Code             | 3                | 85                         |
| P2       | Design and implement minimal chat UI (chat pane + memory panel)     | Code (frontend-light)     | 3                | 75                         |
| P3       | Enhance memory integration to use advanced MemoryManager prompt-context APIs where appropriate | Code | 4 | 70 |
| P3       | Add logging and basic metrics for memory usage and tier behavior    | Code                      | 3                | 80                         |
| P3       | Write tests for ChatSessionService, config loader, and HTTP endpoints | Code + Test             | 3                | 85                         |
| P3       | Author docs/NEUROCA_OLLAMA_CHAT_SETUP.md with end-to-end instructions | Architect → Docs        | 2                | 95                         |
| P4       | Add scripts to start API and open UI (run_neuroca_chat_api, run_neuroca_chat_demo) | Code          | 2                | 90                         |
| P4       | Add optional scripts or tests to demonstrate consolidation and decay behavior explicitly | Code + Test | 4 | 70 |

### Notes on Tasks

- **Finalize chat API surface choice (P1).**  
  Decide explicitly whether the demo exposes:
  - Only /llm endpoints,  
  - A dedicated /chat router, or  
  - A hybrid, where /chat wraps /llm.  
  This decision should be recorded in the decision log and used to drive DTO and UI contract design.

- **Define ChatSessionService (P1).**  
  Specify a clear, small interface for the planned service, for example:
  - `process_turn(session_id: str, user_message: str) -> ChatTurnResult`  
  - `get_memory_snapshot(session_id: str) -> MemorySnapshot`  
  Along with the data fields in `ChatTurnResult` and `MemorySnapshot` that the UI will depend on (reply text, memory context list, tier stats, etc.).

- **Shared local-LLM config loader (P1).**  
  Implement a helper that:
  - Attempts to read a local-LLM YAML file (e.g., config/local-llm.yaml).  
  - Falls back to the inline defaults currently encoded in the /llm router if the file is missing.  
  - Returns a dict suitable for passing directly to LLMIntegrationManager.

- **Implement ChatSessionService (P2).**  
  Use:
  - MemoryManager to store user and assistant messages (tagged with session_id).  
  - LLMIntegrationManager to generate responses with `memory_context=True`.  
  - A consistent mapping from session_id to memory metadata.

- **Chat endpoints (P2).**  
  Introduce thin HTTP handlers that:
  - Parse incoming JSON into request DTOs.  
  - Call ChatSessionService.  
  - Return replies and memory context in a stable, documented shape.

- **Minimal chat UI (P2).**  
  Create a single-page HTML/JS client that:
  - Sends messages to the chosen endpoint (/chat or /llm/query).  
  - Consumes either JSON responses or SSE streams.  
  - Renders both the chat transcript and a memory panel (showing a list of memory context items and basic tier stats).

- **Deeper memory integration (P3).**  
  Once the basic demo is stable, extend integration to:
  - Use richer MemoryManager context-update and prompt-context APIs.  
  - Optionally enable “fast tiers” for demos that reveal consolidation and decay within a short test session.

- **Observability and tests (P3).**  
  Add:
  - Logs at the service level to trace which tiers contributed to a reply.  
  - Tests that verify:
    - Messages are stored with correct metadata.  
    - Memory context items are included in responses.  
    - Session scoping behaves as designed.

- **Docs and scripts (P3/P4).**  
  Produce:
  - A complete setup and run guide in docs/NEUROCA_OLLAMA_CHAT_SETUP.md.  
  - Simple scripts (PowerShell or shell) to start the API and optionally open the demo UI in a browser.

## 2) Quality Gate Self-Assessment

On a 0–5 scale:

1. **Resumability:** 5  
   - A future agent can scan this matrix and immediately see which tasks are foundational (P1), which produce the first working demo (P2), and which are refinements (P3/P4).

2. **Ambiguity Reduction:** 4  
   - Tasks are concrete and bounded.  
   - The main remaining ambiguity is the still-open API surface choice, which is explicitly captured as the top P1 item.

3. **Context Density:** 4  
   - The table provides a compact view; the subsequent bullet notes encode only the essential elaboration needed to act without re-reading the full narrative.

4. **Liminal Capture:** 4  
   - The incremental strategy (baseline integration first, deeper memory use later) is implicitly encoded in the priority ordering and task descriptions.

## 3) Top Risk

**Top Risk:**  
The exact HTTP API surface for the demo (reuse /llm, add /chat, or hybrid) has not yet been finalized. This affects route structure, DTO design, and the chat UI’s expectations. If future work proceeds without an explicit decision, multiple incompatible implementations could emerge.

**Mitigation:**  
Treat the “Finalize chat API surface choice” task as a strict prerequisite for any implementation of ChatSessionService, chat endpoints, or UI. Update the decision log as soon as a choice is made.