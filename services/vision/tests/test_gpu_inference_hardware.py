"""Hardware-gated GPU inference checks (skipped when CUDA EP unavailable).

Portable CI should not require a GPU — these tests auto-skip.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import onnxruntime as ort

CUDA_AVAILABLE = "CUDAExecutionProvider" in ort.get_available_providers()
MODEL = Path(__file__).resolve().parents[3] / "data" / "models" / "yolox_s.onnx"

pytestmark = pytest.mark.skipif(
    not CUDA_AVAILABLE,
    reason="CUDAExecutionProvider not available in this ORT build",
)


def test_cuda_mode_activates_cuda_ep() -> None:
    if hasattr(ort, "preload_dlls"):
        ort.preload_dlls(cuda=True, cudnn=True, msvc=True)
    from detectors.yolox_onnx import YoloxOnnxDetector

    assert MODEL.is_file(), f"missing model {MODEL}"
    det = YoloxOnnxDetector(MODEL, execution_provider="cuda")
    info = det.provider_info
    assert info.get("using_cuda") is True
    assert "CUDAExecutionProvider" in (info.get("active_providers") or [])


def test_cpu_mode_forces_cpu_even_if_cuda_listed() -> None:
    from detectors.yolox_onnx import YoloxOnnxDetector

    assert MODEL.is_file()
    det = YoloxOnnxDetector(MODEL, execution_provider="cpu")
    info = det.provider_info
    assert info.get("using_cuda") is False
    assert info.get("active_providers") == ["CPUExecutionProvider"]
