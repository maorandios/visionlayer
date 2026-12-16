# VisionLayer — Phase 3.3.5D.2  
## דוח מימוש: מרחב אירועי אבטחה למפעילים (Security Operations Event Workspace)

**תאריך:** 16.12.2026  
**מצלמה חיה לאימות:** Seattle Jackson (`cam_live_seattle_jackson`)  
**URL פיתוח:** Web `http://localhost:3000` · API `http://127.0.0.1:8024`  
**סטטוס:** מימוש + אימות דפדפן + רגרסיה · **אין commit** · **אין התקדמות ל־3.3.5D.3**  
**מסמכי בסיס:** `PHASE_335D1_EVENT_LIFECYCLE_REPORT.md` · `PHASE_335D_EVENT_SYSTEM_AUDIT.md` · `PHASE_335C_SECURITY_RULES_REPORT.md`

### מקרא אמינות

| תווית | משמעות |
|--------|--------|
| **מאומת** | נצפה בקוד ו/או בריצה חיה בסשן זה |
| **הנחה** | מסקנה סבירה |
| **לא מאומת** | לא נבדק במלואו |

---

## A. תקציר מנהלים

Phase 3.3.5D.2 בונה את **מרחב אירועי האבטחה** למפעיל על גבי חוזי ה־API של Phase 3.3.5D.1: תור + פירוט, מונים מהשרת, סינון ו־cursor pagination, claim / הערות / סגירה עם disposition / פתיחה מחדש, סנכרון בזמן אמת עם revision, והפרדה בין אירועים תפעוליים לאירועי מעבדה.

| יעד | תוצאה |
|-----|--------|
| `/events` כמרחב מבצעי | **מאומת** |
| לשונית אירועים במצלמה — אותם רכיבים | **מאומת** |
| Claim ללא auto-claim בצפייה | **מאומת** |
| Disposition חובה בסגירה | **מאומת** |
| מונים מ־`/events/counts` (לא מעמוד ראשון) | **מאומת** |
| exclude_lab בתורים תפעוליים | **מאומת** |
| צילומי מסך + בדיקות אוטומטיות | **מאומת** |

---

## B. זרימות עבודה שמומשו

| מצב | פעולות מפעיל |
|-----|----------------|
| **חדש** / **אושר (legacy)** | כפתור ראשי: «קבלת האירוע לטיפול» — צפייה **אינה** מבצעת claim |
| **בטיפול** | הצגת מפעיל משויך · הערות · סגירה · שיוך/שיוך־מחדש ל־admin/supervisor |
| **סגור** | הצגת disposition · סוגר · זמן סגירה · יומן פעילות · פתיחה מחדש (admin/supervisor + סיבה) |

**סיווגי סגירה (disposition):**

1. אירוע אבטחה אמיתי  
2. התראת שווא  
3. פעילות תקינה ומורשית  
4. לא ניתן לקבוע  

חומרה בעברית: `info`→נמוכה · `warning`→בינונית · `critical`→קריטית.  
מצבים: `new`→חדש · `in_progress`→בטיפול · `resolved`→סגור · `acknowledged` נשאר מזוהה כ־«אושר (מסמך ישן)» ולא מסווג כסגור.

---

## C. צילומי מסך (מאומת)

נתיב: `docs/assets/phase335d2/`

| קובץ | תוכן |
|------|------|
| `phase335d2-01-global-workspace.png` | מרחב גלובלי: מונים, מסננים, תור RTL |
| `phase335d2-02-event-detail.png` | פירוט אירוע נבחר + ראיות / הסבר / טיפול |
| `phase335d2-03-claim-action.png` | אחרי claim — מצב בטיפול + מפעיל admin |
| `phase335d2-04-resolve-dialog.png` | דיאלוג סגירה עם ארבעת ה־dispositions |
| `phase335d2-05-resolved-activity.png` | אירוע סגור + יומן פעילות (claim + resolve) |
| `phase335d2-06-camera-events-tab.png` | לשונית אירועים במצלמה + תצוגה חיה |

**רשומת הדגמה מבודדת:** `evt_phase335d2_demo` (לא שינוי אירועים היסטוריים תפעוליים לצורך הדגמה).

---

## D. ארכיטקטורת רכיבי Frontend

```
EventWorkspace          ← global (/events) או camera-queue (ops panel)
├── EventCounters       ← new / in_progress / resolved מהשרת
├── EventFilters        ← camera, state, severity, class, operator, disposition, dates, sort
├── EventQueue          ← שורות + thumbnail + severity/state/assignee
└── EventDetailView     ← evidence · explanation · workflow · activity
    ├── EventResolveDialog
    └── EventActivityHistory
```

| קובץ | תפקיד |
|------|--------|
| `components/events/EventWorkspace.tsx` | פריסת desktop (תור מימין ב־RTL) + mobile (תור→פירוט) |
| `components/events/EventQueue.tsx` | שורות תור |
| `components/events/EventFilters.tsx` | סרגל מסננים קומפקטי |
| `components/events/EventCounters.tsx` | מונים + היקף (הכל / מסונן) |
| `components/events/EventDetailView.tsx` | הרחבת D.2 לזרימת מפעיל |
| `components/events/EventResolveDialog.tsx` | דיאלוג סגירה |
| `components/events/EventActivityHistory.tsx` | יומן פעילות |
| `lib/event-workspace.ts` | סינון WS, revision merge, תוויות |
| `lib/api.ts` | `listPage` / `counts` / `claim` / `resolve` / `reopen` / `reconcile` / `users` |
| `providers/EventsProvider.tsx` | WS + connection status + reconcile + subscribeRealtime |

שימור: Camera workspace, Rule wizard, Activity, Semantic search, Video Lab, ניווט קיים.

---

## E. אינטגרציית API

| פעולה | נתיב |
|--------|------|
| רשימה + cursor + filters | `GET /api/v1/events?as_list=false&exclude_lab=true&…` |
| מונים | `GET /api/v1/events/counts?exclude_lab=true` |
| Reconcile אחרי reconnect | `POST /api/v1/events/reconcile` |
| Claim / Notes / Resolve / Reopen / Assign | לפי D.1 |
| יומן | `GET /api/v1/events/{id}/activity` |
| מדריך מפעילים לשיוך | `GET /api/v1/auth/users` (admin/supervisor בלבד; ללא סיסמאות) |

**הרחבות שרת מינימליות ב־D.2:** `exclude_lab` ל־list/counts · `sort=severity` · `GET /auth/users`.

---

## F. סנכרון בזמן אמת

| התנהגות | מימוש |
|---------|--------|
| `event.created` / `event.updated` | `applyWsMessage` + `upsertFilteredEvents` |
| בחירה נשמרת בעדכונים חיים | **מאומת** — לא מאפסים `selectedId` |
| Revision ישן לא דורס חדש | **מאומת** (יחידות + ספרייה) |
| Reconnect | reconcile + רענון עמוד ראשון של המרחב (לא «100 אחרונים בלבד») |
| סטטוס חיבור | «מחובר בזמן אמת» / מתחבר / מנותק |
| Toasts | קריטי בלבד + rate-limit 15ש׳ — בלי הצפה ל־info |

---

## G. הרשאות וקונפליקטים

- פעולות מוצגות לפי תפקיד UI, אך **השרת הוא מקור האמת**.  
- 409 / 403 → רענון מצב מהשרת + הודעה בעברית («האירוע עודכן על ידי מפעיל אחר…» / «אין הרשאה…»).  
- מניעת לחיצות כפולות בזמן `pending`.  
- Claim מקביל נבדק ב־D.1; ה־UI מרענן במקרה קונפליקט.

---

## H. תאימות Legacy ומעבדה

| נושא | התנהגות |
|------|---------|
| `acknowledged` | נשאר מזוהה; ניתן ל־claim / resolve; **לא** מוצג כסגור |
| `context` היסטורי | מועדף על קונפיגורציה חיה; חסרים מוצגים בכנות |
| Video Lab | `exclude_lab=true` בתורים תפעוליים; אירועי מעבדה נשארים ב־Video Lab / returnTo |
| הקלטה חיה | לא מומשה; מוצג «הקלטה חיה אינה זמינה בשלב זה» |

**מגבלת סיווג מקור:** אם `source_analysis_run_id` חסר באירוע מעבדה ישן — ייתכן זיהום חלקי בתור התפעולי. מתועד; אין ניחוש.

---

## I. תוצאות בדיקות אוטומטיות

| חבילה | תוצאה |
|--------|--------|
| Web vitest (מלא) | **199 passed** / 29 files |
| edge-api pytest | **323 passed**, 7 skipped |
| Vision pytest | **79 passed** |
| GPU hardware (`test_gpu_inference_hardware.py`) | **2 passed** |

בדיקות UI ייעודיות: `events-ui.test.ts`, `event-workspace.test.ts`, עדכון `video-lab-ui` / `camera-ai-test-ui`.

---

## J. אימות דפדפן חי

1. כניסה ל־`http://localhost:3000/events` — תור + מונים + חיבור בזמן אמת.  
2. בחירת `evt_phase335d2_demo` — פירוט ללא claim אוטומטי.  
3. Claim → מונים: חדש↓ בטיפול↑.  
4. Resolve → disposition «התראת שווא» + הערה → סגור + יומן.  
5. לשונית אירועים במצלמה Seattle Jackson — תור מסונן + תצוגה חיה נשמרת.

---

## K. מגבלות שנותרו

1. אין מקליט קליפים חי — אין נגן מזויף.  
2. אין overlays גיאומטריה חדשים על ראיות.  
3. אין push חיצוני.  
4. אין ACL לפי מצלמה/אתר (מגבלה מ־D.1).  
5. מיון לפי חומרה עם cursor מבוסס־זמן — יציב מספיק לתפעול, לא pagination מושלם לפי דירוג חומרה.  
6. סיווג מקור מעבדה חלקי באירועים ישנים ללא `source_analysis_run_id`.

---

## L. מוכנות ל־Phase 3.3.5D.3

המרחב המבצעי מוכן כבסיס ל־D.3 (למשל מקליט ראיות / overlays / שיפורי תפעול נוספים).  
**לא התחלנו D.3 בסשן זה.**

---

## M. שירותים פעילים

| שירות | כתובת |
|--------|--------|
| Web | **http://localhost:3000** |
| API | **http://127.0.0.1:8024** |

אין commit. אין קידום ל־3.3.5D.3.
