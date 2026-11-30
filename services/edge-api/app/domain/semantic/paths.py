"""Filesystem layout for semantic indexes and thumbnails."""

from __future__ import annotations

from pathlib import Path

from app.core.config import get_settings


def semantic_root() -> Path:
    settings = get_settings()
    raw = getattr(settings, "semantic_data_dir", None) or "./data/semantic"
    root = Path(str(raw))
    if root.is_absolute():
        root.mkdir(parents=True, exist_ok=True)
        return root
    repo = Path(__file__).resolve().parents[4]
    candidate = repo / "data" / "semantic"
    if (repo / "data").is_dir():
        candidate.mkdir(parents=True, exist_ok=True)
        return candidate
    resolved = (Path.cwd() / root).resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def qdrant_path() -> Path:
    p = semantic_root() / "qdrant"
    p.mkdir(parents=True, exist_ok=True)
    return p


def thumbnails_dir(asset_id: str) -> Path:
    p = semantic_root() / "thumbnails" / asset_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def object_thumbnails_dir(asset_id: str) -> Path:
    p = semantic_root() / "object-thumbnails" / asset_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def model_cache_dir() -> Path:
    p = semantic_root() / "models"
    p.mkdir(parents=True, exist_ok=True)
    return p
