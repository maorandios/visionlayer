"""Development detector using ONNX Runtime + YOLOX (Apache-2.0).

Product Layer must never import this module.

Important: Megvii YOLOX ONNX exports emit *raw* head outputs that require
grid/stride decoding (demo_postprocess) before boxes are usable.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import cv2
import numpy as np

from detectors.base import RawDetection

logger = logging.getLogger(__name__)

# COCO 80-class names (YOLOX / standard COCO)
COCO_NAMES = (
    "person",
    "bicycle",
    "car",
    "motorcycle",
    "airplane",
    "bus",
    "train",
    "truck",
    "boat",
    "traffic light",
    "fire hydrant",
    "stop sign",
    "parking meter",
    "bench",
    "bird",
    "cat",
    "dog",
    "horse",
    "sheep",
    "cow",
    "elephant",
    "bear",
    "zebra",
    "giraffe",
    "backpack",
    "umbrella",
    "handbag",
    "tie",
    "suitcase",
    "frisbee",
    "skis",
    "snowboard",
    "sports ball",
    "kite",
    "baseball bat",
    "baseball glove",
    "skateboard",
    "surfboard",
    "tennis racket",
    "bottle",
    "wine glass",
    "cup",
    "fork",
    "knife",
    "spoon",
    "bowl",
    "banana",
    "apple",
    "sandwich",
    "orange",
    "broccoli",
    "carrot",
    "hot dog",
    "pizza",
    "donut",
    "cake",
    "chair",
    "couch",
    "potted plant",
    "bed",
    "dining table",
    "toilet",
    "tv",
    "laptop",
    "mouse",
    "remote",
    "keyboard",
    "cell phone",
    "microwave",
    "oven",
    "toaster",
    "sink",
    "refrigerator",
    "book",
    "clock",
    "vase",
    "scissors",
    "teddy bear",
    "hair drier",
    "toothbrush",
)

PRIMARY_CLASSES = frozenset({"person", "car", "truck", "bus", "bicycle", "motorcycle"})

# Higher floor cuts false bicycle/motorcycle on legs/floor; person stays usable at 0.40.
DEFAULT_CONF = 0.40
DEFAULT_NMS = 0.45
DEFAULT_SCORE = 0.40
# Collapse look-alike / mutually exclusive labels on the same physical object.
# - bike ↔ moto: detector confusion
# - car ↔ truck ↔ bus: large vehicles often get a second partial "car" box
# Do NOT merge person↔vehicle (riders) or person↔bike.
_VEHICLE_CONFUSED = frozenset({"car", "truck", "bus"})
CONFUSED_CLASS_GROUPS = (
    frozenset({"bicycle", "motorcycle"}),
    _VEHICLE_CONFUSED,
)
# When confidences are close, prefer the more specific large-vehicle label.
_VEHICLE_CLASS_RANK = {"bus": 3, "truck": 2, "car": 1}
CLASS_CONF = {
    "person": 0.40,
    "bicycle": 0.45,
    "motorcycle": 0.50,
    "car": 0.40,
    "truck": 0.40,
    "bus": 0.40,
}


class YoloxOnnxDetector:
    """YOLOX ONNX detector with correct Megvii grid decoding."""

    def __init__(
        self,
        model_path: Path | str | None = None,
        *,
        input_size: tuple[int, int] = (416, 416),
        conf_threshold: float = DEFAULT_CONF,
        nms_threshold: float = DEFAULT_NMS,
        score_threshold: float = DEFAULT_SCORE,
        with_p6: bool = False,
        class_filter: frozenset[str] | None = None,
        # When True, ignore per-class CLASS_CONF floors (debug / correctness mode).
        uniform_threshold: bool = False,
        # Optional person-only confidence floor (does not lower vehicle floors).
        person_conf: float | None = None,
        # auto | cuda | cpu — None reads VISION_EXECUTION_PROVIDER / runtime_config
        execution_provider: str | None = None,
    ) -> None:
        self._input_size = input_size
        self._conf = conf_threshold
        self._nms = nms_threshold
        self._score = score_threshold
        self._with_p6 = with_p6
        self._uniform_threshold = bool(uniform_threshold)
        self._person_conf = float(person_conf) if person_conf is not None else None
        self._execution_provider = execution_provider
        filt = class_filter if class_filter is not None else PRIMARY_CLASSES
        self._class_filter = frozenset(c for c in filt if c in PRIMARY_CLASSES) or PRIMARY_CLASSES
        self._session = None
        self._provider_info: dict | None = None
        self._model_path = Path(model_path) if model_path else _default_model_path()
        self._load()

    @property
    def name(self) -> str:
        return "yolox_onnx"

    @property
    def supported_classes(self) -> tuple[str, ...]:
        return tuple(sorted(self._class_filter))

    @property
    def model_path(self) -> Path:
        return self._model_path

    @property
    def provider_info(self) -> dict:
        """Effective ORT providers after load (includes using_cuda evidence)."""
        return dict(self._provider_info or {})

    def _load(self) -> None:
        if not self._model_path.is_file():
            raise FileNotFoundError(
                f"ONNX model missing at {self._model_path}. "
                "Run scripts/download-dev-model.py"
            )
        import onnxruntime as ort

        from execution_providers import create_inference_session, resolve_execution_mode

        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        mode = self._execution_provider
        try:
            from runtime_config import get_vision_runtime_config

            rt = get_vision_runtime_config()
            opts.intra_op_num_threads = int(rt.onnx_intra_op_num_threads)
            opts.inter_op_num_threads = int(rt.onnx_inter_op_num_threads)
            if mode is None:
                mode = rt.execution_provider
            logger.info(
                "onnx_threads intra=%s inter=%s execution_provider=%s",
                opts.intra_op_num_threads,
                opts.inter_op_num_threads,
                resolve_execution_mode(mode),
            )
        except Exception:
            opts.intra_op_num_threads = 4
            opts.inter_op_num_threads = 1
            if mode is None:
                mode = "auto"

        self._session, selection = create_inference_session(
            str(self._model_path),
            mode=resolve_execution_mode(mode),
            sess_options=opts,
        )
        self._provider_info = selection.to_dict()
        self._provider_info["model_path"] = str(self._model_path)
        self._provider_info["model_name"] = self._model_path.name
        self.last_stage_ms = {"preprocess": 0.0, "gpu_infer": 0.0, "postprocess": 0.0}
        # Prefer model input HW when available
        shape = self._session.get_inputs()[0].shape
        if len(shape) == 4 and all(isinstance(x, int) for x in shape[2:]):
            self._input_size = (int(shape[2]), int(shape[3]))
        logger.info(
            "loaded_onnx_model path=%s input=%s classes=%s using_cuda=%s active=%s",
            self._model_path,
            self._input_size,
            sorted(self._class_filter),
            selection.using_cuda,
            selection.active_providers,
        )

    def detect(self, image_bgr: np.ndarray) -> list[RawDetection]:
        assert self._session is not None
        t0 = time.perf_counter()
        img, ratio = _preprocess(image_bgr, self._input_size)
        t1 = time.perf_counter()
        input_name = self._session.get_inputs()[0].name
        outputs = self._session.run(None, {input_name: img})
        t2 = time.perf_counter()
        predictions = demo_postprocess(outputs[0], self._input_size, p6=self._with_p6)
        out = _postprocess(
            predictions,
            ratio=ratio,
            conf_threshold=self._conf,
            nms_threshold=self._nms,
            score_threshold=self._score,
            class_filter=self._class_filter,
            uniform_threshold=self._uniform_threshold,
            person_conf=self._person_conf,
        )
        t3 = time.perf_counter()
        self.last_stage_ms = {
            "preprocess": round((t1 - t0) * 1000.0, 2),
            "gpu_infer": round((t2 - t1) * 1000.0, 2),
            "postprocess": round((t3 - t2) * 1000.0, 2),
        }
        return out


class ScriptedDetector:
    """Deterministic detector for automated tests — no ONNX required.

    Detects a green rectangle painted by MockSource as `person`.
    """

    @property
    def name(self) -> str:
        return "scripted_test_detector"

    @property
    def supported_classes(self) -> tuple[str, ...]:
        return ("person", "car", "truck", "bus", "bicycle", "motorcycle")

    def detect(self, image_bgr: np.ndarray) -> list[RawDetection]:
        mask = cv2.inRange(image_bgr, (0, 200, 0), (40, 255, 40))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        out: list[RawDetection] = []
        for c in contours:
            x, y, w, h = cv2.boundingRect(c)
            if w * h < 200:
                continue
            out.append(
                RawDetection(
                    class_name="person",
                    confidence=0.95,
                    bbox=(float(x), float(y), float(x + w), float(y + h)),
                )
            )
        return out


def _default_model_path() -> Path:
    root = Path(__file__).resolve().parents[3]
    models = root / "data" / "models"
    try:
        from runtime_config import resolve_model_order

        order = resolve_model_order()
    except Exception:
        order = ("yolox_s.onnx", "yolox_m.onnx", "yolox_tiny.onnx", "yolox_nano.onnx")
    preferred = order[0] if order else "yolox_s.onnx"
    preferred_path = models / preferred
    if preferred_path.is_file():
        return preferred_path
    # A selected model must not silently fall through to a different ONNX file.
    raise FileNotFoundError(
        f"Selected detector model is missing: {preferred_path}. "
        "Restore the file or update data/config/detector_runtime.json."
    )


def _preprocess(image_bgr: np.ndarray, input_size: tuple[int, int]) -> tuple[np.ndarray, float]:
    """Official Megvii YOLOX letterbox preprocess (BGR kept, pad 114, NCHW float32).

    Matches ``yolox.data.data_augment.preproc``: no /255 normalization and no BGR→RGB.
    Channel order stays BGR; ``transpose(2,0,1)`` is HWC→CHW only.
    """
    ih, iw = input_size
    h, w = image_bgr.shape[:2]
    ratio = min(ih / h, iw / w)
    nw, nh = int(w * ratio), int(h * ratio)
    resized = cv2.resize(image_bgr, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas = np.ones((ih, iw, 3), dtype=np.uint8) * 114
    canvas[:nh, :nw] = resized
    chw = np.ascontiguousarray(canvas.transpose(2, 0, 1), dtype=np.float32)[None, ...]
    return chw, ratio


def demo_postprocess(outputs: np.ndarray, img_size: tuple[int, int], p6: bool = False) -> np.ndarray:
    """Decode YOLOX raw ONNX outputs into cxcywh in letterbox pixel space.

    Port of Megvii YOLOX `yolox.utils.demo_postprocess`.
    """
    grids = []
    expanded_strides = []
    strides = [8, 16, 32] if not p6 else [8, 16, 32, 64]

    hsizes = [img_size[0] // stride for stride in strides]
    wsizes = [img_size[1] // stride for stride in strides]

    for hsize, wsize, stride in zip(hsizes, wsizes, strides, strict=True):
        xv, yv = np.meshgrid(np.arange(wsize), np.arange(hsize))
        grid = np.stack((xv, yv), 2).reshape(1, -1, 2)
        grids.append(grid)
        shape = grid.shape[:2]
        expanded_strides.append(np.full((*shape, 1), stride))

    grids_arr = np.concatenate(grids, 1).astype(np.float32)
    strides_arr = np.concatenate(expanded_strides, 1).astype(np.float32)

    outputs = outputs.copy()
    if outputs.ndim == 2:
        outputs = outputs[None, ...]

    outputs[..., :2] = (outputs[..., :2] + grids_arr) * strides_arr
    outputs[..., 2:4] = np.exp(outputs[..., 2:4]) * strides_arr
    return outputs


def _postprocess(
    predictions: np.ndarray,
    *,
    ratio: float,
    conf_threshold: float,
    nms_threshold: float,
    score_threshold: float,
    class_filter: frozenset[str],
    uniform_threshold: bool = False,
    person_conf: float | None = None,
) -> list[RawDetection]:
    """Decode YOLOX decoded output [1, N, 85] or [N, 85] (cx,cy,w,h,obj,cls...)."""
    preds = predictions
    if preds.ndim == 3:
        preds = preds[0]
    if preds.size == 0:
        return []

    boxes = preds[:, :4]
    obj = preds[:, 4:5]
    cls_scores = preds[:, 5:]
    scores = obj * cls_scores

    # Per-class NMS first, then cross-class NMS so a strong person box
    # suppresses a weak overlapping bicycle/motorcycle false positive.
    final: list[RawDetection] = []
    for class_id, name in enumerate(COCO_NAMES):
        if name not in class_filter:
            continue
        if name == "person" and person_conf is not None:
            class_floor = float(person_conf)
        elif uniform_threshold:
            class_floor = max(conf_threshold, score_threshold)
        else:
            class_floor = max(conf_threshold, score_threshold, CLASS_CONF.get(name, conf_threshold))
        class_conf = scores[:, class_id]
        keep = np.where(class_conf >= class_floor)[0]
        if keep.size == 0:
            continue
        b = boxes[keep]
        c = class_conf[keep]
        xyxy = np.zeros_like(b)
        xyxy[:, 0] = b[:, 0] - b[:, 2] / 2
        xyxy[:, 1] = b[:, 1] - b[:, 3] / 2
        xyxy[:, 2] = b[:, 0] + b[:, 2] / 2
        xyxy[:, 3] = b[:, 1] + b[:, 3] / 2
        xyxy /= max(ratio, 1e-6)
        order = _nms(xyxy, c, nms_threshold)
        for j in order:
            x1, y1, x2, y2 = xyxy[j].tolist()
            if x2 - x1 < 4 or y2 - y1 < 4:
                continue
            final.append(
                RawDetection(
                    class_name=name,
                    confidence=float(c[j]),
                    bbox=(float(x1), float(y1), float(x2), float(y2)),
                )
            )
    # Vehicle twins (bus front as "car" + body as truck/bus) need looser
    # geometric gates than bike/moto; applied inside the collapser per group.
    return apply_class_collapse(final)


def vehicle_merge_mode() -> str:
    """legacy | nms_only | conservative. Default is conservative after Reliability 1.0."""
    raw = (os.getenv("VISION_VEHICLE_MERGE") or "conservative").strip().lower()
    if raw in {"legacy", "nms_only", "conservative"}:
        return raw
    return "conservative"


def apply_class_collapse(dets: list[RawDetection]) -> list[RawDetection]:
    mode = vehicle_merge_mode()
    if mode == "nms_only":
        kept = list(dets)
    elif mode == "legacy":
        kept = _collapse_confused_classes(dets, iou_thr=0.45, contain_thr=0.55)
    else:
        kept = _collapse_conservative(dets)
    try:
        from reliability_trace import record, trace_enabled

        if trace_enabled():
            kept_ids = {id(d) for d in kept}
            for det in dets:
                accepted = id(det) in kept_ids
                record(
                    "postprocess",
                    class_name=det.class_name,
                    confidence=round(float(det.confidence), 4),
                    bbox=[round(float(x), 2) for x in det.bbox],
                    accepted=accepted,
                    rejection_reason=None if accepted else f"vehicle_merge:{mode}",
                    merge_mode=mode,
                )
    except Exception:
        pass
    return kept


def _collapse_conservative(dets: list[RawDetection]) -> list[RawDetection]:
    """Keep distinct overlapping vehicles; suppress only strong duplicate evidence.

    Bike/moto collapse keeps the previous gates. Vehicle pairs require high IoU,
    or a smaller box that is mostly inside a substantially larger box.
    Center-in-larger alone is not sufficient — a nearby car whose center falls
    inside an expanded bus box must survive.
    """
    if len(dets) <= 1:
        return dets
    suppressed = [False] * len(dets)
    groups = (
        (frozenset({"bicycle", "motorcycle"}), False),
        (_VEHICLE_CONFUSED, True),
    )
    for group, is_vehicle in groups:
        idxs = [i for i, d in enumerate(dets) if d.class_name in group]
        for a in idxs:
            if suppressed[a]:
                continue
            for b in idxs:
                if a == b or suppressed[b]:
                    continue
                if is_vehicle:
                    overlap = _vehicle_duplicate_kind(dets[a].bbox, dets[b].bbox)
                else:
                    overlap = _overlap_kind(
                        dets[a].bbox,
                        dets[b].bbox,
                        iou_thr=0.45,
                        contain_thr=0.55,
                        center_in_larger=False,
                    )
                if overlap is None:
                    continue
                if _prefer_detection(
                    dets[a],
                    dets[b],
                    containment=(overlap in {"contain", "center"}),
                    vehicle_pair=is_vehicle,
                ):
                    suppressed[b] = True
                else:
                    suppressed[a] = True
                    break
    return [d for i, d in enumerate(dets) if not suppressed[i]]


def _vehicle_duplicate_kind(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> str | None:
    iou = _iou_xyxy(a, b)
    if iou >= 0.45:
        return "iou"
    ioa = _ioa_smaller(a, b)
    area_a, area_b = _bbox_area(a), _bbox_area(b)
    larger = max(area_a, area_b)
    size_gap = abs(area_a - area_b) / larger if larger > 0 else 0.0
    # Nested headlight / partial twin: most of the smaller box sits inside a
    # clearly larger body. A separate car beside a bus has low IoA.
    if ioa >= 0.65 and size_gap >= 0.25:
        return "contain"
    return None


def _collapse_confused_classes(
    dets: list[RawDetection],
    *,
    iou_thr: float,
    contain_thr: float = 0.55,
) -> list[RawDetection]:
    """Keep one label per overlapping look-alike group (bike/moto, car/truck/bus).

    Uses IoU, intersection-over-smaller-area, and center-in-larger so a partial
    ``car`` box on bus headlights is suppressed even when classic IoU is low.
    """
    if len(dets) <= 1:
        return dets
    suppressed = [False] * len(dets)
    for group in CONFUSED_CLASS_GROUPS:
        idxs = [i for i, d in enumerate(dets) if d.class_name in group]
        # Large vehicles: lower gates — headlight "car" vs body often has IoU < 0.45.
        is_vehicle = group == _VEHICLE_CONFUSED
        g_iou = 0.25 if is_vehicle else iou_thr
        g_contain = 0.35 if is_vehicle else contain_thr
        for a in idxs:
            if suppressed[a]:
                continue
            for b in idxs:
                if a == b or suppressed[b]:
                    continue
                overlap = _overlap_kind(
                    dets[a].bbox,
                    dets[b].bbox,
                    iou_thr=g_iou,
                    contain_thr=g_contain,
                    center_in_larger=is_vehicle,
                )
                if overlap is None:
                    continue
                if _prefer_detection(
                    dets[a],
                    dets[b],
                    containment=(overlap in {"contain", "center"}),
                    vehicle_pair=is_vehicle,
                ):
                    suppressed[b] = True
                else:
                    suppressed[a] = True
                    break
    return [d for i, d in enumerate(dets) if not suppressed[i]]


def _prefer_detection(
    a: RawDetection,
    b: RawDetection,
    *,
    containment: bool = False,
    vehicle_pair: bool = False,
) -> bool:
    """True if ``a`` should win over ``b`` when both describe the same object."""
    area_a = _bbox_area(a.bbox)
    area_b = _bbox_area(b.bbox)
    larger = max(area_a, area_b)
    # Nested / center-in-larger / big size gap: keep the more complete box.
    # Night buses often get a high-conf tiny "car" on headlights — size wins.
    if larger > 0:
        size_gap = abs(area_a - area_b) / larger
        if containment and size_gap > 0.12:
            return area_a >= area_b
        if vehicle_pair and size_gap > 0.45:
            return area_a >= area_b
    # Clear confidence gap wins (after size gates).
    if abs(a.confidence - b.confidence) >= 0.08:
        return a.confidence >= b.confidence
    # Near-tie: prefer more specific vehicle label, else bicycle over motorcycle.
    rank_a = _VEHICLE_CLASS_RANK.get(a.class_name, 0)
    rank_b = _VEHICLE_CLASS_RANK.get(b.class_name, 0)
    if rank_a or rank_b:
        if rank_a != rank_b:
            return rank_a > rank_b
    if a.class_name == "bicycle" and b.class_name == "motorcycle":
        return True
    if a.class_name == "motorcycle" and b.class_name == "bicycle":
        return False
    if larger > 0 and abs(area_a - area_b) / larger > 0.25:
        return area_a >= area_b
    return a.confidence >= b.confidence


def _bbox_area(box: tuple[float, float, float, float]) -> float:
    x1, y1, x2, y2 = box
    return max(0.0, x2 - x1) * max(0.0, y2 - y1)


def _bbox_center(box: tuple[float, float, float, float]) -> tuple[float, float]:
    x1, y1, x2, y2 = box
    return (0.5 * (x1 + x2), 0.5 * (y1 + y2))


def _center_inside(
    inner: tuple[float, float, float, float],
    outer: tuple[float, float, float, float],
    *,
    margin: float = 0.08,
) -> bool:
    """True if ``inner`` center lies inside ``outer`` expanded by ``margin`` of outer size."""
    ox1, oy1, ox2, oy2 = outer
    ow, oh = max(1.0, ox2 - ox1), max(1.0, oy2 - oy1)
    mx, my = ow * margin, oh * margin
    cx, cy = _bbox_center(inner)
    return (ox1 - mx) <= cx <= (ox2 + mx) and (oy1 - my) <= cy <= (oy2 + my)


def _overlap_kind(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
    *,
    iou_thr: float,
    contain_thr: float,
    center_in_larger: bool = False,
) -> str | None:
    """Return ``iou``, ``contain``, ``center``, or None if boxes do not conflict."""
    iou = _iou_xyxy(a, b)
    if iou >= iou_thr:
        return "iou"
    if _ioa_smaller(a, b) >= contain_thr:
        return "contain"
    if center_in_larger:
        area_a, area_b = _bbox_area(a), _bbox_area(b)
        if area_a <= area_b and _center_inside(a, b):
            return "center"
        if area_b < area_a and _center_inside(b, a):
            return "center"
    return None


def _ioa_smaller(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> float:
    """Intersection over the smaller box area (containment-friendly)."""
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0:
        return 0.0
    smaller = min(_bbox_area(a), _bbox_area(b))
    return inter / smaller if smaller > 0 else 0.0


def _iou_xyxy(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def _nms(boxes: np.ndarray, scores: np.ndarray, thr: float) -> list[int]:
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = np.maximum(0, x2 - x1) * np.maximum(0, y2 - y1)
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
        inter = np.maximum(0, xx2 - xx1) * np.maximum(0, yy2 - yy1)
        iou = inter / (areas[i] + areas[order[1:]] - inter + 1e-6)
        inds = np.where(iou <= thr)[0]
        order = order[inds + 1]
    return keep
