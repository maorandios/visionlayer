# VisionLayer — Phase 3.3.5D  
## אודיט מערכת אירועים קיימת (קריאה בלבד — ללא מימוש)

**תאריך:** 16.12.2026  
**היקף:** מיפוי UX · נתיב יצירה · מודל נתונים · ראיות · WebSocket · מחזור חיים · זרימת מפעיל · אחסון · כיסוי בדיקות · המלצות  
**מצלמה חיה:** Seattle Jackson (`cam_live_seattle_jackson`)  
**סטטוס:** אודיט בלבד — **לא** מומשו פיצ׳רי מחזור־חיי אירוע / UI חדש / שינויי מודל AI / Qdrant  
**מסמך קדם:** `docs/PHASE_335C_SECURITY_RULES_REPORT.md` (§R סגירה)

### מקרא אמינות

| תווית | משמעות |
|--------|--------|
| **מאומת** | נצפה בקוד ו/או בריצה חיה בסשן זה |
| **הנחה** | מסקנה סבירה מהקוד בלי אימות ריצה ייעודי |
| **לא מאומת** | לא נבדק בסשן / חסר ראיה |

---

## תקציר מנהלים

מערכת האירועים הקיימת היא **צינור התראות מבוסס־חוקים**: Detection → Tracking → SpatialEvent → RuleMatch → שורת `events` → (אופציונלי) מדיה → `event.created` ב־WebSocket → Timeline/Detail ב־UI.

מה שקיים היום מתאים ל־«היסטוריה כרונולוגית של מה שהחוקים יצרו» — לא לחדר בקרה עם תיק חקירה.  
`acknowledge` קיים ב־API בלבד; ה־UI במכוון **אינו** מציג כפתור אישור. **אישור ≠ אימות שאיום אבטחה אמיתי התרחש.**

| רכיב | מצב |
|------|------|
| יצירת אירוע מחוק חי | **מאומת** (Jackson חי + סימולציה מבוקרת) |
| Snapshot חי + bbox | **מאומת** (`media_status=snapshot_only`) |
| קליפ חי pre/post | **חסר** — מסומן ביושר `live_source_no_recorder` |
| קליפ Video Lab | **מאומת בקוד** (`domain/media`) |
| מחזור חיים תפעולי (חקירה / false alarm / שיוך) | **חסר** |
| סינון/חיפוש עשיר | **חלקי** (camera/state/limit ב־API; UI כמעט בלי פילטרים) |

---

## 1. חוויית משתמש נוכחית

### 1.1 ממשקים — מפה

| ממשק | נתיב / רכיב | מאומת |
|------|-------------|--------|
| טאב אירועי מצלמה | `/?camera=…&tab=events` · `CameraOpsPanel` + `EventTimeline` | כן — צילום |
| דף אירועים גלובלי | `/events` · `apps/web/src/app/(shell)/events/page.tsx` | כן — צילום |
| פרטי אירוע (דף) | `/events/[id]` · `EventDetailView` variant=`page` | כן — צילום |
| פרטי אירוע (פאנל ops) | אותו `EventDetailView` variant=`panel` | כן |
| התראות חיות | `EventsProvider` → toast `toastNewEvent` + מונה «אירועים חדשים» ב־`AppShell` | כן |
| כרטיס/שורה | `EventTimeline` (ציר כרונולוגי, אייקון לפי type) | כן |
| תמונת מצב | `EventThumbnail` + תמונה גדולה ב־Detail | כן |
| נגן וידאו | `<video>` ב־Detail כש־`has_clip` | כן בקוד; חי — אין קליפ |
| סינון / חיפוש | API: `camera_id`, `state`, `limit`; UI גלובלי: scoping ל־Video Lab runs בלבד | חלקי |
| פעולות מפעיל ב־UI | צפייה בראיה + קישור לחוק; **אין** ack/שיוך/הערות ב־UI | כן |

**הערה מאומתת:** דף `/events` מסנן לפי `scopeEventsToLatestTestRuns` — אירועי Video Lab ישנים מוסתרים; אירועי production חיים מוצגים.

### 1.2 צילומי מסך (סשן אודיט)

| קובץ | תוכן |
|------|------|
| `docs/assets/phase335d/phase335d-audit-01-camera-events-tab.png` | Jackson חי + טאב אירועים (line_cross / zone_enter / dwell / presence) |
| `docs/assets/phase335d/phase335d-audit-02-event-snapshot.jpg` | Snapshot API של אירוע dwell חי עם bbox |
| `docs/assets/phase335d/phase335d-audit-03-event-detail.png` | דף פרטי אירוע — מדיה + מטא־דאטה |
| `docs/assets/phase335d/phase335d-audit-04-global-events.png` | `/events` — timeline גלובלי |

### 1.3 פעולות מפעיל קיימות (UI)

- פתיחת אירוע מהטיימליין (ops או גלובלי)  
- צפייה ב־snapshot / ניסיון play לקליפ  
- מעבר לחוק המותאם (`/rules/{id}`)  
- חזרה ל־Video Lab כש־payload מציין מקור פיתוח  
- **אין** ב־UI: acknowledge, false-alarm, שיוך מפעיל, הערות, סטטוס חקירה  

(`events-ui.test.ts` מאמת במכוון ש־`acknowledge` **אינו** מוצג ב־Detail.)

---

## 2. יצירת אירוע — נתיב ביצוע מלא

```
YOLOX / ByteTrack (vision)
  → Detection dict (bbox, track_id, class, family, frame_size, …)
  → LiveManager.handle_detections  — או — bus TOPIC_DETECTIONS (simulate / video-lab)
  → DetectionPipeline.handle_batch
       → ZonePresenceTracker / LineCrossingTracker
       → SpatialEvent (zone_enter | appeared_inside | zone_exit | track_lost | line_cross | …)
       → RuleEngine.match (RuleSnapshot + DetectionContext)
       → Event ORM insert (state=new)
  → [Live] כתיבת snapshot מהפריים הנוכחי + payload.live / clip_unavailable_reason
  → broadcast_event_created → WS type=event.created
  → EventsProvider.prependEvent → Timeline / Toast
```

### 2.1 קבצים ופונקציות מרכזיים — **מאומת**

| שלב | מיקום |
|------|--------|
| Live ingest | `services/edge-api/app/domain/live/manager.py` · `handle_detections` |
| Pipeline | `…/domain/pipeline/detection_pipeline.py` · `handle_batch` · יצירת `Event(` |
| Spatial | `…/domain/rules/tracker.py` · `…/domain/spatial/` |
| Rules | `…/domain/rules/engine.py` · `_match_zone_enter` / presence / dwell / line_cross |
| Serialize | `…/api/event_serializers.py` · `event_to_payload` |
| REST | `…/api/events.py` · list/get/snapshot/clip/acknowledge |
| WS | `…/api/event_broadcast.py` · `broadcast_event_created` |
| Bus simulate | `…/main.py` · `on_detection` · `…/api/simulate.py` |
| Video Lab media | `…/domain/media/service.py` · `clip.py` · `snapshots.py` |
| FE realtime | `apps/web/src/providers/EventsProvider.tsx` · `lib/events-realtime.ts` |
| FE presentation | `components/events/{EventTimeline,EventDetailView,EventThumbnail}.tsx` |

### 2.2 שני צינורות יצירה — **מאומת**

1. **LiveManager.pipeline** — פריים BGR זמין → snapshot נכתב → אחר כך WS.  
2. **`app.state.detection_pipeline` (bus)** — simulate / חלק מנתיבי lab → WS בלי snapshot (אין תמונה).

זה מסביר למה אירועי `CLOSE335C` בסימולציה הגיעו כ־`media_status=none`, בעוד אירועי Jackson הטבעיים הם `snapshot_only`.

### 2.3 חוזים (contracts)

- **Detection:** schema_version `1.0` ב־payload.detection  
- **SpatialEvent:** kind, occurrence_id, geometry_snapshot, trajectory נקודות, confirmation_reason  
- **RuleMatch → Event:** `type`, `severity`, `message_he`, `payload_json` (zone/line/direction/duration/actions/spatial_diagnostic/…)  
- **API EventResponse:** ראו §3  
- **WS:** `{ "type": "event.created", "event": <EventResponse JSON> }`

---

## 3. מודל נתונים

### 3.1 ORM `events` — `app/adapters/models.py` · **מאומת**

| שדה | קיים | הערות |
|------|------|--------|
| `id` | כן | מחרוזת |
| `camera_id` | כן | index |
| `rule_id` | כן | index, nullable |
| `skill_id` | כן | כמעט לא בשימוש מוצרי |
| `type` | כן | zone_enter / line_cross / dwell / … |
| `severity` | כן | info/warning/critical (מחוק) |
| `object_class` | כן | מחלקה יציבה |
| `track_id` | כן | |
| `zone_id` | כן | קו נשמר בעיקר ב־payload |
| `confidence` | כן | |
| `started_at` / `ended_at` | כן | ended לרוב null בחי |
| `state` | כן | בפועל `new` / `acknowledged` |
| `thumbnail_path` / `snapshot_path` / `clip_path` | כן | |
| `media_status` | כן | none / snapshot_only / … |
| `trigger_timestamp_sec` | כן | בעיקר Video Lab |
| `source_analysis_run_id` | כן | ניתוח/lab |
| `message_he` | כן | |
| `payload_json` | כן | מטא־דאטה עשירה |
| `synced_at` | כן | ענן? לא נבדק באודיט |
| `created_at` | כן | |

### 3.2 שדות מוצריים / חסרים

| צורך | מצב |
|------|------|
| Scenario id | ב־payload / rule.conditions — **לא** עמודה באירוע |
| Object family | ב־payload (`object_family`) — **לא** עמודה |
| Detection vs confirmation timestamps | בעיקר `started_at` + נקודות ב־spatial_diagnostic — **אין** זוג עמודות ייעודי |
| Geometry / trajectory | ב־`payload.spatial_diagnostic` / detection — **לא** נורמלי בטבלה |
| Operator assignment / notes / resolution | **חסר** |
| Audit trail לשינויי state | **חסר** |
| False/true alarm | **חסר** |
| Severity כפילטר UI | API לא מסנן לפי severity |

### 3.3 Payload נפוץ (חי) — **מאומת מאירוע Jackson**

דוגמאות מפתחות: `detection`, `spatial_event`, `spatial_diagnostic` (כולל `trajectory`, `intersection_point`, `confirmation_reason`), `rule_name`, `actions`, `line_id`/`direction`/`zone_id`, `duration_seconds`, `live`, `clip_unavailable_reason`, `frame_index`.

---

## 4. ראיות (Evidence)

### 4.1 Snapshot חי — **מאומת**

- נכתב ב־`LiveManager.handle_detections` מ־`frame.packet.image_bgr` **של אותו פריים** שבו נוצר האירוע.  
- `_write_event_snapshot` מצייר מלבן bbox מ־`payload.detection.bbox` (צבע ציאן/צהוב).  
- נשמר תחת `event-media/<event_id>/snapshot.jpg`.  
- `media_status=snapshot_only`.  
- API: `GET /api/v1/events/{id}/snapshot` — נבדק בסשן (200 + קובץ ~400KB).

**סנכרון זמן:** ה־snapshot הוא הפריים שבו ה־pipeline יצר את האירוע — לא «הפריים היפה ביותר» ולא best-frame כמו ב־Video Lab gallery.  
**הנחה:** `started_at` קרוב לזמן הפריים; אין שדה נפרד `snapshot_captured_at`.

### 4.2 Overlay גיאומטריה על snapshot

| רכיב | על ה־JPEG | בפרטי אירוע / payload |
|------|-----------|------------------------|
| BBox אובייקט | כן (מלבן) | כן |
| קו / פוליגון | **לא** מצויר על ה־JPEG | מזהים + שמות ב־UI; נקודות ב־payload/diagnostic |
| כיוון חצייה | לא על התמונה | כן ב־UI (`directionLabelHe`) |
| Trajectory | לא על התמונה | כן ב־`spatial_diagnostic.trajectory` (נקודות מנורמלות) |
| Geometry היסטורית | snapshot של נקודות ב־SpatialEvent בזמן האירוע (payload) | גיאומטריית ה־zone/line ב־DB עלולה להשתנות אחרי עריכה |

### 4.3 קליפים

| מקור | Pre/Post | מצב |
|------|----------|------|
| Live RTSP | אין מקליט | `clip_unavailable_reason=live_source_no_recorder` — **ייצוג כן** |
| Video Lab | `CLIP_PRE_SEC` / `CLIP_POST_SEC` ב־`domain/media/clip.py` | נכתב כשניתוח מסתיים |

UI: אם אין קליפ — אין כפתור Play; אם יש כשל טעינה — `eventClipUnavailable`.

### 4.4 אחסון ושליפה

- שורש: `settings.event_media_dir` → בדרך כלל `services/edge-api/data/event-media/`  
- שליפה: path יחסי ב־ORM → `resolve_stored_media` / fallback ל־`snapshot_file(id)`  
- **לא מאומת:** מדיניות ניקוי/retention אוטומטית לקבצי מדיה

### 4.5 אחרי עריכה / מחיקת חוק

- אירוע נשאר ב־DB עם `rule_id` ישן; `payload.rule_name` עשוי להיות העתק מזמן היצירה.  
- UI: `ruleName(rule_id)` מהקטלוג — אם החוק נמחק יוצג «—» / חסר.  
- **הנחה:** מחיקת חוק אינה מוחקת אירועים או מדיה (אין cascade אירועים ב־ORM שנצפה).  
- גיאומטריה מקושרת מוגנת ב־409 ב־335C; אירועים היסטוריים לא «ננעלים» לגרסת גיאומטריה בטבלה נפרדת.

---

## 5. מסירת אירועים חיה (WebSocket)

### 5.1 ארכיטקטורה — **מאומת**

- נקודה: `WS /ws/events?token=…`  
- מנהל: `EventConnectionManager` — שידור לכל החיבורים המחוברים  
- הודעה יחידה מוצרית: **`event.created`**  
- אימות JWT ב־query; בלי טוקן → close 4401  
- הלקוח שולח טקסט (ping); השרת מתעלם מהתוכן

### 5.2 התנהגויות

| נושא | מצב | אמינות |
|------|------|--------|
| Reconnect | backoff כפול עד 30ש׳ ב־`EventsProvider` / `nextReconnectDelayMs` | מאומת בקוד |
| Missed recovery | אחרי reconnect — **אין** catch-up ייעודי; רק `refresh()` ברענון/טעינה ראשונית (`limit=100`) | מאומת |
| כפילויות | `applyWsMessage` מדלג לפי `event.id` | מאומת |
| סדר | prepend לראש הרשימה; תלוי סדר שידור | הנחה |
| טעינה ראשונית | REST list | מאומת |
| עדכוני אירוע (state/media) | **אין** `event.updated` ב־WS | מאומת |
| ניתוק מצלמה | אירועים קיימים נשארים; יצירה חדשה נעצרת עם ה־worker | הנחה סבירה |
| restart API | חיבורי WS נופלים; לקוח מתחבר מחדש; אירועים ב־DB נשמרים | הנחה + דפוס קוד |
| שני צינורות שידור | Live משדר אחרי snapshot; bus משדר מיד אחרי insert | מאומת |

### 5.3 פער UX מאומת

אירועים שהגיעו ב־WS ונמחקו מה־DB (ניקוי בדיקות) נשארים בזיכרון ה־Provider עד refresh — פתיחה מציגה «אירוע לא נמצא». אין סנכרון מחיקה.

---

## 6. מחזור חיי אירוע

| מצב / יכולת | קיים? | היכן |
|-------------|--------|------|
| New | כן | default `state=new` |
| Acknowledged | API בלבד | `PATCH …/acknowledge` → `state=acknowledged` |
| Under investigation | לא | — |
| Confirmed true alarm | לא | — |
| False alarm | לא | — |
| Resolved | תווית i18n/`format.ts` קיימת; **אין** מעבר state מוצרי | חלקי/מת |
| Operator assignment | לא | — |
| Operator notes | לא | — |
| Resolution reason | לא | — |
| Audit trail | לא | — |

**עקרון מוצר:** Acknowledge = «ראיתי / טיפלתי בהתראה ברמת תור» — **לא** אישור שאיום אבטחה אמיתי התרחש.  
ה־UI הנוכחי אף נמנע מ־ack כדי לא לרמוז ל־ticketing (`EventDetailView` comment: media-first historical record).

---

## 7. זרימת מפעיל אחרי אירוע

### מה אפשר היום

1. לקבל toast + לראות מונה «חדשים».  
2. לפתוח מהמצלמה או מ־`/events`.  
3. להסתכל על snapshot (חי) / קליפ (lab).  
4. לקרוא חוק, אובייקט, אזור/קו, כיוון, משך, מצלמה, זמן.  
5. (מפתחים) לפתוח פרטים טכניים + JSON.

### פערים לחדר בקרה אמיתי

- אין תור עבודה / SLA / שיוך משמרת  
- אין סימון false positive עם למידה לאחור  
- אין שרשור חקירה או קישור לאירועים קשורים (אותו track/אזור)  
- אין פילטר severity/type/time ב־UI  
- מונה «100 אירועים חדשים» נשען על `state=new` ללא lab — עלול להתנפח בלי workflow ack ב־UI  
- אין התראת push חיצונית (ידוע מ־335C)  
- Evidence חי חסר וידאו סביב האירוע  
- אין הבחנה ויזואלית חזקה בין critical ל־info ברשימה (אייקון לפי type יותר מאשר severity)

---

## 8. אחסון וביצועים

### 8.1 DB — **מאומת מהמודל**

- טבלה `events` ב־SQLite (פיתוח): `…/services/edge-api/data/visionlayer.db`  
- אינדקסים: `camera_id`, `rule_id` (+ PK)  
- **אין** אינדקס מפורש על `created_at` / `state` / `severity` במודל  
- Pagination: `limit` 1–200, ברירת מחדל 50; **אין** cursor/offset  
- Filtering: `camera_id`, `state` בלבד  
- FE טוען עד 100 בבת אחת ל־Provider

### 8.2 Retention / מדיה / כפילויות

| נושא | תצפית |
|------|--------|
| Retention אירועים | **לא מאומת** — אין job ניקוי שנמצא באודיט |
| מדיה על דיסק | גדלה עם כל אירוע חי (`snapshot_only`) |
| כפילויות | Dedupe מרחבי (`_spatial_seen`) + cooldown per-track/rule; simulate עלול לייצר יותר מרשומה אחת ל־presence מהיר |
| נפח גבוה | שידור לכל WS clients; list מלא בזיכרון FE — סיכון UX/זיכרון (לא נמדד benchmark) |
| הרשאות | כל משתמשי API מאומתים רואים את כל האירועים — **אין** ACL לפי אתר/מצלמה שנצפה |

---

## 9. כיסוי בדיקות קיים

### Backend (דוגמאות)

| אזור | קבצים |
|------|--------|
| יצירה / חוקים מרחביים | `test_spatial_rules.py`, `test_phase335a_zones.py`, `test_integration_flow.py` |
| מדיה | `test_event_media.py` |
| Live | `test_live_cameras.py` |
| Video Lab + אירועים | `test_video_lab.py` |
| Simulate / dedupe | `test_phase16_simulation.py` |
| Continuous / stale | `test_deepstream_replay.py` |
| Security rules 335C | `test_phase335c_security_rules.py` |

### Frontend

| אזור | קבצים |
|------|--------|
| Timeline / detail / אין ack ב־UI | `events/events-ui.test.ts` |
| Realtime dedupe/backoff | `lib/events-realtime.test.ts` |
| Run scoping | `lib/events-run-scope.test.ts` |
| כותרות/אייקונים | `lib/event-timeline.test.ts` |

### Live / סשן סגירה

- אירועים טבעיים על Jackson עם snapshot — **מאומת**  
- `CLOSE335C` simulate + WS + שני tracks — **מאומת**  
- E2E אוטומטי מלא לחדר בקרה — **חסר**

---

## 10. המלצות ל־Phase 3.3.5D (ללא מימוש כעת)

### לשמור

- צינור SpatialEvent → RuleMatch → Event  
- הבחנות 3.3.5A (enter / appeared_inside / exit / track_lost)  
- Snapshot חי כנה + סימון היעדר קליפ  
- WS `event.created` + dedupe לפי id  
- Timeline כרונולוגי + Detail media-first  
- Payload diagnostic עשיר (trajectory, confirmation_reason)

### להרחיב

- מחזור חיים מפורש (new → ack → investigating → true/false → resolved) בלי לבלבל ack עם «איום מאומת»  
- `event.updated` ב־WS + רענון מדיה/state  
- פילטרים: severity, type, camera, time range, state  
- ייצוג severity בטיימליין  
- נעילת שמות חוק/גיאומטריה לזמן האירוע (denormalize)  
- איחוד או תיאום בין bus-pipeline ל־live-pipeline (מדיה + cooldown)

### חסר ב־Backend

- טבלת/עמודות: assignee, notes, resolution_reason, resolved_at, disposition  
- Audit log לשינויי state  
- API חיפוש/cursor pagination  
- Retention policy  
- (אופציונלי) מקליט חי קצר ל־pre/post clip  
- מחיקת/ארכוב אירועים מבוקרת

### חסר ב־Frontend

- תור מפעיל / פעולות state  
- מסננים וחיפוש  
- מצבי ריק/שגיאה אחרי מחיקה מהשרת  
- הבחנה ויזואלית ל־critical  
- קישור לאירועים קשורים (track)

### שינויי DB מומלצים (כיוון בלבד)

1. עמודות מחזור חיים + אינדקסים `(state, created_at)`, `(camera_id, created_at)`, `(severity, created_at)`  
2. Denormalize `rule_name_he`, `scenario_id`, `object_family`  
3. טבלת `event_audit` או JSON append-only  
4. (אופציונלי) טבלת evidence נפרדת

### סדר מימוש מומלץ ל־3.3.5D

1. מודל state + API מעברים + audit (בלי UI כבד)  
2. WS `event.updated` + סנכרון Provider  
3. UI תור מפעיל בסיסי (ack / false / resolve) עם ניסוח שלא מאשר «איום»  
4. פילטרים + pagination  
5. שיפור evidence חי (גיאומטריה על snapshot / מקליט קצר אם יוחלט)  
6. Retention + ניטור נפח  
7. רק אז אינטגרציות חיצוניות (push / ticket)

---

## פריטים לא מאומתים / הנחות שדורשות זהירות

| פריט | סטטוס |
|------|--------|
| Retention אוטומטי של **שורות** Event | לא נמצא job מחיקה |
| ACL לפי אתר/מצלמה | לא נמצא מעבר ל־JWT |
| התנהגות מדויקת אחרי crash באמצע כתיבת מדיה | לא מאומת |
| Benchmark תחת 100+ אירועים/דקה | לא בוצע |
| כפילות presence תחת cooldown ב־live טבעי (לא simulate) | לא מאומת במלואו |
| `synced_at` / סנכרון ענן | לא נבדק |

---

## נספח A — השלמות מאומתות בקוד (סריקה משלימה)

מקורות מחקר משלימים (קריאה בלבד): [Event system audit research](2fe1574e-117a-493c-9e2a-3adea5c27df1), [Event system audit facts](79683cf8-3459-4c7d-9880-f2070d4729da).

| נושא | פירוט | אמינות |
|------|--------|--------|
| EventCard | **לא קיים** — `events-ui.test.ts` אוסר במפורש | מאומת בקוד |
| מפתחות i18n לסינון | `filterNew` / `filterAcknowledged` קיימים ב־`i18n/he.ts` אך **לא מחוברים** ל־UI אירועים | מאומת בקוד |
| Video Lab — בחירת פריים | `pick_representative_observation` / `score_for_event_trigger` (~65% איכות תצפית + ~35% קרבה ל־trigger ±3ש׳); fallback ל־track gallery | מאומת בקוד |
| Video Lab — חלון קליפ | `CLIP_PRE_SEC=1.3` · `CLIP_POST_SEC=1.5` (`domain/media/clip.py`) | מאומת בקוד |
| Lab WS לפני מדיה | `event.created` משודר עם יצירת השורה; `generate_media_for_video_lab_events` **לא** משדר `event.updated` אחרי snapshot/clip | מאומת בקוד |
| Reconnect FE | backoff עד 30ש׳; **אין** `refresh()` ב־`onopen` אחרי reconnect | מאומת בקוד |
| פעולת חוק | `_base_gate` דורש `actions` לא־ריק; `push_notification` לבדו עדיין מאפשר persist Event (לא gated ל־`create_event` בלבד) | מאומת בקוד |
| `skill_id` | קיים ב־ORM; **לא** ב־`EventResponse` / `EventItem` | מאומת בקוד |
| Schema drift | `shared/schemas/event.schema.json` (סוגי `type`/`state` ישנים) ≠ סוגי ריצה בפועל (`dwell`, `zone_presence`, …) | מאומת בקוד |
| Retention מדיה | `VL_EVENT_MEDIA_RETENTION_DAYS` / `event_media_retention_days` — מוגדר ב־config כ־**not enforced yet** | מאומת בקוד |
| אינדקסים | Alembic: `ix_events_camera_id`, `ix_events_rule_id` בלבד — **אין** אינדקס על `created_at` | מאומת בקוד |
| מחיקת חוק | hard-delete ל־Rule; `Event.rule_id` ללא FK → dangling id; מדיה לא נמחקת | מאומת בקוד |
| Badge TopBar | סופר `state===new` **ו־** `!source_analysis_run_id` (מסתיר lab) | מאומת בקוד |

---

## מצב מערכת בסיום האודיט

| שירות | מצב |
|--------|------|
| Web `localhost:3000` | רץ |
| edge-api `127.0.0.1:8024` | רץ |
| Seattle Jackson | online (~30 fps) |
| מימוש 3.3.5D | **לא בוצע** |
| Commit | **לא בוצע** |

---

**סוף אודיט Phase 3.3.5D (קריאה בלבד).**
