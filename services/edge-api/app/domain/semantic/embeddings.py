"""SigLIP 2 embedding provider — local image/text vectors via transformers + torch."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Protocol, Sequence

import numpy as np

from app.domain.semantic import SEMANTIC_MODEL_ID, SEMANTIC_MODEL_REVISION
from app.domain.semantic.paths import model_cache_dir

logger = logging.getLogger(__name__)


class EmbeddingProvider(Protocol):
    model_id: str
    model_revision: str
    dim: int

    def embed_images(self, images_bgr: Sequence[np.ndarray]) -> np.ndarray: ...
    def embed_texts(self, texts: Sequence[str]) -> np.ndarray: ...
    def device_info(self) -> dict[str, Any]: ...
    def close(self) -> None: ...


@dataclass(slots=True)
class ProviderDiagnostics:
    model_id: str
    model_revision: str
    dim: int
    requested_provider: str
    effective_device: str
    using_cuda: bool
    gpu_name: str | None
    init_ms: float
    last_image_embed_ms: float | None = None
    last_text_embed_ms: float | None = None


def _l2_normalize(x: np.ndarray) -> np.ndarray:
    if x.ndim == 1:
        n = float(np.linalg.norm(x) + 1e-12)
        return (x / n).astype(np.float32)
    norms = np.linalg.norm(x, axis=1, keepdims=True) + 1e-12
    return (x / norms).astype(np.float32)


class MockEmbeddingProvider:
    """Deterministic mock for portable unit tests (no torch required)."""

    model_id = "mock/hash-embed-v1"
    model_revision = "test"
    dim = 64

    def __init__(self, *, requested_provider: str = "cpu") -> None:
        self._requested = requested_provider
        self._diag = ProviderDiagnostics(
            model_id=self.model_id,
            model_revision=self.model_revision,
            dim=self.dim,
            requested_provider=requested_provider,
            effective_device="cpu",
            using_cuda=False,
            gpu_name=None,
            init_ms=0.0,
        )

    def embed_images(self, images_bgr: Sequence[np.ndarray]) -> np.ndarray:
        t0 = time.perf_counter()
        rows = []
        for img in images_bgr:
            h, w = img.shape[:2]
            mean = float(img.mean()) if img.size else 0.0
            seed = (h * 1009 + w * 9176 + int(mean * 10)) % (2**31 - 1)
            rng = np.random.default_rng(seed)
            rows.append(rng.standard_normal(self.dim).astype(np.float32))
        out = _l2_normalize(np.stack(rows, axis=0))
        self._diag.last_image_embed_ms = (time.perf_counter() - t0) * 1000.0
        return out

    def embed_texts(self, texts: Sequence[str]) -> np.ndarray:
        t0 = time.perf_counter()
        rows = []
        for text in texts:
            seed = abs(hash(text.strip().lower())) % (2**31 - 1)
            rng = np.random.default_rng(seed)
            rows.append(rng.standard_normal(self.dim).astype(np.float32))
        out = _l2_normalize(np.stack(rows, axis=0))
        self._diag.last_text_embed_ms = (time.perf_counter() - t0) * 1000.0
        return out

    def device_info(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "model_revision": self.model_revision,
            "dim": self.dim,
            "requested_provider": self._requested,
            "effective_device": "cpu",
            "using_cuda": False,
            "gpu_name": None,
            "init_ms": self._diag.init_ms,
            "last_image_embed_ms": self._diag.last_image_embed_ms,
            "last_text_embed_ms": self._diag.last_text_embed_ms,
            "mock": True,
        }

    def close(self) -> None:
        return None


class Siglip2EmbeddingProvider:
    """Official SigLIP 2 via Hugging Face transformers (Apache-2.0)."""

    model_id = SEMANTIC_MODEL_ID
    model_revision = SEMANTIC_MODEL_REVISION

    def __init__(
        self,
        *,
        execution_provider: str = "auto",
        model_id: str | None = None,
        model_revision: str | None = None,
        batch_size: int = 4,
    ) -> None:
        self.model_id = model_id or SEMANTIC_MODEL_ID
        self.model_revision = model_revision or SEMANTIC_MODEL_REVISION
        self._requested = (execution_provider or "auto").strip().lower()
        self._batch_size = max(1, int(batch_size))
        self._lock = threading.Lock()
        self._model = None
        self._processor = None
        self._torch = None
        self._device = "cpu"
        self._dim = 0
        self._diag: ProviderDiagnostics | None = None
        self._load()

    @property
    def dim(self) -> int:
        return self._dim

    def _resolve_device(self, torch: Any) -> str:
        mode = self._requested
        if mode in {"gpu", "cuda_ep"}:
            mode = "cuda"
        if mode == "cuda":
            if not torch.cuda.is_available():
                raise RuntimeError(
                    "CUDA semantic inference requested but torch.cuda.is_available() is False. "
                    "Install a CUDA build of PyTorch or use execution_provider=auto|cpu."
                )
            return "cuda"
        if mode == "cpu":
            return "cpu"
        # auto
        return "cuda" if torch.cuda.is_available() else "cpu"

    def _load(self) -> None:
        t0 = time.perf_counter()
        try:
            import torch
            from transformers import AutoModel, AutoProcessor
        except ImportError as exc:
            raise RuntimeError(
                "Semantic search requires optional deps: torch, transformers, Pillow. "
                "Install the [semantic] extra."
            ) from exc

        self._torch = torch
        device = self._resolve_device(torch)
        cache = str(model_cache_dir())
        logger.info(
            "semantic_model_load start model=%s revision=%s device=%s cache=%s",
            self.model_id,
            self.model_revision,
            device,
            cache,
        )
        # Slow processor: avoids requiring torchvision (SiglipImageProcessorFast).
        processor = AutoProcessor.from_pretrained(
            self.model_id,
            revision=self.model_revision,
            cache_dir=cache,
            use_fast=False,
        )
        model = AutoModel.from_pretrained(
            self.model_id,
            revision=self.model_revision,
            cache_dir=cache,
        )
        model.eval()
        model.to(device)
        # Probe dim with a blank image
        from PIL import Image

        blank = Image.new("RGB", (224, 224), color=(0, 0, 0))
        inputs = processor(images=[blank], return_tensors="pt")
        inputs = {k: v.to(device) for k, v in inputs.items()}
        with torch.no_grad():
            feats = model.get_image_features(**inputs)
        dim = int(feats.shape[-1])
        self._model = model
        self._processor = processor
        self._device = device
        self._dim = dim
        gpu_name = None
        using_cuda = device.startswith("cuda")
        if using_cuda:
            try:
                gpu_name = torch.cuda.get_device_name(0)
            except Exception:
                gpu_name = "cuda"
        init_ms = (time.perf_counter() - t0) * 1000.0
        self._diag = ProviderDiagnostics(
            model_id=self.model_id,
            model_revision=self.model_revision,
            dim=dim,
            requested_provider=self._requested,
            effective_device=device,
            using_cuda=using_cuda,
            gpu_name=gpu_name,
            init_ms=init_ms,
        )
        logger.info(
            "semantic_model_load done dim=%s device=%s using_cuda=%s init_ms=%.1f gpu=%s",
            dim,
            device,
            using_cuda,
            init_ms,
            gpu_name,
        )

    def _bgr_to_pil(self, image_bgr: np.ndarray):
        from PIL import Image

        if image_bgr is None or image_bgr.size == 0:
            raise ValueError("empty image")
        rgb = image_bgr[:, :, ::-1]
        return Image.fromarray(rgb)

    def embed_images(self, images_bgr: Sequence[np.ndarray]) -> np.ndarray:
        if not images_bgr:
            return np.zeros((0, self._dim), dtype=np.float32)
        assert self._model is not None and self._processor is not None and self._torch is not None
        torch = self._torch
        t0 = time.perf_counter()
        pil_images = [self._bgr_to_pil(img) for img in images_bgr]
        rows: list[np.ndarray] = []
        with self._lock:
            for i in range(0, len(pil_images), self._batch_size):
                batch = pil_images[i : i + self._batch_size]
                inputs = self._processor(images=batch, return_tensors="pt")
                inputs = {k: v.to(self._device) for k, v in inputs.items()}
                with torch.no_grad():
                    feats = self._model.get_image_features(**inputs)
                arr = feats.detach().float().cpu().numpy()
                rows.append(arr)
                del inputs, feats
                if self._device.startswith("cuda"):
                    torch.cuda.empty_cache()
        out = _l2_normalize(np.concatenate(rows, axis=0))
        if self._diag:
            self._diag.last_image_embed_ms = (time.perf_counter() - t0) * 1000.0
        return out

    def embed_texts(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self._dim), dtype=np.float32)
        assert self._model is not None and self._processor is not None and self._torch is not None
        torch = self._torch
        t0 = time.perf_counter()
        # SigLIP2 Gemma tokenizer has no finite model_max_length; pad/truncate explicitly.
        text_max_length = 64
        rows: list[np.ndarray] = []
        with self._lock:
            for i in range(0, len(texts), self._batch_size):
                batch = list(texts[i : i + self._batch_size])
                inputs = self._processor(
                    text=batch,
                    padding="max_length",
                    truncation=True,
                    max_length=text_max_length,
                    return_tensors="pt",
                )
                inputs = {k: v.to(self._device) for k, v in inputs.items()}
                with torch.no_grad():
                    feats = self._model.get_text_features(**inputs)
                rows.append(feats.detach().float().cpu().numpy())
                del inputs, feats
                if self._device.startswith("cuda"):
                    torch.cuda.empty_cache()
        out = _l2_normalize(np.concatenate(rows, axis=0))
        if self._diag:
            self._diag.last_text_embed_ms = (time.perf_counter() - t0) * 1000.0
        return out

    def device_info(self) -> dict[str, Any]:
        d = self._diag
        if d is None:
            return {"model_id": self.model_id, "status": "not_loaded"}
        return {
            "model_id": d.model_id,
            "model_revision": d.model_revision,
            "dim": d.dim,
            "requested_provider": d.requested_provider,
            "effective_device": d.effective_device,
            "using_cuda": d.using_cuda,
            "gpu_name": d.gpu_name,
            "init_ms": round(d.init_ms, 1),
            "last_image_embed_ms": None
            if d.last_image_embed_ms is None
            else round(d.last_image_embed_ms, 2),
            "last_text_embed_ms": None
            if d.last_text_embed_ms is None
            else round(d.last_text_embed_ms, 2),
            "mock": False,
            "license": "apache-2.0",
        }

    def close(self) -> None:
        with self._lock:
            self._model = None
            self._processor = None
            if self._torch is not None and self._device.startswith("cuda"):
                try:
                    self._torch.cuda.empty_cache()
                except Exception:
                    pass


_provider_singleton: EmbeddingProvider | None = None
_provider_lock = threading.Lock()
_provider_key: tuple[str, str, str] | None = None


def get_embedding_provider(
    *,
    execution_provider: str = "auto",
    mock: bool = False,
    force_reload: bool = False,
) -> EmbeddingProvider:
    """Lazy reusable embedding provider (serialized with YOLOX if needed)."""
    global _provider_singleton, _provider_key
    key = ("mock" if mock else SEMANTIC_MODEL_ID, execution_provider, SEMANTIC_MODEL_REVISION)
    with _provider_lock:
        if (
            not force_reload
            and _provider_singleton is not None
            and _provider_key == key
        ):
            return _provider_singleton
        if _provider_singleton is not None:
            try:
                _provider_singleton.close()
            except Exception:
                pass
        if mock:
            _provider_singleton = MockEmbeddingProvider(requested_provider=execution_provider)
        else:
            _provider_singleton = Siglip2EmbeddingProvider(execution_provider=execution_provider)
        _provider_key = key
        return _provider_singleton


def reset_embedding_provider() -> None:
    global _provider_singleton, _provider_key
    with _provider_lock:
        if _provider_singleton is not None:
            try:
                _provider_singleton.close()
            except Exception:
                pass
        _provider_singleton = None
        _provider_key = None
