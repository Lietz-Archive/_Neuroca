# Environment Specification and Assumptions – Neuroca × Ollama Local Memory Chat

## 1) Repository and Key Paths

- **Repository root:** `c:/git/_Neuroca`
- **Primary code and docs referenced in this session:**
  - Top-level metadata and standards:
    - [`README.md`](README.md)
    - [`TABLE_OF_CONTENTS.md`](TABLE_OF_CONTENTS.md:1)
    - [`AGENTS.md`](AGENTS.md)
    - [`ARCHITECTURE_RULES.md`](ARCHITECTURE_RULES.md)
  - Local LLM configuration and guides:
    - [`docs/guides/local-llm-quickstart.md`](docs/guides/local-llm-quickstart.md:1)
    - [`config/local-llm.example.yaml`](config/local-llm.example.yaml:1)
  - LLM integration stack:
    - Manager: [`python.class LLMIntegrationManager()`](src/neuroca/integration/manager.py:41)
    - Ollama adapter: [`python.class OllamaAdapter()`](src/neuroca/integration/adapters/ollama.py:62)
  - API surface:
    - LLM routes: [`src/neuroca/api/routes/llm.py`](src/neuroca/api/routes/llm.py:1)
  - Memory system:
    - Overview: [`src/neuroca/memory/README.md`](src/neuroca/memory/README.md:1)
    - Core package: [`python.module neuroca.memory`](src/neuroca/memory/__init__.py:1) and submodules (`tiers`, `manager`, `models`, etc.)
    - Example clients: [`sandbox/working_nca_client.py`](sandbox/working_nca_client.py:1), [`scripts/test_memory_with_llm.py`](scripts/test_memory_with_llm.py:1)
  - Progress and handoff:
    - Progress log: [`docs/progress/NEUROCA_OLLAMA_CHAT_PROGRESS.md`](docs/progress/NEUROCA_OLLAMA_CHAT_PROGRESS.md:1)
    - Handoff artifacts: `handoff/*.md`, `handoff/*.json`, `handoff/*.mmd`

## 2) Runtime Environment Assumptions

- **Operating system:**
  - Host: Windows 11 (per environment details).
  - Project guidance: Linux or macOS are recommended; Windows WSL2 is supported.

- **Python version:**
  - Recommended versions: Python 3.10 or 3.11.
  - Restriction: PyTorch (and some dependencies) do not support 3.12 in this repository context, so 3.12 should be avoided.

- **Virtual environment:**
  - Assumed usage of a dedicated venv using either:
    - `python -m venv .venv` + `pip install -e .`, or
    - Poetry-managed environment (`poetry env use 3.10/3.11` + `poetry install --with dev,test`).
  - The handoff assumes that `neuroca-api` or `uvicorn neuroca.api.main:app` can be run in such an environment.

## 3) External Services and Dependencies

### 3.1 Ollama

- **Requirement:**  
  Ollama must be installed and running as a local daemon.

- **Default base URL:**  
  - `http://127.0.0.1:11434` (equivalent to `http://localhost:11434`).

- **Example model:**
  - `gemma3:4b` (pulled via `ollama pull gemma3:4b`).

- **Authentication:**  
  The native Ollama API does not require an API key; the integration uses unauthenticated HTTP requests to the local daemon.

### 3.2 Neuroca Configuration for Local LLMs

- **YAML example:**
  - [`config/local-llm.example.yaml`](config/local-llm.example.yaml:1) contains:
    - `default_provider: ollama`
    - `default_model: gemma3:4b`
    - `providers.ollama.base_url: http://localhost:11434`
    - Timeouts, retries, and optional generation defaults (`temperature`, `max_tokens`, `top_p`, etc.).
  - For the demo, a user is expected to copy this to a runtime config file (e.g., `config/local-llm.yaml`) and adjust as needed.

- **Inline default config:**
  - The LLM API router defines [`python.function _default_config()`](src/neuroca/api/routes/llm.py:102), which constructs a minimal in-process config pointing at `http://127.0.0.1:11434` with `ollama` as the provider and `gemma3:4b` as the model.
  - This ensures `/llm/query` and `/llm/stream` work without external YAML for simple runs.

### 3.3 Database, Redis, Vector Stores

- While the repository supports multiple backends (Postgres, Redis, Milvus, SQLite, etc.), the current planning session assumes:
  - The memory system can run in an in-memory or lightweight persistent configuration for the demo.
  - Full external DB/Redis/vector-store setup is not strictly required for a first local chat harness, unless a specific memory backend configuration is chosen.

- Standard `.env` entries (for broader Neuroca usage) include:
  - `SECRET_KEY`
  - `DATABASE_URL`
  - `REDIS_URL`
  - Optional Milvus host/port

These were not modified or deeply leveraged during this session.

## 4) Architectural and Coding Standards

- **Architecture rules (`ARCHITECTURE_RULES.md`):**
  - Clean architecture with strict layering (presentation → application/services → domain/memory/LLM ports → infrastructure/adapters).
  - No source file may exceed 500 lines of code.
  - At most one class per file.
  - Prefer fewer than ~10 code files per folder, with sub-packages introduced as needed for organization.
  - Controllers/handlers must be thin; business logic must live in services or other application-layer components.
  - Dependencies must flow inward (outer layers depend on inner abstractions; inner layers do not depend on outer layers).

- **Agent standards (`AGENTS.md`):**
  - Comprehensive docstrings are mandatory for modules, classes, and public functions.
  - Strong emphasis on unit testing (with a 95%+ coverage goal at the project level).
  - Prohibition on “shims” for deprecated patterns; refactors must be complete, not partial.
  - Enforcement of safe subprocess patterns and clear error handling.

These standards heavily influenced the decision to introduce a `ChatSessionService` and to avoid embedding LLM or memory logic in route handlers.

## 5) Integration Stacks and Their Roles

### 5.1 LLM Integration Stack

- **Manager:**
  - [`python.class LLMIntegrationManager()`](src/neuroca/integration/manager.py:41) is the central abstraction for LLM interactions.
  - Responsibilities:
    - Provider selection and fallback.
    - Prompt enhancement via `_enhance_prompt`, using memory, health, and goals if managers are present.
    - Dispatch to provider adapters via `execute(request: LLMRequest)` or fallback `generate(...)`.

- **Ollama adapter:**
  - [`python.class OllamaAdapter()`](src/neuroca/integration/adapters/ollama.py:62) implements:
    - Text generation via `/api/generate`.
    - Embeddings via `/api/embeddings`.
    - Asynchronous HTTP using `aiohttp` and configurable timeouts/retries.

- **Canonical models:**
  - `LLMRequest`, `LLMResponse`, and `ResponseType` (referenced in [`docs/guides/local-llm-quickstart.md`](docs/guides/local-llm-quickstart.md:18)) standardize how prompts, responses, and metadata are represented.

### 5.2 Memory System

- **Entry point:**
  - `MemoryManager` (defined in the memory package; referenced heavily in `scripts/test_memory_with_llm.py` and sandbox clients).
  - Responsibilities:
    - Orchestrate STM, MTM, and LTM tiers.
    - Provide APIs for storing, retrieving, searching, and maintaining memory.
    - Support higher-level operations like context updates and prompt-context construction.

- **Legacy façade:**
  - `MemorySystem` in [`python.module neuroca.memory`](src/neuroca/memory/__init__.py:1) exists but is considered legacy for new work; current design favors direct use of `MemoryManager`.

## 6) Demo-Specific Expectations

- **Neuroca API:**
  - The demo is expected to run on the existing FastAPI app:
    - Entry: `neuroca.api.main:app`.
    - HTTP LLM endpoints: `/llm/query`, `/llm/stream` as defined in [`src/neuroca/api/routes/llm.py`](src/neuroca/api/routes/llm.py:1).

- **Chat harness:**
  - A new application-layer service (ChatSessionService) will be introduced to:
    - Mediate between HTTP handlers and the `MemoryManager`/`LLMIntegrationManager`.
    - Provide a stable API for chat-specific logic and testing.

- **UI:**
  - A minimal static web UI (likely served from the same API or via a simple static file) will:
    - Use the decided chat/LLM endpoints for communication.
    - Render both a chat transcript and a memory panel with basic tier and context information.

## 7) Out-of-Scope / Non-Goals for This Session

- No concrete code changes to the Neuroca core, integration, or API modules were made; all work in this session was planning and documentation.
- Full deployment automation (Docker, Compose, CI/CD) for the demo was not addressed; they remain governed by existing project docs under `docs/operations`.
- No assumptions were made about Codacy tooling, GitHub project integration, or production-grade metrics beyond honoring the existing standards where relevant.

This environment spec is intended as a quick reference for a future implementer so they can reconstruct the assumed runtime and architectural context without scanning the entire repository or earlier conversation logs.