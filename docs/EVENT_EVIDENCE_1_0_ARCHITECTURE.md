# Event Evidence 1.0 — ארכיטקטורה קיימת לפני השינוי

מסמך זה מתעד את המצב שנבדק לפני מימוש מערכת ראיות האירועים. הוא לא משנה קוד.

## קליטת וידאו חי

- מצלמת RTSP פעילה רצה ב־`LiveCameraManager` (`services/edge-api/app/domain/live/manager.py`).
- כל מצלמה מחזיקה worker אחד. המקור הוא `LiveRtspSource` ב־`services/vision/sources/rtsp_live.py`.
- הפענוח נעשה בתהליך FFmpeg נפרד: RTSP over TCP, פלט raw BGR ל־pipe. אין מאגר חבילות דחוסות ואין הקלטת מקטעים.
- המצלמה החיה הנוכחית, Seattle Jackson, קוראת `rtsp://127.0.0.1:8554/cam03`. MediaMTX מקומי מקבל ממסר FFmpeg ממקור HLS.
- ניתוח, מעקב, חוקים ומדדים רצים על הפריימים המפוענחים. התצוגה החיה משתמשת ב־JPEG עדכני, לא בהקלטת וידאו.

## אירועים ומדיה

- אירוע נשמר בטבלת `events` עם `snapshot_path`, `clip_path`, `media_status`, `payload_json` ו־`context_json`.
- `context_json` מקפיא שם מצלמה, שם חוק, גאומטריה ונקודות בזמן האירוע.
- באירוע חי נכתב snapshot של הפריים שנותח, עם תיבה סביב האובייקט בלבד. `media_status` הוא `snapshot_only`, וה־payload מסמן `clip_unavailable_reason=live_source_no_recorder`.
- Video Lab מייצר snapshot וקליפ קצר אחרי ניתוח קובץ, בחלון של כ־1.3 שניות לפני ו־1.5 שניות אחרי. זה לא מאגר חי.
- הקבצים נשמרים תחת `data/event-media/<event_id>/`. הנתיב נפתר רק בתוך תיקיית המדיה.
- קיימים 76 אירועים עם קליפ, 5525 עם snapshot בלבד, ו־7929 בלי מדיה. הנתונים האלה לא נמחקים.

## API וממשק

- `GET /api/v1/events/{id}/snapshot` ו־`GET /api/v1/events/{id}/clip` דורשים התחברות ומחזירים קובץ.
- `FileResponse` של Starlette תומך ב־Range, אבל הממשק טוען את הקליפ כ־blob.
- WebSocket שולח `event.created` ו־`event.updated`.
- לחיצה על התראה פותחת את `AlertEvidencePanel` בתוך סביבת העבודה. הפאנל מציג snapshot, ואם יש קליפ גם נגן בסיסי.
- סטטוס החי מדווח `clips_supported: false` ו־`live_source_no_recorder`.

## אחסון ושמירה

- `VL_EVENT_MEDIA_DIR` ברירת המחדל היא `./data/event-media`.
- `event_media_retention_days` קיים בהגדרות ואינו נאכף.
- אין אבחון נפרד לנפח ראיות, תור הקלטה או מקטעים זמניים.

## פערים מול היעד

- אין מאגר וידאו מתגלגל למצלמה חיה.
- אין מחזור חיים של ראיה: pending, recording, processing, ready, partial, failed, expired, unavailable.
- ה־snapshot החי לא מצייר קו, אזור, כיוון או נקודת ייחוס, ולא שומר עותק מקורי נפרד.
- אין עדכון אוטומטי כשהקליפ מוכן, ואין סימון של רגע האירוע בתוך הקליפ.
- אין מדיניות אחסון לראיות ואין אבחון אחסון.
