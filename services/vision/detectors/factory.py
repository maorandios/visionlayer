"""Detector factory for isolated experiments.

Production live/lab construction remains ``lab_api.create_detector`` and stays
on YOLOX unless an explicit experimental caller uses this factory.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from detectors.yolox_onnx import YoloxOnnxDetector

ROOT = Path(__file__).resolve().parents[3]
MODELS = ROOT / "data" / "models"
CACHE = ROOT / "data" / "reliability-2-6" / "models"

LOCAL_RTDETR = {
    "PekingU/rtdetr_v2_r18vd": CACHE / "rtdetr_v2_r18vd",
    "PekingU/rtdetr_v2_r50vd": CACHE / "rtdetr_v2_r50vd",
    "PekingU/rtdetr_r50vd": CACHE / "rtdetr_r50vd",
    "rtdetr_v2_r18vd": CACHE / "rtdetr_v2_r18vd",
    "rtdetr_v2_r50vd": CACHE / "rtdetr_v2_r50vd",
    "rtdetr_r50vd": CACHE / "rtdetr_r50vd",
}


def create_benchmark_detector(spec: dict[str, Any]):
    kind = str(spec["kind"]).lower()
    conf = float(spec.get("conf", 0.35))
    person_conf = spec.get("person_conf")
    person_conf = float(person_conf) if person_conf is not None else None
    if kind == "yolox":
        model = spec.get("model") or "yolox_s_960.onnx"
        path = Path(model)
        if not path.is_file():
            path = MODELS / model
        input_size = spec.get("input_size")
        kwargs: dict[str, Any] = {
            "execution_provider": spec.get("provider") or "cuda",
            "conf_threshold": conf,
            "score_threshold": conf,
            "uniform_threshold": True,
            "person_conf": person_conf if person_conf is not None else conf,
        }
        if input_size:
            kwargs["input_size"] = tuple(input_size)
        return YoloxOnnxDetector(path, **kwargs)
    if kind in {"rtdetr", "rtdetrv2"}:
        from detectors.rtdetr_hf import RtDetrHfDetector

        model_id = spec["model_id"]
        local = LOCAL_RTDETR.get(str(model_id))
        load_id = str(local) if local is not None and local.is_dir() else str(model_id)
        return RtDetrHfDetector(
            load_id,
            conf_threshold=conf,
            person_conf=person_conf,
            cache_dir=CACHE,
            revision=spec.get("revision"),
        )
    if kind == "peoplenet":
        from detectors.peoplenet_onnx import PeopleNetOnnxDetector

        path = Path(spec.get("model") or (CACHE / "resnet34_peoplenet_int8.onnx"))
        return PeopleNetOnnxDetector(
            path,
            conf_threshold=conf,
            person_conf=person_conf,
            execution_provider=spec.get("provider") or "cuda",
        )
    if kind == "rfdetr":
        from detectors.rfdetr_adapter import RfDetrDetector

        return RfDetrDetector(
            spec.get("size") or "small",
            conf_threshold=conf,
            person_conf=person_conf,
        )
    if kind == "yolo11":
        from detectors.yolo11_adapter import Yolo11Detector

        weights = Path(spec["weights"])
        if not weights.is_file():
            weights = CACHE / spec["weights"]
        return Yolo11Detector(
            weights,
            conf_threshold=conf,
            person_conf=person_conf,
            imgsz=int(spec.get("imgsz") or 640),
        )
    raise ValueError(f"unknown detector kind: {kind}")
