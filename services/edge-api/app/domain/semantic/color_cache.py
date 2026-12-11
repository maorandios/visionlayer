"""Bounded cache for controlled color-prompt text embeddings."""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Any

import numpy as np

from app.domain.semantic import SEMANTIC_MODEL_ID, SEMANTIC_MODEL_REVISION

COLOR_PROMPT_TEMPLATE_VERSION = "color-prompt-v1"
_MAX_ENTRIES = 256
_lock = threading.Lock()
# key -> float32 vector
_cache: OrderedDict[tuple[Any, ...], np.ndarray] = OrderedDict()


def _key(
    *,
    model_id: str,
    model_revision: str,
    template_version: str,
    object_class: str,
    prompt: str,
    dim: int,
) -> tuple[Any, ...]:
    return (
        model_id,
        model_revision,
        template_version,
        object_class,
        prompt,
        int(dim),
        "l2",
    )


def clear_color_prompt_cache() -> None:
    with _lock:
        _cache.clear()


def cache_stats() -> dict[str, int]:
    with _lock:
        return {"size": len(_cache), "max_entries": _MAX_ENTRIES}


def get_cached_prompt_vectors(
    *,
    model_id: str,
    model_revision: str,
    object_class: str,
    prompts: dict[str, str],
    dim: int,
) -> dict[str, np.ndarray] | None:
    """Return all prompt vectors if every key is cached; else None."""
    with _lock:
        out: dict[str, np.ndarray] = {}
        for color, text in prompts.items():
            k = _key(
                model_id=model_id,
                model_revision=model_revision,
                template_version=COLOR_PROMPT_TEMPLATE_VERSION,
                object_class=object_class,
                prompt=text,
                dim=dim,
            )
            if k not in _cache:
                return None
            _cache.move_to_end(k)
            out[color] = _cache[k]
        return out


def put_prompt_vectors(
    *,
    model_id: str,
    model_revision: str,
    object_class: str,
    prompts: dict[str, str],
    vectors: np.ndarray,
) -> None:
    keys = list(prompts.keys())
    if len(keys) != int(vectors.shape[0]):
        return
    with _lock:
        for i, color in enumerate(keys):
            text = prompts[color]
            k = _key(
                model_id=model_id,
                model_revision=model_revision,
                template_version=COLOR_PROMPT_TEMPLATE_VERSION,
                object_class=object_class,
                prompt=text,
                dim=int(vectors.shape[1]),
            )
            _cache[k] = np.asarray(vectors[i], dtype=np.float32).reshape(-1)
            _cache.move_to_end(k)
            while len(_cache) > _MAX_ENTRIES:
                _cache.popitem(last=False)


def resolve_model_meta(provider: Any) -> tuple[str, str, int]:
    info = {}
    if hasattr(provider, "device_info"):
        try:
            info = provider.device_info() or {}
        except Exception:
            info = {}
    model_id = str(info.get("model_id") or getattr(provider, "model_id", None) or SEMANTIC_MODEL_ID)
    revision = str(
        info.get("model_revision")
        or getattr(provider, "model_revision", None)
        or SEMANTIC_MODEL_REVISION
    )
    dim = int(info.get("dim") or getattr(provider, "dim", 768) or 768)
    return model_id, revision, dim
