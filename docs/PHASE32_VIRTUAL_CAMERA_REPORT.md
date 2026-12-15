# VisionLayer — Phase 3.2: מצלמה וירטואלית (MediaMTX + FFmpeg) — דוח סיכום

תאריך: 2026-12-11 · סביבה: Windows x64 (10.0.26200), i7-13620H (16 לוגיים), RTX 4050 Laptop 6 GB, 16 GB RAM.

**מקרא:** **[נמדד]** נמדד בפועל · **[אומת]** נבדק עם תוצאה עוברת/נכשלת · **[נגזר]** חושב ממאפייני המקור, לא נמדד ישירות · **[לא בוצע]**.

---

## A. תקציר

- שרת **MediaMTX v1.22.1** native רץ מקומית, ומשדר מצלמה וירטואלית אחת: `rtsp://127.0.0.1:8554/cam01` **[אומת]**.
- המקור הוא סרטון "כביש ראשי" הקיים (`vlab_d7ea01bad217.mp4`), מפורסם ב־**real-time** (`-re`), בלולאה אינסופית (`-stream_loop -1`), ב־**stream copy** (ללא טרנסקוד), ברזולוציה המקורית.
- אימות עצמאי 5 דקות **[נמדד]**: 7,434 פריימים, **25.00 fps**, 0 קריאות שנכשלו, **16 מעברי לולאה ללא אף חריגה ברצף הפריימים**, פריימים זהים ל־bit למקור (מרחק התאמה 0.0).
- עלות משאבים נמוכה **[נמדד]**: MediaMTX ≈ 3.8% ליבה ו־39 MB RSS; publisher ≈ 1.9% ליבה ו־17 MB RSS.
- ניתוק/הפעלה מחדש של publisher ושל MediaMTX נבדקו ומתועדים (סעיף J).
- האפליקציה הקיימת לא הושפעה (סעיף L). **לא שונה אף קוד אפליקציה**; לא בוצע commit.
- **תוצאה: Phase 3.2 הושלם. מוכנות ל־Phase 3.3: כן, עם הסתייגויות בסעיף O.**

---

## B. רכיבים וגרסאות

| רכיב | גרסה | מקור | SHA-256 (אומת מול הרשמי) |
|---|---|---|---|
| MediaMTX | **v1.22.1** (windows_amd64) | GitHub `bluenviron/mediamtx` Releases | `6e089bab…b80a2` (תואם `checksums.sha256` הרשמי) |
| FFmpeg / FFprobe | **9.1 essentials build** (gyan.dev) | GitHub `GyanD/codexffmpeg` release 9.1 | `b9bbbb3a…8fd` (תואם ה־digest שמפרסם GitHub) |

הגרסאות, ה־URL וה־checksum נעוצים ב־`infra/mediamtx/versions.json`. `dev_vcam_install.ps1` מוריד ומאמת (ומוחק קובץ שה־hash שלו לא תואם); הרצה חוזרת אידמפוטנטית **[אומת]**.
הקבצים הבינאריים (≈ 408 MB כולל ה־zip-ים) ב־`infra/mediamtx/bin/` ו־`downloads/` — **מוחרגים מ־Git** (`git check-ignore` אומת).

## C. שיטת פריסה והנימוק

**Native Windows executable (לא Docker).**
1. אין תוספת RAM של Docker/WSL על מכונה שכבר רצה ב־85–99% RAM (MediaMTX משתמש ב־≈ 40 MB).
2. RTSP/RTP דרך port-mapping של Docker Desktop על Windows מוסיף שכבת NAT ו־UDP/זיהוי כתובות מורכב יותר; כאן הכל loopback ישיר.
3. בינארי יחיד (Go), הפעלה ועצירה ב־~1 שניה, אין תלות ב־daemon.
4. לא נוגע ב־containers הקיימים (`visionlayer-qdrant`, `aivault-db` נשארו ללא שינוי).

### תצורת MediaMTX (`infra/mediamtx/mediamtx.yml`)
- מאזין **יחיד**: `127.0.0.1:8554` TCP בלבד (`rtspTransports: [tcp]`; אין UDP/multicast) **[אומת ב־`Get-NetTCPConnection` / `Get-NetUDPEndpoint`: מאזין אחד, 0 נקודות UDP]**.
- כבויים: `rtmp`, `hls`, `webrtc`, `srt`, **`moq`**, `api`, `metrics`, `pprof`, `playback`; `record: false`.
- **ממצא במהלך העבודה:** בגרסה 1.22 קיים פרוטוקול MoQ שמופעל כברירת מחדל ופתח מאזינים על `::8892/8893` (כלל הממשקים). זוהה בבדיקת sockets, **נוטרל** (`moq: false`) ונבדק מחדש; כל המדידות הסופיות בסעיפים H–J בוצעו על התצורה המתוקנת.
- אימות: `internal` ברירת מחדל (אנונימי) — בטוח כי הכל קשור ל־loopback. לוג לקובץ `run/mediamtx.log`.

## D. כתובת ה־RTSP

`rtsp://127.0.0.1:8554/cam01` (transport: TCP). ללא אימות, ללא חשיפה חיצונית.

## E. מאפייני סרטון המקור **[נמדד, ffprobe]**

`C:\VISIONLAYER\data\test-videos\vlab_d7ea01bad217.mp4` ("כביש ראשי", `0101.mp4` המקורי): H.264 High, yuv420p (bt709), **1280×720, 25 fps**, 462 פריימים, **18.48 s**, ≈ 2,773 kb/s (≈ 0.35 MB/s), עם B-frames, IDR כל 3.04 s (כולל פריים 0), בלי אודיו. הקובץ לא שונה (קריאה בלבד). לא נעשה שימוש ב־CARS2.

פרמטרי ה־publisher:
`ffmpeg -re -stream_loop -1 -i <mp4> -map 0:v:0 -c copy -an -f rtsp -rtsp_transport tcp rtsp://127.0.0.1:8554/cam01` — ללא טרנסקוד (אין עומס CPU/GPU), ללא אודיו (מצלמת וידאו בלבד).

## F. כל הקבצים שנוספו / שונו

**נוסף (`infra/mediamtx/`):**
| קובץ | תפקיד |
|---|---|
| `mediamtx.yml` | תצורת MediaMTX מינימלית (סעיף C) |
| `versions.json` | גרסאות, URL ו־SHA-256 נעוצים |
| `scripts/_vcam_common.ps1` | פונקציות משותפות: בעלות על תהליכים (PID file), המתנה חסומה בזמן |
| `scripts/dev_vcam_install.ps1` | הורדה ואימות checksum של הבינאריים |
| `scripts/dev_mediamtx_start.ps1` / `dev_mediamtx_stop.ps1` | הפעלה / עצירה של MediaMTX |
| `scripts/dev_vcam_publish_start.ps1` / `dev_vcam_publish_stop.ps1` | הפעלה / עצירה של ה־publisher |
| `scripts/dev_vcam_health.ps1` | בדיקת בריאות (תהליכים, פורט, codec/רזולוציה/fps, פענוח קצר) |
| `scripts/vcam_verify.py` | כלי אימות (stream / failure); תלוי ב־opencv+psutil שב־venv של edge-api |

**שונה:** `.gitignore` (+5 שורות: `infra/mediamtx/bin/`, `downloads/`, `run/`). **לא שונה שום קוד של edge-api/web/vision.** `run/` (PID files, לוגים, תוצאות JSON) אינו ב־Git.

## G. פקודות הפעלה / עצירה (מ־`C:\VISIONLAYER`)

```powershell
# חד־פעמי
powershell -File infra\mediamtx\scripts\dev_vcam_install.ps1
# הפעלה
powershell -File infra\mediamtx\scripts\dev_mediamtx_start.ps1
powershell -File infra\mediamtx\scripts\dev_vcam_publish_start.ps1
# בדיקה
powershell -File infra\mediamtx\scripts\dev_vcam_health.ps1        # exit 0 = healthy
# עצירה
powershell -File infra\mediamtx\scripts\dev_vcam_publish_stop.ps1
powershell -File infra\mediamtx\scripts\dev_mediamtx_stop.ps1      # עוצר גם publisher בבעלותנו (או -KeepPublisher)
```

התכונות של כל הסקריפטים **[אומת]**:
- **זיהוי כפילויות:** הפעלה שנייה מדווחת "already running" ויוצאת 0 בלי להפעיל עותק נוסף.
- **בעלות:** `run/<name>.pid.json` = `{pid, exe, started}`. תהליך נחשב "שלנו" רק אם ה־PID חי, נתיב ה־exe תואם לבינארי המוצמד **וגם** זמן ההתחלה תואם. נבדק: קובץ PID מזויף שמצביע על תהליך זר (`ping`) — **לא נהרג**; הרשומה נמחקה.
- **פורט תפוס ע"י זר:** `dev_mediamtx_start` מסרב עם הודעה ברורה ולא נוגע בתהליך (נבדק עם מאזין python זר על 8554; נשאר חי).
- **המתנות חסומות:** MediaMTX עד 15 s (בפועל 1.0–2.6 s), publisher עד 20 s; בכשל — הדפסת זנב הלוג וניקוי.
- **שגיאות ניתנות לפעולה:** חסר בינארי → "הרץ dev_vcam_install.ps1"; publisher בלי MediaMTX → "הפעל קודם dev_mediamtx_start.ps1".
- עצירה כשאין כלום רצה בשקט ("No VisionLayer-owned … is running"). **לא** מופעל אוטומטית בהפעלה רגילה של VisionLayer.
- הסקריפטים משגרים תהליכים ללא ירושת pipe handles (נבדק: הפעלה דרך `| Out-String` חוזרת ב־~3 s ולא נתקעת), והלוגים נכתבים לקובץ (`mediamtx.yml` ו־`FFREPORT`).

---

## H. אימות הזרם (5 דקות, שני קליינטים עצמאיים) **[נמדד]**

קליינט 1: OpenCV/FFmpeg (פענוח מלא + התאמת כל פריים לפריים המקור); קליינט 2: `ffmpeg` CLI עצמאי (פענוח ל־null) — במקביל. תוצאות הריצה הסופית (`run/verify_stream.json`):

| מדד | תוצאה |
|---|---|
| חיבור RTSP / codec / רזולוציה | הצליח · h264 · 1280×720 · 25/1 fps · yuv420p |
| זמן עד פריים ראשון (OpenCV, חיבור קר) | 1.2 s ו־2.6 s בריצות קודמות, 3.7 s בריצה הסופית |
| פריימים שהתקבלו / נכשלו | **7,434 / 0** ב־297.3 s |
| fps מגיע (זמני הגעה בקליינט) | **25.00** ממוצע, 25.0 יציב אחרי 10 s הראשונות |
| fps לשנייה (min / max) | 17 / 32 — פיזור בצד הקליינט (ראו להלן); ממוצע 25.0 |
| מרווח בין פריימים | חציון 40.4 ms · p99 55.0 ms · מקסימום 404.6 ms · 8 מרווחים מעל 200 ms |
| רצף פריימים מול המקור | **7,433/7,433 מעברים עוקבים (0 חריגות)** |
| מעברי לולאה (461→0) | **16**, כולם רציפים |
| דיוק פריים | מרחק ממוצע/מקסימלי 0.0 (פריימים זהים למקור) |
| קליינט ffmpeg CLI | יצא 0; `frame=7427 time=00:05:00.00 speed=1x` |

**חותמות זמן ולולאה [נמדד, `ffmpeg -c copy -f framecrc`, 46 s ≈ 2.4 לולאות, 1,131 חבילות]:** DTS **עולה מונוטונית ללא יוצא מן הכלל**; כל המרווחים בדיוק 3,600 ticks ב־90 kHz (= 40 ms); IDR מופיע כל 76 פריימים כולל בגבול הלולאה; ממוצע 25.000 fps. כלומר ה־`-stream_loop` של ה־publisher מייצר חותמות רציפות — אין קפיצה/איפוס בגבול.

**פענוח בהצטרפות:** אזהרות h264 ("reference picture missing", "co located POCs unavailable") מופיעות **רק בתחילת חיבור** של קליינט (הצטרפות באמצע GOP עד ה־keyframe הבא, עד 3.04 s), ולא בגבולות לולאה — בדיקת הפריימים (מרחק 0.0) מוכיחה שאף פריים שהוצג לא היה פגום.

**סיבת הפיזור ב־fps לשנייה ובמרווחים הגדולים [נמדד/נטען בזהירות]:** ב־log של ה־publisher נרשמו (בריצה הראשונה של 5 דקות) 3 אירועי lag ("Resumed reading … after a lag of 1.007/0.585/0.436 s"), כשה־RAM של המערכת הגיע ל־94–95%; ה־publisher השלים אותם ב־1.05× — זה גם מקור המרווחים הארוכים. הקורלציה סבירה ולא הוכחה במדויק; אין קשר לגבולות הלולאה (ה־pts של האירועים אינו כפולה של 18.48 s).

## I. משאבים **[נמדד, דגימה 1 Hz במשך 298 s, עם 2 קליינטים מפענחים]**

| תהליך | CPU ממוצע (% מליבה אחת) | CPU מקס' | RSS ממוצע | RSS מקס' |
|---|---|---|---|---|
| MediaMTX | **3.79%** (≈ 0.24% מכלל ה־CPU) | 15.4% | **38.5 MB** | 39.2 MB |
| FFmpeg publisher (stream copy) | **1.93%** | 7.7% | **17.0 MB** | 17.3 MB |
| ffmpeg קליינט (פענוח 720p) — לשם השוואה | 23.3% | — | 84.7 MB | — |

- **RAM מערכת בזמן הריצה:** 84.5–89.4%, מינימום פנוי 1,700 MB (ללא ירידה מתחת לספי ה־guard; הספים לא שונו: 900 MB / 93% / 5 GB / 400 MB).
- **Throughput:** ה־bitrate של הזרם הוא bitrate המקור **[נגזר]**: ≈ 2.77 Mbps ≈ 0.35 MB/s לכל חיבור (stream copy). ה־publisher קורא את הקובץ ב־0.349 MB/s **[נמדד, IO counters]**, בהתאם. **תעבורת loopback בפועל לא נמדדה ישירות** (ל־Windows אין מונה loopback אמין; מונה ה־IO של תהליכי הרשת אינו מייצג בייטים של socket) — עם publisher אחד ושני קליינטים ≈ 8.3 Mbps בסך הכל **[נגזר]**.
- **זמן הפעלה [נמדד]:** MediaMTX מוכן ב־1.0–2.6 s; publisher קריא ל־ffprobe עצמאי ב־1.5–2.7 s.
- ריצה ראשונה (לפני נטרול MoQ): 25.07 fps, MediaMTX 3.1%/40.8 MB, publisher 1.6%/17.2 MB — כמעט זהה; הריצה הסופית מחליפה אותה.

## J. ניתוק והפעלה מחדש **[נמדד/אומת, `run/verify_failure.json`]**

הבחנה חשובה: **לולאת ה־publisher איננה reconnect.** בלולאה סשן ה־RTSP אחד נשאר פתוח (ב־`mediamtx.log` של ריצת ה־5 דקות הראשונה — שורת "is publishing" אחת בלבד לאורך כל ה־5 דקות ו־16 הלולאות; בריצה הסופית הקליינט לא ראה ניתוק, 0 read failures). reconnect אמיתי של מצלמה = סשן שנסגר ונפתח מחדש, והוא נבדק בנפרד:

| תרחיש | התנהגות שנצפתה |
|---|---|
| **A. publisher נהרג (כמו ניתוק חשמל של מצלמה)** | MediaMTX נשאר חי. הנתיב נעלם מיד: `DESCRIBE → 404 Not Found` (ffprobe נכשל תוך ~0.1 s). הקליינט הקורא קיבל read-failed מיידי (`stream_lost`). |
| **B. הפעלה מחדש של publisher** | הסקריפט סיים תוך 3.2 s (הזרם קריא ב־1.6 s); קליינט מתחבר-מחדש חזר לקבל פריימים **1.8 s** אחרי ההפעלה. |
| **C. MediaMTX נעצר ונפתח מחדש** | ה־publisher (ffmpeg) **יוצא מיד** (`Broken pipe` → "Conversion failed", exit שגיאה) — **אין auto-reconnect** (בכוונה, ראו O). MediaMTX חזר ב־1.2 s. בלי publisher: `404` (נבדק). אחרי הפעלת publisher — הזרם קריא ב־1.6 s ו־`ffprobe` עצמאי עבר. |
| **C. קליינט OpenCV בעת ההפעלה מחדש** | ניסיון החיבור שנפל על חלון ה־MediaMTX הכבוי **נתקע 30 s** (timeout ברירת המחדל של OpenCV; ניסוי עם `timeout` של 3 s לא קיצר), ובניסיון הבא התחבר תוך 1 s. אימות נוסף: חיבור ל־loopback סגור ב־Windows נכשל רק אחרי ה־timeout המלא (ffprobe עם timeout 5 s: 5.5 s). זו התנהגות **צד־קליינט/Windows**, לא תקלת שרת: בצד השרת ההתאוששות 1–2 s. |

מסקנה ל־Phase 3.3: ה־consumer חייב watchdog משלו (פתיחה ב־thread עם דדליין, קריאת פריים עם timeout) ולא להסתמך על timeouts של הספרייה.

## K. מה לא נעשה בכוונה

אין מצלמה פיזית / ONVIF / DeepStream / מודלים חדשים / שינוי pipeline / הקלטה / קליטת RTSP בתוך VisionLayer / שינוי frontend / מחיקת assets / מיגרציית DB / הרפיית guard. לא הורד שום וידאו חיצוני.

## L. אימות שהאפליקציה הקיימת לא הושפעה **[אומת — בדיקות חיות בזמן שהמצלמה רצה]**

- Backend `/health`: `ok`, v0.2.4, `vector_db` server, reachable (6–64 ms). Frontend `GET /` = 200. Qdrant `healthz` תקין, `visionlayer-qdrant` healthy; `aivault-db` (לא שלנו) לא נגע.
- `/semantic/status`: **54 וקטורי סצנה, 892 אובייקט**, collections green, ללא שגיאות (`consecutive_failures 0`); resource guard בספים המקוריים (900 / 93% / 5 / 400).
- חיפוש Semantic Lab (16 שאילתות עברית/אנגלית, כולל סינוני class/color/asset): תוצאות כצפוי, thumbnails/crops/bbox תקינים; "red car" → 20 תוצאות (כביש ראשי), "white truck" → 3, "people" → 20 (PEOPLE.mp4); `נבדק asset ללא אינדקס` → 0 תוצאות — **זהה להתנהגות Phase 3.1**, כולל המגבלה הידועה "כביש ריק" → 0 (לא שונתה).
- Video Lab: רשימת assets (12) ו־range/seek playback ל־asset (206 Partial Content) תקינים.
- `git status`: שינויים רק ב־`.gitignore` ובתיקייה החדשה `infra/mediamtx/`; אף קובץ מעקב אחר לא שונה.
- **לא הורצו מחדש** סוויטות הרגרסיה המלאות (edge-api/vision/web) — לא שונה קוד אפליקציה, והמשימה אסרה עומסי AI כבדים. הבדיקות לעיל הן בדיקות חיות בלבד; אין טענה על ריצת סוויטות ב־3.2.

## M. מצב סופי

המצלמה הווירטואלית נעצרה לאחר הבדיקות (אין `mediamtx`/`ffmpeg` רצים, פורט 8554 פנוי, 0 קבצי PID). Backend/Frontend/Qdrant ממשיכים לרוץ כפי שהיו.

---

## N. מגבלות ידועות

1. **אין auto-reconnect ב־publisher.** נפילת MediaMTX מפילה את ה־publisher; יש להפעיל מחדש ידנית. (Reconnect ב"מצלמה אמיתית" הוא בצד המצלמה; כאן סימולציה בלבד.)
2. **TCP בלבד** — אין UDP/multicast. מתאים ל־Phase 3.3 (קליינט TCP), אך לא מדמה מצלמות UDP.
3. **אין אודיו**, מקור יחיד, נתיב יחיד (`cam01`). Stream copy מחייב מקור H.264.
4. **ג'יטר בהגעת הפריימים** בעומס RAM גבוה (lag של עד ~1 s ב־publisher; מרווחים עד 400–670 ms בקליינט). מצלמה אמיתית תהיה בעלת ג'יטר שונה.
5. **זמן עד פריים ראשון** של קליינט חדש: עד ה־keyframe הבא (≤ 3.04 s) ועוד ~1 s חיבור.
6. **אזהרת MediaMTX** `RTP packets are too big (1472 > 1452)` — MediaMTX מפצל מחדש; לא הושפע פענוח; לא נוטרל (קוסמטי).
7. **תעבורת רשת לא נמדדה ישירות** (ראו I). המספרים נגזרים מה־bitrate.
8. **ה־RAM של המכונה** נשאר 85–95% בכל הבדיקות; ה־guard לא הורפה.
9. **ה־asset המקור** נמצא ב־`data/` שמוחרג מ־Git; על מכונה אחרת יש לספק קובץ זהה (`-Source` ב־`dev_vcam_publish_start.ps1`).
10. הבדיקות הרציפות נמשכו 5 דקות (לא שעות); יציבות ארוכת טווח לא נבדקה.
11. **לוג יחיד קודם בלבד** נשמר (`*.prev.log`).

## O. מוכנות ל־Phase 3.3

**מוכן.** תשתית הזרם יציבה ומאומתת, והיא נפרדת לחלוטין מ־VisionLayer.
המלצות ל־3.3 (לא מומשו כאן):
- קליינט RTSP עם `rtsp_transport=tcp`, watchdog לפתיחה/קריאה (ראו J), ו־backoff ל־reconnect;
- טיפול בפריימים הראשונים אחרי join (עד keyframe) ובאזהרות פענוח תקינות;
- הפעלת MediaMTX/publisher רק ידנית או מתוך סקריפט ייעודי, לא בהפעלה רגילה (כפי שנקבע);
- התחשבות ב־guard: האפליקציה עצמה ב־85–95% RAM, ולכן קליטה רציפה + AI יחד דורשים ניטור זהיר.
