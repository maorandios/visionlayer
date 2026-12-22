# VisionLayer — Event Evidence 1.2

ייצוב שלמות חותמות זמן ותצוגת זמינות ראיות. לא נוספו יכולות מוצר חדשות. לא בוצע commit. לא הופעלה הקלטה על Seattle Jackson. לא נמחקו נתונים תפעוליים. שמירה הרסנית נשארה כבויה.

המערכת נשארה פעילה:

- ממשק: http://127.0.0.1:3000
- API: http://127.0.0.1:8024
- build: `phase31-20261222-085742`

## שורש תקלת חותמת הזמן

האירוע `evt_dca469ebe89f` נשמר ב־SQLite כ־`2026-12-22 06:27:16.760180`. זהו שעון UTC בלי ציון אזור זמן.

ה־API החזיר:

```text
2026-12-22T06:27:16.760180
```

מחרוזת תאריך־שעה בלי `Z` או היסט מתפרשת בדפדפן כשעה מקומית. בדפדפן ב־Asia/Jerusalem הוצג 06:27 במקום 08:27. זמן ההתרחשות עצמו לא היה שגוי. התצוגה פירשה UTC כאילו הוא כבר שעון ישראל.

בנוסף, ייצוג הראיה של אותו אירוע כבר כלל `+00:00`, בעוד ייצוג האירוע ב־REST לא כלל אזור זמן. שני הייצוגים לא היו זהים.

## ממצאי הביקורת

נבדקו עמודות זמן ב־SQLite לפני כל שינוי. לא בוצעה מיגרציה ולא נכתבו מחדש ערכים שמורים.

| מקור | מה נמצא | מסקנה |
| --- | --- | --- |
| `events.started_at` | 13,548 אירועים עם `payload.detection.timestamp` | ההפרש מול Unix הוא 0 כאשר השדה נקרא כ־UTC. אין אי־התאמה מעל 2 שניות |
| האירוע הישן ביותר שנבדק | `evt_808472f592a6`, `2026-10-06 09:39:38.677920` | תואם Unix כ־UTC |
| `event_evidence.event_at` | זהה ל־`events.started_at` | אותו רגע UTC |
| מדדים | `metric_samples.bucket_start` האחרון בזמן הביקורת היה `2026-12-22 06:43:00` בזמן ששעון ישראל היה כבר אחרי 08:43 | השדות נכתבים כ־UTC |
| כותבי הקוד | `datetime.now(UTC)` ו־`func.now()` של SQLite | כתיבה עתידית נשארת UTC |
| חלק מהשורות | `settings` ו־`geometry_revisions` כוללים גם ערכים עם `+00:00` | גם אלה UTC מפורש |

רשומות שלא הומרו ולא נוחשו:

- `evt_phase335d2_demo` — אין `detection.timestamp` להשוואה עצמאית. הפורמט זהה לשאר אירועי UTC, והערך השמור לא שונה.
- `users.created_at` ו־`settings.hub.timezone` — `2026-10-06 09:35:35`, בלי חותמת Unix עצמאית.
- `rules.rule_multi.last_triggered_at` = `2027-05-11 01:46:40.300000`, ו־`metric_samples` מגיע עד `2027-05-11 01:00:00`. אלה ערכים עתידיים ביחס ל־22 בדצמבר 2026. לא שוכתבו.

זמני וידאו יחסיים, כמו `trigger_timestamp_sec`, ומשכי זמן מונוטוניים נשארו מספרים ולא הומרו לחותמות מוחלטות.

חוקי תזמון כבר פירשו `HH:MM` ב־Asia/Jerusalem. חלונות מדדים כבר השתמשו ברגע UTC ובגבולות לוח של Asia/Jerusalem. יום מעבר שעון בישראל נמדד: 27 במרץ 2026 הוא 23 שעות, ו־25 באוקטובר 2026 הוא 25 שעות.

## חוזה הזמן

- חותמת מוחלטת היא רגע UTC.
- תגובת API של אירוע כוללת `Z`.
- ערך נאיבי היסטורי נקרא כ־UTC רק משום שהביקורת אישרה ששדות האירועים נכתבו כ־UTC. הערך השמור עצמו לא הוזז.
- התצוגה משתמשת ב־`VL_DISPLAY_TIMEZONE`, וברירת המחדל היא Asia/Jerusalem. אין היסט קבוע של UTC+2 או UTC+3.
- שעון הקיץ מחושב לפי אזור IANA.
- REST ו־WebSocket של אותו אירוע עוברים דרך `event_to_payload`, ולכן שניהם מחזירים את אותה חותמת עם `Z`.

## דוגמאות API לפני ואחרי

לפני:

```text
started_at: 2026-12-22T06:27:16.760180
created_at: 2026-12-22T06:27:16
evidence.event_at: 2026-12-22T06:27:16.760180+00:00
```

אחרי, בלי שינוי הערך השמור `2026-12-22 06:27:16.760180`:

```text
started_at: 2026-12-22T06:27:16.760180Z
created_at: 2026-12-22T06:27:16Z
evidence.event_at: 2026-12-22T06:27:16.760180Z
live.checked_at: 2026-12-22T06:58:25.739155Z
```

בתצוגה, `2026-12-22T06:27:16.760180Z` הופיע כ־`22.12.2026, 08:27` בפרטי האירוע, בפאנל הראיות ובתור ההתראות.

## תאימות מסד היסטורי

- לא בוצעה מיגרציה.
- `evt_dca469ebe89f` נשאר `2026-12-22 06:27:16.760180`.
- `evt_7c553d57a509` נשאר `car` בזמן `2026-12-22 06:30:00.464819`.
- מספר הקליפים נשאר 76.
- אחרי ההפעלה מחדש נספרו 13,561 אירועים ו־31 רשומות ראיה. העלייה מול תחילת הביקורת היא אירועי לייב חדשים בזמן שהמצלמה המשיכה לרוץ, לא מחיקה ולא איפוס.
- השוואות סינון ודפדוף ב־SQLite עברו ל־`julianday`, כי ערכים באותה שנייה נשמרו גם בלי שברירי שנייה ו־SQLAlchemy קושר השוואה עם `.000000`. בלי זה דף האירועים הבא חזר על הדף הראשון.

## בדיקות אזור זמן ושעון קיץ

| בדיקה | תוצאה |
| --- | --- |
| חורף בישראל, `06:27Z` | `08:27` |
| קיץ בישראל, `06:27Z` ב־1 ביולי 2026 | `09:27` |
| תחילת שעון קיץ, 27 במרץ 2026 | יום של 23 שעות |
| סיום שעון קיץ, 25 באוקטובר 2026 | יום של 25 שעות |
| חצות בירושלים, `2026-12-21T22:30:00Z` | תחילת "היום" היא `2026-12-21T22:00:00Z` |
| חלון 15 דקות, שעה ו־24 שעות | משך קבוע סביב רגע UTC, לא היסט מקומי |
| תזמון חוק 08:00–09:00 ביום שלישי | 08:27 בירושלים בפנים, 07:30 בחוץ, כולל ערך נאיבי שמפורש כ־UTC |
| מסנן אירועים `מ־ 22.12.2026 08:27` | האירוע של 08:27 נשאר בתור, ואירועי 21.12 יצאו |
| דפדפן באזור אחר | `formatClockTime` עם `Asia/Jerusalem` נשאר 08:27 גם כאשר `TZ=America/New_York` |
| זמן יחסי בווידאו | `trigger_timestamp_sec=12.5` לא השתנה |
| רשומה היסטורית שנכתבה לפני השינוי | ה־API הוסיף `Z` והשאיר את ערך SQLite |

## שינוי סטטוס ראיות

מצלמה שההקלטה שלה כבויה או לא מורשית אינה מוצגת ככישלון יצירת קליפ. הרשומה ההיסטורית נשארה עם `failure_reason=no_rolling_buffer`. ה־API מוסיף `reason_code` בזמן הקריאה, בלי לשכתב את השורה.

| מצב | קוד | הודעה |
| --- | --- | --- |
| הקלטה כבויה | `recording_disabled` | הקלטת וידאו אינה מופעלת במצלמה זו |
| מקור לא מורשה | `recording_not_authorized` | מקור הווידאו אינו מורשה להקלטה |
| מאגר עדיין לא זמין | `buffer_warming` | מאגר הווידאו עדיין בהכנה |
| ממתין או בעיבוד | `evidence_pending` / `evidence_processing` | קליפ האירוע בהכנה |
| מוכן | `evidence_ready` | בלי הודעת חוסר, עם ניגון אם יש קובץ |
| חלקי | `evidence_partial` | קליפ חלקי — חלק מהווידאו אינו זמין |
| כישלון | `evidence_failed` | יצירת קליפ האירוע נכשלה |
| פג תוקף | `evidence_expired` | הקליפ אינו זמין בהתאם למדיניות השמירה |
| אירוע היסטורי בלי וידאו | `historical_no_video` | לא נשמר וידאו עבור אירוע זה |

על `evt_dca469ebe89f` הפאנל הציג `מקור הווידאו אינו מורשה להקלטה`, השאיר את תמונת הראיה, ולא הציג כפתורי ניגון. `recording_allowed("cam_live_seattle_jackson")` נשאר כבוי. סטטוס הלייב נשאר `clips_supported=false` ו־`clip_unavailable_reason=live_source_no_recorder`.

## צילומי הממשק

- [פרטי האירוע ב־08:27](assets/event-evidence-1.2/event-detail-0827.png)
- [לייב והתראות, כולל 08:27](assets/event-evidence-1.2/live-alerts-0827.png)
- [פאנל ראיה: המקור אינו מורשה להקלטה](assets/event-evidence-1.2/evidence-not-authorized.png)
- [אירוע המשאית שסווג כרכב, 08:30](assets/event-evidence-1.2/truck-event-classification.png)
- [ניגון MP4 קיים](assets/event-evidence-1.2/existing-clip-playback.png)
- [מסנן אירועים מ־08:27 שעון ירושלים](assets/event-evidence-1.2/events-filter-jerusalem.png)

אירוע מעבדה היסטורי `evt_3bb52c447cbd` נשמר כ־`2026-12-18 10:39:36` והוצג כ־`18.12.2026, 12:39`. הקליפ נוגן.

## בדיקות רגרסיה

ממשק:

```text
vitest: 33 files, 226 passed
```

שרת, אחרי תיקון הדפדוף:

```text
53 passed  — lifecycle, timestamps, evidence availability, evidence, live cameras, metrics API, health
149 passed — rules, line crossing, zones, spatial rules, metrics engine, analytics integrity, event media, video lab, video timestamp rules, hardware isolation, integration, schemas
```

נבדקו בפועל גם צפייה חיה ב־Seattle Jackson, פיד התראות, snapshot, והפעלת קליפ קיים. WebSocket של יצירת אירוע נשאר מכוסה ב־`test_live_cameras.py`, ו־REST מחזיר את אותה חותמת `Z` שמייצר `event_to_payload`.

## מגבלת סיווג ידועה

מצלמה: `cam_live_seattle_jackson`  
אירוע: `evt_7c553d57a509`  
זמן שמור: `2026-12-22 06:30:00.464819`  
תצוגה: `22.12.2026, 08:30`

בבדיקת 1.1 נצפתה משאית גדולה שסווגה כ־`car`. הרשומה השמורה:

- `object_class`: `car`
- `stabilized_class`: `car`
- `raw_class`: `bus`
- `object_family`: `VEHICLE`

המשפחה הרחבה נשארה רכב. הכלל `חציה דרום - אוידנס` מוגדר על `object_families=["VEHICLE"]` בלי רשימת מחלקות, ולכן האירוע נוצר. מדד משפחת הרכב בחלון 24 שעות החזיר חציות קו מאוגדות. מדד לפי מחלקה עדיין סופר את האובייקט הזה כ־`car`, כי סמנטיקת המדדים לא שונתה.

לא שונו YOLOX, רזולוציה, ספי ביטחון, NMS, מעקב, ייצוב מחלקה, גאומטריה, סמנטיקת חוקים או סמנטיקת מדדים. הסיווג ההיסטורי לא שונה, ולא נוספה יוריסטיקה למשאית הזו.

זו מגבלת סיווג מפורט של כלי רכב: המחלקה `car` / `truck` / `bus` יכולה להיות שגויה גם כשהמשפחה `VEHICLE` נכונה.

## בעיות שנותרו

- סמן רגע האירוע על ציר הקליפ לא נבדק על Seattle, כי אין קליפ ואין הרשאת הקלטה.
- `cam_multi_cross` הופיע עם פריים לא עדכני, והמצלמה `m` במצב מתחברת. Seattle Madison נשארה מושבתת. אלה לא טופלו בסבב הזה.
- ערכי 2027 ב־`rule_multi` ובחלק מדגימות המדדים נשארו כפי שהם.
- דף פרטי האירוע עדיין מציג משפט כללי שאין הקלטה חיה. ההודעה המדויקת נמצאת בפאנל הראיות.
- פורמטי הטקסט ב־SQLite נשארו מעורבים. הקריאה וה־API מנרמלים אותם, והשורות עצמן לא הומרו.

## קבצים ששונו בסבב 1.2

שרת:

- `services/edge-api/app/core/timestamps.py`
- `services/edge-api/app/core/config.py`
- `services/edge-api/app/adapters/db.py`
- `services/edge-api/app/api/event_serializers.py`
- `services/edge-api/app/api/events.py`
- `services/edge-api/app/api/health.py`
- `services/edge-api/app/api/live.py`
- `services/edge-api/app/api/cameras.py`
- `services/edge-api/app/api/semantic.py`
- `services/edge-api/app/domain/evidence/availability.py`
- `services/edge-api/app/domain/evidence/service.py`
- `services/edge-api/app/domain/metrics/evaluate.py`
- `services/edge-api/app/domain/video_lab/service.py`
- `services/edge-api/app/domain/video_lab/benchmark_store.py`
- `services/edge-api/tests/test_timestamp_integrity.py`
- `services/edge-api/tests/test_evidence_availability.py`
- `services/edge-api/tests/test_phase335d1_event_lifecycle.py`

ממשק:

- `apps/web/src/lib/time.ts`
- `apps/web/src/lib/time.test.ts`
- `apps/web/src/lib/evidence-status.ts`
- `apps/web/src/lib/evidence-status.test.ts`
- `apps/web/src/lib/format.ts`
- `apps/web/src/lib/event-timeline.ts`
- `apps/web/src/lib/event-timeline.test.ts`
- `apps/web/src/lib/metrics.ts`
- `apps/web/src/lib/metrics.test.ts`
- `apps/web/src/lib/event-workspace.ts`
- `apps/web/src/lib/live-intelligence.ts`
- `apps/web/src/lib/rule-describe.ts`
- `apps/web/src/lib/activity-from-definitions.ts`
- `apps/web/src/lib/activity-metrics.ts`
- `apps/web/src/lib/types.ts`
- `apps/web/src/i18n/he.ts`
- `apps/web/src/components/control/AlertEvidencePanel.tsx`
- `apps/web/src/components/control/AlertFeed.tsx`
- `apps/web/src/components/control/LiveAnalyticsPanel.tsx`
- `apps/web/src/components/events/EventFilters.tsx`
- `apps/web/src/components/experience/ExperienceAlerts.tsx`
- `apps/web/src/components/experience/ExperienceHeader.tsx`
- `apps/web/src/components/layout/StatusBar.tsx`
- `apps/web/src/components/operations/CameraAiTestBar.tsx`
- `apps/web/src/components/rules/wizard/RuleTestPanel.tsx`

עץ העבודה כולל גם שינויים לא מקומטים מסבבי 1.0 ו־1.1. הם לא אופסו.

## חזרה לאחור

1. להחזיר את קבצי 1.2 למצב שלפני הסבב. אין מיגרציית מסד לבטל, כי הערכים השמורים לא שונו.
2. להפעיל מחדש את ה־API על פורט 8024.
3. לבנות מחדש את הממשק ולהפעיל אותו על פורט 3000.
4. לא למחוק את `visionlayer.db`, לא לאפס אירועים, ולא להפעיל שמירה הרסנית.
5. להשאיר את `VL_EVIDENCE_ALLOW_PUBLIC_LIVE` כבוי.

אחרי חזרה לאחור התצוגה תחזור לפרש חותמת בלי אזור זמן כשעה מקומית, והאירוע של 06:27 UTC יוצג שוב כ־06:27.
