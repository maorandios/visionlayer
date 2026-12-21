"""Ultralytics YOLO11 adapter for technical benchmarking only.

YOLO11 code and weights are AGPL-3.0. This adapter must not be wired into the
production application without a separate commercial license decision.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from detectors.base import RawDetection
from detectors.coco_map import map_class
from detectors.yolox_onnx import PRIMARY_CLASSES


class Yolo11Detector:
    def __init__(
        self,
        weights: Path | str,
        *,
        conf_threshold: float = 0.35,
        person_conf: float | None = None,
        imgsz: int = 640,
        device: str = "cuda",
    ) -> None:
        from ultralytics import YOLO

        self.weights = Path(weights)
        self._model = YOLO(str(self.weights))
        self._conf = float(conf_threshold)
        self._person_conf = float(person_conf) if person_conf is not None else self._conf
        self._imgsz = int(imgsz)
        self._device = device
        self.last_stage_ms = {"preprocess": 0.0, "gpu_infer": 0.0, "postprocess": 0.0}

    @property
    def name(self) -> str:
        return f"yolo11:{self.weights.stem}"

    @property
    def supported_classes(self) -> tuple[str, ...]:
        return tuple(sorted(PRIMARY_CLASSES))

    def detect(self, image_bgr: np.ndarray) -> list[RawDetection]:
        import time

        t0 = time.perf_counter()
        results = self._model.predict(
            source=image_bgr,
            conf=min(self._conf, self._person_conf),
            imgsz=self._imgsz,
            device=self._device,
            verbose=False,
        )
        t1 = time.perf_counter()
        out: list[RawDetection] = []
        if not results:
            return out
        res = results[0]
        names = res.names
        if res.boxes is None:
            return out
        for box in res.boxes:
            raw = str(names[int(box.cls.item())])
            mapped = map_class(raw)
            if mapped is None:
                continue
            conf = float(box.conf.item())
            floor = self._person_conf if mapped == "person" else self._conf
            if conf < floor:
                continue
            x1, y1, x2, y2 = (float(v) for v in box.xyxy[0].tolist())
            out.append(RawDetection(class_name=mapped, confidence=conf, bbox=(x1, y1, x2, y2)))
        t2 = time.perf_counter()
        self.last_stage_ms = {
            "preprocess": 0.0,
            "gpu_infer": round((t1 - t0) * 1000.0, 2),
            "postprocess": round((t2 - t1) * 1000.0, 2),
        }
        return out
