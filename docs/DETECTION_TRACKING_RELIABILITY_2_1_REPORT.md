# Detection & Tracking Reliability 2.1

Date: 19 December 2026.  
This phase measured end-to-end counting and rule accuracy after Detection Quality 2.0. The persisted YOLOX-S 960 baseline was kept. Detector resolution and class floors were not reduced. The UI was not redesigned. Production event history was not modified. No commit was made.

The objective was operational correctness: real crossings, directions, false alerts, and live stability. Sampled detector recall from Quality 2.0 is not treated as counting accuracy.

## Baseline preserved

Active and rollback detector files are identical:

| Item | Value |
| --- | --- |
| Model | `yolox_s_960` |
| Input | 960×960 |
| Provider | CUDA |
| Vehicle / default confidence | 0.35 |
| Person confidence | 0.30 |
| Vehicle merge | conservative |
| Track retention | 2.0 s elapsed time |
| Lost-track recovery | conservative, enabled |

Files:

- `data/config/detector_runtime.json`
- `data/reliability-2-1/rollback_detector_runtime.json`

Quality 2.0 raised sampled exact recall from 55.2% to 75.3%. That gain did not by itself establish live counting accuracy.

## What changed in this phase

Two software changes were kept:

1. Live analysis is decoupled from SQLite commit contention. The ordered rules queue is bounded at 8 (`VL_LIVE_RULES_QUEUE_MAX`, default 8). Counting work waits rather than being dropped. The analysis queue remains bounded at 2. Frames older than 1.5 s are discarded.
2. A person line-cross is suppressed when that person box overlaps a motorcycle or bicycle in the same observation batch. The two-wheeler crossing is kept. Pedestrians who are not overlapping a two-wheeler are unchanged. Tracker association, finite-line semantics, and zone semantics were not changed.

The rider-split change is evidence-supported. On the S 960 real-time replay it removed 9 false person crossings:

- clip 0101: 3 rider boxes counted as people
- clip 30001: 5 rider boxes counted as people
- clip 4fa5: 1 overlapping person/bicycle duplicate

True matches stayed 77 / 128. Recall stayed 0.602. Incorrect crossings fell from 17 to 9.

## Independent ground truth

Labels were written from source frames only. System events were not used as labels.

A crossing counts only when ground contact traverses the finite evaluation segment. Standing on the line, walking beside it, passing beyond an endpoint, body overlap without wheel or foot traversal, and objects already across at t=0 do not count.

File: `data/reliability-2-1/crossing_gt.json`

| Sequence | Role | Annotated crossings | Conditions |
| --- | --- | --- | --- |
| jackson_45s | tuning | 8 | wet day, bus + car, opposing directions, two lines per vehicle |
| jackson_40s | validation | 2 | two cars toward camera |
| clip_0101 | tuning | 29 | dense two-way traffic, motorcycles, stationary SUV on the line |
| people | tuning | 21 | overhead pedestrian flow, mill group standing on the line |
| clip_30001 | validation | 27 | dense motorcycles and taxis, sidewalk cyclist outside the finite segment |
| clip_32287 | validation | 0 | crowded street; near feet stay below the drawn line |
| cars2 | validation | 0 | night/dusk aerial; vehicles stay on the carriageway |
| cars_lot | validation | 0 | body overlap without wheel traversal |
| clip_4fa5 | validation | 41 | dense plaza, simultaneous opposing flow, occlusion, stationary people |

Total: **128** independently annotated crossings, **62** people and **66** vehicles. Tuning sequences contain 58 crossings. Held-out sequences contain 70. Jackson alone is 10 crossings and is not used as a general accuracy claim.

Matching window: 0.8 s, same line, same family. Motorcycles and bicycles are matched separately from cars, trucks, buses, pickups, and taxis. Opposite-direction leftovers count as wrong-direction only when the pair is unique in the window, so simultaneous two-way traffic is not auto-paired.

## Isolated full-pipeline replay

Replay path: Detection → Tracking → Spatial Events → Rules → Metrics → Database → API.

Each sequence used an ephemeral SQLite database under `data/reliability-2-1/replay_db/`. Production `visionlayer.db` stayed at **10925** events, latest `2026-12-19 16:15:48`.

Real-time pacing was used for the operating comparison. Replay JSON:

- before rider-split: `replay_yolox_s_960_rt_before.json`, `replay_yolox_m_rt_before.json`
- after rider-split: `replay_yolox_s_960_rt_after.json`, `replay_yolox_m_rt_after.json`

### Crossing accuracy after the rider-split fix

S 960 real-time, 128 annotated crossings:

| Split | GT | System | True | Missed | Incorrect | Duplicate | Wrong direction | Precision | Recall | Count error | Latency p50 / p95 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Overall | 128 | 115 | 77 | 44 | 9 | 22 | 7 | 0.670 | 0.602 | −13 | 0.14 s / 0.68 s |
| People | 62 | 57 | 36 | 24 | 4 | 15 | 2 | 0.632 | 0.581 | −5 | 0.13 s / 0.68 s |
| Vehicles | 66 | 58 | 41 | 20 | 5 | 7 | 5 | 0.707 | 0.621 | −8 | 0.16 s / 0.68 s |
| Tuning | 58 | 51 | 37 | 15 | 4 | 4 | 6 | 0.725 | 0.638 | −7 | 0.14 s / 0.58 s |
| Held-out | 70 | 64 | 40 | 29 | 5 | 18 | 1 | 0.625 | 0.571 | −6 | 0.14 s / 0.68 s |

Before the rider-split fix, S 960 produced 124 crossings, precision 0.621, recall 0.602, 17 incorrect events, and people count error +4. The earlier total count looked closer to 128 because false rider-person events offset missed vehicles. After the fix, false person alerts fell and the remaining count error is missed objects plus duplicates.

Jackson 45 s and Jackson 40 s remain exact on this set: 8/8 and 2/2, correct directions, no duplicates.

### Sequence notes

- **0101.** Stationary white SUV sits on the yellow line for the whole clip and is not a crossing. Left-lane motorcycles at about 5.7 s, 10.4 s, and 11.4 s are real `b_to_a` crossings. The right-lane motorcycle at 2.88 s is going away (`a_to_b`); both models still emit `b_to_a`. Rider-person events are gone after the fix. Remaining errors are missed vehicles, one duplicate car, and wrong-direction motorcycle/car pairs.
- **people.** Mill group on the left stands on or near the line and is not counted. Walking down/toward camera is `b_to_a`; walking up/away is `a_to_b`. Late events at 13.32 s and 13.44 s are incorrect: those walkers are still below the line.
- **30001.** Yellow taxi and left black SUV are still straddling at t=0.00 and finish crossing by t=0.48. The right white SUV is still straddling at t=15.84 and is not counted. The left-sidewalk cyclist is outside the finite segment. After the fix, person-class crossings on this clip are 0. Remaining misses are simultaneous vehicles and motorcycles.
- **32287.** Near pedestrian feet stay well below the line. S 960 still emits one person crossing at 4.938 s. M 640 emits none.
- **cars2 / cars_lot.** Zero crossings is the correct operational result.
- **4fa5.** Standing pair and the woman at the left kiosk are not crossings. The dense group at t=1.0 s is still under-counted. Several track IDs recross, which is counted as duplicate when a second event falls inside the match window of an already matched person.

## Rules, zones, occupancy, dwell, ledger

Isolated replay emitted line-cross, zone-enter, and zone-exit events into a temporary database and served them through the same event path used by the API reader in the harness.

| Check | S 960 after | Result |
| --- | --- | --- |
| Jackson 45 s line events | 8 | matches 8 annotated crossings |
| Jackson 45 s zone enter / exit | 4 / 4 | matches 4 vehicles through the zone |
| Jackson 40 s line events | 2 | matches 2 annotated crossings |
| Duplicate event IDs | 0 | ledger/event IDs unique |
| Metric ledger rows | 1663 | written only to the isolated DB |
| 32287 false person crossing | 1 | remaining false alert |
| 0101 / 30001 rider-person alerts | 0 | removed by the rider-split fix |

Rule precision and recall follow the crossing scores above, because the evaluated security rules on these sequences are the line-cross and zone rules attached to the same objects. Simultaneous crossings remain independent per track: `test_two_simultaneous_crossings_are_independent`, `test_three_simultaneous_crossings_are_independent`, and `test_five_simultaneous_crossings_are_independent` still pass.

Finite-line and zone semantics were not changed. Endpoint rejection, jitter suppression, intentional return crossing, and unconfirmed-track rejection tests passed.

## Temporal tracking

Identity quality was measured on continuous sequences, not isolated frames. Fragmentation is the replay proxy: a new track that overlaps a recently lost track at IoU ≥ 0.25. Counts are normalized by independently estimated real trajectories.

| Sequence | Trajectories | S 960 fragments | Fragments / trajectory | M 640 fragments | M 640 / trajectory |
| --- | --- | --- | --- | --- | --- |
| jackson_45s | 12 | 3 | 0.25 | 3 | 0.25 |
| jackson_40s | 8 | 0 | 0.00 | 0 | 0.00 |
| clip_0101 | 35 | 54 | 1.54 | 46 | 1.31 |
| people | 31 | 3 | 0.10 | 4 | 0.13 |
| clip_30001 | 40 | 2 | 0.05 | 3 | 0.08 |
| clip_32287 | 50 | 16 | 0.32 | 11 | 0.22 |
| cars2 | 4 | 0 | 0.00 | 2 | 0.50 |
| cars_lot | 6 | 9 | 1.50 | 2 | 0.33 |
| clip_4fa5 | 80 | 110 | 1.38 | 83 | 1.04 |

Jackson 40 s track 1 at 0.355 s and track 3 at 2.723 s are two different cars, not an identity switch of the first SUV.

Fragmentation is concentrated in dense 0101 and 4fa5. Higher S 960 recall produces more tracks, which is why the raw fragment count rose in Quality 2.0. After normalization, the dense-scene problem remains. The observed causes are detection instability and short observation gaps under dense overlap, plus processing cadence when live FPS falls. There is no MOT identity-switch table that would justify loosening association or recovery. Tracker settings were left unchanged.

## S 960 versus M 640

Same real-time-paced sequences, same geometry, same rider-split rule.

| Config | Crossings | True | Precision | Recall | People P / R | Vehicles P / R | Held-out P / R | Count error |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S 960 after | 115 | 77 | 0.670 | 0.602 | 0.632 / 0.581 | 0.707 / 0.621 | 0.625 / 0.571 | −13 |
| M 640 after | 112 | 76 | 0.679 | 0.594 | 0.648 / 0.565 | 0.707 / 0.621 | 0.623 / 0.543 | −16 |

Vehicle scores are identical. M 640 is slightly higher on overall precision and lower on recall, including held-out people. M 640 also leaves one person crossing on 30001. That is not a meaningful operational improvement. **YOLOX-S 960 stays active.**

## Live pipeline latency

Measured on Seattle Jackson, CUDA, `yolox_s_960.onnx`, RTX 4050 Laptop GPU.

### Stage latency, clean idle after the queue bound

From `live_r21_q8_idle.json`, preview encodes 0, RAM 84.3%:

| Stage | p50 |
| --- | --- |
| Preprocess | 4.7 ms |
| GPU inference | 39.1 ms |
| Post-process | 4.9 ms |
| Infer total | 49.5 ms |
| Tracking | 0.8 ms |
| Overlay copy | 1.2 ms |
| Rules wait | 20.1 ms |
| DB load | 3.2 ms |
| Spatial + rules | 2.0 ms |
| Metrics | 9.5 ms |
| DB commit | 3.6 ms |
| Pipeline | 78 ms p50 / 94 ms p95 |

Decode and acquisition are outside the analysis thread. Received FPS was about 29–31. Analysis queue max is 2. Rules queue max is 8. JPEG preview is rate-limited to 10 FPS and is encoded only when requested.

### UI comparison after the queue bound

| Mode | Detection FPS mean | Infer mean | Drop delta | Queue max | Notes |
| --- | --- | --- | --- | --- | --- |
| Browser / poller closed | 9.46 | 54.8 ms | 0 | 0 | `live_r21_q8_idle.json` |
| Overview-style poll, 1 s | 9.18 | 54.3 ms | 0 | 0 | `live_r21_q8_overview.json` |
| Focused camera, no overlay | 8.93 | 53.9 ms | 0 | 0 | poll 0.12 s |
| Focused camera, overlays | 8.64 | 53.5 ms | 0 | 0 | JPEG overlay poll |
| Overlay + analytics | 9.12 | 53.4 ms | 0 | 0 | poll p50 83 ms |
| Overlay + analytics + metrics | 6.92 | 53.5 ms | 0 | 0 | camera reconnecting; not a clean metrics sample |

UI activity correlates with a modest FPS drop, about 0.3–0.8 FPS, when the machine is otherwise healthy. The Quality 2.0 collapse to 2.9–7.7 FPS with hundreds of overflow drops was mainly the analysis thread blocking on unbounded rules/SQLite work while the UI polled. After the bounded rules queue, that overflow stopped in the clean q8 samples.

### Later samples under higher laptop load

After isolated GPU replay and an API restart, the same S 960 process was slower:

| Mode | FPS mean | Infer mean | Drop delta | RAM | Preview |
| --- | --- | --- | --- | --- | --- |
| Restart idle, no new preview requests during the 16 s window | 7.13 | 112.2 ms | 36 | 86.9–88.1% | requests stayed at 52 |
| Overlay + analytics | 6.84 | 111.6 ms | 40 | — | poll p50 217 ms |
| Overlay + analytics + metrics | 4.89 | 117.2 ms | 80 | — | poll p50 274 ms |

Idle restart stage p50: preprocess 22.3 ms, GPU infer 43.6 ms, post-process 22.3 ms, metrics 41.1 ms, DB commit 15.0 ms, rules wait 86.1 ms, pipeline 360 ms p50. Analysis queue hit its bound of 2. Rules enqueue wait p50 stayed 0.0 ms, so the rules queue was not the stall. The extra cost is CPU preprocess/post-process, metrics, and commit under RAM pressure, plus UI JPEG/analytics polling when those requests are active.

VRAM telemetry matched `nvidia-smi` within about 0–4 MB in the clean samples and within 1 MB in the restart samples. Reported used VRAM moved between about 438 MB and 647 MB across the session as the CUDA session warmed or reloaded; the API figure tracked the driver figure.

### Laptop limits versus software bottlenecks

Laptop limits on this machine:

- RTX 4050 Laptop GPU, 6141 MB
- RAM typically 84–90% used, about 1.5–3.3 GB available
- S 960 live target 10 FPS is not consistently met
- Public RTSP can stall and reconnect; one restart sample went offline with `read_stall` / `stream_not_found` before recovering

Software bottlenecks that were measured:

- Quality 2.0 live path let rules/SQLite work stall analysis and overflow the 2-frame queue
- JPEG overlay and analytics polling add CPU and encode cost
- Metrics reads add further DB contention
- Rider boxes were counted as extra people

Software changes kept the queues bounded and removed the rider double-count. Detector resolution was not lowered to chase FPS.

## Acceptance

| Requirement | Result |
| --- | --- |
| No material increase in false or duplicate security alerts | Incorrect crossings fell from 17 to 9 after the rider-split fix. Duplicate event IDs remained 0. One 32287 false person alert remains on S 960. |
| Improved counting under simultaneous movement | Rider/motorcycle pairs no longer emit two crossings. Dense plaza and simultaneous vehicle misses remain. |
| Stable bounded queues | Analysis queue max 2. Rules queue max 8. Clean q8 samples had drop delta 0. Later loaded samples still overflow when analysis FPS falls. |
| Independent per-object rule and metric processing | Simultaneous-crossing tests pass. Replay events remain per track. |
| No finite-line or zone regression | Existing line and zone tests passed. Jackson 45 s zone enter/exit stayed 4/4. |
| Full regression tests | edge-api: 360 passed, 6 skipped. vision: 92 passed. |

## Remaining limitations

- Held-out crossing recall is 0.571 on S 960. This is not general high accuracy.
- Dense plaza flow at t=1.0 s on clip 4fa5 is still under-counted.
- Several 0101 and 30001 vehicles and motorcycles are missed when objects cross together.
- 0101 motorcycle direction is still wrong on the 2.88 s right-lane rider.
- S 960 still emits one false 32287 crossing.
- Duplicate person events remain on 4fa5 when tracks fragment and recross.
- cars2 detector recall remains poor; no crossing was expected or produced.
- Live 10 FPS is not stable on this laptop when RAM is high or the UI is polling metrics.
- No independent MOT identity-switch annotation was available beyond the fragment proxy and visual track review.

## Rollback

Detector rollback, if a later change replaces the current file:

1. Copy `data/reliability-2-1/rollback_detector_runtime.json` over `data/config/detector_runtime.json`.
2. Restart the edge API with `VISION_YOLOX_*` unset so the persisted S 960 file is loaded.

Current rollback file is the same S 960 baseline. Quality 2.0 rollback to YOLOX-S 640 / class floors is a separate earlier restore and is not the 2.1 baseline.

Rider-split rollback: remove the person overlap suppression in `services/edge-api/app/domain/pipeline/detection_pipeline.py` and restart the API.

Queue rollback: set `VL_LIVE_RULES_QUEUE_MAX` only if a later measurement shows the bound of 8 is harmful. Do not restore production history. The production event table was not written by this phase.

## Runtime left running

Checked again at 22:44 local time:

- UI: `http://127.0.0.1:3000`, listening
- API: `http://127.0.0.1:8024`, pid 29516
- MediaMTX: `127.0.0.1:8554`, listening
- Live camera: online, detection FPS 8.85
- Live model: `yolox_s_960.onnx`, CUDA
- Active and rollback detector files remain the S 960 baseline
- Production events: 10925, latest `2026-12-19 16:15:48`
- No commit was made
