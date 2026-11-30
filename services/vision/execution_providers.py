"""ONNX Runtime execution-provider selection for YOLOX (CPU / CUDA / auto).

Modes (env ``VISION_EXECUTION_PROVIDER`` or ``VISION_ONNX_PROVIDER``):
- ``auto`` — try CUDA when available; fall back to CPU with a clear log reason
- ``cuda`` — require operational CUDA; never silent CPU fallback
- ``cpu``  — CPUExecutionProvider only

Availability of ``CUDAExecutionProvider`` in ``get_available_providers()`` is
necessary but not sufficient — session creation must succeed for CUDA to be
considered active.
"""

from __future__ import annotations

import logging
import os
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

logger = logging.getLogger(__name__)

ExecutionMode = Literal["auto", "cuda", "cpu"]
VALID_MODES = frozenset({"auto", "cuda", "cpu"})


class CudaProviderUnavailableError(RuntimeError):
    """Raised when mode=cuda but CUDA EP cannot be initialized."""


@dataclass
class ProviderSelection:
    mode: ExecutionMode
    requested_providers: list[str]
    available_providers: list[str]
    active_providers: list[str] = field(default_factory=list)
    using_cuda: bool = False
    fallback_reason: str | None = None
    init_error: str | None = None
    cuda_preload_ok: bool | None = None
    gpu_device_name: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def resolve_execution_mode(explicit: str | None = None) -> ExecutionMode:
    raw = (
        explicit
        or os.getenv("VISION_EXECUTION_PROVIDER")
        or os.getenv("VISION_ONNX_PROVIDER")
        or "auto"
    ).strip().lower()
    if raw in {"gpu", "cuda_ep"}:
        raw = "cuda"
    if raw not in VALID_MODES:
        logger.warning("unknown execution mode %r — using auto", raw)
        return "auto"
    return raw  # type: ignore[return-value]


def _try_preload_cuda_dlls() -> tuple[bool | None, str | None]:
    """Best-effort preload of CUDA/cuDNN DLLs shipped with onnxruntime-gpu extras."""
    try:
        import onnxruntime as ort
    except ImportError as exc:
        return None, f"onnxruntime import failed: {exc}"
    preload = getattr(ort, "preload_dlls", None)
    if preload is None:
        return None, None
    try:
        preload(cuda=True, cudnn=True, msvc=True)
        return True, None
    except Exception as exc:  # pragma: no cover - depends on wheel extras
        return False, str(exc)


def _probe_gpu_name() -> str | None:
    try:
        import subprocess

        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name",
                "--format=csv,noheader",
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        name = out.strip().splitlines()[0].strip() if out.strip() else None
        return name or None
    except Exception:
        return None


def list_available_providers() -> list[str]:
    try:
        import onnxruntime as ort

        return list(ort.get_available_providers())
    except Exception:
        return []


def build_provider_list(mode: ExecutionMode, available: list[str] | None = None) -> list[str]:
    avail = available if available is not None else list_available_providers()
    has_cuda = "CUDAExecutionProvider" in avail
    if mode == "cpu":
        return ["CPUExecutionProvider"]
    if mode == "cuda":
        if not has_cuda:
            raise CudaProviderUnavailableError(
                "VISION_EXECUTION_PROVIDER=cuda but CUDAExecutionProvider is not "
                "available. Install onnxruntime-gpu (and CUDA/cuDNN runtime DLLs) "
                "or set VISION_EXECUTION_PROVIDER=auto|cpu."
            )
        return ["CUDAExecutionProvider", "CPUExecutionProvider"]
    # auto
    if has_cuda:
        return ["CUDAExecutionProvider", "CPUExecutionProvider"]
    return ["CPUExecutionProvider"]


def create_inference_session(
    model_path: str,
    *,
    mode: ExecutionMode | None = None,
    sess_options: Any | None = None,
):
    """Create an ORT InferenceSession with provider selection + diagnostics."""
    import onnxruntime as ort

    resolved = resolve_execution_mode(mode)
    preload_ok, preload_err = _try_preload_cuda_dlls()
    available = list(ort.get_available_providers())
    selection = ProviderSelection(
        mode=resolved,
        requested_providers=[],
        available_providers=available,
        cuda_preload_ok=preload_ok,
        gpu_device_name=_probe_gpu_name(),
        init_error=preload_err,
    )

    try:
        providers = build_provider_list(resolved, available)
    except CudaProviderUnavailableError:
        selection.requested_providers = ["CUDAExecutionProvider"]
        selection.init_error = (
            selection.init_error or "CUDAExecutionProvider not in available providers"
        )
        raise

    selection.requested_providers = list(providers)
    opts = sess_options if sess_options is not None else ort.SessionOptions()

    if resolved == "cuda":
        try:
            session = ort.InferenceSession(model_path, sess_options=opts, providers=providers)
        except Exception as exc:
            selection.init_error = str(exc)
            raise CudaProviderUnavailableError(
                f"CUDA session init failed: {exc}. "
                "Check onnxruntime-gpu, CUDA/cuDNN DLLs, and GPU driver."
            ) from exc
        active = list(session.get_providers())
        selection.active_providers = active
        if "CUDAExecutionProvider" not in active:
            selection.init_error = f"session providers={active} (CUDA not active)"
            raise CudaProviderUnavailableError(
                "VISION_EXECUTION_PROVIDER=cuda but the session did not activate "
                f"CUDAExecutionProvider (active={active})."
            )
        selection.using_cuda = True
        logger.info(
            "onnx_session mode=cuda active=%s gpu=%s",
            active,
            selection.gpu_device_name,
        )
        return session, selection

    if resolved == "auto" and providers[0] == "CUDAExecutionProvider":
        try:
            session = ort.InferenceSession(model_path, sess_options=opts, providers=providers)
            active = list(session.get_providers())
            selection.active_providers = active
            if "CUDAExecutionProvider" in active:
                selection.using_cuda = True
                logger.info(
                    "onnx_session mode=auto using_cuda=true active=%s gpu=%s",
                    active,
                    selection.gpu_device_name,
                )
                return session, selection
            selection.fallback_reason = (
                f"CUDA EP listed but session activated {active}; falling back to CPU"
            )
        except Exception as exc:
            selection.fallback_reason = f"CUDA session init failed: {exc}"
            selection.init_error = str(exc)
            logger.warning("onnx_cuda_fallback reason=%s", selection.fallback_reason)

        # Fall back to CPU-only session
        providers = ["CPUExecutionProvider"]
        selection.requested_providers = list(providers)

    session = ort.InferenceSession(
        model_path,
        sess_options=opts,
        providers=["CPUExecutionProvider"],
    )
    selection.active_providers = list(session.get_providers())
    selection.using_cuda = False
    if resolved == "auto" and selection.fallback_reason is None and "CUDAExecutionProvider" not in available:
        selection.fallback_reason = "CUDAExecutionProvider not available in this ORT build"
    logger.info(
        "onnx_session mode=%s using_cuda=false active=%s fallback=%s",
        resolved,
        selection.active_providers,
        selection.fallback_reason,
    )
    return session, selection


def describe_inference_runtime() -> dict[str, Any]:
    """Snapshot for health/diagnostics (does not load a model)."""
    mode = resolve_execution_mode()
    available = list_available_providers()
    preload_ok, preload_err = _try_preload_cuda_dlls()
    return {
        "configured_mode": mode,
        "available_providers": available,
        "cuda_ep_listed": "CUDAExecutionProvider" in available,
        "cuda_preload_ok": preload_ok,
        "cuda_preload_error": preload_err,
        "gpu_device_name": _probe_gpu_name(),
        "note": (
            "cuda_ep_listed does not prove GPU inference is active; "
            "see YoloxOnnxDetector.provider_info after model load."
        ),
    }
