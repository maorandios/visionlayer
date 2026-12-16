# VisionLayer — Phase 3.3.5C  
## דוח מימוש ואימות: מערכת חוקי אבטחה ממוקדת-מצלמה

**תאריך:** 16.12.2026  
**מצלמה חיה לפיתוח:** Seattle Jackson (`cam_live_seattle_jackson`)  
**גלאי / ריצה:** YOLOX-M · ByteTrack משפחתי · SpatialEvent · מנוע חוקים קיים (ללא שכתוב)  
**סטטוס:** Phase 3.3.5C — **סגירה סופית הושלמה** (ראו §Q + §R).  
**URL פיתוח:** Web `http://localhost:3000` · API `http://127.0.0.1:8024`  
**Commit סגירה:** לא בוצע (לפי דרישה).  
**אודיט אירועים (קריאה בלבד):** `docs/PHASE_335D_EVENT_SYSTEM_AUDIT.md`  
**שלב הבא:** לא לממש Phase 3.3.5D ללא אישור מפורש.

מסמכי בסיס שנקראו לפני המימוש:
- `docs/PHASE_335C_RULE_SYSTEM_AUDIT.md`
- `docs/phase-3.3.5A-validation-report.md`

---

## A. תקציר מנהלים

Phase 3.3.5C ממיר את אשף החוקים הגנרי ל**קטלוג תרחישי אבטחה** על גבי אותם פרימיטיבים מרחביים (`zone_enter` / `zone_presence` / `dwell` / `line_cross`), בלי לשנות את מנוע הביצוע.

| יעד | תוצאה |
|-----|--------|
| יצירה רק מתוך דף מצלמה | **מאושר** — `cameraLocked` + הסרת זרימת יצירה עצמאית מ־`/rules/new` |
| תרחישי אבטחה בעברית | **מאושר** — 5 presets ביצירה (`scenario_id` יציב); `vehicle_passage_dwell` אוחד ל־`extended_presence` (נשמר לעריכת חוקים ישנים) |
| בדיקת טיוטה מבודדת | **מאושר** — `RuleTestSession` + API `rule-test/*` ללא כתיבת אירועים/מדדים |
| תאימות לחוקים ישנים | **מאושר** — עריכת legacy לפי `action` נשמרת; אין מיגרציה אוטומטית |
| הגנת גיאומטריה מקושרת | **מאושר** — מחיקה → 409 + דוח `geometry-health` לקריאה בלבד |
| סינון משפחות / מחלקות מדויק | **מאושר** — `object_classes` גובר על `object_families` |

---

## B. לפני / אחרי — זרימת עבודה

### לפני (אודיט 3.3.5C)

```
[/rules «חוק חדש»] → /rules/new → בחירת מצלמה → אובייקט → פעולה גיאומטרית → מקום → תנאים → סיכום
[דף מצלמה → חוקים] → אשף עם presetCameraId (בלי מצלמה) אך עדיין מודל «פעולה» גנרי
```

חסרים: תרחיש אבטחה, בדיקת טיוטה חיה, severity מוצרי, שכפול מתוך ops, הגנת מחיקת גיאומטריה.

### אחרי (מימוש)

```
דף מצלמה → טאב חוקים → «חוק חדש»
  → תרחיש אבטחה
  → בחירת אובייקט (+ מצב כניסה לחדירה)
  → מקום / גיאומטריה (תצוגת מצלמה חיה)
  → [פרטי משך — לשהייה בלבד]
  → תנאים (לו״ז / חומרה / קולדאון כשרלוונטי)
  → סיכום + בדיקת טיוטה חיה → שמירה והפעלה
```

| נקודת כניסה | התנהגות אחרי 3.3.5C |
|-------------|---------------------|
| `/?camera=…&tab=rules` | יצירה/עריכה/שכפול/מחיקה/הפעלה במקום |
| `/rules` | ניהול גלובלי בלבד — CTA מפנה לבחירת מצלמה / ניווט |
| `/rules/new?cameraId=…` | Redirect ל־`/?camera=…&tab=rules&createRule=1` |
| `/rules/new` בלי מצלמה | Redirect ל־`/` (ניווט מצלמות) |
| Setup / Video Lab | `presetCameraId` נשמר; אין בחירת מצלמה באשף הייצור |

**אימות UI חי:** נפתח אשף על Seattle Jackson; השלב הראשון הוא «איזה תרחיש אבטחה?» — **ללא** שלב בחירת מצלמה. שם המצלמה מוצג בכותרת האשף לאורך כל השלבים.

---

## C. תרחישי האבטחה שמומשו

| מזהה יציב | עברית | גיאומטריה | אובייקטים | תנאים ייעודיים |
|-----------|--------|-----------|-----------|----------------|
| `restricted_area_intrusion` | חדירה לאזור מוגבל | פוליגון | אדם / רכב / מחלקות מפורטות | מצב כניסה: `outside_to_inside` **או** `confirmed_presence` |
| `boundary_crossing` | חציית גבול | קו סופי | כנ״ל | כיוון אחד / שני כיוונים + חיצים |
| `extended_presence` | שהייה חריגה | פוליגון | אדם / רכב / מחלקות (כולל רכב במעבר) | `dwell` + משך; **ללא** טענת חסימה פיזית |
| `after_hours_activity` | פעילות מחוץ לשעות המותרות | פוליגון או כל הפריים | כנ״ל | לו״ז **שעות פעילות האזעקה** (כולל overnight) |
| `object_presence` | זיהוי אובייקט | פוליגון או כל הפריים | כנ״ל | נוכחות מאושרת (`zone_presence`) |
| `vehicle_passage_dwell` *(legacy)* | (אוחד לשהייה חריגה) | — | — | נשמר רק לעריכת חוקים שכבר נשמרו |

מטא־דאטה נשמרת ב־`conditions_json`:
- `scenario_id`
- `scenario_options` (`entry_mode`, `use_full_frame`, …)
- `severity` (`info` | `warning` | `critical`)
- `object_families` ו/או `object_classes`

**חשוב:** נוכחות `scenario_id` **אינה** משנה סמנטיקת ביצוע — רק מנחה את המיפוי בזמן יצירה/עריכה ואת תצוגת ה־UI.

---

## D. מיפוי תרחיש → טריגר מנוע

| תרחיש | אפשרות | `trigger` | שדות נדרשים |
|--------|---------|-----------|-------------|
| חדירה | כניסה מבחוץ־פנימה בלבד | `zone_enter` | `zone_id` |
| חדירה | נוכחות מאושרת (כולל `appeared_inside`) | `zone_presence` | `zone_id`, `min_duration_seconds=0` |
| חציית גבול | — | `line_cross` | `line_id`, `direction` |
| שהייה חריגה | — | `dwell` | `zone_id`, `min_duration_seconds` |
| אחרי שעות | — | `zone_presence` | `zone_id` או full-frame, `schedule` |
| שהיית רכב במעבר | — | `dwell` | משפחת/מחלקות רכב + משך |
| זיהוי אובייקט | — | `zone_presence` | אזור או full-frame |

### הבהרות מוצריות שנשמרו במכוון

1. **`appeared_inside` אינו מוצג כ«כניסה פיזית מאושרת»** — מצב `confirmed_presence` מנוסח כנוכחות מאושרת באזור.  
2. **שהייה** משתמשת בטריגר `dwell` האמיתי — לא ב־`zone_presence` + `min_duration` לא נתמך כתחליף.  
3. **After-hours:** הלו״ז הוא חלון **פעילות האזעקה**, לא היפוך עמום של לו״ז קיים. overnight (למשל 22:00–06:00) נשען על `is_within_schedule` הקיים.  
4. **שהיית רכב במעבר:** אין טענת blockage / stopped-vehicle.  
5. **`running_count` / ספירה:** אינם תרחיש אבטחה חדש; חוקי count ישנים נשארים בעריכת legacy.  
6. **Push notifications:** לא מוצגות באשף הייצור (משלוח לא ממומש).

---

## E. צילומי מסך — שלבי האשף (חי)

צילומים מאימות UI על Seattle Jackson (לילה, גיאומטריות קיימות על הפריים):

| שלב | קובץ |
|-----|------|
| 1 — בחירת תרחיש | `docs/assets/phase335c/phase335c-impl-01-scenario-step.png` |
| 2 — אובייקט + מצב כניסה | `docs/assets/phase335c/phase335c-impl-02-object-entry-mode.png` |
| 3 — מקום / אזור | `docs/assets/phase335c/phase335c-impl-03-place-zone.png` |
| 4 — תנאים + חומרה | `docs/assets/phase335c/phase335c-impl-04-conditions-severity.png` |
| 5 — סיכום + בדיקת טיוטה | `docs/assets/phase335c/phase335c-impl-05-review-test.png` |

צילומי רקע מהאודיט (לפני): `phase335c-01` … `phase335c-05` באותה תיקייה.

**RTL עברית:** מאושר בתצפית — כותרות, כרטיסי תרחיש, כפתורי המשך/חזרה, ותצוגת מצלמה קבועה משמאל לאשף.

---

## F. שינויי API / נתונים

### Additive — ללא מיגרציית DB חובה

לא נדרשה מיגרציית סכמת DB. שדות חדשים נשמרים בתוך `conditions_json` הקיים של `Rule`.

### סכמות / ולידציה (`schemas.py`, `rules.py`)

- `object_families: ["PERSON"|"VEHICLE"]` — מותר **בלי** `object_classes` (תוקן חוסר־עקביות).
- חובה: לפחות אחד מ־`object_classes` / `object_families`.
- `severity`: `info` | `warning` | `critical` (ברירת מחדל במנוע: `warning`).
- `scenario_id` / `scenario_options` — אופציונליים, max length מוגבל.

### סינון אובייקטים (`vision_taxonomy` + mirror ב־`services/vision/object_taxonomy.py`)

- אם `object_classes` **לא ריק** → סינון מדויק לפי מחלקות; `object_families` **לא מרחיב**.
- אחרת → הרחבת משפחות למחלקות מפורטות:  
  `PERSON` → `person`  
  `VEHICLE` → `car, truck, bus, motorcycle, bicycle`
- חוק «מכונית בלבד» **לעולם** לא מתרחב לכל הרכבים בשקט.

### גיאומטריה

- `DELETE /zones/{id}` / `DELETE /lines/{id}` → **409 Conflict** אם מקושר לחוק או למדד, עם פירוט ההפניות.
- `GET /api/v1/cameras/{id}/geometry-health` → `{orphans, dangling_rule_refs}` — **קריאה בלבד**; לא מוחק/משבית חוקים.

### בדיקת טיוטה

| מתודה | נתיב |
|--------|------|
| POST | `/api/v1/cameras/{camera_id}/rule-test/start` |
| GET | `/api/v1/cameras/{camera_id}/rule-test/status` |
| POST | `/api/v1/cameras/{camera_id}/rule-test/stop` |

גוף start: `conditions` (טיוטה), `cooldown_seconds`, `max_duration_seconds` (ברירת מחדל 120ש׳, חסום).

### Severity באירועים

`RuleMatch.severity` / `Event.severity` נגזרים מ־`conditions.severity` כשמוגדר; אחרת `warning`.

---

## G. ארכיטקטורת מצב בדיקה (Test Mode) ובידוד

```
LiveManager (detections קיימים מהמצלמה)
        │  feed (ללא YOLOX נוסף)
        ▼
RuleTestSession
  • DetectionPipeline פרטי (ZonePresenceTracker / LineCrossingTracker / CounterStore חדשים)
  • MetricsEngine = Noop (ingest ריק)
  • rules_override = [טיוטה אחת עם id=draft_test]
  • match_sink בזיכרון בלבד
  • auto-stop אחרי max_duration + stop מפורש משחרר מצב
```

### מה הבדיקה **אינה** עושה (מאומת בקוד + טסט)

| פעולה תפעולית | בזמן test |
|----------------|-----------|
| יצירת `Event` | לא |
| Broadcast התראות | לא |
| כתיבת מדדים | לא |
| שינוי `Rule.last_triggered_at` / cooldown תפעולי | לא |
| שינוי tracker/spatial של הייצור | לא |
| עדכון רשומת חוק | לא |
| הבטחת דיוק עתידי | לא (העתק אזהרה ב־UI) |

ב־UI: «התחל בדיקה» / עצירה; התאמות מועמדות/מאושרות עם חותמות זמן. אם אין התאמה:

> «לא נצפה אירוע תואם במהלך הבדיקה.»

אין סימון כ«בדיקת זיהוי שעברה». ניתן לשמור בלי התאמה חיה — סטטוס לא־מאומת מוצג באשף.

**Smoke חי (API):**  
`start` → `session=rtest_…`, `live=True` → 5ש׳ → `matches=0` → `stop` → `active=False`. לא נוצרו אירועי טסט תפעוליים.

---

## H. ניהול חוקים בטאב המצלמה

| פעולה | סטטוס |
|--------|--------|
| יצירה | מאושר |
| עריכה | מאושר (security + legacy) |
| הפעלה / השבתה | מאושר |
| שכפול **באותה מצלמה** | מאושר (`RulesList` / `RuleListRow`) |
| מחיקה עם אישור | מאושר |

תצוגת שורה: שם · תרחיש (אם יש `scenario_id`) · מסנן אובייקט · גיאומטריה · לו״ז · מופעל · חומרה (כשמוגדרת).

חוקים ישנים **בלי** `scenario_id` נערכים במסלול action-based ונשמרים ללא איבוד שדות legacy (למשל `count_threshold`, `running_count`).

---

## I. תאימות לאחור ושמירת סמנטיקה

| רכיב | שינוי בביצוע? |
|------|----------------|
| YOLOX / פרופיל ריצה | לא |
| ByteTrack משפחתי | לא |
| נקודת ייחוס / מסלול | לא |
| חציית קו סופי | לא |
| חברות באזור | לא |
| SpatialEvent pipeline | לא (נוסף רק dry-run path לבדיקה) |
| מנוע חוקים | Additive: severity + families precedence |
| מדדים | לא |
| Semantic search / Qdrant | לא |
| רשומות DB / אירועים קיימים | לא נדרסו |

**אין מיגרציה אוטומטית** של חוקים קיימים ל־presets.

---

## J. תוצאות בדיקות אוטומטיות (קבלה סופית 16.12.2026)

### edge-api — סוויטה מלאה

**309 passed · 7 skipped · 4 failed**

ארבע הבדיקות שכשלו בעבר **סווגו ותוקנו בסגירה** (ראו §R) — כעת **4/4 עוברות**.  
שורש הסמנטיקה: Phase 3.3.5A (`appeared_inside` / `track_lost`) + ניקוי `_spatial_seen` ב־`clear_run_dedupe`.

`test_phase335c_security_rules.py`: **17/17**.  
`test_integration_flow` — cooldown **per-track** (מוצר מאושר): **עובר**.

### vision

**79/79 passed** עם `VISION_EXECUTION_PROVIDER=auto`.

### GPU / hardware

| סוויטה | תוצאה |
|--------|--------|
| `services/vision/tests/test_gpu_inference_hardware.py` | **2/2** |
| `services/edge-api/tests/test_hardware_isolation.py` | **6/6** |

CUDA פעיל בריצת Jackson החיה (`CUDAExecutionProvider` · RTX 4050).

### web — Vitest מלא

**28 files · 192/192 passed** (כולל `rule-describe`, `ux-reorg`, wizard 335C).

### אינטגרציה חיה + רשומות מבודדות `ACCEPT335C_*`

ראו §Q. כל רשומות הבדיקה **נמחקו** בסיום; חוקים/אירועים תפעוליים קיימים לא נדרסו.

---

## K. מגבלות ידועות

1. **אין push notification אמיתי** — מוסתר באשף הייצור.  
2. **אין מחזור חיי אירוע אבטחה** (ack, שיוך, false-alarm) — שמור ל־3.3.5D.  
3. **אין בריאות מצלמה / חסימת עדשה כחוק**.  
4. **אין זיהוי חסימה פיזית / רכב עצור** מעבר ל־dwell.  
5. **אין מולטי־מצלמה** לתרחיש בודד.  
6. בדיקת טיוטה קצרה **אינה** מדד דיוק שטח; תלויה בתנועה בפריים בזמן הבדיקה.  
7. חוקי `count` / `running_count` נשארים במסלול legacy בלבד — לא חלק מקטלוג האבטחה.  
8. ביטול אשף מנקה גיאומטריות שנוצרו בסשן (`sessionCreatedZoneIds` / lines) כל עוד אינן נשמרו בחוק; גיאומטריה מקושרת לעולם לא נמחקת בשקט (409).  
9. קטלוג יצירה: **5** תרחישים (`vehicle_passage_dwell` אוחד ל־`extended_presence`).

---

## L. פריטים שלא אומתו / חלקיים

| פריט | סטטוס |
|------|--------|
| Event תפעולי חי מחוק אבטחה חדש בחלון קצר | **לא נצפה** ב־8ש׳ על Jackson — **לא זויף** |
| התאמת dwell ארוכה ב־test mode מול תנועה חיה | לא נצפתה בחלון הקצר |
| ניתוק מצלמה בזמן draft test | מאומת בקוד (`LiveManager.stop_camera` → `stop_rule_test`); לא הורץ ניתוק ידני בקבלה |
| Setup UI מלא | נקודת כניסה עם `presetCameraId` נשמרת; לא נבדק ידנית בסשן קבלה |
| 4 כשלי edge-api (metrics/video_lab/phase16/deepstream) | **תוקנו בסגירה** — ראו §R |

---

## M. קבצים עיקריים שנגעו

### Frontend
- `apps/web/src/lib/rule-wizard/scenarios.ts` — קטלוג תרחישים
- `apps/web/src/lib/rule-wizard/{steps,convert,types,config}.ts`
- `apps/web/src/components/rules/wizard/{RuleWizard,steps-security,RuleTestPanel,StepPlace,StepReview,steps-details}.tsx`
- `apps/web/src/app/(shell)/rules/new/page.tsx` — redirect camera-centric
- `apps/web/src/components/operations/CameraOpsPanel.tsx` — deep-link `createRule` + duplicate
- `apps/web/src/components/rules/{RulesList,RuleListRow}.tsx`
- `apps/web/src/lib/api.ts` — `ruleTest`, `geometryHealth`

### Backend
- `services/edge-api/app/domain/rules/rule_test.py`
- `services/edge-api/app/api/rule_test.py`
- `services/edge-api/app/domain/geometry_references.py` + `app/api/geometry.py`
- `services/edge-api/app/api/{zones,lines,schemas,rules}.py`
- `services/edge-api/app/domain/{vision_taxonomy,rules/engine}.py`
- `services/edge-api/app/domain/pipeline/detection_pipeline.py` — dry-run / `match_sink`
- `services/edge-api/app/domain/live/manager.py` — feed ל־rule-test
- `services/edge-api/tests/test_phase335c_security_rules.py`
- `services/vision/object_taxonomy.py` — mirror precedence

---

## N. מצב מערכת בפיתוח (בסיום סגירה)

| שירות | URL | מצב |
|--------|-----|------|
| Web | **http://localhost:3000** | רץ (HTTP 200) |
| edge-api | **http://127.0.0.1:8024** | רץ |
| מצלמה | Seattle Jackson | **online** · ~30 fps (לאחר שחזור MediaMTX/ffmpeg) |
| geometry-health | Jackson | orphans=0 · dangling=0 |

תיקונים מקומיים אחרי commit `b7612ca` (לא־committed):  
per-track cooldown · metrics `appeared_inside`/`track_lost` · `clear_run_dedupe` → `_spatial_seen` · עדכוני טסטים · `objectForClasses` · draft unmount stop · ניסוח UX.

**לא מומש** Phase 3.3.5D — רק אודיט קריאה בלבד ב־`PHASE_335D_EVENT_SYSTEM_AUDIT.md`.

---

## O. הוראות Rollback

1. **קוד:** `git revert` / `git restore` לפי הצורך מ־`b7612ca`; תיקוני הקבלה המקומיים — `git checkout --` על הקבצים המשונים.  
2. **נתונים:** אין מיגרציית DB.  
3. **API זמני:** הסרת רואטרים `rule_test` / `geometry` מ־`main.py`.  
4. **UI:** שחזור `rules/new/page.tsx` מחזיר אשף גלובלי עם בחירת מצלמה.  
5. **אין צורך** ב־rollback של YOLOX/ByteTrack/מדדים.

---

## P. המלצה לפני 3.3.5D

1. ~~לתפוס Event חי / סימולציה מבוקרת~~ — **בוצע בסגירה** (§R).  
2. ~~לטפל ב־4 כשלי edge-api~~ — **בוצע בסגירה** (§R).  
3. לקרוא את `docs/PHASE_335D_EVENT_SYSTEM_AUDIT.md` לפני מימוש מחזור־חיי אירוע.  
4. לא לפתוח מימוש 3.3.5D ללא אישור מפורש.

---

## Q. קבלה סופית — סיכום אימות (16.12.2026)

### תרחישי אבטחה (מיפוי מבוקר + API)

| תרחיש | trigger | severity | תוצאה |
|--------|---------|----------|--------|
| חדירה · כניסה מבחוץ | `zone_enter` | critical | מאושר |
| חדירה · נוכחות מאושרת | `zone_presence` | critical | מאושר |
| חציית גבול | `line_cross` | warning | מאושר |
| שהייה חריגה (כולל רכב במעבר) | `dwell` | warning | מאושר |
| אחרי שעות | `zone_presence` + schedule overnight | critical | מאושר |
| זיהוי אובייקט | `zone_presence` | info | מאושר |

### מחזור חיים (רשומות `ACCEPT335C_*` מבודדות)

Camera → Create (API) → Draft test → Activate → Edit severity → Disable → Delete cleanup — **מאושר**.  
Event חי בחלון 8ש׳ הראשון — **לא נצפה** (לא זויף). בסגירה (§R) — סימולציה מבוקרת + אירועים טבעיים חיים על Jackson.

### Draft test

| דרישה | תוצאה |
|--------|--------|
| Reuse detections (ללא YOLOX נוסף) | מאושר בקוד + live session על Jackson |
| אין Event/metrics תפעוליים | מאושר (טסטי בידוד + `last_triggered_at` לא השתנה) |
| אין שינוי tracker/cooldown תפעולי | מאושר (pipeline פרטי + Noop metrics) |
| Stop מפורש | מאושר |
| Auto-stop אחרי `max_duration` (≥5ש׳) | מאושר (5ש׳ → inactive) |
| Concurrent sessions | מאושר — start חדש **מחליף** session קודם לאותה מצלמה |
| ניווט Away / unmount | תוקן: `RuleTestPanel` עוצר session ב־cleanup עם refs |
| ניתוק מצלמה | מאושר בקוד (`stop_camera` → `stop_rule_test`); לא הורץ ידנית |

### גיאומטריה

- יצירת אזור טיוטה + מחיקה — מאושר.  
- מחיקת אזור מקושר — **409**.  
- `geometry-health` — orphans=0.  
- ביטול אשף — `cleanupSessionGeometry` (לא מוחק גיאומטריה שמורה/מקושרת).

### Severity

`info` / `warning` / `critical` — נוצרו ונשמרו ב־conditions; עריכה critical→warning — מאושר.

### Legacy / Video Lab

- חוק `count_threshold` נוצר (disabled) ונמחק — מאושר.  
- `GET /api/v1/video-lab/assets` — 200.  
- טסטי Video Lab כבדים — עודכנו לסמנטיקת `appeared_inside` (§R).

### באגים שתוקנו בקבלה (ללא פיצ׳רים חדשים)

1. Cooldown presence — per-track (מוצר) + עדכון טסט אינטגרציה.  
2. `objectForClasses` — קבוצת רכב קלאסית בלי bicycle עדיין = «כלי רכב».  
3. `RuleTestPanel` — עצירה ב־unmount באמת עובדת.  
4. הערת UX ב־`CameraOpsPanel` שלא שוברת `ux-reorg` test.

---

## R. סגירה סופית — ארבע בדיקות + אימות מחזור חיים (16.12.2026)

### R.1 סיווג ארבע הבדיקות שנכשלו

| בדיקה | סיווג | מה נעשה | למה זה נכון |
|--------|--------|----------|-------------|
| `test_metrics_persist_from_pipeline_without_rules` | **ציפיית טסט מיושנת** + השלמת מדדים | הטסט מעביר תחילה מחוץ לאזור ואז פנימה; `MetricsEngine` סופר `zone_entries` רק על `zone_enter`, ומעדכן occupancy גם ל־`appeared_inside` | Phase 3.3.5A: כניסה נצפית ≠ הופעה בפנים |
| `test_video_lab_fixture_creates_event` | **ציפיית טסט מיושנת** | `zone_entries == 0` מותר כשהאובייקט מתחיל בפנים; occupancy peak ≥ 1 | אותו הבחנה; אירוע presence עדיין נוצר |
| `test_restart_clears_run_dedupe` | **פגם מימוש אמיתי** | `clear_run_dedupe()` מלא מנקה גם `_spatial_seen` ו־`_rule_track_cooldown` | בלי זה, restart של ניתוח מדחיק occurrence_ids זהים בשקט |
| `test_continuous_mode_no_artificial_exit_until_stale` | **השלמת סמנטיקה 3.3.5A** | `track_lost` מוריד occupancy בלי `zone_exit`/`dwell` | אובדן תצפית זמני ≠ יציאה מאושרת |

**אימות:** ארבע הבדיקות האלה — **4/4 passed** (pytest עם `PYTHONPATH` כולל `services/vision`).  
**לא** הוחלשו assertions ו**לא** דולגו טסטים. התנהגות ייצור לא שונתה רק כדי «לעבור טסט».

הבחנות שנשמרו במכוון:

| מושג | משמעות מוצרית |
|------|----------------|
| Observed entry (`zone_enter`) | מעבר מבחוץ→פנים שנצפה |
| Appeared inside (`appeared_inside`) | הופעה ראשונה כבר בפנים — occupancy / presence, לא כניסה |
| Confirmed presence (`zone_presence`) | התאמת חוק נוכחות אחרי אישור מרחבי |
| Observed exit (`zone_exit`) | יציאה מבפנים→חוץ שנצפתה |
| Temporary observation loss (`track_lost`) | ניקוי occupancy בלי יציאה/dwell |

### R.2 מחזור חיים מבוקר — רשומות `CLOSE335C_*`

על Jackson **online** (~30–36 fps), עם רשומות מבודדות שנמחקו בסיום:

| שלב | ראיה |
|------|------|
| יצירת אזור + חוק | `zone_close335c_zone` · `rule_close335c_intrusion` · `enabled=true` · `severity=critical` · `scenario_id=restricted_area_intrusion` |
| הפעלה | נוצר enabled מההתחלה |
| התאמה מבוקרת | `simulate/detection` — tracks `92001` ו־`92002` (person) בתוך האזור |
| Event נשמר | ≥2 אירועים עם `rule_id`/`camera_id`/`severity=critical`/`object_class=person`/`state=new` |
| WebSocket | `event.created` ×2 לפחות (tracks נפרדים) |
| Evidence | בנתיב **simulate→bus** אין פריים חי → `media_status=none` (צפוי). בנתיב **live** הטבעי: `snapshot_only` + `clip_unavailable_reason=live_source_no_recorder` |
| ניקוי | חוק+אזור נמחקו; אירועי tracks 92001/92002 נמחקו מ־SQLite |

**Cooldown per-track:** שני אובייקטים נפרדים (`92001`, `92002`) יצרו התראות בלתי־תלויות — **מאושר**.  
**הערה (מאומתת, לא «מתוקנת בכפייה»):** בסימולציה מהירה עם `min_duration_seconds=0` הופיעו עד 2 אירועים לאותו track בתוך <1ש׳ למרות `cooldown_seconds=30`. ייתכן שמקורו בנתיב bus הנפרד מ־LiveManager; לא שונה ייצור בלי חקירה מוצרית נוספת.

### R.3 אירועים חיים טבעיים (חלון ארוך יותר)

בזמן הסגירה Jackson ייצר אירועים תפעוליים אמיתיים (`line_cross`, `zone_enter`, `dwell`, `zone_presence`) עם:

- snapshot על דיסק (`event-media/<id>/snapshot.jpg`) + bbox  
- `payload.live=true`  
- `clip_unavailable_reason=live_source_no_recorder` (ייצוג כן של היעדר מקליט)  
- שיוך לחוק/מצלמה/severity  
- הצגה בטאב אירועים של המצלמה + `/events` + toast WS  

צילומי מסך באודיט האירועים: `docs/assets/phase335d/`.

### R.4 Draft מקבילים / ניווט

| תרחיש | תוצאה |
|--------|--------|
| Start session A ואז B על אותה מצלמה | B **מחליף** את A (`session_id` חדש) |
| Stop | API מצלמה־ממוקד (`POST .../rule-test/stop`) — בלי `session_id`; עוצר את הסשן הפעיל הנוכחי |
| Unmount / ניווט מהאשף | `RuleTestPanel` + `runningRef` עוצרים ב־cleanup |
| מגבלת מוצר | שני טאבים על אותה מצלמה: stop מטאב ישן עלול לעצור סשן חדש (אין מזהה סשן ב־stop) |

### R.5 קבצים שנגעו בסגירה (לא־committed)

- `services/edge-api/app/domain/metrics/engine.py` — occupancy ל־`appeared_inside`; clear ל־`track_lost`  
- `services/edge-api/app/domain/pipeline/detection_pipeline.py` — `clear_run_dedupe` מנקה `_spatial_seen` / cooldown  
- `services/edge-api/tests/test_metrics_api.py` · `test_video_lab.py` · `test_integration_flow.py`  
- תיקוני FE קודמים (cooldown UX / draft unmount / object labels)

---

**סוף דוח Phase 3.3.5C (סגירה סופית).**  
מימוש Phase 3.3.5D **לא** בוצע — ראו אודיט ב־`docs/PHASE_335D_EVENT_SYSTEM_AUDIT.md`.  
Commit **לא** בוצע. מערכת הפיתוח נשארת רצה.
