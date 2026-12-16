# VisionLayer — Phase 3.3.5D.2B  
## דוח מימוש: עיצוב מחדש לממשק Command & Control (Graphite)

**תאריך:** 16.12.2026  
**מצלמה חיה לאימות:** Seattle Jackson (`cam_live_seattle_jackson`)  
**URL פיתוח:** Web `http://localhost:3000` · API `http://127.0.0.1:8024`  
**סטטוס:** מימוש + אימות דפדפן + רגרסיה Frontend/Edge · **אין commit** · **אין התקדמות ל־3.3.5D.3**  
**מסמכי בסיס:** `PHASE_335C_SECURITY_RULES_REPORT.md` · `PHASE_335D_EVENT_SYSTEM_AUDIT.md` · `PHASE_335D1_EVENT_LIFECYCLE_REPORT.md` · `PHASE_335D2_EVENT_WORKSPACE_REPORT.md`

### מקרא אמינות

| תווית | משמעות |
|--------|--------|
| **מאומת** | נצפה בקוד ו/או בריצה חיה בסשן זה |
| **הנחה** | מסקנה סבירה |
| **לא מאומת** | לא נבדק במלואו |

---

## A. תקציר מנהלים

Phase 3.3.5D.2B מחליף את תחושת «אתר / דשבורד SaaS» במעטפת **תחנת עבודה מבצעית** לחדר בקרה: מערכת עיצוב Graphite נייטרלית, מסילת ניווט ימנית קבועה, סרגל סטטוס עליון, ושישה מרחבי עבודה — שליטה ובקרה, אירועים, מצלמות, חקירה, פעילות, ניהול.

| יעד | תוצאה |
|-----|--------|
| Graphite ללא כתום/זכוכית דקורטיבית | **מאומת** |
| Shell מלא־מסך + rail ימין + status bar | **מאומת** |
| שליטה ובקרה: קיר וידאו + תור + מונים מהשרת | **מאומת** |
| מרכז אירועים full-bleed על D.1/D.2 | **מאומת** |
| מצלמות כניהול נפרד; `/?camera=` נשמר | **מאומת** |
| חקירה / פעילות / ניהול משלבים יכולות קיימות | **מאומת** |
| אין שינוי מודלי AI / סמנטיקת חוקים / Backend חובה | **מאומת** — Frontend בלבד |
| אין commit · אין D.3 | **מאומת** |

---

## B. ארכיטקטורה קודמת מול חדשה

### לפני (דשבורד אתר)

- ניווט תחתון + תפריט המבורגר / drawer  
- דף בית = רשת כרטיסי מצלמה  
- רוחב מקסימלי צר (`max-w-5xl`) בעמודים רבים  
- אמביינט כתום + glassmorphism  

### אחרי (Command & Control)

```
StatusBar (זהות · שעון · חיבור · מצלמות · אירועים חדשים · משתמש)
├── Main workspace (full-bleed)
│   ├── /                 ControlMonitoringWorkspace (קיר + תור)
│   ├── /?camera=         OperationsWorkspace (מצלמה בודדת — ללא שבירה)
│   ├── /events           EventWorkspace (תור + ראיות)
│   ├── /cameras          CamerasManagement
│   ├── /investigation    Semantic search (קיים)
│   ├── /activity         Metrics / insights (קיים)
│   └── /admin            Administration hub
└── NavRail (ימין, desktop) · BottomNav (מובייל)
```

תאימות נתיבים: `/insights`, `/settings`, `/rules`, `/dev/*`, `/cameras?camera=` נשמרו.

---

## C. מערכת עיצוב Graphite

טוקנים ב־`apps/web/src/app/globals.css` (וגם aliases ל־Tailwind הקיים):

| Token | ערך |
|-------|------|
| `--background` | `#121314` |
| `--surface` | `#1B1D1F` |
| `--toolbar` | `#25282B` |
| `--border` | `#34373B` |
| `--text-primary` | `#E6E8EA` |
| `--text-secondary` | `#A0A5AA` |
| `--critical` | `#E53935` |
| `--warning` | `#F59E0B` |
| `--success` | `#4CAF75` |
| `--primary-action` | `#3E7772` |
| `--information` | `#78909C` |
| `--inactive` | `#666B70` |

רדיוס ~2–4px · ללא גרדיאנטים דקורטיביים · ללא glass blur · צבעי מצב רק לחומרה/בריאות/בחירה.

---

## D. מבנה ניווט

| # | עברית | נתיב | הערות |
|---|--------|------|--------|
| 1 | שליטה ובקרה | `/` | מרחב מפעיל ראשי |
| 2 | אירועים | `/events` | מרכז אירועים |
| 3 | מצלמות | `/cameras` | ניהול |
| 4 | חקירה | `/investigation` | חיפוש סמנטי על נכסים מאונדקסים |
| 5 | פעילות | `/activity` | מדדים רציפים |
| 6 | ניהול | `/admin` | הגדרות / סטטוס / משתמשים / dev |

Desktop: `NavRail` ימין (ניתן להרחבה, נשמר ב־localStorage).  
Mobile: `BottomNav` (5) + «עוד».

---

## E. מרחבי עבודה שמומשו

### 1. שליטה ובקרה
- פס סטטוס מבצעי: מצלמות מחוברות/לא זמינות, קריטיים חדשים (`counts?severity=critical`), בטיפול  
- קיר וידאו 1 / 2×2 / 3×3 / 4×4 (snapshot tiles — ללא פענוח חי כפול לכל תא)  
- כפתור/לחיצה כפולה להגדלה + חזרה לפריסה הקודמת  
- תור אירועים חי לצד ה־rail; אירוע חדש **אינו** גונב בחירה  
- אזהרת UI: הפריסה לתצוגה בלבד ואינה מאשרת עיבוד מקבילי  

### 2. אירועים
- Full-bleed · תור ימין · פירוט ראיות במרכז  
- מסננים ראשיים + «מסננים נוספים»  
- Claim / הערות / סגירה / פתיחה מחדש (API D.1)  
- תרגום מזהים למפעיל (`boundary_crossing` → חציית גבול, `finite_segment_intersection` → חציית קו מאומתת)  

### 3. מצלמות
- טבלה תפעולית (שם, מיקום, סטטוס, חוקים, אירועים, פעולות)  
- `תצוגה חיה` / `חוקים` → `/?camera=`  

### 4–6. חקירה / פעילות / ניהול
- חקירה: מעטפת ל־semantic lab הקיים; כיסוי = נכסים מאונדקסים בלבד  
- פעילות: insights/metrics קיימים  
- ניהול: קיצורי דרך להגדרות, סטטוס, משתמשים, חוקים, כלי פיתוח  

---

## F. צילומי מסך (מאומת)

נתיב: `docs/assets/phase335d2b/`

| קובץ | תוכן |
|------|------|
| `phase335d2b-01-control-monitoring.png` | שליטה ובקרה |
| `phase335d2b-02-video-wall-4x4.png` | קיר 4×4 |
| `phase335d2b-03-enlarged-camera.png` | מצלמה מוגדלת |
| `phase335d2b-04-event-center.png` | מרכז אירועים |
| `phase335d2b-05-event-selected.png` | אירוע נבחר + claim |
| `phase335d2b-06-camera-rules.png` | חוקי מצלמה על וידאו חי |
| `phase335d2b-07-cameras-mgmt.png` | ניהול מצלמות |
| `phase335d2b-08-investigation.png` | חקירה / חיפוש סמנטי |
| `phase335d2b-09-activity.png` | פעילות / מדדים |
| `phase335d2b-10-admin.png` | ניהול |
| `phase335d2b-11-resolve-workflow.png` | אירוע סגור + disposition + יומן |
| `phase335d2b-12-resolve-dialog.png` | דיאלוג סגירה (מ־D.2, אותם dispositions) |

---

## G. רכיבים ששומשו / שונו

| חדש | שימוש חוזר / עדכון |
|-----|---------------------|
| `StatusBar`, `NavRail` | `EventWorkspace`, `EventQueue`, `EventDetailView` |
| `ControlMonitoringWorkspace`, `VideoWallTile`, `OperationalStatusStrip` | `OperationsWorkspace`, `CameraStage`, `CameraOpsPanel` |
| `CamerasManagement` | `api.events.counts/listPage`, `EventsProvider` |
| `workspace-prefs.ts` | Semantic lab, Insights, Settings |
| Graphite `globals.css` | Rule wizard (סמנטיקה ללא שינוי) |

---

## H. שינויי Backend

**אין.** כל היכולות נשענות על API קיים (D.1 counts עם `severity`, lifecycle, WS).

---

## I. פונקציונליות שנשמרה

YOLOX · CUDA · ByteTrack · Spatial · Line/Zone · Rule engine · Scenario presets · Live rule test · Event lifecycle · Assignment/notes/audit · Severity/evidence · REST/WS/revision · Metrics · Semantic/Qdrant · Video Lab · Auth · DB records — **ללא שינוי מודלים או ספי זיהוי**.

---

## J. אימות רספונסיבי

| רזולוציה | סטטוס |
|----------|--------|
| 1920×1080 | **מאומת** בדפדפן (Emulation + צילומים) |
| 2560×1440 | **הנחה** — אותה מעטפת full-bleed |
| 1366×768 | **הנחה** — פאנלים נדחסים; תור נסתר במובייל |
| 3840×2160 | **לא מאומת** בסשן זה |
| Mobile bottom nav | **מאומת** בקוד (`md:hidden`) |

---

## K. בדיקות אוטומטיות

| חבילה | תוצאה |
|--------|--------|
| Frontend vitest | **205 passed** (כולל navigation / ux-reorg / workspace-prefs / events) |
| Edge API `test_phase335d1_event_lifecycle.py` | **10 passed** |
| Edge API `test_integration_flow.py` | **6 passed** |
| Vision `test_pipeline_core` + `test_bytetrack` | **17 passed** |
| Vision `test_execution_providers` / GPU hardware | **לא מאומת** בסשן זה (כשלי סביבה/Module — לא קשורים לשינויי FE); אין שינוי בקוד vision |

---

## L. אימות דפדפן חי

| בדיקה | תוצאה |
|--------|--------|
| `/` קיר + תור + rail + status | **מאומת** |
| פריסות 1 / 2×2 / 4×4 | **מאומת** |
| בחירת אירוע → `/events?event=` ללא איבוד מסננים | **מאומת** |
| Claim כפתור גלוי בפירוט | **מאומת** |
| אירוע demo סגור + disposition «התראת שווא» + יומן | **מאומת** |
| `/?camera=…&tab=rules` live + overlays + חוקים | **מאומת** |
| `/cameras` טבלה תפעולית | **מאומת** |
| `/investigation` / `/activity` / `/admin` | **מאומת** |
| מוני אירועים מהשרת (לא מרשימת WS מוגבלת) | **מאומת** |

---

## M. מגבלות ידועות

1. קיר הווידאו משתמש ב־**snapshots** לתאים — לא N זרמי live מקבילים (מכוון, למניעת פענוח כפול).  
2. חלק מהמצלמות בסביבת הפיתוח ללא וידאו / מושבתות — מצבי «לא ניתן לקבל וידאו» אמיתיים.  
3. עומס אירועים חדשים גבוה בסביבת הפיתוח (אלפים) — UI מציג מונים אמיתיים; אין דה־דופ אוטומטי.  
4. חקירה = אינדוקס וידאו קיים בלבד; אין אינדוקס חי למצלמות.  
5. ACL לפי אתר/מצלמה עדיין חלקי בשרת (מתועד גם ב־Admin).  
6. העדפות פריסה ב־localStorage בלבד (לא evidence רגיש).  

---

## N. חוסמי ייצור שנותרו

- עומס אירועים / מדיניות שמירה (מחוץ לסקופ — לא D.3)  
- הקלטת pre/post-event חיה — out of scope  
- ניהול משמרות פורמלי — לא קיים ולא מדומה  
- חיזוק ACL אתר/מצלמה בשרת  

---

## O. הוראות Rollback

1. לא בוצע commit — `git checkout -- apps/web docs/PHASE_335D2B_* docs/assets/phase335d2b` (או השלכת שינויים לא־מחויבים).  
2. אין מיגרציית DB בשלב זה.  
3. נתיבים ישנים (`/insights`, `/settings`, `/?camera=`) נשארים תקינים גם אחרי המימוש.

---

## P. מוכנות ל־Phase 3.3.5D.3

| שאלה | תשובה |
|------|--------|
| UI תפעולי Graphite על D.1/D.2? | **כן — מאומת** |
| מוכן ל־D.3 (recording / advanced ops)? | **לא מתחילים כאן** — לפי הנחיית STOP |
| מערכת פיתוח רצה? | **כן** — Web `http://localhost:3000` · API `http://127.0.0.1:8024` |

**STOP** לאחר מימוש ואימות. אין commit. אין התקדמות לשלבים נוספים.
