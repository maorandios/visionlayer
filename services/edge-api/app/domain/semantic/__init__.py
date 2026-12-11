"""Local Semantic Video Search — embeddings, indexing, and retrieval.

Independent of the Rules Engine. Optional feature gated by FEATURE_SEMANTIC_SEARCH.
"""

from __future__ import annotations

SEMANTIC_MODEL_ID = "google/siglip2-base-patch16-224"
# Pinned to the Hugging Face `main` tip as of 2025-02-21 (Apache-2.0).
SEMANTIC_MODEL_REVISION = "75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2"
# Scene-level (full-frame) index version — Phase 2 compatible.
SEMANTIC_INDEX_CONFIG_VERSION = "sem-v1"
# Object-level crop index version — Phase 2.1.
SEMANTIC_OBJECT_INDEX_VERSION = "obj-v1"
ALLOWED_SAMPLE_INTERVALS_SEC = (0.5, 1.0, 2.0, 5.0)
DEFAULT_SAMPLE_INTERVAL_SEC = 1.0
ALLOWED_RESULT_LIMITS = (10, 20, 50)
DEFAULT_RESULT_LIMIT = 20
# Near-duplicate adjacent frames within this window collapse to the best score.
DEFAULT_DEDUP_WINDOW_SEC = 2.0
ALLOWED_INDEX_MODES = ("scene", "object", "hybrid")
DEFAULT_INDEX_MODE = "hybrid"
# baseline = Phase 2.1 every-sample embed; efficient = track-aware + quality gates
ALLOWED_INDEX_POLICIES = ("baseline", "efficient")
# Product default remains baseline. Efficient is an experimental selectable policy
# (Phase 2.5 measured ~864→446 vectors on the small authorized corpus — not a
# production-wide accuracy claim).
DEFAULT_INDEX_POLICY = "baseline"
EXPERIMENTAL_INDEX_POLICIES = ("efficient",)
ALLOWED_SEARCH_MODES = ("auto", "object", "scene")
DEFAULT_SEARCH_MODE = "auto"
# Soft acceptance floors (calibrated on local eval — not probabilities).
SCENE_ACCEPT_MIN_SCORE = 0.08
OBJECT_ACCEPT_MIN_SCORE = 0.02
DEFAULT_CROP_PAD_RATIO = 0.08
# Object search dedupe: same track / high IoU within window collapses; distinct boxes kept.
DEFAULT_OBJECT_DEDUP_IOU = 0.5
# Track-aware indexing defaults (efficient policy).
DEFAULT_TRACK_REFRESH_SEC = 5.0
DEFAULT_MIN_OBJECT_CONF = 0.45
DEFAULT_MIN_CROP_AREA_PX = 32 * 32
COLOR_HSV_PAYLOAD_VERSION = "hsv-v1"
