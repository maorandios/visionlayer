# VisionLayer — Phase 3.3: אינטגרציית מצלמת RTSP חיה — דוח סיכום

תאריך: 2026-12-14 · סביבה: Windows x64, i7-13620H, RTX 4050 Laptop 6 GB, 16 GB RAM.  
Backend: `http://127.0.0.1:8024` · Frontend: `:3000` · Qdrant Server: `:6333` · מקור: `rtsp://127.0.0.1:8554/cam01` (Phase 3.2).

**מקרא:** **[נמדד]** נמדד בפועל · **[אומת]** נבדק עם תוצאה עוברת/נכשלת · **[נגזר]** חושב מנתונים · **[לא בוצע]** / מוגבל.

---

## A. תקציר מימוש

- חוברה מצלמת RTSP חיה אחת (המצלמה הווירטואלית של Phase 3.2) לצינור הקיים: פענוח → YOLOX CUDA → ByteTrack → Spatial → Rules → Events/Metrics/WebSocket **[אומת]**.
- מקור הפריימים מבודד ב־ffmpeg subprocess עם watchdog (חיבור/קריאה), תורי ניתוח מוגבלים, ספירת פריימים שנזרקו, וחיבור מחדש עם backoff חסום.
- מסך מצלמה: תצוגה חיה (JPEG מאומת עם Bearer), מצב חיבור, FPS קליטה/זיהוי, גיל פריים, התחלה/עצירה.
- בדיקת 5 דקות בזמן אמת: ללא קריסה, ללא צמיחת RAM בלתי מבוקרת, 0 פריימים שנזרקו, 0 הסקות כפולות, ~5 FPS זיהוי מול ~25 FPS קליטה **[נמדד]**.
- **לא בוצע commit / reset / stash.** מצלמה פיזית / ONVIF / DeepStream / הקלטה רציפה / אינדוקס סמנטי רציף — מחוץ להיקף.

**תוצאה: Phase 3.3 הושלם. מוכנות ל־Phase 3.4: כן, עם מגבלות בסעיף N.**

---

## B. ארכיטקטורת קליטת RTSP

```
MediaMTX cam01 (H.264 1280×720 @25)
    → LiveRtspSource (ffmpeg → pipe BGR24, TCP, watchdog)
         ├─ latest-frame slot  → תצוגה מקדימה (JPEG מאומת)
         └─ analysis deque (max 2, oldest-drop)
              → LiveFrameProcessor (YOLOX משותף + ByteTrack)
                   → DetectionPipeline.handle_batch(...)
                        → SQLite Event + snapshot.jpg + WS event.created
```

- **מזהים נפרדים:** `source_id` (= camera_id), `session_id` (לכל worker), `connection_epoch` (עולה בכל (re)connect).
- **חותמות זמן:** `timestamp` לאירוע = שעון קיר עוגן־מונוטוני (לא יורד); `FramePacket.timestamp_sec` מונוטוני מתחילת המקור; אין `video_timestamp_sec` לשידור חי.
- **מצבים:** `disabled → connecting → online → reconnecting → offline|error`. שגיאות משתמש (`invalid_url`, `ffmpeg_missing`, `auth_failed`, `unsupported_stream`) → `error`.
- **לא נפתח worker כפול** לאותה מצלמה (מנעול asyncio + fingerprint של URL/הרשאות).

---

## C. תצורת מצלמה ותצוגה מקדימה

| שדה | התנהגות |
|---|---|
| שם / מיקום / enabled | CRUD רגיל |
| RTSP URL | נשמר מוצפן (Fernet), ללא credentials ב־URL השמור |
| username/password | מוצפנים בנפרד; API מחזיר רק `rtsp_url_masked` + `has_credentials` |
| detection_fps | עמודה חדשה (Alembic `0012`), ברירת מחדל 5, טווח 0.5–15 |
| בדיקת חיבור | `POST /api/v1/cameras/rtsp/test` — probe חסום בזמן, הודעות בעברית |
| תצוגה | `GET .../live/frame.jpg?overlay=0|1` — Bearer בלבד, `Cache-Control: no-store`, rate-limit ~10 FPS בצד שרת |

**[אומת]** יצירת `cam_live_vcam01` → `source_type=rtsp`, URL מוסתר, בלי סיסמה בתשובות.  
**[אומת]** פריים JPEG: 200, ~165 KB, `X-VL-Frame-Seq`, גיל ~31 ms.  
**מגבלת אבטחה ידועה:** credentials מופיעים ב־cmdline של תהליך ffmpeg למשתמשים מקומיים ב־OS — מתועד; לא נחשפים ל־API/לוגים/UI.

---

## D. זיהוי וחוקים על המקור החי

- YOLOX `yolox_s.onnx` על **CUDAExecutionProvider** (RTX 4050) **[אומת]**.
- אזור `zone_road` (0.05–0.95 × 0.35–0.95) וקו `line_mid` הוגדרו בקואורדינטות מנורמלות 0..1 (עקביות עם עורך האזורים/תצוגה).
- חוקים: `rule_live_enter` (zone_enter לרכב), `rule_live_cross` (line_cross), `rule_live_person` (zone_enter לאדם), cooldown 5s, לוח זמנים מלא.
- בניתוק: `finalize_stream(..., emit_exit_rules=False)` — **אין** אירועי zone_exit מלאכותיים **[אומת בבדיקת יחידה + תרחיש H]**.

---

## E. ספירות אירועים בפועל **[נמדד]**

מתוך SQLite (`events` עבור `cam_live_vcam01`), נכון לסיום האימות:

| rule_id × class | כמות |
|---|---|
| rule_live_enter × car | 2,747 |
| rule_live_enter × motorcycle | 1,510 |
| rule_live_cross × car | 1,279 |
| rule_live_person × person | 809 |
| rule_live_enter × truck | 365 |
| rule_live_enter × bus | 79 |
| **סה״כ** | **6,789** |

- `media_status = snapshot_only` ל־**כל** 6,789 האירועים; קליפים חיים **אינם נתמכים** (`clip_unavailable_reason: live_source_no_recorder`).
- במהלך חלון 5 הדקות בלבד: **+2,011** אירועים (מונה worker), latency אירוע p50≈110 ms / p95≈172 ms.

> מספר האירועים גבוה בגלל לולאת הסרטון הקצרה (~18.5 s) + cooldown קצר (5 s) + מספר עצמים בו־זמנית. **אין טענת דיוק מול ground-truth** בשלב זה.

---

## F. WebSocket ו־Persistence **[אומת]**

- שמירה ב־SQLite + snapshot JPEG לכל אירוע חי.
- WebSocket `/ws/events?token=…` מסר `{"type":"event.created","event":{…}}` — נקלטו ≥3 אירועים חיים (car/person) בלקוח ייעודי תוך ~4 s.
- הניתוח ממשיך כשהדפדפן סגור: analyzed 855→895 ב־8 s בלי UI **[אומת]**.

---

## G. ניתוק / חיבור מחדש / הפעלה-כיבוי **[אומת]**

| תרחיש | תוצאה |
|---|---|
| H: עצירת publisher | `online → reconnecting`, `last_error=stream_not_found` |
| I: הפעלת publisher מחדש | חזרה ל־`online`, epoch=2, received≈24.8 FPS |
| J: `live/stop` | `running=false`, threads=0, מצב `disabled` |
| K: `live/start` | חזרה ל־`online`, ניתוח מתחדש |
| L: start חוזר / `start_all_enabled` | רשומת live אחת בלבד, 3 threads |

---

## H. מדידות FPS / Latency / RAM / VRAM — בדיקת 5 דקות **[נמדד]**

| מדד | ערך |
|---|---|
| משך שעון־קיר | 300.1 s (יעד 300) |
| received FPS (סוף) | ≈ 25.0 |
| detection FPS (סוף) | ≈ 5.0 |
| analyzed Δ | 1,495 (יעד ≈ 1,500 @5 FPS) |
| YOLOX Δ / כפילויות | 1,495 / **0** |
| dropped / queue max | **0** / **0** |
| pipeline latency | p50 109 / p95 172 / max 219 ms |
| event latency | p50 110 / p95 172 / max 203 ms |
| API `/health` | p50 26 ms / max 44 ms |
| RAM מערכת | 89–96% (התחלה 95.1 → סוף 92.3; max 95.8) |
| Backend RSS | 1026 → 1192 MB (max 1193; צמיחה מבוקרת &lt;250 MB) |
| VRAM | ≈ 2.9–3.3 GB / 6 GB |
| GPU util (דגימות) | ≈ 13–54% |
| קריסה / תורים לא חסומים | לא |

Resource guards **לא הורחבו** (900 MB / 93% / 5 GB / 400 MB). אינדוקס רקע נחסם כצפוי תחת RAM גבוה.

---

## I. רגרסיה **[אומת]**

| חבילה | תוצאה |
|---|---|
| vision: `test_rtsp_url` + `test_rtsp_live_source` + `test_live_processor` | **27 passed** |
| edge-api: `test_live_cameras` + architecture + integration_flow | **31 passed** |
| web: live-camera + add-camera-ui + camera-status | **27 passed** |
| web vitest מלא (קודם בהפעלה) | 187 passed · `tsc` נקי |

- Video Lab: `GET /api/v1/video-lab/assets` → 6 assets בזמן שידור חי **[אומת]**.
- Semantic status / Qdrant Server: מחובר, 54 scene + 892 object vectors **[אומת]**.
- חיפוש סמנטי אינטראקטיבי בזמן זיהוי חי: **נכשל** בטעינת `cudnn_cnn64_9.dll` (Torch) תחת לחץ RAM (~95%) — מגבלת סביבה, לא רגרסיית Phase 3.3. הסטטוס וה־vector DB נשארו תקינים; אינדוקס רקע נחסם ע״י ה־guards.

---

## J. קבצים שנוספו / שונו (עיקריים)

**Vision**
- `services/vision/sources/rtsp_url.py`, `rtsp_live.py`
- `services/vision/pipeline/live_processor.py`
- `services/vision/boundary.py`, `detection_contract.py`, `sources/base.py`
- בדיקות: `tests/test_rtsp_url.py`, `test_rtsp_live_source.py`, `test_live_processor.py`

**edge-api**
- `app/domain/live/{manager,camera_config,vision_gateway}.py`
- `app/api/live.py`, עדכוני `cameras.py`, `main.py`, `dev_runtime.py`, `schemas.py`, `models.py`
- `app/core/secrets_box.py`, Alembic `0012_camera_detection_fps.py`
- `tests/test_live_cameras.py`, `pyproject.toml` (+cryptography)

**Web**
- `RtspCameraForm.tsx`, `LiveCameraBar.tsx`, `use-live-camera.ts`, `live-camera.ts`
- עדכוני `AddCameraWizard`, `CameraStage`, `OperationsWorkspace`, `api.ts`, `types.ts`, `camera-source/capabilities`, `i18n/he.ts`

**תצורה משותפת:** `shared/config/features.yaml` (`live_video: true`), `shared/schemas/detection.schema.json` (+`rtsp`).

---

## K. הוראות בדיקה ידניות

מ־`C:\VISIONLAYER`:

```powershell
# 1) Qdrant + backend
powershell -File services\edge-api\scripts\dev_edge_start.ps1
# 2) מצלמה וירטואלית
powershell -File infra\mediamtx\scripts\dev_mediamtx_start.ps1
powershell -File infra\mediamtx\scripts\dev_vcam_publish_start.ps1
powershell -File infra\mediamtx\scripts\dev_vcam_health.ps1
# 3) Frontend (אם לא רץ)
cd apps\web; npm run dev
```

בממשק (עברית RTL):
1. **הוספת מצלמה** → מצלמת רשת (RTSP) → `rtsp://127.0.0.1:8554/cam01` → בדיקת חיבור → קצב זיהוי 5 → שמירה.
2. מסך המצלמה: תמונה חיה, מצב «מחוברת», FPS קליטה ~25, FPS זיהוי ~5.
3. הגדרת אזור/קו וחוק קיים → ווידוא אירועים בפעילות + WebSocket.
4. עצירת publisher → «מתחברת מחדש»; הפעלה מחדש → חזרה ל־online.
5. «עצירת ניתוח» → שחרור משאבים; «הפעלת ניתוח» → חידוש.

API שימושי: `/api/v1/cameras/{id}/live`, `/live/frame.jpg`, `/api/v1/dev/runtime` → `live_cameras`.

---

## L. מגבלות שנותרו

1. מצלמה וירטואלית אחת בלבד — אין multi-camera / מצלמה פיזית / ONVIF.
2. אין הקלטת קליפים לשידור חי (snapshot בלבד).
3. תצוגה = polling JPEG מאומת (לא MJPEG/WebRTC) — לא פתרון ייצור לריבוי מצלמות.
4. Credentials ב־cmdline של ffmpeg (מגבלת OS מקומית).
5. יציאות zone_exit «טבעיות» רק כש־inside=False מגיע; בניתוק — metrics בלבד, בלי התראות מומצאות.
6. מכונה ב־~90%+ RAM: אינדוקס סמנטי נחסם; חיפוש אינטראקטיבי עלול להיכשל בטעינת Torch/cuDNN.
7. לא נמדדה אמינות ייצור / דיוק מול ground-truth / קיבולת מרובת־מצלמות.

---

## M. תרחישי קבלה (A–M)

| # | תרחיש | סטטוס |
|---|---|---|
| A | חיבור ל־vcam | **עבר** |
| B | תצוגה חיה | **עבר** |
| C | YOLOX CUDA | **עבר** |
| D | חוקי אזור/קו | **עבר** |
| E | Persistence SQLite | **עבר** (6,789) |
| F | WebSocket | **עבר** |
| G | עצמאות מהדפדפן | **עבר** |
| H | ניתוק publisher | **עבר** |
| I | Reconnect אוטומטי | **עבר** |
| J | Disable נקי | **עבר** |
| K | Re-enable | **עבר** |
| L | בלי workers כפולים | **עבר** |
| M | Video Lab + semantic status | **עבר** / חיפוש אינטראקטיבי **מוגבל** (cuDNN/RAM) |

---

## N. מוכנות ל־Phase 3.4

**כן**, על בסיס מצלמה חיה יחידה שעובדת מקצה לקצה עם חוקים ואירועים.  
מומלץ ב־3.4: הקשחת משאבים למכונות 16 GB, תכנון multi-camera זהיר, ואופציית מדיה/קליפים עם recorder ייעודי — בלי להרפות את ה־resource guards.

---

## O. אי־ביצוע מפורש

לא בוצעו: מצלמות פיזיות, ONVIF, DeepStream, מודלי AI חדשים, אינדוקס סמנטי רציף, הקלטה רציפה, multi-camera, שירותי ענן, רידיזיין UI משמעותי, הרחבת מגבלות RAM, מחיקת נכסים/אינדקסים, commit/push.
