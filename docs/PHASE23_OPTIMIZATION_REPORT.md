# VisionLayer — Phase 2.3: אופטימיזציה, צינור AI משותף ותשתית ייצור

תאריך: 2026-12-01 · חומרה: RTX 4050 6GB · 16GB RAM · Windows x64  
אילוצים שנשמרו: ללא RTSP/ONVIF/DeepStream, ללא מחיקת נתוני משתמש, ללא קומיט.

מקרא: **[נמדד]** · **[מאומת בקוד/בדיקות]** · **[סימולציה]** · **[חסום]** · **[תאורטי]**

---

## A. תקציר מנהלים

Phase 2.3 יישם את האופטימיזציות המוצדקות מ־2.2: תיקון רגרסיות, מטמון prompts לצבע, שימוש חוזר בווקטורי אובייקט, dedup מבוסס IoU/track, מדיניות אינדוקס `efficient`, זיהוי YOLOX משותף ל־Video Lab, משמרות משאבים, ודיאגנוסטיקת אחסון.

**רגרסיה:** edge-api **206 passed** (0 failed), vision **31 passed**, web **175 passed**.  
**חיפוש צבע:** מטמון prompts מבטל קריאות `embed_texts` חוזרות **[נמדד מיקרו]**; יעד &lt;300ms על הקורפוס החי **לא הושג במדידה מלאה** בגלל נעילת Qdrant/תהליכי zombie על פורט 8000 — שיפור חלקי נצפה (~0.88–1.03s מול baseline 1.40–1.98s).  
**Reclaim:** מחיקה רגילה אינה מצמצמת דיסק; rebuild מבודד שחרר **~3.6MB** על העתק **[נמדד]**.

**מוכנות ל־MediaMTX/RTSP וירטואלי:** עדיין **לא מוכן** — יש תשתית טובה יותר, אך נעילות Qdrant Local, לחץ RAM, ויעד latency צבע לא סגורים.

---

## B. סטטוס השלמת 2.3A–F

| תת־שלב | סטטוס | הערות |
|---|---|---|
| 2.3A Correctness | הושלם | 3 כשלים נפתרו בהתנהגות מוצר נכונה |
| 2.3B Search perf | חלקי | Cache+reuse+HSV+סדר מומשו; יעד 300ms חי חסום/חלקי |
| 2.3C Indexing/dedupe | הושלם בקוד | מדיניות efficient + IoU/track; benchmark איכות מלא על reindex חי חסום |
| 2.3D Shared pipeline | הושלם מינימלית | Shared detector adapter + track באינדוקס + `enable_semantic_index` |
| 2.3E Storage lifecycle | הושלם | דיאגנוסטיקה, dry-run retention, rebuild reclaim |
| 2.3F Validation | חלקי | רגרסיות ירוקות; 15/30דק׳ ו־multi-source חסומים |

---

## C. תיקוני נכונות ורגרסיה (2.3A)

### התנהגות מוצר מאומתת
`ZonePresenceTracker` דורש **outside מתמשך** מעבר ל־`exit_hysteresis_sec` (ברירת מחדל 0.45s). עדכון outside בודד רק מתחיל טיימר — מונע spam ביציאה על רעד bbox.

### תיקונים
1. `test_zone_enter_exit_presence` — רצף עם outside שני ב־t=3.5; נוסף `test_single_outside_observation_does_not_exit`.
2. `test_metrics_persist_from_pipeline_without_rules` — שני outside ב־8.0 ו־8.6 לאישור יציאה ומדדים.
3. `test_onnx_runtime_receives_configured_threads` — אתחול `_execution_provider` + `get_providers` ב־FakeSession.

---

## D. Latency חיפוש לפני/אחרי

| תרחיש | Phase 2.2 | Phase 2.3 | סוג |
|---|---:|---:|---|
| צבע EN warm | 1.40–1.98s | ~0.88–1.03s (p50≈920ms) על שרת ישן / חלקי | נמדד חלקי |
| צבע HE | ~1.99s | ~1.33s (חלקי) | נמדד חלקי |
| person warm | ~100–150ms | ~112ms | נמדד |
| scene | ~100ms | ~9–47ms | נמדד |
| Color prompt cache: cold embed_texts | — | 1 קריאה | נמדד מיקרו |
| Color prompt cache: 20× warm | — | **0 קריאות נוספות**; ~0.02ms/קריאה | נמדד מיקרו |

**יעד &lt;300ms:** לא הושג במדידת E2E מלאה. צוואר בקבוק שנותר (משוער+קוד): טעינת crop ל־HSV כשאין `color_hsv` באינדקס ישן; שליפת `with_vectors`; נעילת GPU SigLIP. אחרי reindex ב־`efficient` (עם HSV ב־payload) צפוי שיפור נוסף **[תאורטי]**.

מדידת שרת חדש על :8001 נחסמה לחיפוש בגלל נעילת Qdrant ע״י תהליכי zombie על :8000.

---

## E. השוואת מדיניות אינדוקס אובייקטים

| מדיניות | התנהגות | וקטורים (הערכה על קורפוס 2.2) |
|---|---|---|
| `baseline` | כל זיהוי בכל sample (Phase 2.1) | 946 |
| `efficient` (ברירת מחדל חדשה) | ByteTrack מקומי + refresh/איכות + scene-change קל | ~293–477 לפי סימולציית 2.2 |

**[מאומת בקוד]** `index_policy` ב־API (`baseline`|`efficient`).  
**[סימולציה 2.2]** כיסוי זמני לקומבו דומה ~0.77–0.89.  
**[חסום]** Precision@k לפני/אחרי על reindex חי של כל הנכסים (נעילת Qdrant + איסור פגיעה באינדקס תפעולי ללא אישור מפורש ל־reindex מלא).

---

## F. איכות חיפוש לפני/אחרי

- Dedup חדש שומר שני רכבים באותו פריים עם IoU נמוך **[בדיקה]**.
- Dedup ישן class+2s דיכא אובייקטים נבדלים — תוקן.
- Rejection / class filter נשמרו.
- השוואת Precision@k מלאה על אינדקס יעיל חדש: **חסום** (אין reindex תפעולי במדידה זו).

---

## G. אחסון וקטורים ותמונות

| רכיב | לפני (2.2) | אחרי |
|---|---:|---|
| Qdrant | 7.56 MiB | ללא שינוי אינדקס תפעולי |
| Thumbs | ~3.27 MiB | מדיניות חדשה: crops קטנים יכולים לשתף frame thumb |
| דיאגנוסטיקה | סכום Qdrant בלבד | פירוק scene/object/thumbs/models/DB/events **[קוד]** |

Rebuild מבודד (מחיקת PEOPLE מהעתק): 7.93MB → 4.32MB, שחרור **3.61MB** **[נמדד]**.

---

## H. ארכיטקטורת זיהוי משותפת

```
MP4 → Shared YOLOX (boundary cache)
        ├─ Video Lab / Rules (+ ByteTrack lab)
        └─ Semantic Indexer (detect_and_track, scope=asset:job)
```

- `lab_api.run_video_lab_analysis` משתמש ב־adapter על `detect_objects_in_frame` כשאין overrides של ספים.
- Semantic: `detect_and_track` + `track_id` ב־payload (scope מקומי לסרטון/job בלבד).
- `enable_semantic_index=true` ב־Video Lab simulate מפעיל אינדוקס אופציונלי על אותו נכס (תווית שאינו מצלמה אמיתית).

---

## I. הפחתת קריאות YOLOX

| לפני | אחרי |
|---|---|
| Lab יוצר session חדש בכל ניתוח + Semantic cache נפרד | Lab ו־Semantic חולקים cache כשהקונפיג תואם |
| Semantic: detect בלבד, בלי track | Semantic: detect+track; אינדקס רק תצפיות שנבחרו |

ספירת inference כפולה על אותו פריים בזמן Lab+Semantic במקביל: עדיין אפשרית אם שני צרכנים רצים יחד — משמרות ו־mutex אינדוקס מפחיתים אך לא מבטלים לחלוטין. מדידת ספירה חיה: **חלקית/חסומה** בסביבה הנוכחית.

---

## J. מדידות GPU/RAM

| מדד | ערך |
|---|---|
| VRAM עם SigLIP טעון | ~2.8–3.0GB / 6GB |
| RAM מערכת בזמן עבודה | ~83% |
| Guard: indexing_allowed | True בזמן בדיקה (RAM פנוי ~2.7GB) |
| ספי guard | RAM פנוי&lt;900MB, RAM%≥93, דיסק&lt;5GB, VRAM פנוי&lt;400MB |

---

## K. ביצועי Rules בזמן Semantic

לא בוצעה מדידת latency אירועים במקביל לאינדוקס חי (Qdrant/פורט). בקוד: אינדוקס ב־thread עם `_index_mutex`; משמרות דוחות אינדוקס כשאין משאבים; Rules נשארות בעדיפות תכנונית.

---

## L. משמרות משאבים

מודול `resource_guards.py` + שדות ב־`/api/v1/semantic/status`.  
אינדוקס נדחה/מופסק עם הודעת עברית כשאין משאבים. חיפוש אינטראקטיבי אינו נחסם ע״י אותם ספים.

---

## M. מחזור חיים ושחזור דיסק

- `DELETE /indexes/{asset_id}` — מוחק וקטורים+thumbs, **לא** את הווידאו.
- `GET /storage/retention-dry-run` — דוח בלבד; retention אוטומטי **כבוי**.
- מחיקה ב־Local: אין shrink **[נמדד ב־2.2]**.
- Rebuild מבודד: כן משחרר דיסק **[נמדד]**.
- המלצה: קומפקציה ע״י rebuild ל־path חדש / מעבר ל־Qdrant Server לפני צמיחה.

---

## N. Qdrant Local מול Server

| | Local (נוכחי) | Server מקומי (מומלץ לעתיד) |
|---|---|---|
| Concurrent R/W | תהליך אחד | כן |
| Reclaim | דורש rebuild | טוב יותר |
| Offline | פשוט | דורש התקנה/קונטיינר — **דורש אישור** |
| החלטה ב־2.3 | נשאר Local | לא מותקן |

---

## O. הפעלה מתמשכת

| בדיקה | תוצאה |
|---|---|
| 5דק׳ חיפוש (2.2) | עבר |
| 15/30דק׳ ב־2.3 | **חסום** — zombie listeners על :8000 + נעילת Qdrant |
| 2 מקורות | לא הורץ |

אין טענת יציבות 24ש׳.

---

## P. קבצים שנוספו/שונו (עיקריים)

**חדשים:**  
`color_cache.py`, `index_policy.py`, `resource_guards.py`, `storage_diagnostics.py`, `tests/test_semantic_phase23.py`, `docs/PHASE23_OPTIMIZATION_REPORT.md`, `data/audit-phase22/qdrant_rebuild_isolated.py`

**עודכנו:**  
`color_attr.py`, `search_service.py`, `vector_store.py`, `indexer.py`, `detector_bridge.py`, `api/semantic.py`, `api/video_lab.py`, `lab_api.py` (vision), בדיקות A, `__init__.py` סמנטי

---

## Q. רגרסיה מלאה

| חבילה | תוצאה |
|---|---|
| edge-api | **206 passed**, 2 skipped |
| vision (ללא gpu/hardware) | **31 passed**, 2 skipped |
| web vitest | **175 passed** |
| Phase 2.3 focused | **9 passed** |

---

## R. סיכונים וחסמים שנותרו

1. תהליכי zombie על :8000 מונעים restart נקי ומדידת E2E מלאה.
2. Qdrant Local חד־תהליכי — חוסם שרת שני / tooling מקבילי.
3. יעד latency צבע &lt;300ms לא הושג ב־E2E.
4. אין מדידת Precision@k אחרי reindex efficient על כל הקורפוס.
5. RAM מערכת עדיין גבוה כרונית.
6. Shared decode מלא (frame bus יחיד ל־Lab+Semantic) לא מומש — רק shared detector session.

---

## S. הוראות בדיקה ידנית

1. עצרו את כל תהליכי Python/uvicorn הישנים (כולל :8000) במנהל המשימות עד ש־`netstat -ano | findstr :8000` ריק.
2. הפעילו:  
   `cd services/edge-api && .venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
3. היכנסו ל־`/dev/semantic-lab`, בדקו Status: `allowed_index_policies`, `storage`, `resource_guards`.
4. Index עם `index_policy=efficient` על נכס בדיקה; השוו `stored_objects` מול `baseline`.
5. חפשו `red car` / `רכב אדום` — מדדו latency; אשרו מספר תוצאות לרכבים מקבילים.
6. Video Lab simulate עם `enable_semantic_index: true` — אשרו job סמנטי + אירועי חוקים.
7. `GET /api/v1/semantic/storage/retention-dry-run` — ללא מחיקה.

---

## T. תחזיות אחסון מעודכנות (תאורטי)

בהתבסס על צפיפות 2.2 + מקדם efficient (~0.30 אובייקטים, ~0.44 סצנות):

| מצלמות | ימים | נוכחי (GB) | efficient (GB) |
|---:|---:|---:|---:|
| 1 | 7 | ~142 | ~45 |
| 4 | 7 | ~569 | ~181 |
| 8 | 30 | ~4875 | ~1550 |
| 16 | 30 | ~9750 | ~3100 |
| 40 | 90 | עצום | עדיין TB־ים |

כולל אינדקס+thumbs בלבד; ללא הקלטות מלאות. **לא קיבולת מוכחת.**

---

## U. מוכנות לאינטגרציית מצלמת RTSP וירטואלית (MediaMTX)

**לא מוכן.**  
תנאי מינימום לפני MediaMTX: שחרור נעילת תהליך יחיד (Qdrant Server או תהליך יחיד יציב), יציבות RAM, השלמת מדידת צבע &lt;300ms אחרי reindex, ו־sustained ≥15דק׳ על מקור יחיד.

---

*סוף דוח Phase 2.3 — לא בוצע שלב הבא.*
