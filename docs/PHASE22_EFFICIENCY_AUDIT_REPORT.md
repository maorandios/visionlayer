# VisionLayer — Phase 2.2: ביקורת יעילות, ארכיטקטורה וסקלביליות

תאריך מדידה: 2026-12-01 · חומרה: Intel i7-13620H · RTX 4050 Laptop 6GB · 16GB DDR5 · Windows x64  
אילוצים שנשמרו: ללא שינוי קוד מוצר, ללא RTSP/ONVIF, ללא מחיקת אינדקסים תפעוליים, ללא קומיטים.  
ארטיפקטים זמניים: `C:\VISIONLAYER\data\audit-phase22\` (מועתקים/מבודדים בלבד).

מקרא סיווג ראיות: **[נמדד]** · **[מאומת בקוד]** · **[סימולציה]** · **[תאורטי]** · **[חסום]**

---

## A. תקציר מנהלים

המערכת **עובדת** כמעבדת Edge מקומית (Video Lab + Rules + Semantic Hybrid), אך **אינה מוכנה** להפעלה רציפה מסחרית עם מצלמות חיות ללא אופטימיזציות ממוקדות.

נקודות מפתח:

1. **אחסון 7.6MB מול ~11MB**: ה־UI מדווח `vector_storage_bytes` = גודל **כל תיקיית Qdrant** (~7.93MB). ~11MB ≈ Qdrant + תמונות ממוזערות סצנה+אובייקט (~3.3MB). נתוני וקטור גולמיים תאורטיים: ~2.77MB בלבד. **[נמדד]**
2. **כפילות אינדוקס אובייקטים גבוהה**: 892 אובייקטים מול ~388 מסלולים מקומיים מוערכים; אין `track_id`; YOLOX רץ מחדש על כל פריים מדגום. סצנות שכנות כמעט זהות (cosine ממוצע ~0.94–0.99). **[נמדד]**
3. **Dedup חיפוש לפי class+חלון 2ש׳** מדכא אובייקטים נבדלים באותה מחלקה — 64 קבוצות multi-object בפריים; סימולציה על כל האינדקס מדכאת מאות תצפיות נמוכות-IoU. **[נמדד/סימולציה]**
4. **חיפוש צבע 1.4–2.0ש׳** בגלל טעינת crop + embedding מחדש + prompts צבע בכל מועמד; חיפוש רגיל ~100–150ms אחרי warmup. **[נמדד]**
5. **Qdrant Local**: נעילת תהליך יחיד; מחיקת נקודות **לא משחררת דיסק**; float16 לא הקטין דיסק ב־embedded. **[נמדד]**
6. **RAM מערכת ~83–91% תפוסה** במצב עבודה רגיל; סיכון יציבות לפני מצלמות חיות. **[נמדד]**
7. **מוכנות למצלמה חיה: לא מוכן / מוכן עם תנאים מחמירים** — ראו סעיף S.

---

## B. ארכיטקטורה נוכחית

```
MP4 (Video Lab)
  → decode (OpenCV / vision pipeline)
  → YOLOX ONNX (ORT CUDA) → ByteTrack → Spatial → Rules → Events/WS
  → (נפרד) Semantic Indexer: sample@interval → YOLOX שוב לכל פריים → SigLIP scene/object → Qdrant Local
Text query → SigLIP text → Qdrant search → class filter → dedupe(class,2s) → color(HSV+semantic) → UI
```

| רכיב | מימוש | הערות |
|---|---|---|
| Backend | FastAPI modular monolith | SQLite+Alembic+JWT |
| Frontend | Next.js 15 / React 19 RTL | Semantic Lab `/dev/semantic-lab` |
| Detection | YOLOX ONNX `yolox_s.onnx` | ORT 1.30 GPU ב־edge-api venv |
| Tracking | ByteTrack (video-local) | לא בשימוש באינדוקס סמנטי |
| Embeddings | SigLIP 2 Base 768-d | PyTorch CUDA, singleton + lock |
| Vectors | Qdrant-client 1.13.2 path mode | collections `sem-v1` / `obj-v1` |
| Feature flag | `FEATURE_SEMANTIC_SEARCH` | |

**[מאומת בקוד]** אינדוקס סמנטי **אינו** צורך פלטי detection/tracking של Video Lab — `detect_objects_in_frame` נפרד, ללא `track_id` ב־payload.

כפילויות/סיכונים ארכיטקטוניים מאומתים:

- שני צרכני YOLOX נפרדים (Lab/Rules מול Semantic) עם cache נפרד (`_frame_detector` ב־boundary).
- `_index_mutex` מסריאל אינדוקס; SigLIP `_lock` מסריאל embedding.
- Qdrant Local: תהליך אחד בלבד (portalocker) — חיפוש ואינדוקס חייבים באותו process.
- תור סימולציה `maxsize=512` — חסום אך עלול לחסום worker ב־`put` timeout.

---

## C. פירוט אחסון (הסבר 7.6–11MB)

### מה מדווח ה־UI?

`storage_size_bytes()` סוכם `rglob` על **`data/semantic/qdrant` בלבד** — לא thumbnails, לא מודל, לא SQLite האפליקציה.  
סטטוס API: `vector_storage_bytes = 7,930,933` ≈ **7.56MB**. **[נמדד]**

### פירוק נמדד (לוגי)

| רכיב | גודל | סוג עלות |
|---|---:|---|
| Qdrant scene `storage.sqlite` | 520,192 B (~0.50MB) | צומח |
| Qdrant object `storage.sqlite` | 7,409,664 B (~7.07MB) | צומח |
| Qdrant meta/lock | ~1KB | קבוע זניח |
| **סה״כ Qdrant (=UI)** | **~7.56MB** | צומח |
| Scene thumbnails | 0.86MB | צומח |
| Object thumbnails | 2.41MB | צומח |
| **Qdrant+thumbs ≈ תחושת ~11MB** | **~10.8MB** | צומח |
| SigLIP model cache | **1,468MB** | קבוע התקנה |
| YOLOX weights (`yolox_s/m/nano`) | ~134MB | קבוע |
| SQLite app DB (+WAL/SHM) | 33.96MB + 86KB + 32KB | צומח איטי |
| Event media (71 clips+snaps) | 69.7MB | צומח עם אירועים |
| edge-api `.venv` | ~6.98GB | קבוע התקנה |
| web `node_modules` | ~474MB | קבוע פיתוח |

### מתמטיקת וקטורים

- נקודות: 54 scene + 892 object = **946**
- ממד: **768**, מרחק Cosine, `datatype=None` (ברירת מחדל float32 בקונפיג)
- תאורטי גולמי float32: `946 × 768 × 4 = 2,906,112 B ≈ 2.77MB` **[תאורטי]**
- Qdrant בפועל: 7.56MB → יחס תקורה ≈ **2.7×** (payload JSON + SQLite + יישור) **[נמדד]**
- `indexed_vectors_count=0` — אין HNSW פעיל על קורפוס קטן; חיפוש מדויק בזיכרון/SQLite. **[נמדד]**

**מסקנה:** 7.6MB ו־11MB אינם סותרים — הראשון Qdrant בלבד, השני כולל תמונות ממוזערות. שניהם קטנים מול מודל SigLIP (1.47GB), אך **קצב הצמיחה של אובייקטים** הוא הסיכון לטווח ארוך.

---

## D. כפילות אינדוקס אובייקטים

### ממצאים שנמדדו מהעתק Qdrant מבודד

| נכס | סצנות | אובייקטים | מסלולים מוערכים (IoU≥0.3, gap≤2.5s) | ממוצע תצפיות/מסלול | singletons |
|---|---:|---:|---:|---:|---:|
| מכוניות | 21 | 24 | 15 | 1.6 | 12 |
| PEOPLE | 14 | 413 | 174 | 2.37 | 117 |
| כביש ראשי | 19 | 455 | 199 | 2.29 | 126 |

- צפיפות ממוצעת: **18.2 אובייקטים לפרים מדגום** (עד 37). **[נמדד]**
- 342/892 crops עם שטח &lt; 64×64; 30 &lt; 32×32. **[נמדד]**
- אין `track_id` ב־payload — **[מאומת בקוד]** אינדוקס מזהה מחדש בכל interval.
- סצנות עוקבות: ב־PEOPLE/כביש **100%** מהזוגות עם cosine&gt;0.98. **[נמדד]**

**סיבה עיקרית ל־892 מול ~54 סצנות:** בכל שנייה מריצים YOLOX ומאנדקסים **כל** זיהוי — כולל אותם אנשים/רכבים לאורך מסלול קצר, וכולל crops קטנים/ברקע.

---

## E. השוואת אסטרטגיות אינדוקס

מקור: סימולציה על האינדקס הקיים (ללא רישום מחדש). כיסוי = שיעור ביני זמן 2ש׳ לפי (asset,class) שנשמרו.

| אסטרטגיה | וקטורים | אומדן Qdrant+thumbs | כיסוי זמני | הערות |
|---|---:|---:|---:|---|
| A baseline 1s הכל | 946 | ~11.4MB | 1.00 | נוכחי |
| B interval 2s | 490 | ~5.9MB | 0.91 | סביר |
| B interval 5s | 201 | ~2.4MB | 0.38 | איבוד כיסוי גבוה |
| B interval 10s | 117 | ~1.4MB | 0.20 | לא מקובל לדיוק |
| C scene-change 0.985 | 290 | ~3.6MB | 0.68 | חוסך סצנות סטטיות |
| D track refresh 5s | 477 | ~5.7MB | 0.89 | מומלץ לאובייקטים |
| E quality 64px/0.5 | 555 | ~7.0MB | 0.95 | סינון בלבד |
| **F קומבו (מומלץ)** | **293** | **~3.6MB** | **0.77** | scene-change+track+quality |

**[סימולציה]** — לא נמדד זמן אינדוקס/GPU מחדש לכל אסטרטגיה (איסור שינוי אינדקס תפעולי).  
המלצה: **F או D+E** — חיסכון ~3× באובייקטים עם כיסוי &gt;0.75; לא לרדת ל־5–10ש׳ גלובלי בלבד.

---

## F. הערכת בסיס הוקטורים (Qdrant)

| נושא | ממצא | סוג |
|---|---|---|
| מצב פריסה | Embedded Local (`QdrantClient(path=...)`) | מאומת |
| פורמט | SQLite per collection | נמדד |
| בעלות תהליך | נעילה בלעדית — כשל בפתיחה שנייה | נמדד |
| אינדקס | אין HNSW על 946 נקודות | נמדד |
| מחיקה | נקודות נמחקות; **דיסק לא מתכווץ** (before≈after) | נמדד |
| float16 datatype | דיסק זהה ל־f32 ב־N=2000 (16.48MB); overlap top10=10/10 | נמדד |
| Quantization | בתיעוד: נשמר **לצד** המקור → לא מחליף אוטומטית דיסק | תיעוד רשמי |
| התאמה לעתיד | Local טוב ל־dev/pilot קטן; ל־רציף+ריבוי כתיבות עדיף **Qdrant Server** מקומי או FAISS+metadata עם lifecycle מפורש | המלצה |

---

## G. ביצועי Detection (YOLOX)

פרופיל על `vlab_95cd69b5750b.mp4`, 60 פריימים, ORT CUDA מ־edge-api (SigLIP כבר ב־VRAM):

| שלב | תוצאה |
|---|---|
| Init+warmup | 1.26s |
| Decode avg | 2.3ms |
| detect() end-to-end avg | **15.0ms** (~66 FPS שקול) |
| VRAM אחרי init (עם SigLIP קיים) | ~3000MB מתוך 6141 |
| תוספת YOLOX מעל SigLIP | ~+220MB |

**[נמדד]** פיצול פנימי preprocess/H2D/NMS **לא בוצע** (ללא שינוי קוד מוצר) — `detect()` כולל הכל.  
Bottleneck בסימולציית Lab בזמן אמת: כנראה קצב וידאו+rules+I/O ולא GPU detection בלבד (detection מהיר מספיק ל־720p).

Vision venv ללא CUDA EP → ~90ms/frame CPU — מעיד על רגישות לסביבת ORT.

---

## H. ביצועי Semantic

| פעולה | Latency | הערות |
|---|---:|---|
| Warmup מודל | ~10.2s (status הראה גם init ארוך קודם) | טעינת SigLIP |
| חיפוש scene/object רגיל | 96–150ms | אחרי warmup |
| hybrid ראשון | ~502ms | כולל העלאה חלקית |
| **צבע HE/EN** | **1.40–1.98s** | bottleneck מאומת |
| Text embed (status) | ~121ms | |
| Image embed (status) | ~37.5ms | |

**שורש עיכוב צבע [מאומת בקוד]:** לכל מועמד אחרי dedupe — טעינת crop מ־דיסק, `embed_images` מחדש, ו־`score_semantic_colors` שקורא `embed_texts` ל־prompts צבע **בכל קריאה** ללא cache.

Batch אינדוקס נוכחי: `batch_size=2` לתמונות — לא אופטימלי ל־GPU. **[מאומת בקוד]**

---

## I. משאבי GPU משותפים

| מצב | VRAM מערכת | הערות |
|---|---:|---|
| Idle דסקטופ (תחילת ביקורת) | ~0 alloc / 6140 | דווח קודם |
| אחרי warmup SigLIP (API) | ~2770–2837MB | נמדד |
| SigLIP + YOLOX CUDA ב־process נפרד | ~3000MB | נמדד |
| חיפוש 5דק׳ רציף | יציב ~2770MB | נמדד |

- SigLIP: threading.Lock על inference.
- Indexer: `_index_mutex` על כל job.
- **אין** mutex משותף מפורש בין ORT YOLOX ל־PyTorch SigLIP — תלות בנדיבות CUDA + RAM.
- RAM מערכת: לעיתים &lt;1GB פנוי בזמן טעינת YOLOX נוסף — **סיכון P1**.

סדר עדיפויות מומלץ (לא מיושם):  
1 Rules/alerts → 2 decode/detect חובה → 3 search אינטראקטיבי → 4 index רקע.

---

## J. תוצאות הפעלה רציפה

| בדיקה | תוצאה |
|---|---|
| 5 דקות חיפוש חוזר (137 איטרציות) | 0 שגיאות; latency avg 192ms; VRAM יציב | **[נמדד]** |
| 15 / 30 דקות | **[חסום]** — RAM מערכת גבוה + הימנעות מעומס כפול על GPU | |
| לולאות וידאו כ־"מצלמה חדשה" | לא בוצע (מניעת ייצוג שווא) | |

אין טענת יציבות ייצור מ־5 דקות בלבד.

---

## K. איכות חיפוש מול אופטימיזציות

- Baseline איכות Phase 2/2.1 (עברית+אנגלית, rejection, class filter) נשמר במערכת חיה; שאילתות ביקורת החזירו תוצאות עקביות. **[נמדד חלקית]**
- ספי cosine נוכחיים (scene≈0.08, object≈0.02) עדיין נמוכים מספרי "דמיון אנושי" — הם ספי דירוג יחסי ל־SigLIP, לא הסתברויות. **[מאומת]**
- השפעת אסטרטגיות על Precision@k: **[חסום]** בלי reindex / בלי טעינת SigLIP שני (OOM). פרוקסי: כיסוי זמני F≈0.77, B@2s≈0.91.
- Dedup class+2s: סיכון מוכח לאובדן רכבים/אנשים מקבילים — ראו D/E.

---

## L. תחזיות אחסון

נוסחה (תאורטית, מצפיפות מדגם נוכחי):

```
vectors ≈ cameras × days × 86400 × (scene_per_sec + obj_per_sec) × strategy_factor
storage_GB ≈ vectors_scaled_via_measured_overhead + thumbnails
```

צפיפויות שנמדדו על הקורפוס הקצר:

- low (מכוניות): ~1.02 scene/s, ~1.17 obj/s  
- high (כביש): ~1.03 scene/s, ~24.6 obj/s  
- med: ממוצע שלושת הנכסים  

דוגמאות **[תאורטי]** (מדגם med, אינדקס בלבד, ללא הקלטות מלאות):

| מצלמות | ימים | אסטרטגיה | אומדן אינדקס כולל |
|---:|---:|---|---:|
| 1 | 7 | נוכחי | ~142 GB |
| 1 | 7 | קומבו F | ~45 GB |
| 4 | 7 | נוכחי | ~569 GB |
| 4 | 30 | נוכחי | ~2.4 TB |
| 8 | 30 | קומבו F | ~1.55 TB |

**אזהרה:** הצפיפות נגזרת מקליפים קצרים עתירי עצמים — עלולה להיות גבוהה ממצלמת שער שקטה, או נמוכה מצומת עמוס 24/7. הקלטות מלאות (אם יישמרו) דומיננטיות בהרבה על וקטורים.

---

## M. מסד נתונים ומחזור חיים

| נושא | ממצא |
|---|---|
| SQLite WAL | פעיל (WAL 86KB, SHM 32KB) |
| semantic_index_states | 3 שורות מסונכרנות עם אינדקסים |
| מחיקת וקטורים ב־Qdrant Local | לא משחררת דיסק **[נמדד]** |
| Reindex | מוחק נקודות+thumbs לפי asset ואז כותב מחדש **[קוד]** — עלול להשאיר גידול קבצי SQLite |
| Orphans | אין garbage-collector מלא ל־thumbs/Qdrant אחרי כשלים חלקיים |
| Retention אוטומטי | לא קיים |

---

## N. ממצאי Frontend

| נושא | ממצא | סוג |
|---|---|---|
| Semantic Lab polling | `setInterval` בזמן job פעיל בלבד; cleanup קיים | קוד |
| Events WebSocket | Provider יחיד ב־shell | קוד |
| Video Lab polling | קיים בזמן ריצה | קוד |
| רגרסיית UI | **175/175 עברו** | נמדד |
| בעיות נמדדות בדפדפן | לא פרופילו (אין אוטומציית דפדפן בביקורת זו) | חסום/לא בוצע |
| סיכון | רשימות אירועים/תוצאות ללא virtualization לסקאלה גדולה | תאורטי |

---

## O. איכות קוד וסיכונים (P0–P3)

### P0 — חוסם קריטי
- אין כרגע קריסה מוכחת בנתיב הנוכחי. **אין P0 פתוח** על בסיס הראיות.

### P1 — חובה לפני מצלמה חיה
1. ניהול RAM/VRAM (מערכת ~90% תפוסה; טעינות כפולות מסוכנות).
2. שיתוף detection/tracking עם semantic (מניעת YOLOX כפול + track-based indexing).
3. עדיפות GPU: rules לפני index.
4. Dedup תוצאות מבוסס bbox/track במקום class+זמן בלבד.
5. Qdrant lifecycle: מעבר ל־Server מקומי או מדיניות compact/recreate; מדידת reclaim.
6. Cache ל־color prompt embeddings + שימוש ב־embedding קיים של האובייקט.

### P2 — לפני פיילוט לקוח
7. הקטנת אינדוקס (אסטרטגיית F) + מדיניות retention.
8. batch embedding גדול יותר; precompute צבע באינדוקס.
9. ניטור בריאות GPU/תורים/נפח דיסק.
10. תיקון בדיקות רגרסיה שנכשלות (ראו P).
11. הנחות Windows paths / portalocker לקראת Linux/Jetson.

### P3 — אופטימיזציה עתידית
12. float16/quantization — רק אחרי מדידה ב־Server; Local לא הוכיח חיסכון דיסק.
13. HNSW כשהיקף גדל.
14. DeepStream / multi-stream decode — מחוץ להיקף Phase 2.2.

---

## P. תוצאות רגרסיה

| חבילה | תוצאה |
|---|---|
| edge-api pytest | **196 passed**, **2 failed**, **2 skipped** |
| apps/web vitest | **175 passed**, 0 failed |
| vision pytest (ללא gpu/hardware mark) | **30 passed**, **1 failed**, **2 skipped** |

### כשלים ידועים — עדיין קיימים

1. `test_ai_test_debug.py::test_zone_enter_exit_presence`  
   מצפה ל־`zone_exit` אחרי רצף קצר; בפועל `['zone_enter','zone_presence','zone_presence']`.  
   **שורש מזוהה:** `ZonePresenceTracker.exit_hysteresis_sec=0.45` דורש עדכון "outside" מתמשך; עדכון outside בודד רק מתחיל `outside_since` ולא פולט exit. הבדיקה לא עודכנה להתנהגות ההיסטרזיס. **[מאומת]**

2. `test_metrics_api.py::test_metrics_persist_from_pipeline_without_rules`  
   `zone_exits` בפועל 0 במקום 1 — אותה לוגיקת יציאה/היסטרזיס בצינור הסימולציה. **[מאומת חלקית]**

3. `vision/tests/test_track_gallery_perf.py::test_onnx_runtime_receives_configured_threads`  
   `AttributeError: YoloxOnnxDetector has no attribute '_execution_provider'` — חוסר התאמה בין בדיקה ל־API הפנימי של הדטקטור. **[נמדד]**

לא שונו בדיקות או קוד לתיקון.

---

## Q. ארכיטקטורה מומלצת ממוקדת

לשמור ללא שינוי גדול:

- YOLOX ONNX + ByteTrack + Rules/Spatial/Events  
- SigLIP 2 + ממשק Semantic Lab  
- SQLite לאפליקציה  

לשנות קטן ויעיל (Phase 2.3 מוצע):

```
Frame Source → Shared Decode → Shared YOLOX → ByteTrack
                              ├─ Rules Consumer (עדיפות גבוהה)
                              └─ Semantic Consumer (דגימה/מסלול; לא חוסם rules)
                                   → SigLIP (mutex) → Vector Store → Thumbs
```

- אינדוקס אובייקט: 1–N תצפיות למסלול מקומי + רענון תקופתי + סינון איכות  
- Dedup חיפוש: `(asset_id, track_id)` או `(asset_id, class, bbox_iou, time)`  
- צבע: cache prompts; אופציונלי precompute באינדוקס  
- אחסון וקטורים: תכנון מעבר ל־Qdrant Server מקומי לפני צמיחה

---

## R. מפת דרכים מתועדפת

| עדיפות | פריט | תועלת | מורכבות | סיכון דיוק |
|---|---|---|---|---|
| מיידי | Track-based object index + quality gate | אחסון/GPU | בינונית | נמוך–בינוני |
| מיידי | Color embedding cache | latency צבע | נמוכה | נמוך |
| מיידי | Dedup מבוסס IoU/track | תוצאות נכונות | נמוכה | משפר דיוק |
| מיידי | Resource guard (לא index כש־RAM/VRAM נמוכים) | יציבות | נמוכה | אין |
| קצר | Shared detect בין Lab ל־Semantic | VRAM/CPU | בינונית | נמוך |
| קצר | Retention + compact/recreate Qdrant | דיסק | בינונית | נמוך |
| בינוני | Qdrant Server מקומי | concurrency | בינונית | נמוך |
| מאוחר | Quantization/HNSW | סקאלה | בינונית | לבדוק |

---

## S. מוכנות לאינטגרציית מצלמה חיה

**המלצה: לא מוכן** (או: מוכן עם תנאים מחמירים בלבד ל־PoC פנימי של מקור יחיד).

חסמים לפני RTSP:

1. צריכת RAM מערכת גבוהה כרונית  
2. אינדוקס סמנטי לא מותאם לרציפות (כפילות אובייקטים + אין reclaim)  
3. אין תזמון עדיפויות מול rules  
4. Qdrant Local חד-תהליכי + גדילת דיסק  
5. Multi-source לא הוכח; תור סימולציה/סשן יחיד  
6. בדיקות רגרסיה שבורות ב־zone exit/metrics  

אין לטעון תמיכה ב־8/16/40 מצלמות על בסיס החומרה והמדידות הנוכחיות.

---

## T. תוכנית Phase 2.3 מוצעת (ללא ביצוע)

1. **Indexing policy v2** — track-local + refresh + quality; scene-change או interval 2s.  
2. **Search dedupe v2** — IoU/track; שמירת אובייקטים מקבילים.  
3. **Color path** — cache text prompts; reuse object vectors; מדידת latency יעד &lt;300ms.  
4. **Shared detector façade** — צרכן סמנטי אופציונלי מפלטי Lab ללא חסימת rules.  
5. **Resource guardrails** — דחיית index ברמות RAM/VRAM; מדדי תור.  
6. **Storage lifecycle** — בדיקת Server מקומי; מדיניות מחיקה+compact; דיווח דיסק מדויק ב־UI (Qdrant מול thumbs מול models).  
7. **תיקון בדיקות** — hysteresis ב־ai_test_debug/metrics; attribute ב־vision perf test.  
8. **מדידת המשך** — הרצת דיוק Precision@k אחרי reindex מבודד; ניסוי 15–30דק׳ רק אחרי הורדת לחץ RAM.

---

## נספח: ארטיפקטי ביקורת

| קובץ | תוכן |
|---|---|
| `data/audit-phase22/qdrant-copy/` | העתק לקריאה |
| `data/audit-phase22/strategy_sim_results.json` | סימולציות A–F + תחזיות |
| `data/audit-phase22/search_latency.json` | מדידות חיפוש |
| `data/audit-phase22/compression_bench.json` | f32 מול f16 |
| `data/audit-phase22/reclaim_test.json` | מחיקה ללא reclaim |
| `data/audit-phase22/yolox_profile.json` / stdout | פרופיל YOLOX |
| `data/audit-phase22/continuous_5min.json` | יציבות 5דק׳ |
| `data/audit-phase22/pytest_*.txt` | לוג רגרסיות |

---

*סוף דוח Phase 2.2 — ביקורת בלבד; Phase 2.3 לא בוצע.*
