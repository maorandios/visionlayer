"""Official NVIDIA PeopleNet ONNX adapter (person-focused).

Uses the NGC pruned quantized PeopleNet DetectNet_v2 ONNX and the published
DetectNet_v2 grid decode (stride 16, bboxNorm 35). This is not a clean-room
network reimplementation. Commercial redistribution remains license-uncertain.
"""

from __future__ import annotations

import time
from pathlib import Path

import cv2
import numpy as np

from detectors.base import RawDetection
from detectors.yolox_onnx import PRIMARY_CLASSES

INPUT_W = 960
INPUT_H = 544
STRIDE = 16
BBOX_NORM = 35.0
# Channel order verified on VisionLayer frames: 0 person, 1 bag, 2 face.
CLASS_NAMES = ("person", "bag", "face")


def _nms(boxes: np.ndarray, scores: np.ndarray, iou_thr: float) -> list[int]:
    if len(boxes) == 0:
        return []
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    order = scores.argsort()[::-1]
    keep: list[int] = []
    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
        iou = inter / (areas[i] + areas[order[1:]] - inter + 1e-9)
        order = order[1:][iou <= iou_thr]
    return keep


def decode_detectnet_v2(
    coverage: np.ndarray,
    bbox: np.ndarray,
    *,
    conf_threshold: float,
    nms_threshold: float = 0.5,
    class_index: int = 0,
) -> list[tuple[float, float, float, float, float]]:
    """Decode DetectNet_v2 coverage/bbox tensors into network-space xyxy boxes."""
    cov = np.asarray(coverage)
    box = np.asarray(bbox)
    if cov.ndim == 4:
        cov = cov[0]
    if box.ndim == 4:
        box = box[0]
    grid_h, grid_w = int(cov.shape[1]), int(cov.shape[2])
    xs: list[list[float]] = []
    scores: list[float] = []
    for h in range(grid_h):
        gc_y = (h * STRIDE + 0.5) / BBOX_NORM
        for w in range(grid_w):
            conf = float(cov[class_index, h, w])
            if conf < conf_threshold:
                continue
            gc_x = (w * STRIDE + 0.5) / BBOX_NORM
            base = class_index * 4
            x1 = (float(box[base + 0, h, w]) - gc_x) * -BBOX_NORM
            y1 = (float(box[base + 1, h, w]) - gc_y) * -BBOX_NORM
            x2 = (float(box[base + 2, h, w]) + gc_x) * BBOX_NORM
            y2 = (float(box[base + 3, h, w]) + gc_y) * BBOX_NORM
            x1 = min(max(x1, 0.0), INPUT_W - 1.0)
            y1 = min(max(y1, 0.0), INPUT_H - 1.0)
            x2 = min(max(x2, 0.0), INPUT_W - 1.0)
            y2 = min(max(y2, 0.0), INPUT_H - 1.0)
            if x2 <= x1 or y2 <= y1:
                continue
            xs.append([x1, y1, x2, y2])
            scores.append(conf)
    if not xs:
        return []
    boxes_np = np.asarray(xs, dtype=np.float32)
    scores_np = np.asarray(scores, dtype=np.float32)
    keep = _nms(boxes_np, scores_np, nms_threshold)
    return [
        (float(boxes_np[i, 0]), float(boxes_np[i, 1]), float(boxes_np[i, 2]), float(boxes_np[i, 3]), float(scores_np[i]))
        for i in keep
    ]


class PeopleNetOnnxDetector:
    def __init__(
        self,
        model_path: Path | str,
        *,
        conf_threshold: float = 0.35,
        person_conf: float | None = None,
        execution_provider: str = "cuda",
        nms_threshold: float = 0.5,
    ) -> None:
        import onnxruntime as ort

        self.model_path = Path(model_path)
        self._conf = float(person_conf if person_conf is not None else conf_threshold)
        self._nms = float(nms_threshold)
        preload = getattr(ort, "preload_dlls", None)
        if preload is not None:
            try:
                preload(cuda=True, cudnn=True, msvc=True)
            except Exception:
                pass
        providers: list[str] = []
        available = set(ort.get_available_providers())
        if execution_provider == "cuda" and "CUDAExecutionProvider" in available:
            providers.append("CUDAExecutionProvider")
        providers.append("CPUExecutionProvider")
        self._session = ort.InferenceSession(str(self.model_path), providers=providers)
        if execution_provider == "cuda" and "CUDAExecutionProvider" not in self._session.get_providers():
            raise RuntimeError("PeopleNet CUDA execution provider failed to initialize")
        self._input = self._session.get_inputs()[0].name
        self.providers = self._session.get_providers()
        self.last_stage_ms = {"preprocess": 0.0, "gpu_infer": 0.0, "postprocess": 0.0}

    @property
    def name(self) -> str:
        return "peoplenet_onnx"

    @property
    def supported_classes(self) -> tuple[str, ...]:
        return ("person",)

    def detect(self, image_bgr: np.ndarray) -> list[RawDetection]:
        t0 = time.perf_counter()
        orig_h, orig_w = image_bgr.shape[:2]
        rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        resized = cv2.resize(rgb, (INPUT_W, INPUT_H), interpolation=cv2.INTER_LINEAR)
        blob = resized.astype(np.float32) / 255.0
        blob = np.transpose(blob, (2, 0, 1))[None, ...]
        t1 = time.perf_counter()
        outputs = self._session.run(None, {self._input: blob})
        t2 = time.perf_counter()
        cov, box = outputs[0], outputs[1]
        decoded = decode_detectnet_v2(cov, box, conf_threshold=self._conf, nms_threshold=self._nms, class_index=0)
        sx = orig_w / float(INPUT_W)
        sy = orig_h / float(INPUT_H)
        out: list[RawDetection] = []
        for x1, y1, x2, y2, conf in decoded:
            out.append(
                RawDetection(
                    class_name="person",
                    confidence=conf,
                    bbox=(x1 * sx, y1 * sy, x2 * sx, y2 * sy),
                )
            )
        t3 = time.perf_counter()
        self.last_stage_ms = {
            "preprocess": round((t1 - t0) * 1000.0, 2),
            "gpu_infer": round((t2 - t1) * 1000.0, 2),
            "postprocess": round((t3 - t2) * 1000.0, 2),
        }
        return out
