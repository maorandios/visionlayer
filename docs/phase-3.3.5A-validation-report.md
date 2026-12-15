# VisionLayer — Phase 3.3.5A  
## דוח אימות: זהות אובייקט, מעקב וגיאומטריה מרחבית

**תאריך:** 15.12.2026  
**מצלמה חיה:** Seattle Jackson בלבד  
**גלאי:** YOLOX-M · 640 · full-frame · person 0.30 · vehicle 0.35 · detection FPS ≈10 · CUDA  
**סטטוס:** Phase 3.3.5A הושלם. ממתין לאישור לפני 3.3.5B.  
**Commit:** לא בוצע (לפי דרישה).

---

## 1. ממצאי המימוש הקיים (לפני השינוי)

| נושא | ממצא |
|------|------|
| חציית קו | חתימת צד על **קו אינסופי** דרך A→B — ללא חיתוך קטע סופי |
| ByteTrack | ליבה **לכל מחלקה מפורטת** — car↔truck = `track_id` חדש |
| אזורים | ריפוי פיצולי ID לרכבים; קווים **בלי** ריפוי מקביל |
| נקודת ייחוס | `bbox_bottom_center` אחיד לכל המחלקות |
| כניסה לאזור | תצפית ראשונה בפנים = `zone_enter` |
| כיוון חץ UI↔backend | מיושר ומכוסה בטסטים — לא שורש false crossings מעבר לקצה |
| Overlay ops | `showOverlays` בקוד אך לא מחובר לטאב המוצר |

---

## 2. שורשי כשל מאושרים לחציות שגויות

1. **מאושר בקוד:** חצייה לפי החלפת סימן על קו אינסופי — אובייקט יכול «לחצות» מעבר לקצוות A/B.  
2. **מנגנון מאושר:** שינוי מחלקה car↔truck יוצר `track_id` חדש; מצב קו לא עובר איתו.  
3. **סביר:** רעד bbox / bottom-center ליד הקו (הוקטן עם היסטרזיס + EMA אדפטיבי).  
4. **סביר:** FPS נמוך + קפיצה בין תצפיות.  
5. **נמוך:** מיפוי כיוון חץ (נבדק).  

**מקרה רגרסיה חובה:** `outside_segment` — תנועה שמחליפה צד מעבר לקצה הקטע **נדחית**. מכוסה ב־`test_phase335a_line_crossing.py`.

---

## 3. היררכיית סיווג אובייקטים

- משפחות: `PERSON` · `VEHICLE`
- מחלקות מפורטות: `person` | `car` | `truck` | `bus` | `motorcycle` | `bicycle`
- מודולים: `services/vision/object_taxonomy.py`, `services/edge-api/app/domain/vision_taxonomy.py`
- חוקים/מדדים: תמיכה ב־`object_classes` **וגם** `object_families`
- חוק `object_classes: ["car"]` **נשאר** car בלבד — לא מתרחב ל־VEHICLE
- שדות detection אופציונליים: `object_family`, `raw_class`, `stabilized_class`, `tracking_state`, `observed`

---

## 4. זהות מעקב וייצוב סיווג

- ByteTrack: **ליבה למשפחה** (person / vehicle) — לא לאדם↔רכב
- ייצוב מחלקה: רוב רצוף של ≥3 הצבעות לפני החלפת `stabilized_class`
- תחזית Kalman בלבד (`observed=false`) לא מאשרת אירועים מרחביים
- רוכבים: אדם ואופנוע נשארים מזהים נפרדים

---

## 5. חוזה קואורדינטות וגיאומטריה

- מודול: `app/domain/spatial/coords.py` — pixel ↔ normalized ↔ letterbox ↔ preview 640×360
- מנועים מרחביים צורכים **רק** נורמליזציה של פריים המקור
- נקודת ייחוס: `reference_point.py` — lower-center (estimated); לרכב EMA על אותה נקודה **ללא** היסט ממדי שרירותי; קפיצה גדולה → אמון גבוה בתצפית החדשה
- מסלול: `trajectory.py` — היסטוריה חסומה, ניקוי אחרי פער זמן, בלי הזיות תנועה

---

## 6. תיקוני חציית קו

- `evaluate_crossing` + `segment_intersection` עם `ENDPOINT_EPSILON=0.02`
- נדרשים: החלפת צד + חיתוך קטע סופי + תנועה מינימלית + רציפות זמן + כיוון
- קודי דחייה: `outside_segment`, `insufficient_movement`, `wrong_direction`, `gap_too_large`, `unconfirmed_track`, `jitter`, `duplicate`, …
- אותו `SpatialEvent` מסוג `line_cross` מזין חוקים ומדדים

---

## 7. חברות באזור (Zone)

| מצב / אירוע | משמעות |
|-------------|--------|
| `zone_enter` | מעבר מאושר מחוץ→פנים |
| `appeared_inside` | תצפית ראשונה מאושרת בפנים (לא חציית גבול) |
| `zone_presence` | נוכחות מאושרת — **כולל** אחרי `appeared_inside` (התראות נוכחות נשמרות) |
| `zone_exit` | מעבר מאושר פנים→חוץ (אחרי היסטרזיס) |
| `track_lost` | אובדן מעקב בלי יציאה מאושרת |

**תאימות:** ספירת `zone_entries` / חוקי `zone_enter` דורשים עכשיו מחוץ→פנים. אובייקט שמופיע בתוך אזור מוגבל עדיין מקבל `zone_presence` / dwell. סוף וידאו בלי outside → `track_lost` ולא `zone_exit` מלאכותי.

---

## 8. שינויי SpatialEvent

שדות חדשים (בין היתר): `object_family`, `stabilized_class`, `raw_class`, `geometry_id`/`geometry_snapshot`, `frame_seq`, `prev_point`, `intersection_point`, `trajectory`, `confirmation_reason`, `rejection_reason`, `geometry_kind`.  
Dedup לפי `occurrence_id`. אין lifecycle אירועי אבטחה מלא (3.3.5D).

---

## 9. אבחון מרחבי

- Video Lab / debug bundle — הרחבת סיבות דחייה  
- **לייב (מפתחים):** כפתור «אבחון מרחבי (מפתחים)» ב־`LiveCameraBar` / `CameraStage`  
- API: `GET /api/v1/cameras/{id}/live/spatial-diagnostics`  
- מציג: קווים+קצוות+חצים, אזורים, מסלולים, נקודות raw/stabilized, מזהי track, משפחה/מחלקה, חיתוכי חצייה, סיבות דחייה — על אותו פריים מנותח

---

## 10. תוצאות טסטים דטרמיניסטיים

| חבילה | תוצאה |
|-------|--------|
| `test_phase335a_line_crossing.py` | עבר (כולל outside_segment) |
| `test_phase335a_zones.py` | עבר |
| `test_phase335a_coords.py` | עבר |
| `test_phase335a_taxonomy.py` | עבר |
| `test_phase335a_family_track.py` (vision) | עבר |
| סה״כ קריטי edge-api (כולל רגרסיות למטה) | **101 passed** |
| vision bytetrack + family | **12 passed** |

---

## 11. רגרסיות

עודכנו במכוון לסמנטיקה החדשה:

- `test_spatial_rules.py` — first-inside → `appeared_inside`
- `test_ai_test_debug.py` — כנ״ל
- `test_phase15_ground_truth.py::test_s05c_*` — finalize בלי outside לא יוצר `zone_exit`

`test_phase15_ground_truth` + `test_ai_test_debug` + מדדים/גיאומטריה: **עברו** אחרי העדכון.

---

## 12. אימות חי (Jackson)

| פריט | תוצאה |
|------|--------|
| מודל | `yolox_m.onnx` · CUDA (RTX 4050) |
| Tile | `none` · forward_passes=1 |
| detection_fps מוגדר | 10 |
| detection_fps בפועל | ≈9.3 |
| פריים | 1920×1080 H.264 |
| משפחת אובייקט ב־diag | `VEHICLE` + `car` |
| דחיות לדוגמה | `insufficient_movement` (רעד ליד קו — צפוי) |
| אירוע חדש אחרי הפריסה | `line_cross` עם `object_family=VEHICLE` ו־`intersection_point` |

**לא מאומת במלואו בדוגם קצר:** דיוק גילוי הולכי רגל רחוקים בכל הפריים (מגבלת גלאי ידועה). לא בוצע benchmark גלאי חדש.

---

## 13. צפוי מול בפועל (מדגם)

| תרחיש | צפוי | בפועל | סיווג כשל |
|--------|------|--------|-----------|
| חצייה מחוץ לקטע | אין אירוע | דחייה `outside_segment` (סינתטי) | גיאומטריה — תוקן |
| רעד ליד קו | אין אירוע | `insufficient_movement` בלייב | גיאומטריה — תקין |
| car↔truck | אותו track | משפחתי + ייצוב (סינתטי) | מעקב — תוקן |
| הופעה בפנים | presence בלי enter | `appeared_inside` + presence | חוקים — שינוי מכוון |
| חציית יציאה Jackson (קו 6) | `a_to_b` | נצפה עם intersection | תקין במדגם |

---

## 14. מגבלות שנותרו

- גיאומטריה **מוערכת** בלבד — אין כיול מצלמה / הומוגרפיה / נפח 3D
- גלאי עדיין מפספס הולכי רגל רחוקים / קטנים
- ייצוב מחלקה עלול לאחר תגובה ב־~3 פריימים
- אבחון לייב למפתחים בלבד — לא עיצוב מוצר מחדש
- אמינות אבטחה מסחרית **לא** נטענת על סמך טסטים סינתטיים / מדגם חי קצר

---

## 15. קבצים ומיגרציות

**מיגרציית DB:** לא נדרשה (שדות ב־payload / SpatialEvent בזיכרון; `object_families` ב־JSON תנאים).

קבצים עיקריים שנוספו/שונו:

- `services/vision/object_taxonomy.py`, `trackers/bytetrack_adapter.py`, `trackers/bytetrack_core.py`, `trackers/base.py`, `detection_contract.py`, `pipeline/live_processor.py`, `pipeline/video_analyzer.py`
- `services/edge-api/app/domain/vision_taxonomy.py`
- `domain/spatial/{coords,reference_point,trajectory,lines,line_tracker,__init__}.py`
- `domain/rules/{tracker,engine}.py`, `domain/pipeline/detection_pipeline.py`, `domain/live/manager.py`, `api/{schemas,live}.py`
- `shared/schemas/{detection,rule}.schema.json`
- `apps/web/.../CameraStage.tsx`, `LiveCameraBar.tsx`, `lib/api.ts`, `i18n/he.ts`
- טסטים: `test_phase335a_*.py`, עדכוני `test_spatial_rules` / `test_phase15` / `test_ai_test_debug`

---

## 16. Rollback

1. לשחזר את הענף/קבצים לפני Phase 3.3.5A (`git checkout -- <paths>` או שחזור commit קודם — **רק באישור**).  
2. להפעיל מחדש edge-api עם אותם `VISION_*` ops.  
3. אין מיגרציית DB להחזיר.  
4. חוקים קיימים עם `object_classes` מפורטות ממשיכים לעבוד ללא שינוי נתונים.

---

## 17. כתובות והוראות בדיקה ידנית

| שירות | URL |
|--------|-----|
| Frontend | http://127.0.0.1:3000 |
| API | http://127.0.0.1:8024 |
| Login | `admin` / `admin123` |

**בדיקה ידנית מומלצת:**

1. לפתוח מצלמת Seattle Jackson — לוודא ניתוח פעיל.  
2. להפעיל «הצגת זיהויים» ואז «אבחון מרחבי (מפתחים)».  
3. לוודא קווים אדומים עם קצוות וחצים, מסלולים, נקודות ייחוס, תוויות `track_id` / משפחה.  
4. לעקוב אחרי רכב שחוצה את קו 5/6 — לוודא כיוון וחוסר חציות מחוץ לקטע.  
5. לבדוק אירוע חדש: `intersection_point` / `object_family` בפרטי האירוע (payload).  
6. לוודא שחוק car-only לא נורה על truck (אם קיים).

האפליקציה נשארת רצה לבדיקה ידנית.  
**אין מעבר ל־Phase 3.3.5B / 3.4 ללא אישור מפורש.**
