"""Official RT-DETR / RT-DETRv2 adapter via HuggingFace Transformers.

Uses the published PekingU checkpoints and the official image processor.
This is not a clean-room reimplementation.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from detectors.base import RawDetection
from detectors.coco_map import map_class
from detectors.yolox_onnx import PRIMARY_CLASSES


class RtDetrHfDetector:
    def __init__(
        self,
        model_id: str,
        *,
        conf_threshold: float = 0.35,
        person_conf: float | None = None,
        cache_dir: Path | str | None = None,
        device: str = "cuda",
        revision: str | None = None,
    ) -> None:
        import torch
        from transformers import AutoImageProcessor, AutoModelForObjectDetection

        self.model_id = model_id
        self._conf = float(conf_threshold)
        self._person_conf = float(person_conf) if person_conf is not None else self._conf
        self._device = device if torch.cuda.is_available() and device.startswith("cuda") else "cpu"
        kwargs = {}
        if cache_dir is not None:
            kwargs["cache_dir"] = str(cache_dir)
        if revision:
            kwargs["revision"] = revision
        self._processor = AutoImageProcessor.from_pretrained(model_id, use_fast=False, **kwargs)
        self._model = AutoModelForObjectDetection.from_pretrained(model_id, **kwargs)
        self._model.to(self._device)
        self._model.eval()
        self._torch = torch
        self.last_stage_ms = {"preprocess": 0.0, "gpu_infer": 0.0, "postprocess": 0.0}

    @property
    def name(self) -> str:
        return f"rtdetr_hf:{self.model_id}"

    @property
    def supported_classes(self) -> tuple[str, ...]:
        return tuple(sorted(PRIMARY_CLASSES))

    def detect(self, image_bgr: np.ndarray) -> list[RawDetection]:
        import time

        t0 = time.perf_counter()
        rgb = image_bgr[:, :, ::-1]
        image = Image.fromarray(rgb)
        inputs = self._processor(images=image, return_tensors="pt")
        inputs = {k: v.to(self._device) for k, v in inputs.items()}
        t1 = time.perf_counter()
        with self._torch.no_grad():
            outputs = self._model(**inputs)
        t2 = time.perf_counter()
        target_sizes = self._torch.tensor([(image.height, image.width)])
        results = self._processor.post_process_object_detection(
            outputs, target_sizes=target_sizes, threshold=min(self._conf, self._person_conf)
        )[0]
        id2label = self._model.config.id2label
        out: list[RawDetection] = []
        for score, label, box in zip(results["scores"], results["labels"], results["boxes"], strict=False):
            raw = str(id2label[int(label)])
            mapped = map_class(raw)
            if mapped is None:
                continue
            conf = float(score)
            floor = self._person_conf if mapped == "person" else self._conf
            if conf < floor:
                continue
            x1, y1, x2, y2 = (float(v) for v in box.tolist())
            out.append(RawDetection(class_name=mapped, confidence=conf, bbox=(x1, y1, x2, y2)))
        t3 = time.perf_counter()
        self.last_stage_ms = {
            "preprocess": round((t1 - t0) * 1000.0, 2),
            "gpu_infer": round((t2 - t1) * 1000.0, 2),
            "postprocess": round((t3 - t2) * 1000.0, 2),
        }
        return out
