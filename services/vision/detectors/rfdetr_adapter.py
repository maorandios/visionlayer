"""Official RF-DETR adapter using the Roboflow rfdetr package.

Only Apache-2.0 sizes (Nano/Small/Medium/Large) are constructed here.
"""

from __future__ import annotations

import numpy as np

from detectors.base import RawDetection
from detectors.coco_map import map_class
from detectors.yolox_onnx import PRIMARY_CLASSES

_SIZE_TO_CLASS = {
    "nano": "RFDETRNano",
    "small": "RFDETRSmall",
    "medium": "RFDETRMedium",
    "large": "RFDETRLarge",
}


class RfDetrDetector:
    def __init__(
        self,
        size: str = "small",
        *,
        conf_threshold: float = 0.35,
        person_conf: float | None = None,
    ) -> None:
        import rfdetr

        key = size.lower()
        if key not in _SIZE_TO_CLASS:
            raise ValueError(f"unsupported RF-DETR size: {size}")
        cls = getattr(rfdetr, _SIZE_TO_CLASS[key])
        self.size = key
        self._model = cls()
        self._conf = float(conf_threshold)
        self._person_conf = float(person_conf) if person_conf is not None else self._conf
        self.last_stage_ms = {"preprocess": 0.0, "gpu_infer": 0.0, "postprocess": 0.0}

    @property
    def name(self) -> str:
        return f"rfdetr_{self.size}"

    @property
    def supported_classes(self) -> tuple[str, ...]:
        return tuple(sorted(PRIMARY_CLASSES))

    def detect(self, image_bgr: np.ndarray) -> list[RawDetection]:
        import time

        t0 = time.perf_counter()
        rgb = np.ascontiguousarray(image_bgr[:, :, ::-1])
        t1 = time.perf_counter()
        pred = self._model.predict(rgb, threshold=min(self._conf, self._person_conf))
        t2 = time.perf_counter()
        out: list[RawDetection] = []
        names = None
        if hasattr(pred, "data") and isinstance(pred.data, dict):
            names = pred.data.get("class_name")
        for i in range(len(pred)):
            raw = None
            if names is not None:
                raw = str(names[i])
            elif hasattr(pred, "class_id"):
                raw = str(int(pred.class_id[i]))
            mapped = map_class(raw or "")
            if mapped is None:
                continue
            conf = float(pred.confidence[i])
            floor = self._person_conf if mapped == "person" else self._conf
            if conf < floor:
                continue
            x1, y1, x2, y2 = (float(v) for v in pred.xyxy[i])
            out.append(RawDetection(class_name=mapped, confidence=conf, bbox=(x1, y1, x2, y2)))
        t3 = time.perf_counter()
        self.last_stage_ms = {
            "preprocess": round((t1 - t0) * 1000.0, 2),
            "gpu_infer": round((t2 - t1) * 1000.0, 2),
            "postprocess": round((t3 - t2) * 1000.0, 2),
        }
        return out
