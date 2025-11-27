"""Integration tests for memory search/count/stats FastAPI endpoints (v1).

The tests construct a minimal FastAPI app, register Neuroca routers lazily via
register_routes(app), and override authentication + service dependencies so calls
do not require an actual database or vector backend.
"""

from fastapi import FastAPI
from fastapi.testclient import TestClient

# Lazy router registration and DI dependency identifiers
from neuroca.api.routes import register_routes
from neuroca.api.routes.memory_v1 import authenticate_request, get_memory_service


class DummyUser:
    """Minimal user model for dependency override."""

    def __init__(self, user_id: str = "user-1", is_admin: bool = False):
        self.id = user_id
        self.is_admin = is_admin
        self.roles: list[str] = []


class DummyMemoryManager:
    """Stub memory manager exposing the subset used by the endpoints."""

    async def search_memories(
        self,
        *,
        query: str | None,
        embedding=None,
        tags: list[str] | None = None,
        metadata_filters: dict | None = None,
        limit: int | None = None,
        min_relevance: float | None = None,
        tiers: list[str] | None = None,
        scope: dict | None = None,
    ) -> list[dict]:
        # Return five synthetic memory items with STM tier
        return [
            {
                "id": f"m-{i}",
                "text": f"memory {i}",
                "metadata": {"tier": "stm", "user_id": "user-1"},
            }
            for i in range(5)
        ]


class DummyService:
    """Stub service with minimal surface used by the endpoints."""

    def __init__(self) -> None:
        self.memory_manager = DummyMemoryManager()

    async def _ensure_initialized(self) -> None:  # no-op
        return None

    def _build_scope(self, *, user: DummyUser, roles: list[str], allow_admin: bool) -> dict:
        # Provide a trivial scope shape
        return {"user_id": getattr(user, "id", None), "admin": allow_admin}

    async def get_memory_stats(self, *, user_id: str | None = None) -> dict:
        return {"total": 5, "by_tier": {"stm": 5}}


def make_app() -> FastAPI:
    app = FastAPI()
    register_routes(app)

    # Override security and service dependencies used in memory v1/search routes
    app.dependency_overrides[authenticate_request] = lambda: DummyUser()

    async def _svc_override() -> DummyService:
        return DummyService()

    app.dependency_overrides[get_memory_service] = _svc_override
    return app


def test_search_count_stats_endpoints_behave_with_overrides() -> None:
    app = make_app()
    client = TestClient(app)

    payload = {
        "query": "test",
        "limit": 2,
        "offset": 1,
        "tags": ["x"],
    }

    # Search: expect 2 items (window of 5 with offset=1, limit=2), total_count=5
    r = client.post("/api/v1/memory/search", json=payload)
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, dict)
    assert body.get("total_count") == 5
    assert isinstance(body.get("results"), list) and len(body["results"]) == 2
    assert "memory" in body["results"][0]
    assert body["results"][0].get("tier") in {"stm", "mtm", "ltm"}

    # Count should match total_count observed in search
    r2 = client.post("/api/v1/memory/count", json=payload)
    assert r2.status_code == 200, r2.text
    assert r2.json() == 5

    # Stats should provide a dict with tier breakdown
    r3 = client.get("/api/v1/memory/stats")
    assert r3.status_code == 200, r3.text
    stats = r3.json()
    assert isinstance(stats, dict)
    assert stats.get("total") == 5
    assert isinstance(stats.get("by_tier"), dict) and stats["by_tier"].get("stm") == 5


def test_routes_are_registered_under_api_prefix() -> None:
    app = make_app()
    client = TestClient(app)

    # Smoke: documentation should be available and include the memory paths
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    spec = openapi.json()
    paths = set(spec.get("paths", {}).keys())
    assert "/api/v1/memory/search" in paths
    assert "/api/v1/memory/count" in paths
    assert "/api/v1/memory/stats" in paths