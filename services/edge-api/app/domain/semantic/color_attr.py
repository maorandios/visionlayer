"""Vehicle color attribute matching — HSV evidence + optional semantic prompts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np

from app.domain.semantic.query_parser import SUPPORTED_COLORS, VEHICLE_CLASSES

# Hue ranges in OpenCV HSV (H: 0..179)
_HUE_RANGES: dict[str, list[tuple[int, int]]] = {
    "red": [(0, 10), (170, 179)],
    "orange": [(11, 22)],
    "yellow": [(23, 35)],
    "green": [(36, 85)],
    "blue": [(86, 130)],
    "brown": [(10, 20)],  # low-S brown handled separately
}


@dataclass(slots=True)
class ColorDecision:
    requested: str | None
    predicted: str | None
    hsv_scores: dict[str, float]
    semantic_scores: dict[str, float]
    combined_score: float
    accepted: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "requested": self.requested,
            "predicted": self.predicted,
            "hsv_scores": self.hsv_scores,
            "semantic_scores": self.semantic_scores,
            "combined_score": round(self.combined_score, 4),
            "accepted": self.accepted,
            "reason": self.reason,
        }


def _center_mask(h: int, w: int) -> np.ndarray:
    """Prefer object body; exclude outer 15% (tires/background) and bottom 20% (road)."""
    mask = np.zeros((h, w), dtype=np.uint8)
    y0, y1 = int(h * 0.12), int(h * 0.78)
    x0, x1 = int(w * 0.12), int(w * 0.88)
    mask[y0:y1, x0:x1] = 1
    return mask


def analyze_crop_color_hsv(image_bgr: np.ndarray) -> dict[str, float]:
    """Return soft scores per supported color from masked HSV distribution."""
    import cv2

    scores = {c: 0.0 for c in SUPPORTED_COLORS}
    if image_bgr is None or image_bgr.size == 0:
        return scores
    h, w = image_bgr.shape[:2]
    if h < 8 or w < 8:
        return scores
    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)
    mask = _center_mask(h, w)
    pixels = hsv[mask == 1]
    if pixels.size == 0:
        return scores
    H = pixels[:, 0].astype(np.int32)
    S = pixels[:, 1].astype(np.float32)
    V = pixels[:, 2].astype(np.float32)

    # Achromatic: low saturation or extreme value
    achromatic = (S < 35) | (V < 40) | (V > 230)
    chromatic = ~achromatic
    n = float(len(H))
    if n <= 0:
        return scores

    black_n = float(((V < 55) & (S < 80)).sum())
    white_n = float(((V > 185) & (S < 55)).sum())
    gray_n = float(((S < 40) & (V >= 55) & (V <= 185)).sum())
    scores["black"] = black_n / n
    scores["white"] = white_n / n
    scores["gray"] = gray_n / n

    if chromatic.any():
        Hc = H[chromatic]
        Sc = S[chromatic]
        Vc = V[chromatic]
        cn = float(len(Hc))
        for color, ranges in _HUE_RANGES.items():
            if color in {"brown"}:
                continue
            hit = np.zeros(len(Hc), dtype=bool)
            for lo, hi in ranges:
                hit |= (Hc >= lo) & (Hc <= hi)
            # Weight by saturation
            scores[color] = float((hit.astype(np.float32) * (Sc / 255.0)).sum() / max(cn, 1.0))
        # Brown: orange-ish hue with lower value
        brown_hit = ((Hc >= 8) & (Hc <= 22) & (Vc < 160) & (Sc > 40)).astype(np.float32)
        scores["brown"] = float(brown_hit.sum() / max(cn, 1.0))

    # Normalize soft scores to sum≈1 among non-zero for readability
    total = sum(scores.values()) + 1e-9
    return {k: float(v / total) for k, v in scores.items()}


def semantic_color_prompts(object_class: str, colors: Sequence[str] | None = None) -> dict[str, str]:
    cls = object_class if object_class in SUPPORTED_COLORS or True else "vehicle"
    noun = {
        "car": "car",
        "truck": "truck",
        "bus": "bus",
        "motorcycle": "motorcycle",
        "bicycle": "bicycle",
        "person": "person",
    }.get(object_class, "vehicle")
    use = list(colors) if colors else sorted(SUPPORTED_COLORS)
    return {c: f"a {c} {noun}" for c in use}


def score_semantic_colors(
    provider: Any,
    crop_embedding: np.ndarray,
    object_class: str,
) -> dict[str, float]:
    """Compare crop embedding to controlled 'a {color} {class}' prompts.

    Prompt text embeddings are cached (bounded) by model/revision/template/class.
    """
    from app.domain.semantic.color_cache import (
        get_cached_prompt_vectors,
        put_prompt_vectors,
        resolve_model_meta,
    )

    prompts = semantic_color_prompts(object_class)
    model_id, revision, dim = resolve_model_meta(provider)
    cached = get_cached_prompt_vectors(
        model_id=model_id,
        model_revision=revision,
        object_class=object_class,
        prompts=prompts,
        dim=dim,
    )
    if cached is None:
        texts = list(prompts.values())
        tvecs = provider.embed_texts(texts)
        put_prompt_vectors(
            model_id=model_id,
            model_revision=revision,
            object_class=object_class,
            prompts=prompts,
            vectors=tvecs,
        )
        cached = {k: np.asarray(tvecs[i], dtype=np.float32) for i, k in enumerate(prompts.keys())}
    # crop_embedding is L2-normalized; text vectors too → cosine = dot
    q = crop_embedding.astype(np.float32).reshape(-1)
    out: dict[str, float] = {}
    for key, vec in cached.items():
        out[key] = float(np.dot(q, vec.astype(np.float32).reshape(-1)))
    return out


def decide_color(
    *,
    requested: str | None,
    object_class: str,
    crop_bgr: np.ndarray | None = None,
    crop_embedding: np.ndarray | None = None,
    provider: Any | None = None,
    semantic_margin: float = 0.015,
    hsv_min_score: float = 0.18,
    hsv_scores: dict[str, float] | None = None,
) -> ColorDecision:
    """Combined HSV + semantic attribute decision for vehicle-like classes.

    Prefer indexed ``hsv_scores`` / indexed ``crop_embedding`` when available so
    search does not re-embed crops or recompute HSV from disk thumbnails.
    """
    if hsv_scores is not None:
        hsv = {str(k): float(v) for k, v in hsv_scores.items()}
    elif crop_bgr is not None:
        hsv = analyze_crop_color_hsv(crop_bgr)
    else:
        hsv = {c: 0.0 for c in SUPPORTED_COLORS}
    sem: dict[str, float] = {}
    if provider is not None and crop_embedding is not None and object_class in VEHICLE_CLASSES | {"person"}:
        try:
            sem = score_semantic_colors(provider, crop_embedding, object_class)
        except Exception:
            sem = {}

    if not requested:
        pred = max(hsv, key=hsv.get) if hsv else None
        return ColorDecision(
            requested=None,
            predicted=pred,
            hsv_scores=hsv,
            semantic_scores=sem,
            combined_score=1.0,
            accepted=True,
            reason="no_color_requested",
        )

    req = requested.lower().strip()
    hsv_score = float(hsv.get(req, 0.0))
    sem_score = float(sem.get(req, 0.0)) if sem else 0.0
    best_sem = max(sem.values()) if sem else 0.0
    second_sem = sorted(sem.values(), reverse=True)[1] if len(sem) > 1 else 0.0
    margin_ok = (sem_score >= best_sem - 1e-6) and (sem_score - second_sem >= -0.005)
    if sem:
        margin_ok = sem_score >= (best_sem - semantic_margin) and sem_score == max(sem.values()) or (
            sem_score >= best_sem - semantic_margin and sem_score >= second_sem
        )
        # stricter: requested must be top-1 or within tiny margin of top-1
        margin_ok = sem_score >= best_sem - semantic_margin

    hsv_ok = hsv_score >= hsv_min_score and hsv_score >= max(hsv.values()) * 0.85
    # Accept if either strong HSV evidence OR semantic top match
    accepted = bool(hsv_ok or (sem and margin_ok and sem_score > 0.0))
    # If both available and they strongly disagree, prefer rejection when HSV clear other color
    if sem and hsv:
        hsv_top = max(hsv, key=hsv.get)
        sem_top = max(sem, key=sem.get)
        if hsv_top != req and sem_top != req and hsv.get(hsv_top, 0) > hsv_min_score:
            accepted = False

    pred = None
    if sem:
        pred = max(sem, key=sem.get)
    elif hsv:
        pred = max(hsv, key=hsv.get)

    combined = 0.55 * hsv_score + 0.45 * (sem_score if sem else hsv_score)
    reason = "accepted" if accepted else "color_mismatch"
    if not accepted and not sem and hsv_score < hsv_min_score:
        reason = "weak_hsv_color"
    return ColorDecision(
        requested=req,
        predicted=pred,
        hsv_scores=hsv,
        semantic_scores=sem,
        combined_score=combined,
        accepted=accepted,
        reason=reason,
    )
