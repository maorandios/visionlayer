# VisionLayer — Phase 1.6: דוח סימולציית וידאו בזמן אמת

תאריך: 2026-11-30

---

## סיכום מימוש

Phase 1.6 הופך את מעבדת הווידאו למסך אחד לסימולציית מצלמה אבטחה על בסיס MP4:

1. **צינור אינקרמנטלי** — זיהויים מוזרמים ל־`DetectionPipeline` בצ׳אנקים קטנים (~8) בזמן הניתוח, עם שידור WebSocket מיידי לכל אירוע.
2. **סשן סימולציה** — `POST /api/v1/video-lab/assets/{id}/simulate` עם pause / resume / stop / restart.
3. **סנכרון 1x** — קצב מקור (realtime) עם האטה כשה־GPU מאחר; מצב `accelerated` לריצה מהירה.
4. **מסך מאוחד** — העלאה, ציור אזורים/קווים על הווידאו, אשף חוקים מוטמע, בקרות סימולציה, אירועים חיים, אבחון.
5. **סוף זרם** — `emit_exit_rules=False` כברירת מחדל: סוף סרטון / עצירה **לא** מייצרים התראת יציאה פיזית כוזבת.

---

## זרימה קודמת מול חדשה

| קודם | עכשיו |
|------|--------|
| העלאה → ניווט לאזור → ניווט לחוק → חזרה → ניתוח מלא → תוצאות | הכל ב־`/dev/video-lab` |
| זיהוי מלא ואז חוקים | זיהוי→חוקים→WS תוך כדי הריצה |
| אירועים אחרי הסרטון | אירועים מוקדמים מופיעים לפני EOF |
| יציאה סינתטית ב־finalize | מדדים בלבד; אין התראת יציאה מ־EOF |

---

## ארכיטקטורה בפועל

```mermaid
sequenceDiagram
  participant UI as VideoLab_UI
  participant API as simulate_API
  participant VA as analyze_uploaded_video
  participant DP as DetectionPipeline
  participant WS as WebSocket

  UI->>API: POST simulate
  API->>VA: on_detection paced 1x
  loop each detection microbatch
    VA->>API: detection
    API->>DP: handle_batch finalize=false
    DP->>WS: event.created
    WS->>UI: live event panel
  end
  API->>DP: finalize_stream emit_exit_rules=false
```

סנכרון תצוגה: השעון הקובע הוא `session.current_video_sec` (זמן מקור). נגן הווידאו נגרר אחריו; אם העיבוד מאחר מוצגת אזהרה והסימולציה ממתינה (realtime).

---

## קבצים ששונו / נוספו

| קובץ | תפקיד |
|------|--------|
| `app/domain/pipeline/detection_pipeline.py` | `emit_exit_rules`, `finalize_stream` |
| `app/domain/video_lab/simulation.py` | **חדש** — אורקסטרציית סשן |
| `app/api/video_lab.py` | endpoints סימולציה |
| `tests/test_phase16_simulation.py` | **חדש** |
| `tests/test_phase15_ground_truth.py` | EOS ללא יציאה כוזבת |
| `apps/web/.../video-lab/page.tsx` | מסך מאוחד |
| `apps/web/components/video-lab/SimulationStage.tsx` | **חדש** — וידאו+overlays |
| `apps/web/src/lib/api.ts`, `types-video-lab.ts` | API/טיפוסים |

---

## תיאור המסך החדש

`/dev/video-lab`:

- שמאל/מרכז: וידאו גדול עם שכבות אזורים, קווים, bbox, track ID, שעון מקור.
- בקרות: התחל / השהה / המשך / עצור / הפעל מחדש; בחירת auto|CUDA|CPU; realtime|מאיץ; stride.
- ימין: העלאת/בחירת MP4; ציור אזור/קו על הווידאו; אשף חוקים מוטמע; פאנל אירועים חי; אבחון ספק/FPS/תור.

---

## אימות GPU

משתמש ב־`VISION_EXECUTION_PROVIDER` דרך בחירת המשתמש בסשן (`auto`/`cuda`/`cpu`). אין התקנת תלויות חדשות. סטטוס ספק בפועל מוצג באבחון הסשן. ראיות CUDA מ־Phase 1.5 (פרופיל ORT) נשמרות.

---

## אימות תזמון אירועים

- זמן התנהגותי = `base_unix_ts + video_timestamp_sec`.
- אירוע כניסה בזמן מקור מוקדם נוצר לפני סיום הסרטון (טסט `test_incremental_chunks_emit_event_before_eof`).
- יצירת קליפ מדיה אינה חוסמת שידור WS (שידור מיד אחרי `handle_batch`).

---

## אסטרטגיית סנכרון ניגון

1. ברירת מחדל: **realtime 1x** — המתנה לפי `video_timestamp_sec` מול שעון קיר של תחילת הסשן.
2. אם העיבוד מאחר >0.35s — דגל `behind_realtime` + המתנה לסנכרון (לא overlays מטעים).
3. **accelerated** — ללא המתנת קיר.
4. בחירת אירוע בפאנל מבצעת seek היסטורי (`scrubSec`) בלי לשנות מצב מעקב של הסימולציה החיה; «חזרה לסימולציה חיה» מבטל scrub.

---

## רגרסיה

| חבילה | תוצאה |
|--------|--------|
| edge-api pytest | **173 passed, 1 skipped** |
| web vitest | **175 passed** |

---

## מגבלות ידועות

1. אין MP4 במאגר — אימות וידאו אמיתי דורש העלאה ידנית.
2. overlays חיים הם חלון מוגבל (~120 פריימים אחרונים) — לא כל היסטוריית הסרטון בזיכרון.
3. Rule Inspector החי מציג כרגע מדדי סשן + זנב; אבחון פריים־מלא של Phase 1.5 נשאר אחרי ניתוח מואץ/debug bundle.
4. מצב accelerated בסימולציה עדיין רץ דרך אותו צינור paced=false; ניתוח מואץ אופליין הישן זמין בנפרד.
5. RTSP/ONVIF לא מומשו (מכוון).

---

## הוראות בדיקה ידנית

1. הפעלת edge-api + web במצב development עם `FEATURE_VIDEO_LAB=true`.
2. פתיחת `/dev/video-lab`.
3. העלאת MP4 מורשה.
4. ציור אזור על הווידאו → שמירה.
5. «חוק חדש» → אשף מוטמע (כניסה לאזור / שהייה וכו׳) על אותה מצלמה וירטואלית.
6. בחירת CUDA (אם זמין) + מצב «זמן אמת 1x».
7. «התחל סימולציה» — לוודא bbox על הווידאו ואירועים בפאנל **לפני** סוף הסרטון כשהאירוע מתרחש מוקדם.
8. השהה / המשך / עצור / הפעל מחדש — לוודא שאין אירועים ישנים כאילו מהריצה החדשה.
9. לחיצה על אירוע → seek לזמן המקור; «חזרה לסימולציה חיה».
10. וידוא שסוף סרטון עם אדם שעדיין באזור **לא** יוצר התראת יציאה.

---

## סטטוס השלמת Phase 1.6

| קריטריון | סטטוס |
|-----------|--------|
| 1 מסך אחד | ✅ |
| 2–3 ציור אזורים/קווים + חוקים במקום | ✅ |
| 4–7 עיבוד/חוקים/אירועים פרוגרסיביים | ✅ (סינתטי + ארכיטקטורה) |
| 8 אירועים לא חסומים במדיה | ✅ |
| 9 pause/resume/stop/restart | ✅ |
| 10 איפוס מצב בין ריצות | ✅ |
| 11 בידוד video_lab scope | ✅ |
| 12 זמן מקור | ✅ |
| 13 אין יציאה כוזבת ב־EOF | ✅ |
| 14–15 רגרסיה | ✅ |
| 16 פער וידאו אמיתי מתועד | ✅ |

**Phase 1.6 הושלם מבחינת מימוש וקריטריוני קבלה טכניים.** אימות דיוק על צילום אמיתי נותר בידי המשתמש (סעיף הוראות).

לא בוצע commit.
