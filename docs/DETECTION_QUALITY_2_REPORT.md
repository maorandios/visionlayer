# Detection Quality 2.0

Date: 19 December 2026.  
This phase measured detector recall after Detection & Tracking Reliability 1.0. Tracking, conservative vehicle merge, finite-line crossing, zone semantics, metric deduplication, and rule deduplication were left unchanged while detector configurations were compared. The UI was not redesigned. Production data was not modified. No commit was made.

Detection is improved. It is not perfect.

## Runtime configuration drift

The Reliability 1.0 runtime was:

| Item | Active value before this phase |
| --- | --- |
| Model actually loaded | `yolox_s.onnx` |
| Input | 640×640 |
| Confidence | class floors, person/car/truck/bus 0.40 |
| Provider | CUDA on RTX 4050 |
| Live camera | Seattle Jackson |

The process log and `/api/v1/dev/runtime` both reported `yolox_s.onnx`. That is the model the running process had loaded.

### Why the runtime reverted

Phase 3.3.2 selected YOLOX-M at confidence 0.35. That selection was applied only by `data/eval_phase332/activate_winning.ps1`, which set `VISION_YOLOX_MODEL=yolox_m` and `VISION_YOLOX_CONF=0.35` in the current shell and then started the API.

A normal restart did not keep that selection:

1. `services/edge-api/scripts/dev_edge_start.ps1` did not set `VISION_YOLOX_*`.
2. `services/vision/runtime_config.py` defaulted `preferred_model` to `yolox_s` when the environment variable was unset.
3. With `VISION_YOLOX_CONF` unset, the detector used `CLASS_CONF`, including 0.40 for person and vehicles.
4. `visionlayer.db` stores cameras, rules, zones, and metrics. It does not store the detector model or thresholds.
5. Later service restarts, including the Reliability 1.0 session, therefore loaded YOLOX-S 640 / 0.40 again.

The stronger Phase 3.3.2 choice was never persisted. Any restart without the one-shot activation script silently returned to the code default.

### Persistence added in this phase

Selected detector settings are now stored in `data/config/detector_runtime.json`.

Precedence:

1. Explicit environment variables: `VISION_YOLOX_MODEL`, `VISION_YOLOX_CONF`, `VISION_PERSON_CONF`, `VISION_EXECUTION_PROVIDER`, `VISION_TILE_MODE`.
2. Persisted file `data/config/detector_runtime.json`.
3. Code default: `yolox_s`, class floors, provider `auto`.

Additional restart guards:

- If the preferred ONNX file is missing, load fails with `FileNotFoundError`. The runtime no longer falls through to another model file.
- If ONNX load fails while `prefer_onnx=True`, `create_detector` raises. It no longer silently substitutes `ScriptedDetector`.
- `dev_edge_start.ps1` prints the persisted config path at startup.

After the restart that activated the selected config, the process log recorded:

```text
loaded_onnx_model path=C:\VISIONLAYER\data\models\yolox_s_960.onnx input=(960, 960) ... using_cuda=True
```

A fresh process with `VISION_YOLOX_*` unset read the persisted file as `yolox_s_960`, confidence 0.35, person confidence 0.30, CUDA, tile mode none.

## Reliability mechanisms preserved

These were not changed while detector configurations were compared:

- Conservative vehicle deduplication (`VISION_VEHICLE_MERGE` default `conservative`).
- Two-second elapsed-time track retention (`lost_track_seconds=2.0`).
- Conservative lost-track recovery (`recover_lost_tracks=True`).
- Family-based ByteTrack.
- Finite line-segment crossing.
- Existing zone entry, exit, and dwell semantics.
- Independent spatial state per object.
- Existing metric and rule deduplication.

## Ground-truth dataset

Labels were written by inspecting source frames. System events were not used as labels. Low-confidence YOLOX-L 1280 overlays were coordinate hints only. CARS2 boxes were measured on highway-strip rulers. Billboard portraits on clip 0101 were rejected.

File: `data/detection-quality-2/ground_truth.json`.

| Sequence | Role | Frames | Objects | Conditions |
| --- | --- | --- | --- | --- |
| Jackson 45s | tuning | 8 | 70 | wet day, distant objects, partial occlusion |
| Clip 0101 | tuning | 4 | 207 | dense urban traffic, motorcycles |
| PEOPLE | tuning | 4 | 163 | dense overhead pedestrians |
| Day Jogja | tuning | 2 | 31 | daytime motorcycles and distant objects |
| Clip 30001 | validation | 4 | 153 | queued traffic, occlusion, people |
| Clip 32287 | validation | 4 | 107 | dense street pedestrians |
| CARS2 | validation | 5 | 10 | dusk aerial highway, small distant cars |
| CARS / cars_lot | validation | 4 | 6 | parking lot, partial-frame vehicles |
| Night Seattle | validation | 5 | 38 | night Jackson, Pike, Madison, glare |

Totals: 40 frames, 785 objects. Tuning 471, validation 314. Small 535, person 387, vehicle 398, occluded 425.

Jackson physical crossings used for spatial scoring remain the four Reliability 1.0 events:

1. Black sedan crosses entry line 2 near 20.5 s.
2. Bus 7104 crosses entry line 2 near 23.5 s.
3. Oncoming vehicle crosses exit line 2 near 27.1 s.
4. Second oncoming vehicle crosses exit line 2 near 30.4 s.

This is a sampled visual set, not a box label for every frame of every video.

## Model input and decoding check

Every tested ONNX file was loaded on CUDA. Runtime input matched the export. Output decoding used the Megvii letterbox path: BGR kept, pad 114, float32, no `/255`. `demo_postprocess` strides 8/16/32 matched the decoded tensor length.

| Model | Runtime input | ONNX output |
| --- | --- | --- |
| YOLOX-S/M/L/X | 640×640 | `[1, 8400, 85]` |
| S/M/L 960 | 960×960 | `[1, 18900, 85]` |
| S/M/L 1280 | 1280×1280 | `[1, 33600, 85]` |

YOLOX-X 960 and 1280 exports are not on disk, so X was measured only at 640. No X 960/1280 file was invented.

CARS2 failure is not a BGR/RGB swap, a `/255` error, or a wrong output shape. Those checks passed on the same runtime that later missed the aerial cars.

## Detector comparison

Dump scoring ran each model once at confidence 0.12, then applied class thresholds offline. Because NMS ran at the dump threshold, those numbers are approximate. Exact-threshold confirmation was run for the baseline, YOLOX-M 640, and the selected YOLOX-S 960 config.

Match rule: family-aware IoU 0.5.

### Dump comparison at person 0.30 / vehicle 0.35

| Model | Input | Mean dump infer | Tuning F1 | Validation F1 | Validation recall | Small recall | Person recall | Vehicle recall | Occluded recall | Night recall | CARS2 recall |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| YOLOX-S | 640 | 65 ms | 0.684 | 0.724 | 0.586 | 0.404 | 0.561 | 0.548 | 0.640 | 0.579 | 0.00 |
| YOLOX-M | 640 | 85 ms | 0.784 | 0.776 | 0.662 | 0.531 | 0.638 | 0.686 | 0.720 | 0.658 | 0.00 |
| YOLOX-L | 640 | 126 ms | 0.776 | 0.784 | 0.675 | 0.548 | 0.631 | 0.711 | 0.713 | 0.658 | 0.00 |
| YOLOX-X | 640 | 205 ms | 0.781 | 0.810 | 0.713 | 0.576 | 0.664 | 0.719 | 0.753 | 0.684 | 0.00 |
| YOLOX-S | 960 | 93 ms | 0.833 | 0.820 | 0.726 | 0.664 | 0.770 | 0.731 | 0.821 | 0.684 | 0.00 |
| YOLOX-M | 960 | 122 ms | 0.837 | 0.830 | 0.755 | 0.686 | 0.798 | 0.739 | 0.840 | 0.658 | 0.00 |
| YOLOX-L | 960 | 175 ms | 0.853 | 0.860 | 0.803 | 0.731 | 0.796 | 0.814 | 0.854 | 0.737 | 0.10 |
| YOLOX-S | 1280 | 115 ms | 0.848 | 0.837 | 0.768 | 0.742 | 0.837 | 0.756 | 0.861 | 0.658 | 0.10 |
| YOLOX-M | 1280 | 173 ms | 0.884 | 0.870 | 0.828 | 0.817 | 0.889 | 0.827 | 0.906 | 0.711 | 0.00 |
| YOLOX-L | 1280 | 264 ms | 0.916 | 0.904 | 0.873 | 0.877 | 0.928 | 0.887 | 0.922 | 0.816 | 0.10 |

The baseline row uses the previous class floors, equivalent to 0.40 / 0.40. Raising resolution helped more than moving from S to M/L/X at 640.

Lowering thresholds to 0.25 / 0.25 raised dump F1 on several models, and also raised prediction count. Selection used verified correctness, not detection count.

### Exact-threshold confirmation on all 785 objects

| Config | Precision | Recall | F1 | Small recall | Person recall | Vehicle recall | Occluded recall | CARS2 recall | TP / FP / FN |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| YOLOX-S 640, class floors 0.40 | 0.958 | 0.552 | 0.700 | 0.406 | 0.561 | 0.543 | 0.638 | 0.00 | 433 / 19 / 352 |
| YOLOX-M 640, 0.35 / 0.35 | 0.951 | 0.665 | 0.783 | 0.533 | 0.638 | 0.691 | 0.722 | 0.00 | 522 / 27 / 263 |
| YOLOX-S 960, person 0.30 / vehicle 0.35 | 0.923 | 0.753 | 0.830 | 0.665 | 0.770 | 0.736 | 0.824 | 0.00 | 591 / 49 / 194 |

YOLOX-S 960 recovered 158 more true objects than the baseline and added 30 false positives. Precision stayed above 0.92.

## End-to-end spatial evaluation

Tracker and spatial settings were frozen. Each viable config was replayed on the authorized clips.

Confirmed line-crossing score is against the four annotated Jackson finite-line events. Extra Jackson crossings in the tables below are the same vehicles crossing the lower production lines, not duplicate counts of the four annotated events.

| Config | Jackson infer | Jackson tracks / fragments | Annotated crossing recall / precision | Missed annotated events | Counting error | 0101 fragments | 30001 crossings | CARS2 tracks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S 640 baseline | 25 ms | 15 / 2 | 1.0 / 1.0 | 0 | 0 | 15 | 25 | 0 |
| M 640 0.35 | 68 ms | 17 / 3 | 1.0 / 1.0 | 0 | 0 | 44 | 28 | 5 |
| S 960 0.30/0.35 | 100 ms | 21 / 3 | 1.0 / 1.0 | 0 | 0 | 54 | 28 | 9 |
| S 1280 | 141 ms | 38 / 17 | 1.0 / 1.0 | 0 | 0 | 66 | 29 | 17 |
| M 960 | 128 ms | 23 / 4 | 1.0 / 1.0 | 0 | 0 | 70 | 29 | 6 |
| L 960 | 193 ms | 26 / 4 | 1.0 / 1.0 | 0 | 0 | 69 | 29 | 8 |
| M 1280 | 207 ms | 26 / 1 | 1.0 / 1.0 | 0 | 0 | 105 | 30 | 18 |
| L 1280 | 328 ms | 29 / 3 | 1.0 / 1.0 | 0 | 0 | 105 | 28 | 14 |

South-lane zone enter and exit on Jackson remained present for the baseline and for YOLOX-S 960. The selected config recorded south-lane enter/exit for the two oncoming vehicles. Full-FOV zone appearances increased because more objects were detected.

32287 measurement-line crossings rose from 0 on the baseline to 2 on YOLOX-S 960. That line is a lab measurement line, not a Jackson production line.

Dense-clip fragmentation rose when recall rose. On clip 0101, fragments went from 15 to 54. That is a tracking cost of the extra detections. The merge and tracker settings were not retuned in this phase.

Security-alert accuracy was assessed only through the spatial events that feed the existing rules. The four annotated Jackson crossings that would trigger line rules were preserved, with no duplicate annotated count. A full production rule replay was not run, because that would write new production events. After the live restart, the Jackson worker created 0 events during the inspection window. The inspected live frames showed distant traffic and one sidewalk pedestrian; no vehicle was observed crossing the short production segments in those frames. Live event latency therefore has no sample.

## Before and after accuracy

Exact frame-level detection, same 40 frames:

| Metric | Before: S 640 / 0.40 | After: S 960 / person 0.30 / vehicle 0.35 |
| --- | --- | --- |
| Precision | 0.958 | 0.923 |
| Recall | 0.552 | 0.753 |
| F1 | 0.700 | 0.830 |
| Small-object recall | 0.406 | 0.665 |
| Person recall | 0.561 | 0.770 |
| Vehicle recall | 0.543 | 0.736 |
| Occluded recall | 0.638 | 0.824 |
| Night recall, dump | 0.579 | 0.684 |
| CARS2 recall | 0.00 | 0.00 |

Spatial events on the Jackson 45 s clip:

| Metric | Before | After |
| --- | --- | --- |
| Annotated finite-line recall | 1.0 | 1.0 |
| Annotated finite-line precision | 1.0 | 1.0 |
| Missed annotated crossings | 0 | 0 |
| Duplicate annotated crossings | 0 | 0 |
| Counting error | 0 | 0 |
| Jackson tracks / fragments | 15 / 2 | 21 / 3 |
| South-lane zone enter/exit | present | present |

The spatial events that Reliability 1.0 already counted correctly stayed correct. The detection gain is recall of smaller and more distant objects, not a change in those four crossing decisions.

## CARS2 investigation

CARS2 is 2560×1440 aerial dusk highway footage. Mean luminance is about 51. Annotated cars are about 70–90 px wide and 35–45 px tall.

Checks performed before treating this as a model limit:

- Frame shape and decode were correct.
- Each model’s ONNX input matched 640, 960, or 1280.
- Output tensors were `[1, 8400, 85]`, `[1, 18900, 85]`, or `[1, 33600, 85]`.
- Preprocess stayed Megvii letterbox, BGR, pad 114, no `/255`.
- A highway-strip crop was run so the cars occupied more of the network input.

On the t=9.6 s frame, full-frame S/M/L 640 found 0 cars. The highway crop with S/M/L 640 still found 0. M 1280 crop found only the left dark car, confidence 0.43. L 1280 full frame and crop found that same car, confidence 0.64 / 0.30. The other three cars remained missed.

Selected YOLOX-S 960 produced a few CARS2 tracks over the clip, but frame-level CARS2 recall on the annotated set stayed 0.0 and no CARS2 crossing was confirmed. Higher resolution and larger YOLOX variants recover at most one of the four visible cars. That is still an open detector-recall failure.

## Performance on the RTX 4050, one camera

Accuracy was the selection priority. Image quality and detection frequency were not reduced to save resources.

Dump and clip timings:

| Config | Dump mean infer | Jackson e2e infer | Live suitability on this machine |
| --- | --- | --- | --- |
| S 640 | 65 ms | 25 ms | Previously about 9–10 FPS |
| M 640 | 85 ms | 68 ms | Previously about 9–10 FPS |
| S 960 | 93 ms | 100 ms | Selected; live rate below 10 FPS |
| S 1280 | 115 ms | 141 ms | Borderline to slow |
| M 960 | 122 ms | 128 ms | Slow for 10 FPS |
| L 640 | 126 ms | not selected | Slow |
| M 1280 | 173 ms | 207 ms | Too slow; 0101 fragments 105 |
| L 960 | 175 ms | 193 ms | Too slow |
| X 640 | 205 ms | not selected | Too slow |
| L 1280 | 264 ms | 328 ms | Too slow; 0101 fragments 105 |

Live Seattle Jackson after the selected restart, CUDA, `yolox_s_960.onnx`:

| Metric | Measured |
| --- | --- |
| Detection FPS target | 10 |
| Detection FPS actual | 4.1–7.7 in the two-minute sample; later samples 2.9–6.0 while the UI preview was active |
| Mean inference | 94–106 ms |
| Last inference | 50–193 ms |
| Pipeline latency p50 / p95 | about 300–375 ms / 420–730 ms |
| Event latency | no live event in the inspection window |
| Frame age | 0.00–0.70 s |
| Analysis frame age | 0–219 ms |
| Dropped analysis frames | queue overflow; 671 to 1108 during the two-minute sample |
| VRAM | about 430–496 MB reported used of 6141 MB |
| RAM | 81–89% used; about 1.8–3.0 GB available |
| API process private memory | about 2.5 GB |

YOLOX-S 960 is the best measured accuracy that still recovered the four annotated Jackson crossings. It is also slower than the 10 FPS live target on this laptop while the UI is open. The two-second elapsed track window does not shrink when FPS drops, which protects identity across short gaps. Queue overflow means some frames are never analyzed. Configurations at 1280, L 960, and X 640 are too slow to preserve reliable live movement and crossing on this machine.

## Selected configuration

```json
{
  "preferred_model": "yolox_s_960",
  "conf_threshold": 0.35,
  "person_conf": 0.30,
  "execution_provider": "cuda",
  "tile_mode": "none",
  "input_size": [960, 960]
}
```

Why this config:

- Exact recall rose from 0.552 to 0.753 and F1 from 0.700 to 0.830.
- Small-object recall rose from 0.406 to 0.665.
- Person recall rose from 0.561 to 0.770.
- Vehicle recall rose from 0.543 to 0.736.
- Precision remained 0.923.
- The four annotated Jackson crossings stayed at recall 1.0 and precision 1.0.
- Larger or higher-resolution models scored higher on frames, then became too slow and increased dense-traffic fragmentation.

YOLOX-M 640 remains the faster alternative if live 10 FPS becomes more important than the extra recall. It was not selected because exact recall was 0.665 against 0.753 for S 960.

## Live Seattle Jackson validation

After restart, the live worker loaded `yolox_s_960.onnx`, input 960×960, CUDA, camera online.

On the inspected live frame, the selected detector found the right-sidewalk pedestrian, the near white SUV, the darker vehicle behind it, and several mid-distance cars. Remaining misses on that same frame:

- A distant pedestrian walking the right sidewalk in the glare.
- A far car with brake lights near the vanishing point.
- Additional parked cars further up the left curb.

Night glare, distant people, and small far vehicles are still incomplete. CARS2 remains undetected at the selected operating point.

## Model alternatives

All tested YOLOX configurations remained insufficient for CARS2, and live S 960 still misses distant Jackson objects. No other detector family was integrated.

If a later phase is approved, the candidates to measure are:

| Family | Why consider it | License / export / TensorRT / NVIDIA deployment |
| --- | --- | --- |
| YOLO11 / YOLOv8 | Strong small-object ecosystem and ONNX export | Ultralytics AGPL must be reviewed before product use |
| RT-DETR | Better dense and occluded scenes in published results | ONNX export exists; heavier than YOLOX-S 960 |
| NVIDIA TAO / PeopleNet | TensorRT and Jetson-oriented deployment | NVIDIA license; detection contract differs from current YOLOX decode |

This machine already exposes TensorRT, CUDA, and CPU ONNX Runtime providers. Any replacement still needs the same ground-truth and end-to-end crossing measurement used here.

## Regression results

Passed:

- Vision unit tests: 92.
- Edge-API spatial, line, zone, rule, metric, and ground-truth tests: 127.

One vision test, `test_onnx_runtime_receives_configured_threads`, failed after CUDA was persisted because the test mocks a CPU-only ONNX Runtime. The test now forces CPU for that thread-wiring check. The detector, tracker, merge, and spatial mechanisms were not changed by that test isolation.

Reliability defaults remain conservative merge, 2.0 s lost-track retention, and conservative recovery.

## Rollback

To restore the previous live detector without changing tracking or spatial code:

1. Edit `data/config/detector_runtime.json` to:

```json
{
  "preferred_model": "yolox_s",
  "conf_threshold": null,
  "person_conf": null,
  "execution_provider": "auto",
  "tile_mode": "none"
}
```

   Or delete that file. With no file and no `VISION_YOLOX_*` variables, the code default is YOLOX-S and class floors.

2. Unset `VISION_YOLOX_MODEL`, `VISION_YOLOX_CONF`, and `VISION_PERSON_CONF` if they are set.
3. Restart the API with `services/edge-api/scripts/dev_edge_start.ps1`.
4. Confirm the process log loads `yolox_s.onnx` at 640×640.

Environment variables still override the file. Setting `VISION_YOLOX_MODEL=yolox_m` and `VISION_YOLOX_CONF=0.35` restores the Phase 3.3.2 shell selection for that process only.

Reliability rollback is unchanged: `VISION_VEHICLE_MERGE=legacy`, and tracker `lost_track_seconds=None` with `recover_lost_tracks=False`.

Do not restore the production database to roll back the detector.

## Remaining limitations

- Detection is not perfect. 194 annotated objects were still missed by the selected config.
- CARS2 aerial dusk cars remain undetected at the selected operating point.
- Distant Jackson pedestrians and far vehicles are still missed in live frames.
- Live analysis FPS stayed below the 10 FPS target, with queue-overflow drops.
- Dense-clip track fragmentation rose with recall.
- Security-alert accuracy was not fully replayed against production rules.
- The ground truth is a sampled visual set, not every frame.

## Service state

The application was left running locally: UI on port 3000, API on port 8024, MediaMTX on port 8554. Seattle Jackson was online on `yolox_s_960.onnx`. No commit was made.
