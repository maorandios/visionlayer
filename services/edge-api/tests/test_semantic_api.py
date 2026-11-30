"""API-level semantic search tests (mock embeddings in VL_ENV=test)."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.fixture(autouse=True)
def _semantic_flags(monkeypatch, tmp_path):
    monkeypatch.setenv("FEATURE_SEMANTIC_SEARCH", "true")
    monkeypatch.setenv("VL_SEMANTIC_USE_MOCK", "true")
    monkeypatch.setenv("VL_SEMANTIC_DATA_DIR", str(tmp_path / "semantic"))
    from app.core.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_semantic_status_and_search_empty(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    st = await client.get("/api/v1/semantic/status", headers=auth_headers)
    assert st.status_code == 200
    body = st.json()
    assert body["feature_enabled"] is True
    assert "index_config_version" in body

    indexes = await client.get("/api/v1/semantic/indexes", headers=auth_headers)
    assert indexes.status_code == 200

    search = await client.post(
        "/api/v1/semantic/search",
        headers=auth_headers,
        json={"query": "white car", "limit": 10},
    )
    assert search.status_code == 200
    assert search.json()["results"] == []


@pytest.mark.asyncio
async def test_semantic_query_validation(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    bad = await client.post(
        "/api/v1/semantic/search",
        headers=auth_headers,
        json={"query": "x"},
    )
    assert bad.status_code in {400, 422}
