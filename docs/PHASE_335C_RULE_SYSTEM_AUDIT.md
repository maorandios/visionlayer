# VisionLayer — Pre-Phase 3.3.5C  
## אודיט מערכת חוקים קיימת (טכני ומוצרי)

**תאריך:** 16.12.2026  
**היקף:** אודיט בלבד — ללא שינוי קוד, נתונים תפעוליים, קונפיגורציה, מודלים או commit.  
**בסיס:** קוד מקור אחרי Phase 3.3.5A + תיקוני המשך (finite line, vehicle collapse, running_count, UI גיאומטריות), תצפיות UI חיות, דגימות JSON מ־API (קריאה בלבד).  
**החלטת מוצר מחייבת:** יצירת חוק חייבת להיות camera-centric מתוך דף מצלמה; בחירת מצלמה בתוך האשף אסורה בזרימה העתידית.

### סיווג ממצאים

| תווית | משמעות |
|--------|---------|
| **מאושר בקוד** | נקרא ישירות מקוד / סכמות / API |
| **מאושר בתצפית** | נצפה ב־UI חי בזמן האודיט |
| **מאושר בדוח קודם** | מתועד ב־`docs/phase-3.3.5A-validation-report.md` או דוחות פאזה |
| **הנחה** | מסקנה סבירה מהקוד ללא הרצה ייעודית |
| **לא מאומת** | אין ראיית קוד/טסט/תצפית מספקת |

---

## A. תקציר מנהלים

מערכת החוקים הקיימת היא מנוע **טריגרים מרחביים גנריים** (כניסה/יציאה/נוכחות/שהייה/חציית קו/סף ספירה) שמייצר רשומות `Event`, ולא קטלוג תרחישי אבטחה מוצריים.

**מה כבר קיים היטב (מאושר בקוד + תצפית):**

1. יצירה מתוך דף מצלמה (`/?camera=…&tab=rules`) עם `presetCameraId` — **שלב המצלמה מדולג**.  
2. אשף אחד (`RuleWizard`) משותף ל־ops, `/rules`, Setup ו־Video Lab.  
3. גיאומטריות (אזורים/קווים) משותפות למצלמה, ניתנות לניהול בטאב חוקים, ומוצגות על הווידאו.  
4. אחרי 3.3.5A: משפחות PERSON/VEHICLE, ByteTrack משפחתי, נקודת ייחוס, חציית קטע סופי, `SpatialEvent` עשיר.  
5. הפרדה ברורה: **מדדים → פעילות**, **חוקים → אירועים**.

**פערים מול זרימת 3.3.5C (מאושר בקוד):**

1. אין בחירת **תרחיש אבטחה** — האשף מתחיל באובייקט → פעולה גיאומטרית.  
2. `/rules/new` הגלובלי **עדיין דורש בחירת מצלמה**.  
3. אין שלב «בדיקת חוק» (test) לפני שמירה/הפעלה.  
4. `push_notification` קיים בסכמה בלבד — אין משלוח התראות אמיתי.  
5. מחזור חיי אירוע אבטחה (ack ב־UI, שיוך, אזעקת שווא, severity מוצרי) חסר / מושהה ל־3.3.5D.  
6. תרחישי בריאות מצלמה (ניתוק / קפוא / חסימת עדשה) **אינם** סוגי חוק.

**מסקנה ארכיטקטונית:** עבור רוב תרחישי האבטחה המרחביים **אין צורך במנוע חוקים חדש**. נדרשת שכבת **presets / UX camera-centric** על פרימיטיבים קיימים, השלמות קטנות (לו״ז after-hours, occupancy כסף, health rules), ושיפור מחזור אירוע. מנוע חדש נדרש רק אם יידרשו לוגיקות שאינן SpatialEvent (בריאות זרם, קורלציות מולטי־מצלמה, מדיניות מורכבת).

---

## B. זרימת יצירת חוק נוכחית

### נקודות כניסה

| כניסה | נתיב / מנגנון | מצלמה מראש? | מאושר |
|--------|----------------|--------------|--------|
| טאב חוקים במצלמה | `/?camera=<id>&tab=rules` → `CameraOpsPanel` → `rule-create` | כן (`presetCameraId`) | קוד + תצפית |
| כפתור «חוק חדש» ברשימת חוקים במצלמה | `RulesList.onCreate` | כן | קוד + תצפית |
| סרגל AI Test | `CameraAiTestBar` → `onNeedRule` | כן | קוד |
| דף גלובלי | `/rules` → «חוק חדש» | לא | קוד + תצפית |
| יצירה גלובלית | `/rules/new` | רק אם `?cameraId=` | קוד + תצפית |
| עריכה | `/rules/[id]` או ops `rule-edit` | מהחוק | קוד |
| Setup | `/setup` phase `rule` | כן | קוד |
| Video Lab | `/dev/video-lab` «חוק חדש» | כן (`selected.camera_id`) | קוד |
| טאב אירועים ריק | מעביר לטאב חוקים (לא פותח אשף) | — | קוד |

**מאושר בתצפית:** ב־Jackson עם `tab=rules`, לחיצה על «חוק חדש» פותחת אשף מוטמע שמתחיל ב־«מה נרצה לזהות?» — **בלי** שלב מצלמה.

### טאבי דף מצלמה

`OPS_TABS` ב־`apps/web/src/components/operations/ops-url.ts`:

1. **פעילות** — מדדים רציפים (`ActivityPanel` + `MetricWizard`)  
2. **אירועים** — ציר אירועי חוקים  
3. **חוקים** — גיאומטריות + רשימת חוקים + יצירה/עריכה

### סדר שלבי האשף (בפועל)

`computeSteps` ב־`apps/web/src/lib/rule-wizard/steps.ts`:

```
[camera?] → object → action → [count_mode?] → [place?] → [details?] → conditions → review
```

| שלב | כותרת עברית | חובה? | ברירות מחדל / אפשרויות |
|------|-------------|--------|-------------------------|
| camera | איזו מצלמה? | רק כשאין `cameraId` | כל המצלמות |
| object | מה נרצה לזהות? | כן | **אדם** / **כלי רכב** בלבד |
| action | מה צריך לקרות? | כן | 7 פעולות (ראו §D) |
| count_mode | איפה לספור? | רק ל־`count` | כניסות / יציאות / חציית קו |
| place | לאיזה אזור / חציית קו / איפה לזהות | לפי פעולה | גיאומטריה קיימת או חדשה; `detected` → כל שדה הראייה |
| details | זמן שהייה / ספירה | לפי פעולה | dwell ברירת מחדל 30ש׳; סף 5 / חלון 600ש׳ |
| conditions | מתי החוק פעיל? | אופציונלי | **כל הזמן** (ברירת מחדל) / שעות מוגדרות |
| review | סיכום החוק | שם אופציונלי (הצעה אוטומטית) | יצירה: מופעל; עריכה: פעיל/מושהה |

**ברירות מחדל נוספות (`DEFAULT_WIZARD_STATE`):** `enabled=true`, `cooldownSeconds=30`, `direction="any"`, `outcome.notify=false`.

### פעולות ניהול

| פעולה | מצלמה (ops) | גלובלי `/rules` |
|--------|-------------|------------------|
| עריכה | כן (אשף מוטמע) | כן |
| הפעלה/השבתה | Switch | כפתורים |
| מחיקה | כן + אישור | כן + אישור |
| שכפול | **לא** | כן (`api.rules.duplicate`) |

### שימור הקשר מצלמה

- **מאושר בקוד:** `presetCameraId={camera.id}` ב־ops / setup / lab; `computeSteps` מדלג על `camera` כש־`cameraId` מוגדר.  
- **מאושר בקוד:** החלפת מצלמה או טאב מאפסת את ה־panel ל־`main` (יוצאים מהאשף).  
- **מאושר בקוד:** שמירה מחזירה לטאב חוקים של אותה מצלמה (`onSaved` / success «חזור למצלמה»).

---

## C. צילומי מסך של ממשקים קיימים

נשמרו תחת `docs/assets/phase335c/` (תצפית חיה, 16.12.2026):

| קובץ | תוכן |
|------|------|
| `phase335c-01-global-rules.png` | דף גלובלי «חוקים ואוטומציות» — 30 חוקים, סינון, שכפול |
| `phase335c-02-camera-rules-tab.png` | טאב חוקים במצלמת Jackson — גיאומטריות + רשימת חוקים + וידאו חי |
| `phase335c-03-wizard-camera-scoped-object.png` | אשף מוטמע מתוך מצלמה — שלב אובייקט **בלי** בחירת מצלמה |
| `phase335c-04-wizard-actions.png` | שלב «מה צריך לקרות?» — 7 סוגי פעולה |
| `phase335c-05-wizard-global-camera-step.png` | `/rules/new` — שלב מצלמה (הפער מול camera-centric) |

---

## D. מטריצת יכולות חוקים

### סוגי פעולה באשף ↔ טריגרים במנוע

| שם UI (עברית) | מזהה אשף | טריגר מנוע | סטטוס | גיאומטריה | Cooldown | הערות |
|---------------|----------|------------|--------|-----------|----------|--------|
| זוהה במצלמה | `detected` | `zone_presence` + אזור מלא־פריים | ממומש (מיפוי) | אזור `[[0,0]…[0,1]]` | חל | אין טריגר `detected` במנוע |
| נכנס לאזור | `zone_enter` | `zone_enter` | ממומש | אזור | **פטור** | אחרי 3.3.5A: כניסה = מחוץ→פנים בלבד |
| יצא מאזור | `zone_exit` | `zone_exit` | ממומש | אזור | **פטור** | Live: `emit_exit_rules=False` ב־finalize/stale |
| נמצא באזור | `zone_presence` | `zone_presence` | ממומש | אזור | חל | כולל `appeared_inside` |
| נשאר באזור זמן מסוים | `dwell` | `dwell` | ממומש | אזור + `min_duration_seconds` | חל | דורש SpatialEvent dwell |
| חצה קו | `line_cross` | `line_cross` | ממומש | קו + כיוון | **פטור** | קטע סופי; `edge_slack=0` |
| הכמות עברה סף | `count` | `count_threshold` **או** enter/exit/cross + `running_count` | ממומש (שני מצבים) | אזור/קו | לפי הטריגר הבסיסי | «רק לספור» → `count_progress` |

**אובייקטים באשף:** `person` → `["person"]`; `vehicle` → `["car","truck","bus","motorcycle","bicycle"]` (ללא bicycle בחלק מהדגימות השמורות — תלוי גרסת שמירה).  
**מנוע:** תומך גם ב־`object_families` (`PERSON`|`VEHICLE`); ולידציית API ב־`rules.py` עדיין דורשת `object_classes` לא־ריק (**פער**).

### התנהגויות רוחביות

| נושא | מצב | מאושר |
|------|------|--------|
| Confirmation מרחבי | כן — סיבות אישור/דחייה ב־SpatialEvent | קוד / 3.3.5A |
| Dedup / once_per_track | Live=`False`; Video Lab=`True` | קוד |
| Cooldown | שדה `cooldown_seconds`; פטור ל־enter/exit/line_cross | קוד |
| Rearm מפורש | אין ישות rearm — רק cooldown + occurrence_id | קוד |
| מניעת כפילות | occurrence_id מרחבי + once_per_track + cooldown לנוכחות/dwell/סף | קוד |
| יצירת התראה | תמיד `Event` על match (אם `actions` לא ריק) | קוד |
| `push_notification` | סכמה בלבד — **אין** שליחה בפועל | קוד |
| Severity מוצרי באשף | לא — ברירת מנוע `"warning"` | קוד |
| בדיקת חוק באשף | לא קיים | קוד + תצפית |

### דגימות JSON אנונימיות (קריאה מ־API, לא שונו)

**line_cross כיווני:**
```json
{
  "trigger": "line_cross",
  "object_classes": ["car", "truck", "bus", "motorcycle"],
  "camera_id": "cam_live_seattle_jackson",
  "line_id": "line_…",
  "direction": "b_to_a"
}
```

**zone_enter:**
```json
{
  "trigger": "zone_enter",
  "object_classes": ["car", "truck", "bus", "motorcycle"],
  "camera_id": "cam_live_seattle_jackson",
  "zone_id": "zone_…"
}
```

**dwell:**
```json
{
  "trigger": "dwell",
  "object_classes": ["car", "truck", "bus", "motorcycle"],
  "camera_id": "cam_live_seattle_jackson",
  "zone_id": "zone_…",
  "min_duration_seconds": 1
}
```

**running_count (ספירה מצטברת בלי סף):**
```json
{
  "trigger": "line_cross",
  "running_count": true,
  "object_classes": ["car", "truck", "bus", "motorcycle"],
  "camera_id": "cam_live_seattle_jackson",
  "line_id": "line_…",
  "direction": "any",
  "aggregation": { "metric": "unique_objects" }
}
```

**zone_presence / detected (מלא־פריים בפועל):**
```json
{
  "trigger": "zone_presence",
  "object_classes": ["person"],
  "camera_id": "vcam_…",
  "zone_id": "zone_…",
  "min_duration_seconds": 0
}
```

בזמן האודיט **לא נמצאו** חוקים שמורים מסוג `count_threshold` או `zone_exit` טהור במסד — היכולת קיימת בקוד/אשף (**מאושר בקוד**, דגימה חיה חסרה).

---

## E. ארכיטקטורת Backend / צינור ביצוע

### נתיב Live (אחרי 3.3.5A)

```
פריים מפוענח
  → Vision (YOLOX + ByteTrack משפחתי + taxonomy)
  → LiveManager.handle_detections
  → DetectionPipeline.handle_batch(
        once_per_track=False,
        metrics_scope="production",
        allow_stale_expiry=True,
        emit_exit_rules=False
     )
      1. נקודת ייחוס (reference_point)
      2. מסלול (trajectory)
      3. ZonePresenceTracker → enter / appeared_inside / presence / dwell / exit
      4. LineCrossingTracker → finite segment intersection
      5. SpatialEvent (+ diagnostic)
      6. CounterStore (ל־count_threshold)
      7. evaluate_rules → RuleMatch
      8. _enrich_running_count → לעיתים event_type=count_progress
      9. Persist Event + last_triggered_at
     10. MetricsEngine.ingest(spatial_events)
     11. snapshot (live) + broadcast_event_created
```

קבצים מרכזיים:

- `services/edge-api/app/domain/live/manager.py`
- `services/edge-api/app/domain/pipeline/detection_pipeline.py`
- `services/edge-api/app/domain/rules/engine.py`
- `services/edge-api/app/domain/rules/tracker.py`
- `services/edge-api/app/domain/spatial/{lines,line_tracker,reference_point,trajectory,__init__}.py`
- `services/edge-api/app/api/event_broadcast.py`
- `services/vision/trackers/bytetrack_*.py`, `object_taxonomy.py`

### Live מול Video Lab

| | Live | Video Lab |
|--|------|-----------|
| `once_per_track` | False | True |
| dedupe בין chunks | לא רלוונטי | `_run_fired[analysis_run_id]` |
| finalize / stale exits כחוקים | `emit_exit_rules=False` | דומה — אין יציאות מוצר סינתטיות |
| שידור WS | אחרי יצירת אירוע | לפי chunk / סימולציה |
| מדיה | snapshot; clips לרוב לא נתמכים בלייב | לפי נכס וידאו |

### הבדלים חשובים שמשפיעים על אמינות התראות

1. Live יכול לייצר מספר אירועים לאותו track לאורך זמן (אין once_per_track) — enter/cross מוגנים ב־occurrence_id + פטור cooldown.  
2. Presence/dwell כפופים ל־cooldown (ברירת אשף 30ש׳).  
3. קווים **ללא** ריפוי פיצול ID לרכב (אזורים כן) — מגבלה ידועה מ־3.3.5A.

---

## F. מודל נתונים וחוזי API

### ישויות SQLAlchemy (`adapters/models.py`)

**Rule:** `id`, `name`, `enabled`, `conditions_json`, `actions_json`, `cooldown_seconds`, `skill_id`, `last_triggered_at`, timestamps.  
**אין FK** ל־zone/line/camera — הקשרים בתוך JSON.

**Zone / Line:** שייכים ל־`camera_id` עם CASCADE במחיקת מצלמה. קו כולל `direction`, `label_a_to_b`, `label_b_to_a`.

**Event:** `camera_id`, `rule_id` (רך), `type`, `severity`, `object_class`, `track_id`, `zone_id`, `confidence`, `started_at`/`ended_at`, `state`, מדיה, `message_he`, `payload_json`, `source_analysis_run_id`.

### `RuleConditions` (API)

שדות עיקריים: `object_classes`, `object_families`, `camera_id`, `zone_id`, `line_id`, `direction`, `trigger`, `schedule`, `min_duration_seconds`, `threshold`/`count`/`operator`/`aggregation*`, `running_count`.

**Actions:** `create_event` | `push_notification` בלבד.

**Schedule:** `from`/`to` HH:MM, `days` אופציונלי, timezone אפקטיבי Asia/Jerusalem (הגדרות metrics).

### Endpoints

- `GET/POST /api/v1/rules`, `PATCH/DELETE /api/v1/rules/{id}`, `POST /validate`, duplicate  
- Zones/Lines תחת מצלמה ו־CRUD גלובלי לפי id  
- Events: list/get, snapshot/clip, `PATCH …/acknowledge`

---

## G. ניהול גיאומטריה

| שאלה | תשובה | מאושר |
|------|--------|--------|
| יצירת קווים / חיצים | אשף (`PlaceLineSetup` / `LineMetricSetup`) + דפי `/cameras/[id]/lines/new` + כיוון על התמונה | קוד |
| פוליגונים | `PolygonEditor` / `ZoneCreateForm` + אשף | קוד |
| אזור מלא־פריים | נוצר אוטומטית בשמירת `detected` בשם «כל שדה הראייה» | קוד |
| שיתוף בין חוקים | כן — אותו `zone_id`/`line_id` ב־JSON של חוקים שונים | קוד + תצפית (מונה «חוקים מקושרים») |
| שיתוף עם מדדים | כן — אותן ישויות גיאומטריה; מדדים ב־`MetricDefinition` | קוד |
| חוק עם מספר גיאומטריות | לא — שדה יחיד zone **או** line | קוד |
| עריכת גיאומטריה | PATCH מעדכן נקודות; חוקים מצביעים ל־id — **משתמשים בגיאומטריה המעודכנת** | הנחה חזקה / קוד |
| מחיקת גיאומטריה | מוחקת שורה בלבד; חוקים נשארים עם id יתום; UI מזהיר על linked rules | קוד + תצפית |
| Snapshot גיאומטריה באירוע | SpatialEvent כולל snapshot בזיכרון; **אינו** נשמר כעותק פוליגון ב־Event DB; יש diagnostic חלקי ב־payload | קוד |
| מערכת קואורדינטות | נורמליזציה 0–1 על פריים מקור; אשף/לייב/ראיות דרך אותו חוזה coords | קוד / 3.3.5A |

ניהול בטאב חוקים: `CameraGeometriesSection` — רשימה, מחיקה בודדת/הכול, סימון על הווידאו.

---

## H. חוקים ↔ מדדים ↔ אירועים

| תת־מערכת | מייצרת | צרכנית UI |
|-----------|---------|-----------|
| SpatialEvent | שכבה מרחבית משותפת | — |
| Rules | `Event` (התראות) | טאב אירועים / `/events` |
| Metrics / MetricDefinition | דגימות + state (ספירות, תפוסה…) | טאב **פעילות** / Insights |
| Activity | תצוגת מדדים רציפים | לא אירועי חוק |
| Events | היסטוריית התראות + מדיה | ציר אירועים |

**אותו SpatialEvent יכול:** להעלות מדד **וגם** להפעיל חוק — אין ספירה כפולה של «ירי חוק» לתוך metrics.

**למה ספירות מדד ≠ ספירות אירוע:**

1. מדד רץ גם בלי חוק תואם.  
2. חוק כבוי / מחוץ ללו״ז / cooldown / once_per_track.  
3. יציאות stale עשויות להזין מדדים בלי אירוע מוצר.  
4. `running_count` / `count_threshold` שונים מספירת metric continuous.  
5. פילטר מחלקות/משפחה שונה בין הגדרות.

כפילות קונceptualית ב־UX: «סף ספירה» כחוק מול «ספירת חציות» כמדד — מוצרים שונים, גיאומטריה משותפת.

---

## I. מחזור חיי אירוע / התראה

| יכולת | קיים? | פירוט |
|--------|--------|--------|
| זמן זיהוי / התחלה | כן | `started_at` (+ `trigger_timestamp_sec` / video ts ב־payload) |
| זמן אישור מרחבי | חלקי | ב־SpatialEvent / diagnostic — לא שדה Event נפרד «confirmed_at» |
| Severity | שדה DB כן; UI מוצרי מוגבל | ברירת מנוע `warning` |
| State | כן | `new` → `acknowledged` (API) |
| Acknowledgment | API + client stub; **UI הוסר במכוון** | טסטים `events-ui.test.ts` |
| שיוך למפעיל | לא | — |
| True/False alarm | לא | — |
| Resolution / סגירה | לא מעבר ל־ack | — |
| הערות מפעיל | לא | — |
| Snapshot | כן | Live לעיתים `snapshot_only` |
| Clip pre/post | חלקי | API קיים; לייב לרוב ללא clips |
| ראיות גיאומטריה/מסלול | חלקי ב־payload | `spatial_diagnostic`, intersection, trajectory |
| WebSocket | `event.created` בלבד | אין `event.updated` |
| התראת Push | סכמה בלבד | אין שליחה |

מסמך 3.3.5A מציין במפורש: אין lifecycle אבטחה מלא עד **3.3.5D**.

---

## J. מטריצת מוכנות לתרחישי אבטחה

| תרחיש מוצע | תמיכה | רכיבים לשימוש חוזר | חסר Backend | חסר Frontend | מנוע חדש? | Preset על פרימיטיבים? |
|-------------|--------|---------------------|-------------|--------------|-----------|------------------------|
| חדירה לאזור מוגבל | **חלקי→מלא** עם preset | `zone_enter` / `zone_presence` + schedule | מדיניות severity/escalation | תרחיש + ניסוח אבטחה | לא | כן — zone_enter + person/vehicle |
| נוכחות מחוץ לשעות | **חלקי** | `zone_presence`/`detected` + `schedule` | לוגיקת «מחוץ לשעות» מפורשת (היום schedule = חלון פעילות) | בחירת after-hours אינטואיטיבית | לא | כן — היפוך לו״ז / preset |
| Loitering | **מלא** (פרימיטיב) | `dwell` | — | שם תרחיש + ברירות זמן | לא | כן |
| חציית גבול כיוונית | **מלא** | `line_cross` + direction + labels | ריפוי ID בקווים | תרחיש | לא חובה | כן |
| כניסת רכב | **מלא** | zone_enter / line + vehicle classes | — | preset רכב | לא | כן |
| יציאת רכב | **חלקי** | `zone_exit` / line | finalize Live לא מייצר יציאות מוצר | preset | לא | כן, עם מגבלת stale |
| חסימת מעבר | **לא / חלש** | occupancy metric / dwell על אזור מעבר | כלל «חסימה» (עצם חוסם מעבר זמן X) | UI תרחיש | אולי הרחבת לוגיקה | חלקי — dwell/occupancy |
| סף תפוסה | **חלקי** | `occupancy_*` במדדים; `count_threshold` בחוקים | כלל occupancy_current כטריגר חוק | חיבור מדד↔התראה | לא בהכרח | כן אם מחברים metric→rule או count |
| ניתוק מצלמה | **לא כחוק** | `Camera.status` / live connection state | Rule trigger על health | תרחיש בריאות | **כן או מנוע health נפרד** | לא על spatial |
| וידאו קפוא | **לא** | אולי גיל פריים בלייב | זיהוי frozen frame + חוק | UI | כן/שירות health | לא |
| חסימת תמונה / עדשה | **לא** | — | זיהוי occlusion/black/blur | UI | כן | לא |

**מסקנה:** רוב תרחישי האבטחה המרחביים = **presets**. תרחישי בריאות מצלמה דורשים יכולת חדשה שאינה SpatialEvent.

---

## K. מלאי רכיבי Frontend

### ליבה לשימור / הרחבה

| נתיב | תפקיד |
|------|--------|
| `apps/web/src/components/rules/wizard/RuleWizard.tsx` | אשף יצירה/עריכה |
| `…/wizard/{steps-choose,steps-details,StepPlace,PlaceLineSetup,StepReview,wizard-context,CameraSnapshot,RulePreview,ChoiceCard}.tsx` | שלבים |
| `apps/web/src/lib/rule-wizard/{steps,config,convert,types}.ts` | מכונת מצבים + מיפוי API |
| `apps/web/src/components/rules/{RulesList,RuleListRow}.tsx` | רשימת חוקים במצלמה |
| `apps/web/src/components/operations/{CameraOpsPanel,OperationsWorkspace,ops-url,CameraGeometriesSection,CameraStage,ActivityPanel}.tsx` | דף מצלמה |
| `apps/web/src/components/metrics/LineMetricSetup.tsx` | ציור קו משותף לחוקים ומדדים |
| `apps/web/src/components/zones/*`, `…/lines/*` | עורכי גיאומטריה |
| `apps/web/src/components/events/{EventTimeline,EventDetailView,EventThumbnail}.tsx` | אירועים |
| `apps/web/src/providers/EventsProvider.tsx` | realtime |

### דף ניהול גלובלי (יישאר לפי החלטת מוצר)

| נתיב | תפקיד |
|------|--------|
| `apps/web/src/app/(shell)/rules/page.tsx` | קטלוג + שכפול |
| `apps/web/src/app/(shell)/rules/new/page.tsx` | יצירה גלובלית (כולל שלב מצלמה) |
| `apps/web/src/app/(shell)/rules/[id]/page.tsx` | עריכה |
| `apps/web/src/components/rules/RuleCard.tsx` | כרטיס בדף הגלובלי בלבד |

### Legacy / לא בשימוש ב־ops

| נתיב | הערה |
|------|------|
| `apps/web/src/components/cameras/CameraMetricsPanel.tsx` | Legacy — אסור ב־ops (`ux-reorg.test.ts`) |
| `createRuleForCam` ב־`he.ts` | מחרוזת ללא שימוש בקומפוננטות |

### צמוד לאשף הנוכחי (ישתנה לתרחישים)

- `config.ts` ACTIONS כרשימת טריגרים גיאומטריים  
- `computeSteps` / `STEP_GROUPS` (אין קבוצת scenario)  
- `steps-choose.tsx` בחירת object→action חופשית  

### תומך camera-centric כבר היום

- `presetCameraId` + `embedded` ב־`RuleWizard`  
- `CameraOpsPanel` views `rule-create` / `rule-edit`  
- `CameraSnapshot` על המצלמה הנוכחית  

---

## L. ניתוח פער — זרימה Camera-Centric עתידית

### יעד מוצר

```
דף מצלמה → חוק חדש → תרחיש אבטחה → סוג אובייקט
  → גיאומטריה → תנאים/לו״ז → בדיקת חוק → שמירה והפעלה
```

המצלמה ידועה מהקשר; **אין** בחירת מצלמה באשף. דף `/rules` נשאר ניהול.

### מה כבר תואם

| דרישה | מצב |
|--------|------|
| פתיחה מתוך דף מצלמה | קיים |
| `camera_id` מהקשר | קיים (`presetCameraId`) |
| בלי בחירת מצלמה ב־ops | קיים |
| תצוגת פריים/לייב של המצלמה | קיים (stage + snapshot) |
| שימוש חוזר בגיאומטריה | קיים |
| הגדרה + הפעלה | קיים (בלי test) |

### מה חייב להשתנות (תכנון בלבד — לא מממשים כאן)

1. **שלב ראשון חדש:** קטלוג תרחישי אבטחה (לא ACTIONS גולמיים).  
2. **מיפוי preset →** object + trigger + geometry hints + schedule defaults + severity.  
3. **שינוי `computeSteps` / `STEP_GROUPS`:** scenario לפני object; camera רק בנתיב ניהול גלובלי או מוסתר.  
4. **`/rules/new`:** להפוך לניהול/הפניה למצלמה, או לחייב deep-link `cameraId` / לאפשר יצירה רק מתוך מצלמה.  
5. **שלב Test:** סימולציה / Video Lab / מצב ניטור זמני לפני activate — **לא קיים**.  
6. **שכפול גם ב־ops** (אופציונלי לניהול).  
7. **אין ישות Scenario ב־DB היום** — אפשר להתחיל כקטלוג FE שממלא `conditions_json`.

---

## M. כיסוי בדיקות ואימות

### Unit / Integration (edge-api) — מאושר בקיום קבצים

| אזור | קבצים מייצגים |
|------|----------------|
| מנוע חוקים | `test_rule_engine.py`, `test_spatial_rules.py`, `test_rules_toggle_isolation.py` |
| 3.3.5A גיאומטריה/טקסונומיה | `test_phase335a_line_crossing.py`, `test_phase335a_zones.py`, `test_phase335a_coords.py`, `test_phase335a_taxonomy.py` |
| מדדים | `test_metrics_engine.py`, `test_metric_definitions.py` |
| מדיה / אינטגרציה | `test_event_media.py`, `test_integration_flow.py` (כולל acknowledge API) |
| Video Lab / timestamps | `test_video_lab.py`, `test_video_timestamp_rules.py` |

דוח 3.3.5A: חבילות phase335a עברו; סה״כ קריטי edge-api דווח כ־101 passed באותו מועד.

### Frontend contracts

`wizard.test.ts`, `wizard-ui.test.ts` (כולל דילוג מצלמה עם `presetCameraId`), `rules-list-ui.test.ts`, `events-ui.test.ts` (אין ack UI), `ux-reorg.test.ts`.

### Vision

`test_phase335a_family_track.py`, `test_bytetrack.py` — זהות מעקב, לא אשף חוקים.

### Live / ידני

- אימות חי Jackson מתועד ב־`phase-3.3.5A-validation-report.md`.  
- **מאושר מוצרית (מחוץ לחבילת acceptance אוטומטית):** בעל המוצר דיווח על בדיקה ידנית מוצלחת של חוקים ואמינות התראות — **אין** לפרש זאת כ־acceptance suite אוטומטי שהושלם.  
- אין suite אוטומטי שמכסה «תרחיש אבטחה מקצה לקצה כולל UI ack / false alarm».

### לא מכוסה / דק

- Presets אבטחה, שלב Test, health rules  
- `push_notification` delivery  
- עריכת גיאומטריה → השפעה על חוקים קיימים (אין טסט ייעודי שמצאנו)  
- השוואת ספירת מדד מול ספירת אירוע כמוצר

---

## N. באגים, מגבלות וחוב טכני

1. **`push_notification` מת־חי** — סכמה/סיד בלבד.  
2. **ולידציית API דורשת `object_classes`** למרות שסכמה/מנוע מאפשרים families.  
3. **חוסר סימטריה:** ריפוי פיצול רכב באזורים ולא בקווים.  
4. **`detected` מזויף** כ־`zone_presence` + אזור מלא־פריים.  
5. **`zone_presence` עם min_duration>0** לא מניע את אותו מסלול dwell spatial כמו `trigger=dwell`.  
6. **יציאות בסוף זרם** לא כאירועי מוצר ב־Live.  
7. **אשף לא חושף cooldown/severity/notify** למשתמש (cooldown נשמר כ־30).  
8. **יתומי גיאומטריה** אחרי מחיקה — חוקים שבורים עד עריכה ידנית.  
9. **אין snapshot גיאומטריה היסטורי** מלא באירוע.  
10. **שכפול רק גלובלי.**  
11. **דף גלובלי עדיין camera-first** — סותר את כיוון המוצר ל־3.3.5C.  
12. **אירועים ללא workflow אבטחה** ב־UI.

---

## O. רכיבים לשמר

- `DetectionPipeline` + `SpatialEvent` + trackers אחרי 3.3.5A  
- `evaluate_rules` / טריגרים מרחביים קיימים  
- `RuleWizard` כמעטפת (עם שינוי סדר/presets)  
- `presetCameraId` + הטמעה ב־`CameraOpsPanel`  
- `CameraGeometriesSection` + עורכי קו/אזור  
- `LineMetricSetup` משותף  
- הפרדת Activity (מדדים) מ־Events (התראות)  
- מערכת coords נורמלית אחידה  
- דף `/rules` כניהול/אדמין (לא כיצירה הראשית)

---

## P. רכיבים לשפר או להחליף

| רכיב | כיוון |
|------|--------|
| `ACTIONS` / בחירת «מה קורה» | להחליף/לעטוף בקטלוג תרחישי אבטחה |
| `computeSteps` | scenario-first; camera רק מחוץ לזרימת מצלמה |
| `/rules/new` | ליישר ל־camera-centric (הפניה / חובת הקשר) |
| Review בלי Test | להוסיף שלב אימות |
| Event UI | מחזור אבטחה (3.3.5D) — ack, disposition, notes |
| `push_notification` | לממש או להסיר מהמוצר |
| LineCrossingTracker | ריפוי זהות רכב כמו באזורים |
| Health monitoring | מודול נפרד / טריגרי חוק חדשים |

---

## Q. רצף מימוש מומלץ ל־Phase 3.3.5C

1. **עיגון UX camera-centric:** כל יצירה מ־ops; `/rules` לניהול בלבד; חסימת/הפניית יצירה גלובלית בלי מצלמה.  
2. **קטלוג תרחישים (presets)** על פרימיטיבים קיימים — בלי מנוע חדש.  
3. **מיפוי תרחיש →** object + trigger + geometry requirements + schedule defaults.  
4. **שלב Test** מינימלי (ניטור זמני / Lab / dry-run על פריים נוכחי).  
5. **שמירה + activate** עם הודעת הצלחה חזרה לטאב חוקים.  
6. **After-hours / occupancy-as-alert** כהרחבות preset קטנות על schedule + count/occupancy.  
7. **לא לכלול ב־3.3.5C:** מנוע health מלא, ticketing אירועים (3.3.5D), redesign מדדים.  
8. **חוב טכני מקביל קטן:** יישור ולידציית `object_families`, אזהרת יתומי גיאומטריה בעריכת חוק.  
9. **קריטריון יציאה:** יצירה מתוך מצלמה בלי בחירת מצלמה; לפחות 4–5 תרחישי אבטחה כ־preset; טסטי חוזה FE + רגרסיית spatial קיימת ירוקה.

---

## נספח: הפרדת עובדות / הנחות / לא מאומת

**עובדות מאושרות בקוד או בתצפית חיה:** סעיפים B–I העיקריים, דילוג מצלמה ב־ops, שלב מצלמה ב־`/rules/new`, שבע פעולות אשף, פטור cooldown, Live vs Lab `once_per_track`, היעדר UI ack, היעדר מימוש push, צילומי מסך ב־`docs/assets/phase335c/`.

**הנחות סבירות:** עריכת נקודות גיאומטריה משפיעה מיידית על חוקים מצביעים ל־id; רוב תרחישי האבטחה המרחביים יספיקו כ־presets.

**לא מאומת באודיט זה:** אמינות שדה מלאה של כל 30 החוקים השמורים; ביצועי false-positive בלייב מעבר לדיווחי מוצר/3.3.5A; התנהגות clips בלייב בכל סוגי מצלמה; קיום חוקי `count_threshold` שמורים בסביבה הנוכחית.

---

**סוף אודיט Pre-Phase 3.3.5C.**  
אין שינויי ארכיטקטורה, קוד, נתונים או commit במסגרת מסמך זה.
