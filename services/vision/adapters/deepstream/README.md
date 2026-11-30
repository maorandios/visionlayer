# DeepStream adapter (replay skeleton)

**Status:** Replay transport implemented. **Native DeepStream / Jetson is NOT implemented.**

No imports of `pyds`, CUDA, TensorRT, GStreamer, or NvDCF.

## Architecture

```text
JSONL fixture  (today)          future Jetson
     │                                │
     ▼                                ▼
DeepStreamJsonlSource          NvDsBatchMeta / pyds probe
     │                                │
     └────────────┬───────────────────┘
                  ▼
         DeepStreamFrameMetadata  (models.py)
                  ▼
              mapper.py
                  ▼
         Unified Detection  (detection_contract)
                  ▼
         boundary.py → DetectionPipeline → Spatial → Metrics / Rules
```

## What future native code replaces

**Only** the metadata source / probe:

| Today | Future |
|-------|--------|
| `replay/deepstream_jsonl_source.py` | Gst buffer → `NvDsBatchMeta` → frame/object meta → `DeepStreamFrameMetadata` |
| `transport="replay"` | `transport="native"` |

**Do not rewrite:** `mapper.py`, Detection contract, DetectionPipeline, Spatial Engine.

Conceptual native path:

```text
GstBuffer → NvDsBatchMeta → NvDsFrameMeta → NvDsObjectMeta
  → fill DeepStreamFrameMetadata / DeepStreamObjectMetadata
  → mapper.map_frame_to_detections()
  → VisionLayer Detection (source="deepstream")
```

## Coordinate space

Mapper output bbox is **full original camera frame** `[x1,y1,x2,y2]`.

Native DeepStream **must** undo streammux scale / resize / letterbox / padding
before mapping. Replay fixtures already use full-frame coordinates.

## Class IDs

Pass a per-detector `class_id_map` into `DeepStreamVisionBackend`. Default for
replay fixtures is COCO-subset in `class_mapping.DEEPSTREAM_REPLAY_CLASS_ID_MAP`.
Do not assume those IDs for future RF-DETR / TensorRT engines.

Unknown class IDs are **skipped** (diagnostic counter) — never mapped to
`vehicle` or a generic `object`.

## Track IDs

`object_id` → `track_id`. NvDCF IDs are stream/session scoped. No ReID merge.

## Enable via boundary

```bash
VISION_BACKEND=deepstream_replay
VISION_DEEPSTREAM_FIXTURE=/path/to/fixture.jsonl
```

Default remains YOLOX + ByteTrack (`VISION_BACKEND=development`).

## Health honesty

- replay: `status=ready`, `native_runtime_available=false`
- native without SDKs: `status=unavailable`, reason documented
