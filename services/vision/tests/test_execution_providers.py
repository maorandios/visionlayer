"""Portable unit tests for ORT provider selection (no GPU hardware required)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from execution_providers import (
    CudaProviderUnavailableError,
    ProviderSelection,
    build_provider_list,
    create_inference_session,
    resolve_execution_mode,
)


def test_resolve_execution_mode_aliases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VISION_EXECUTION_PROVIDER", raising=False)
    monkeypatch.delenv("VISION_ONNX_PROVIDER", raising=False)
    assert resolve_execution_mode(None) == "auto"
    assert resolve_execution_mode("CPU") == "cpu"
    assert resolve_execution_mode("gpu") == "cuda"
    monkeypatch.setenv("VISION_EXECUTION_PROVIDER", "cuda")
    assert resolve_execution_mode(None) == "cuda"


def test_build_provider_list_cpu() -> None:
    assert build_provider_list("cpu", ["CUDAExecutionProvider", "CPUExecutionProvider"]) == [
        "CPUExecutionProvider"
    ]


def test_build_provider_list_auto_with_cuda() -> None:
    assert build_provider_list("auto", ["CUDAExecutionProvider", "CPUExecutionProvider"])[0] == (
        "CUDAExecutionProvider"
    )


def test_build_provider_list_auto_without_cuda() -> None:
    assert build_provider_list("auto", ["CPUExecutionProvider"]) == ["CPUExecutionProvider"]


def test_build_provider_list_cuda_missing_raises() -> None:
    with pytest.raises(CudaProviderUnavailableError):
        build_provider_list("cuda", ["CPUExecutionProvider"])


def test_create_session_cpu_mode() -> None:
    fake_session = MagicMock()
    fake_session.get_providers.return_value = ["CPUExecutionProvider"]
    with (
        patch("onnxruntime.get_available_providers", return_value=["CUDAExecutionProvider", "CPUExecutionProvider"]),
        patch("onnxruntime.InferenceSession", return_value=fake_session) as sess_cls,
        patch("execution_providers._try_preload_cuda_dlls", return_value=(True, None)),
        patch("execution_providers._probe_gpu_name", return_value="Fake GPU"),
    ):
        session, sel = create_inference_session("model.onnx", mode="cpu")
    assert session is fake_session
    assert isinstance(sel, ProviderSelection)
    assert sel.using_cuda is False
    assert sel.mode == "cpu"
    assert sess_cls.call_args.kwargs["providers"] == ["CPUExecutionProvider"]


def test_create_session_cuda_mode_fails_without_ep() -> None:
    with (
        patch("onnxruntime.get_available_providers", return_value=["CPUExecutionProvider"]),
        patch("execution_providers._try_preload_cuda_dlls", return_value=(None, None)),
    ):
        with pytest.raises(CudaProviderUnavailableError):
            create_inference_session("model.onnx", mode="cuda")


def test_create_session_auto_falls_back_when_cuda_init_fails() -> None:
    fake_session = MagicMock()
    fake_session.get_providers.return_value = ["CPUExecutionProvider"]

    def _session(path, sess_options=None, providers=None):
        if providers and providers[0] == "CUDAExecutionProvider":
            raise RuntimeError("cuda dll missing")
        return fake_session

    with (
        patch(
            "onnxruntime.get_available_providers",
            return_value=["CUDAExecutionProvider", "CPUExecutionProvider"],
        ),
        patch("onnxruntime.InferenceSession", side_effect=_session),
        patch("execution_providers._try_preload_cuda_dlls", return_value=(False, "no dll")),
        patch("execution_providers._probe_gpu_name", return_value=None),
    ):
        session, sel = create_inference_session("model.onnx", mode="auto")
    assert session is fake_session
    assert sel.using_cuda is False
    assert sel.fallback_reason
    assert "failed" in sel.fallback_reason.lower() or "dll" in sel.fallback_reason.lower()


def test_create_session_cuda_mode_no_silent_fallback() -> None:
    with (
        patch(
            "onnxruntime.get_available_providers",
            return_value=["CUDAExecutionProvider", "CPUExecutionProvider"],
        ),
        patch("onnxruntime.InferenceSession", side_effect=RuntimeError("init boom")),
        patch("execution_providers._try_preload_cuda_dlls", return_value=(True, None)),
    ):
        with pytest.raises(CudaProviderUnavailableError) as ei:
            create_inference_session("model.onnx", mode="cuda")
    assert "init boom" in str(ei.value)


def test_create_session_auto_uses_cuda_when_active() -> None:
    fake_session = MagicMock()
    fake_session.get_providers.return_value = ["CUDAExecutionProvider", "CPUExecutionProvider"]
    with (
        patch(
            "onnxruntime.get_available_providers",
            return_value=["CUDAExecutionProvider", "CPUExecutionProvider"],
        ),
        patch("onnxruntime.InferenceSession", return_value=fake_session),
        patch("execution_providers._try_preload_cuda_dlls", return_value=(True, None)),
        patch("execution_providers._probe_gpu_name", return_value="RTX 4050"),
    ):
        session, sel = create_inference_session("model.onnx", mode="auto")
    assert session is fake_session
    assert sel.using_cuda is True
    assert sel.gpu_device_name == "RTX 4050"


def test_cuda_mode_rejects_session_without_cuda_active() -> None:
    fake_session = MagicMock()
    fake_session.get_providers.return_value = ["CPUExecutionProvider"]
    with (
        patch(
            "onnxruntime.get_available_providers",
            return_value=["CUDAExecutionProvider", "CPUExecutionProvider"],
        ),
        patch("onnxruntime.InferenceSession", return_value=fake_session),
        patch("execution_providers._try_preload_cuda_dlls", return_value=(True, None)),
    ):
        with pytest.raises(CudaProviderUnavailableError):
            create_inference_session("model.onnx", mode="cuda")
