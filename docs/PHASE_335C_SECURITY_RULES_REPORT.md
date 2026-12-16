# VisionLayer — Phase 3.3.5C  
## דוח מימוש ואימות: מערכת חוקי אבטחה ממוקדת-מצלמה

**תאריך:** 16.12.2026  
**מצלמה חיה לפיתוח:** Seattle Jackson (`cam_live_seattle_jackson`)  
**גלאי / ריצה:** YOLOX-M · ByteTrack משפחתי · SpatialEvent · מנוע חוקים קיים (ללא שכתוב)  
**סטטוס:** Phase 3.3.5C הושלם ברמת מימוש + בדיקות אוטומטיות + אימות UI חי.  
**Commit:** לא בוצע (לפי דרישה).  
**שלב הבא:** לא להתקדם ל־Phase 3.3.5D ללא אישור מפורש.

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

## J. תוצאות בדיקות אוטומטיות

### Backend — `services/edge-api/tests/test_phase335c_security_rules.py`

**17/17 עברו** (הרצה חוזרת ב־16.12.2026):

- סינון `car` מדויק מול `truck`
- משפחת `VEHICLE`
- עדיפות `object_classes` על `object_families`
- סכמת `object_families` בלבד
- לו״ז overnight
- `line_cross` + משפחות
- severity ברירת מחדל / מפורש
- `scenario_id` לא משנה matching
- מחיקת גיאומטריה מקושרת → 409
- `geometry-health` read-only
- בידוד draft test (אין כתיבת Event)
- auto-stop לפי משך
- מחזור חיי API `rule-test`

### רגרסיה נלווית

- `test_phase335a_line_crossing.py` + phase335c: **35/35 עברו**

### Frontend (Vitest)

| קובץ | תוצאה |
|------|--------|
| `src/lib/rule-wizard/wizard.test.ts` | 38 עברו |
| `src/components/rules/wizard/wizard-ui.test.ts` | 14 עברו |
| `src/lib/vision-capabilities.test.ts` | 11 עברו |
| **סה״כ** | **63 עברו** |

כיסוי FE עיקרי: יצירה עם מצלמה נעולה · אין שלב מצלמה · שישה תרחישים · שדות מותנים · ניווט אחורה · מיפוי preset · RTL/מבנה שלבים · bicycle במשפחת רכב.

### אינטגרציה חיה (חלקי)

| תרחיש | תוצאה |
|--------|--------|
| פתיחת אשף מטאב חוקים של Jackson | מאושר |
| תרחיש חדירה → אובייקט אדם → אזור «נתיב צפון» → חומרה קריטי → סיכום | מאושר |
| `rule-test` על זיהויים חיים (15ש׳ / 5ש׳) | session פעיל, 0 matches בתקופה הקצרה — **לא** סומן כהצלחה |
| שמירת חוק חדש בסוף האשף | **לא בוצעה במכוון** (מניעת זיהום נתונים תפעוליים בזמן האימות) |
| יצירת אירוע תפעולי מחוק חדש אחרי שמירה | **לא מאומת בשידור חי בסשן זה** (ראו §L) |

---

## K. מגבלות ידועות

1. **אין push notification אמיתי** — מוסתר באשף הייצור.  
2. **אין מחזור חיי אירוע אבטחה** (ack, שיוך, false-alarm) — שמור ל־3.3.5D.  
3. **אין בריאות מצלמה / חסימת עדשה כחוק**.  
4. **אין זיהוי חסימה פיזית / רכב עצור** מעבר ל־dwell.  
5. **אין מולטי־מצלמה** לתרחיש בודד.  
6. בדיקת טיוטה קצרה **אינה** מדד דיוק שטח; תלויה בתנועה בפריים בזמן הבדיקה.  
7. חוקי `count` / `running_count` נשארים במסלול legacy בלבד — לא חלק מקטלוג האבטחה.  
8. יציאה מאשף בלי שמירה מבטלת טיוטה; גיאומטריות שנוצרו במהלך האשף מנוהלות לפי לוגיקת הקיים (אין orphan אוטומטי על ביטול אם נשמרו לשרת — יש לדווח דרך `geometry-health`).

---

## L. פריטים שלא אומתו / חלקיים

| פריט | סטטוס |
|------|--------|
| שמירה+הפעלה של חוק אבטחה חדש ואז יצירת Event תפעולי בשידור חי | לא בוצע בסשן האימות (מכוון) |
| התאמת dwell ארוכה ב־test mode מול תנועה חיה | לא נצפתה התאמה בחלון הקצר |
| סוויטת edge-api / vision / web המלאה end-to-end מעבר לקבצים לעיל | לא הורצה במלואה; הורצו ממוקדים + רגרסיית קו |
| עריכת כל ששת התרחישים אחד־אחד ב־UI חי | נבדק תרחיש חדירה לעומק; השאר מכוסים בטסטי מיפוי/UI |
| Setup + Video Lab regression מלא | נשמרו נקודות הכניסה בקוד; לא נבדקו ידנית בסשן זה |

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

## N. מצב מערכת בפיתוח (בסיום)

- edge-api ו־web נשארו רצים.  
- Seattle Jackson הוחזר ל־**online** אחרי ניתוק זמני של גשר HLS→RTSP (`ffmpeg` + MediaMTX על `8554/cam03`).  
- `geometry-health` עבור Jackson: `orphans=[]`, `dangling_rule_refs=[]`.  
- לא בוצע commit. לא בוצעה התקדמות ל־3.3.5D.

---

## O. הוראות Rollback

1. **קוד:** `git checkout --` / `git restore` על הקבצים המשונים תחת `apps/web` ו־`services/edge-api` (+ מחיקת קבצים חדשים שלא ב־git).  
2. **נתונים:** אין מיגרציית DB. חוקים עם `scenario_id`/`severity` ב־`conditions_json` ממשיכים לעבוד גם על מנוע ישן (שדות מתעלמים אם לא נתמכים) — מומלץ לא למחוק רשומות.  
3. **API זמני:** הסרת רואטרים `rule_test` / `geometry` מ־`main.py` מחזירה את פני השטח הקודם; מחיקת גיאומטריה תחזור ללא 409 אם גם `zones.py`/`lines.py` משוחזרים.  
4. **UI:** שחזור `rules/new/page.tsx` מחזיר אשף גלובלי עם בחירת מצלמה.  
5. **אין צורך** ב־rollback של YOLOX/ByteTrack/מדדים — לא שונו סמנטיקותיהם.

---

## P. המלצה לפני 3.3.5D

1. לאשר שמירת חוק אבטחה אחד בשידור חי ולתעד Event תפעולי מול תרחיש חדירה/חצייה.  
2. להריץ סוויטות רגרסיה מלאות של edge-api + vision + web לפני מיזוג.  
3. רק אז לפתוח Phase 3.3.5D (מחזור אירוע / ack / false-alarm) — **לא חלק ממסמך זה**.

---

**סוף דוח Phase 3.3.5C — עצירה כאן.**
