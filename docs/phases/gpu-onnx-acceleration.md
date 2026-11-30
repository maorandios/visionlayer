# Phase 1 — ONNX Runtime GPU acceleration (Windows / RTX)

## Status

Development YOLOX inference can use `CUDAExecutionProvider` via `onnxruntime-gpu`.
CPU mode remains supported. Native DeepStream is **not** required for this phase.

## Dependencies (reproducible)

Do **not** install both `onnxruntime` and `onnxruntime-gpu` in the same venv.

```powershell
# In services/edge-api\.venv (or an isolated .venv-gpu-test)
.\.venv\Scripts\python.exe -m pip uninstall -y onnxruntime
.\.venv\Scripts\python.exe -m pip install "onnxruntime-gpu[cuda,cudnn]==1.30.0"
```

Verified against:

| Item | Value |
|------|--------|
| Package | `onnxruntime-gpu==1.30.0` + extras `[cuda,cudnn]` (CUDA 13 pip wheels) |
| Host GPU | NVIDIA GeForce RTX 4050 Laptop GPU |
| Driver | 610.91 (CUDA UMD 13.3 via nvidia-smi) |
| System CUDA Toolkit | **Not required** when using pip CUDA/cuDNN extras + `ort.preload_dlls()` |

Official ORT CUDA notes: https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html

## Configuration

| Env | Values | Behavior |
|-----|--------|----------|
| `VISION_EXECUTION_PROVIDER` | `auto` (default), `cuda`, `cpu` | Provider selection |
| Alias | `VISION_ONNX_PROVIDER` | Same |

- **auto** — try CUDA; fall back to CPU with logged reason  
- **cuda** — require CUDA; fail loudly (no silent CPU)  
- **cpu** — CPU only  

## Evidence of GPU execution

After model load, check logs / `YoloxOnnxDetector.provider_info`:

- `using_cuda: true`
- `active_providers` contains `CUDAExecutionProvider`

Listing CUDA in `get_available_providers()` alone is **not** sufficient.

## Benchmark

```powershell
$env:PYTHONPATH="C:\VISIONLAYER\services\vision"
.\services\edge-api\.venv\Scripts\python.exe scripts\benchmark-onnx-providers.py `
  --video data\test-videos\vlab_45be5df903ba.mp4 --mode cpu --out docs\phases\gpu-bench-cpu.json
.\services\edge-api\.venv\Scripts\python.exe scripts\benchmark-onnx-providers.py `
  --video data\test-videos\vlab_45be5df903ba.mp4 --mode cuda --out docs\phases\gpu-bench-cuda.json
```

### Measured results (2026-11-30, same MP4 / model / stride=3)

Video: `vlab_45be5df903ba.mp4` — 1280×720, 25 fps, 18.48s, 462 frames; YOLOX-S; stride 3 → 154 analyzed frames.

| Metric | CPU | CUDA |
|--------|-----|------|
| `using_cuda` | false | **true** |
| Model init (s) | 0.37 | 0.62 |
| Detector infer avg (ms) | 118.96 | **68.02** |
| Inference FPS | 8.41 | **14.7** |
| E2E wall (s) | 19.51 | **15.85** |
| E2E analyzed FPS | 7.89 | **9.72** |
| Detections | 3447 | 3447 |
| Unique tracks | 126 | 126 |
| Peak VRAM note | ~3.2 GiB (desktop baseline) | ~3.4 GiB after run |

Raw ORT synthetic tensor (640×640, no video decode) in isolated probe: CPU ~72.7 ms vs CUDA ~7.6 ms (~9.5×).

Full JSON: `docs/phases/gpu-bench-cpu.json`, `docs/phases/gpu-bench-cuda.json`.
