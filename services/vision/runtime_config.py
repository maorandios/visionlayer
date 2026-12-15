"""Centralized Vision / Video Lab runtime performance settings (env-configurable)."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from functools import lru_cache


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _execution_mode_env() -> str:
    raw = (
        os.getenv("VISION_EXECUTION_PROVIDER")
        or os.getenv("VISION_ONNX_PROVIDER")
        or "auto"
    ).strip().lower()
    if raw in {"gpu", "cuda_ep"}:
        return "cuda"
    if raw in {"auto", "cuda", "cpu"}:
        return raw
    return "auto"


@dataclass(frozen=True, slots=True)
class VisionRuntimeConfig:
    """Conservative development defaults — protect the host CPU."""

    # ONNX Runtime
    onnx_intra_op_num_threads: int = 4
    onnx_inter_op_num_threads: int = 1
    # auto | cuda | cpu — see execution_providers.py
    execution_provider: str = "auto"
    # OpenCV
    opencv_num_threads: int = 2
    # Detector schedule: analyze every Nth frame (1 = all frames)
    frame_stride: int = 3
    # Preferred model basename (without path): yolox_s | yolox_m | yolox_l | yolox_x | ...
    preferred_model: str = "yolox_s"
    # Optional global confidence override (None = detector DEFAULT_CONF / CLASS_CONF).
    conf_threshold: float | None = None
    # Optional person-only floor (vehicles keep conf_threshold / CLASS_CONF).
    person_conf: float | None = None
    # Tiled inference: none | tiles4 | tiles6 | full_tiles4 | full_tiles6
    tile_mode: str = "none"
    tile_overlap: float = 0.2

    def to_dict(self) -> dict:
        return asdict(self)


@lru_cache(maxsize=1)
def get_vision_runtime_config() -> VisionRuntimeConfig:
    conf_raw = (os.getenv("VISION_YOLOX_CONF") or "").strip()
    conf_val: float | None = None
    if conf_raw:
        try:
            conf_val = float(conf_raw)
        except ValueError:
            conf_val = None
    person_raw = (os.getenv("VISION_PERSON_CONF") or "").strip()
    person_val: float | None = None
    if person_raw:
        try:
            person_val = float(person_raw)
        except ValueError:
            person_val = None
    tile_raw = (os.getenv("VISION_TILE_MODE") or "none").strip().lower().replace("-", "_")
    tile_aliases = {
        "": "none",
        "off": "none",
        "full": "none",
        "4": "tiles4",
        "6": "tiles6",
        "full4": "full_tiles4",
        "full6": "full_tiles6",
        "full_4": "full_tiles4",
        "full_6": "full_tiles6",
    }
    tile_mode = tile_aliases.get(tile_raw, tile_raw)
    if tile_mode not in {"none", "tiles4", "tiles6", "full_tiles4", "full_tiles6"}:
        tile_mode = "none"

    return VisionRuntimeConfig(
        onnx_intra_op_num_threads=max(1, _int_env("VISION_ONNX_INTRA_OP_THREADS", 4)),
        onnx_inter_op_num_threads=max(1, _int_env("VISION_ONNX_INTER_OP_THREADS", 1)),
        execution_provider=_execution_mode_env(),
        opencv_num_threads=max(0, _int_env("VISION_OPENCV_NUM_THREADS", 2)),
        frame_stride=max(1, _int_env("VISION_FRAME_STRIDE", 3)),
        preferred_model=(os.getenv("VISION_YOLOX_MODEL") or "yolox_s").strip().lower().removesuffix(".onnx"),
        conf_threshold=conf_val,
        person_conf=person_val,
        tile_mode=tile_mode,
        tile_overlap=min(0.45, max(0.0, _float_env("VISION_TILE_OVERLAP", 0.2))),
    )


def clear_vision_runtime_config_cache() -> None:
    get_vision_runtime_config.cache_clear()


def apply_opencv_thread_limit(cfg: VisionRuntimeConfig | None = None) -> None:
    cfg = cfg or get_vision_runtime_config()
    try:
        import cv2

        cv2.setNumThreads(int(cfg.opencv_num_threads))
    except Exception:
        pass


MODEL_PRIORITY = ("yolox_x", "yolox_l", "yolox_m", "yolox_s", "yolox_tiny", "yolox_nano")


def resolve_model_order(preferred: str | None = None) -> tuple[str, ...]:
    """Return ONNX filenames in preference order (preferred first, then remaining)."""
    pref = (preferred or get_vision_runtime_config().preferred_model).lower().removesuffix(".onnx")
    names = [f"{pref}.onnx"]
    for base in MODEL_PRIORITY:
        fname = f"{base}.onnx"
        if fname not in names:
            names.append(fname)
    return tuple(names)
