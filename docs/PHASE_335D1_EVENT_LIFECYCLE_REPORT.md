# VisionLayer — Phase 3.3.5D.1  
## דוח מימוש: תשתית ניהול אירועי אבטחה (Backend Foundation)

**תאריך:** 16.12.2026  
**מצלמה חיה:** Seattle Jackson (`cam_live_seattle_jackson`)  
**URL פיתוח:** Web `http://localhost:3000` · API `http://127.0.0.1:8024`  
**סטטוס:** מימוש + אימות הושלמו · **אין commit** · **אין התקדמות ל־3.3.5D.2**  
**מסמכי בסיס:** `PHASE_335D_EVENT_SYSTEM_AUDIT.md` · `PHASE_335C_SECURITY_RULES_REPORT.md` · `phase-3.3.5A-validation-report.md`

### מקרא אמינות

| תווית | משמעות |
|--------|--------|
| **מאומת** | נצפה בקוד ו/או בריצה חיה בסשן זה |
| **הנחה** | מסקנה סבירה |
| **לא מאומת** | לא נבדק במלואו |

---

## A. תקציר מנהלים

Phase 3.3.5D.1 הופך את שורת ה־`events` הקיימת לתשתית ניהול אירועי אבטחה: מחזור חיים מוצרי (חדש → בטיפול → סגור), סיווגי סגירה נפרדים מאימות איום, שיוך מפעיל, הערות, יומן פעילות append-only, הקשר היסטורי קפוא בזמן הטריגר, API מורחב, `event.updated` + reconcile, ותיקון שני באגים שנותרו מ־3.3.5C.

**לא** נבנה UI לחדר בקרה. תצוגות האירועים הקיימות נשמרו עם תאימות סכמה מינימלית.

| יעד | תוצאה |
|-----|--------|
| שימור YOLOX/ByteTrack/Spatial/Rules/Metrics/Qdrant | **מאומת** — אין מנוע אירועים שני |
| תיקון כפילות presence תחת cooldown | **מאומת** — נעילה per-camera ב־`handle_batch` |
| בידוד draft test לפי session_id | **מאומת** |
| מחזור חיים + disposition | **מאומת** (API + טסטים + live) |
| Audit trail אטומי | **מאומת** |
| הקשר היסטורי | **מאומת** לאירועים חדשים; legacy ללא המצאה |
| מיגרציה additive | **מאומת** על עותק + DB פיתוח (10,240 אירועים נשמרו) |

---

## B. מחזור חיים שמומש

| מצב מוצר | ערך API | עברית |
|----------|---------|--------|
| NEW | `new` | חדש |
| IN_PROGRESS | `in_progress` | בטיפול |
| RESOLVED | `resolved` | סגור |

**זרימה:** `new` → `in_progress` → `resolved` (+ `reopen` → `in_progress`).

| כלל | התנהגות |
|-----|----------|
| יצירת אירוע מחוק | תמיד `new` |
| צפייה / פתיחת Detail | **לא** משנה state |
| Claim | `new`/`acknowledged` → `in_progress` + שיוך לשחקן מאומת |
| Resolve | דורש disposition; נשמרים זמן/מפעיל/סיבה |
| Reopen | מנהל/`supervisor` בלבד + סיבה חובה |

**חשוב:** Acknowledge / claim **אינם** אישור שאיום אבטחה אמיתי התרחש.

---

## C. מטריצת מעברי מצב

| מ־ \\ אל | new | in_progress | resolved |
|----------|-----|-------------|----------|
| new | — | claim / assign / resolve* | resolve (claim מרומז) |
| in_progress | ✗ | assign/reassign/note | resolve |
| resolved | ✗ | reopen (+reason) | ✗ |
| acknowledged (legacy) | — | claim / assign | resolve |

\* Resolve מ־`new` משייך אוטומטית את המפעיל הסוגר.

מעברים לא חוקיים → HTTP 409 (`invalid_transition` / `event_already_resolved` / …).

---

## D. שינויי מסד נתונים

**מיגרציה:** `alembic/versions/0013_event_lifecycle.py` (revises `0012_camera_detection_fps`).

### עמודות חדשות ב־`events`

| עמודה | תפקיד |
|--------|--------|
| `revision` | גרסה לאופטימיסטיק concurrency / WS |
| `assigned_user_id` | מפעיל משויך |
| `first_acknowledged_at` | תגובה ראשונה / claim |
| `first_response_at` | תגובה ראשונה (claim/note) |
| `resolved_at` / `resolved_by_user_id` | סגירה |
| `resolution_disposition` / `resolution_reason` | סיווג + סיבה |
| `context_json` | הקשר היסטורי קפוא |

### טבלה חדשה `event_activities`

`id`, `event_id`, `actor_user_id`, `actor_username`, `actor_origin`, `action`, `previous_json`, `new_json`, `metadata_json`, `created_at`.

### אינדקסים

`(state, created_at)`, `(camera_id, created_at)`, `(severity, created_at)`, `(assigned_user_id)`, `(assigned_user_id, state)`, פעילויות לפי `event_id`.

### מדיניות מיגרציה / תאימות

- **Additive בלבד** — אין מחיקת שורות.  
- `state='acknowledged'` היסטורי **נשאר** — לא מפורש מחדש כ־resolved / confirmed threat.  
- אירועים ישנים: `context_json={}` (ריק) — **אין** המצאת נתונים.  
- גיבוי לפני מיגרציה פיתוח: `data/visionlayer_pre_335d1.bak.db`  
- בדיקת מיגרציה על עותק: `visionlayer_335d1_migtest.db` — **הצליחה**, כל האירועים נשמרו.

---

## E. חוזי API

הרחבה של `/api/v1/events` (לא API מקביל):

| פעולה | נתיב |
|--------|------|
| List + filters + cursor | `GET /events` |
| Counts by state | `GET /events/counts` |
| Reconcile אחרי reconnect | `POST /events/reconcile` |
| Get | `GET /events/{id}` |
| Activity | `GET /events/{id}/activity` |
| Claim | `POST /events/{id}/claim` |
| Assign | `POST /events/{id}/assign` |
| Notes | `POST /events/{id}/notes` |
| Resolve | `POST /events/{id}/resolve` |
| Reopen | `POST /events/{id}/reopen` |
| Snapshot / Clip | ללא שינוי חוזה |
| Acknowledge (legacy) | `PATCH …/acknowledge` → **alias ל־claim** → `in_progress` |

**סינון שרת:** camera, state, severity, scenario_id, type, object_class, object_family, assigned_user_id, disposition, טווח זמנים.  
**Pagination:** cursor יציב (`created_at` + `id`); ברירת מחדל ללקוחות ישנים — מערך פשוט (`as_list=true`).

`EventResponse` כולל כעת: `revision`, שדות שיוך/סגירה, `context`.

---

## F. אימות והרשאות

| פעולה | מי מורשה |
|--------|-----------|
| קריאה / מדיה | כל משתמש מאומת (JWT) |
| Claim / notes / resolve | משתמש מאומת; resolve של אירוע משויך לאחר — רק בעלים או admin/supervisor |
| Assign / reassign | `admin` / `supervisor` |
| Reopen | `admin` / `supervisor` |

**מאומת:** זהות השחקן נגזרת מ־`CurrentUser` בשרת — לא מגוף הבקשה.  
**מגבלת פרודקשן (blocker ידוע):** אין ACL לפי אתר/מצלמה — כל מפעיל רואה את כל האירועים. לא הומצא multi-tenant.

תפקידים קיימים במודל: מחרוזת `users.role` (ברירת מחדל `admin`).

---

## G. יומן פעילות (Audit)

פעולות: `created`, `claim`, `assign`, `reassign`, `note`, `resolve`, `reopen` (+ עתידי `media_updated`).  
כל רשומה: מזהה, event_id, actor (או system), action, previous/new, metadata, UTC.  
**מאומת:** שינוי state + activity באותה טרנזקציה לפני commit; WS רק אחרי commit.  
רשומות היסטוריות **אינן** נדרסות בפתיחה מחדש.

---

## H. שימור הקשר היסטורי

בזמן יצירת אירוע חדש נשמר `context_json` עם: מצלמה (id/שם), חוק (id/שם), scenario_id, trigger, severity, מחלקה/משפחה, גיאומטריה (id/שם/נקודות כשזמינות), כיוון, תנאי חוק רלוונטיים, זמן טריגר, confirmation_reason / trajectory כשזמינים מ־SpatialEvent.

**מאומת:** מחיקת חוק אחרי יצירה — ההקשר באירוע נשאר.  
**מאומת:** אירועים ישנים לפני המיגרציה — context ריק (לא מזויף).

---

## I. Realtime ושחזור

| מנגנון | מצב |
|--------|------|
| `event.created` | נשמר |
| `event.updated` | נוסף (claim/assign/note/resolve/reopen) |
| מקור אמת | DB + REST; WS אחרי commit |
| Revision | לקוח מתעלם מעדכון עם revision ישן יותר |
| Reconnect FE | `EventsProvider` קורא `refresh()` ב־`onopen` |
| `POST /events/reconcile` | since + known[{id,revision}] → stale_ids |

---

## J. תאימות Legacy

| פריט | מדיניות |
|------|----------|
| `state=acknowledged` ישן | נשאר לקריאה/סינון; לא = resolved/threat |
| `PATCH /acknowledge` | alias ל־claim → `in_progress` |
| רשימת אירועים ב־FE | עדיין מערך; שדות חדשים אופציונליים |
| מדיה / snapshot / clip | ללא שבירה |
| Video Lab events | ללא שינוי סמנטיקה |

---

## K. סגירת בעיות 3.3.5C שנותרו

### A. כפילות presence תחת cooldown

**שורש (מאומת):** `handle_batch` משותף ל־live ול־bus/simulate ללא נעילה; שתי קורוטינות עברו `_cooldown_ok` לפני עדכון `_rule_track_cooldown` (TOCTOU), עם `once_per_track=False`.

**תיקון:** `asyncio.Lock` per `camera_id` סביב `_handle_batch_locked`.  
**נשמר:** tracks שונים מתריעים בנפרד; אחרי cooldown / יציאה — rearm לגיטימי.

### B. Draft test — stop ישן

**תיקון:** `stop` / `status` מקבלים `session_id`; stop מיושן לא עוצר סשן חדש.  
FE: `RuleTestPanel` מעביר `sessionIdRef` ב־stop/unmount.

---

## L. תוצאות רגרסיה אוטומטית

| סוויטה | תוצאה |
|--------|--------|
| `tests/test_phase335d1_event_lifecycle.py` | **10/10** (+ ack integration) |
| `test_integration_flow` + `test_phase335c` + `test_metrics_api` | **35/35** (לאחר עדכון ציפיית ack) |
| Vitest `events-realtime` + `events-ui` | **10/10** |
| מיגרציה על עותק DB | **עברה** · 10,239+ שורות נשמרו |

כיסוי טסטים עיקרי: state התחלתי, claim, race claim, assign/notes, כל dispositions (דרך resolve מאושר), מעברים לא חוקיים, reopen, audit, context אחרי מחיקת חוק, pagination/filters/counts, `event.updated`, reconcile, cooldown מקבילי, draft stale stop, legacy acknowledged.

---

## M. אימות חי בפועל

| פריט | תוצאה |
|------|--------|
| Jackson | **online** ~26 fps אחרי restart API |
| יצירת אירוע | **סימולציה מבוקרת** (`simulate/detection` track 93001) — **לא** הותאם אירוע תפעולי קיים |
| הקשר היסטורי | `scenario_id=object_presence`, שם חוק `CLOSE335D1_PRESENCE` |
| Claim + WS `event.updated` | **מאומת** (revision 2, state in_progress) |
| Note + Resolve (`authorized_activity`) | **מאומת** |
| Activity | created → claim → note → resolve |
| רשימת אירועים חיים טבעיים | ממשיכה (limit=5) |
| ניקוי | רשומות `CLOSE335D1_*` נמחקו |
| שרידות אחרי restart API | אירועים קיימים + עמודות חדשות זמינים |

**הבחנה:** האימות המחזורי בוצע בסימולציה מבוקרת על מצלמה חיה מחוברת; אירועי line_cross/dwell טבעיים נצפו ברשימה אך לא שונו.

---

## N. מגבלות ו־blockers לפרודקשן

1. אין ACL לפי מצלמה/אתר.  
2. אין UI מפעיל מלא (שמור ל־D.2).  
3. אין מקליט קליפ חי.  
4. `FOR UPDATE` ב־SQLite מוגבל — claim מסתמך על compare-and-set לפי `revision` + `assigned_user_id IS NULL`.  
5. סינון JSON (`scenario_id` / family) תלוי `json_extract` ב־SQLite.  
6. אירועים ישנים ללא context מלא.  
7. WS עדיין משדר לכל הלקוחות המחוברים (אין סינון מצלמה ב־WS).  
8. Retention/מחיקה אוטומטית — מחוץ להיקף.

---

## O. Rollback

1. **קוד:** `git restore` / revert ל־commit לפני 3.3.5D.1 (כשיבוצע commit).  
2. **DB:** לשחזר מ־`visionlayer_pre_335d1.bak.db`, או `alembic downgrade 0012_camera_detection_fps` (מוריד עמודות + `event_activities`).  
3. **API זמני:** הסרת נתיבי lifecycle מחזירה קריאה בסיסית; עמודות יישארו עד downgrade.  
4. **אין** צורך ב־rollback של YOLOX/ByteTrack/מדדים.

---

## P. מוכנות ל־Phase 3.3.5D.2

התשתית ה־Backend מוכנה לחיבור UI חדר־בקרה:

- מצבים + dispositions + API  
- Activity + context  
- WS updated + reconcile  
- תיקוני 335C קריטיים  

**D.2 יכול להתחיל** על תור מפעיל, פילטרים, תצוגת severity/state, ופעולות claim/resolve ב־UI — **רק לאחר אישור מפורש**.  
מימוש D.2 **לא** בוצע במסמך זה.

---

## קבצים עיקריים

- `app/domain/events/{lifecycle,context}.py`  
- `app/adapters/models.py` — Event + EventActivity  
- `alembic/versions/0013_event_lifecycle.py`  
- `app/api/events.py` · `event_serializers.py` · `event_broadcast.py` · `schemas.py`  
- `app/domain/pipeline/detection_pipeline.py` — lock + context  
- `app/domain/live/manager.py` · `api/rule_test.py` — session_id  
- `apps/web` — types, events-realtime, EventsProvider, RuleTestPanel, api.ruleTest.stop  
- `tests/test_phase335d1_event_lifecycle.py`  
- `shared/schemas/event.schema.json`

---

## מצב מערכת בסיום

| שירות | מצב |
|--------|------|
| Web | **http://localhost:3000** |
| edge-api | **http://127.0.0.1:8024** (הופעל מחדש עם קוד D.1) |
| Jackson | online |
| Commit | **לא בוצע** |
| Phase 3.3.5D.2 | **לא התחיל** |

---

**סוף דוח Phase 3.3.5D.1 — עצירה כאן.**
