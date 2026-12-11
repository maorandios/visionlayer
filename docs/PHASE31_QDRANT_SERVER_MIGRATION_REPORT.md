# VisionLayer — Phase 3.1: אינטגרציית Qdrant Server ומיגרציה — דוח סיכום

תאריך: 2026-12-11 · סביבה: Windows, Docker Desktop, RTX 4050 Laptop (6 GB), 16 GB RAM.

**מקרא:** **[נמדד]** נמדד בפועל בריצה · **[אומת]** נבדק בבדיקה/השוואה עם תוצאה עוברת/נכשלת · **[תיאורטי]** הסקה ללא מדידה · **[חסום/לא בוצע]**.

---

## A. תקציר מנהלים

- **המיגרציה הצליחה [אומת].** 54 וקטורי סצנה ו־892 וקטורי אובייקט הועתקו מ־Qdrant Local ל־Qdrant Server v1.13.2 ללא שגיאה: ids, וקטורים (הפרש מקסימלי 3e-8), payloads, bboxes, צבע, thumbnails (54/892/892 קיימים) ו־SQLite index-state — **0 אי־התאמות**. לא בוצע re-embedding.
- **VisionLayer משתמש כעת ב־Qdrant Server כ־primary קבוע [אומת].** `vector_db_primary.json` הופעל רק אחרי שכל בדיקות הקבלה עברו; ללא משתני סביבה, קונפיגורציה נפתרת ל־`server http://127.0.0.1:6333` (מקור: state file).
- **איכות חיפוש זהה [אומת].** 19 שאילתות (עברית ואנגלית) על אותם נתונים: ids, סדר, מקובלים/חלשים/נדחים וציונים זהים (הפרש ציון מקסימלי 1e-6).
- **ה־Local DB המקורי והגיבויים שלמים [אומת]** — זהים byte-for-byte (גודל+SHA-256) ל־backup.
- **נשארו פערים ידועים (סעיף S)** — כולם קיימים מראש או מתועדים; אף אחד אינו חוסם קבלה.
- **תוצאה: Phase 3.1 התקבל (סעיף T).**

---

## B. ארכיטקטורת Qdrant Server הסופית

```
Next.js :3000 ──► edge-api (FastAPI) :8024 ──► SemanticVectorStore ──HTTP/REST (keep-alive)──► Qdrant Server v1.13.2
                       │                          (mode = server | local, ללא fallback אוטומטי)      127.0.0.1:6333 (Docker, volume ייעודי)
                       ├─ YOLOX / ByteTrack / Rules / Events (ללא תלות ב־Qdrant)
                       └─ SigLIP2 (768d) → scene + object collections
```

- Collections: `vl_sem_google_siglip2_base_patch16_224_sem_v1` (סצנות), `vl_sem_obj_google_siglip2_base_patch16_224_obj_v1` (אובייקטים). הועתק גם collection ריק `vl_sem_obj_mock_hash_embed_v1_obj_v1` (קיים ב־Local המקורי, 0 נקודות).
- Payload keyword indexes: `asset_id` (סצנות), `asset_id` + `class_name` (אובייקטים). לא בוצע quantization / truncation / שינוי מודל / שינוי threshold.
- סדר פתרון קונפיגורציה: `VL_VECTOR_DB_MODE` מפורש → `VL_QDRANT_URL` → `vector_db_primary.json` (לא ב־`VL_ENV=test`) → local. בבדיקות יחידה ברירת המחדל נשארת **Local** ללא Docker.
- אין fallback אוטומטי מ־Server ל־Local; כשהשרת למטה — 503 `vector_db_unavailable` והודעה בעברית.

## C. תצורת Docker

קובץ: `infra/docker/docker-compose.qdrant.yml` (אופרטיבי) ו־`docker-compose.qdrant-eval.yml` (בידוד, פורט 6335).

| פריט | ערך |
|---|---|
| Image | `qdrant/qdrant:v1.13.2` (נעוץ; ללא `latest`) |
| Bind | `127.0.0.1:6333` (REST), `127.0.0.1:6334` (gRPC, לא בשימוש) — localhost בלבד |
| Volume | `visionlayer-qdrant-data` (ייעודי); eval: `docker_visionlayer-qdrant-eval` (נפרד, נשמר) |
| Restart | `unless-stopped` |
| Healthcheck | `/readyz` כל 10 שנ׳ (אומת: `healthy`) |
| Limits | `mem_limit 1g`, `cpus 1.0` — שינוי: `VL_QDRANT_MEM_LIMIT` / `VL_QDRANT_CPUS` (volume נשמר) |
| טלמטריה | כבויה |
| אזהרה | **לעולם לא** `docker compose down -v` / `docker volume rm` על volume תפעולי |

## D. שינויי קונפיגורציה באפליקציה

משתנים (`VL_*`): `VECTOR_DB_MODE` (local|server), `QDRANT_URL`, `QDRANT_API_KEY` (אופציונלי, לא נחשף), `QDRANT_TIMEOUT_SEC` (10), `QDRANT_MAX_ATTEMPTS` (3), `QDRANT_LOCAL_PATH` (בדיקות מבודדות), `QDRANT_COLLECTION_SUFFIX`, `QDRANT_ALLOW_REMOTE` (ברירת מחדל: localhost בלבד).

התנהגות ניסיונות חוזרים: מוגבלת, רק על שגיאות חיבור/502/503/504, backoff 0.2→2 שנ׳. **שיפורי אמינות שנוספו ונשמרו:** fail-fast (אחרי ≥2 כשלים רצופים — ניסיון בודד ל־5 שנ׳); לקוח HTTP keep-alive משותף לטלמטריה/health; I/O חוסם של Qdrant רץ ב־thread ולא על ה־event loop; `POST /semantic/index` נדחה מראש ב־503 כש־Qdrant לא זמין; ספירות `/semantic/status` הן `null` (לא 0) כשהמסד לא זמין; `last_error` מתאפס אחרי התאוששות (ההיסטוריה ב־`runtime.last_error_text`).

**RAM guard:** ברירות המחדל בקוד **לא שונו** (`min_avail 900 MB`, `max 93%`, `min_vram_free 400 MB`, `min_disk 5 GB`). בזמן הוולידציה הוגדרו זמנית משתני סביבה מרווחים יותר (97% / 500 MB) **רק בתהליך הבדיקה**; הם הוסרו, לא נשמרו באף קובץ/סקריפט/משתמש/מכונה **[אומת]**, והבקאנד הופעל מחדש עם ברירות המחדל — `/semantic/status` מציג `93.0 / 900.0`.

## E. נוהל מיגרציה

```powershell
cd services\edge-api
.\scripts\dev_qdrant_start.ps1
.venv\Scripts\python.exe scripts\migrate_qdrant_local_to_server.py --dry-run
.venv\Scripts\python.exe scripts\migrate_qdrant_local_to_server.py            # backup + העתקה + אימות
.venv\Scripts\python.exe scripts\migrate_qdrant_local_to_server.py --verify-only
.venv\Scripts\python.exe scripts\migrate_qdrant_local_to_server.py --activate-only   # רק אחרי קבלה
```

מאפיינים: dry-run, התקדמות, דיווח כשלים לפי batch, אידמפוטנטי (נקודות קיימות מדולגות), זיהוי יעד קיים ואי־דריסה (דריסה רק עם `--overwrite-conflicts`), batches מוגבלים, גיבוי byte-exact של ה־Local לפני כל פעולה, סירוב כשה־Local נעול, אין re-embedding. דוחות: `data/migrations/migration_*.json` (הדוח המקורי: `migration_migrate_20261211-092938.json`).

## F. ספירות מקור ויעד [אומת]

| Collection | מקור (Local) | יעד (Server) | הועתקו | batches שנכשלו |
|---|---:|---:|---:|---:|
| scene | 54 | 54 | 54 | 0 |
| object | 892 | 892 | 892 | 0 |

אחרי כל בדיקות הדוח (כולל lifecycle, כשלים, ריצה משולבת) הספירות התפעוליות חזרו ל־**54 / 892**; הנכסים שנוצרו לבדיקות נמחקו.

## G. אימות שלמות נתונים [אומת]

(`--verify-only` חוזר בסוף הקבלה: `ok=True`)

| בדיקה | תוצאה |
|---|---|
| ספירות / ids חסרים | זהות / 0 |
| וקטורים | הפרש מקסימלי 2.9e-8 (סף 1e-5) |
| payload | 0 אי־התאמות |
| bbox / צבע / track_id | תקינים בכל 892 האובייקטים |
| timestamps / bbox לא תקינים | 0 / 0 |
| thumbnails (סצנה / crop / frame) | 54 / 892 / 892 נבדקו, 0 חסרים |
| SQLite index-state | 3 אינדקסים תואמים, ללא חוסר התאמה |
| top-1 search parity (מדגם) | זהה |
| ה־Local המקורי מול backup | זהה (3 קבצים + lock) — שני הגיבויים |

## H. איכות חיפוש לפני/אחרי [אומת]

תהליך אחד, SigLIP אחד, שני stores: Local (עותק של ה־backup) מול Server. כל 19 השאילתות — `same_ids_same_order = True`, מקובלים/נדחים זהים.

| שאילתה | מצב | מקובלים | נדחים |
|---|---|---:|---:|
| red car / מכונית אדומה | object | 20 | 213 |
| white truck / משאית לבנה | object | 3 | 11 |
| black car / רכב שחור | object | 20 | 212 / 209 |
| people / אנשים | object | 20 | 0 |
| empty road | scene | 6 | 3 |
| כביש ריק | scene | **0** | 10 |
| purple elephant / פיל סגול (חסר) | scene | 0 | 16 |
| car / truck+white / person (מסננים) | object | 20 / 3 / 20 | — |
| red car limit=50 | object | 26 | 360 |

Latency חם (חציון): scene 7–13 ms (Local) מול 11–30 ms (Server); object עם בדיקת צבע ~220–240 ms מול ~280–300 ms (העלות העיקרית היא חיתוך/צבע של crops, לא ה־DB). HTTP (Server): bboxes, thumbnails (scene+crop) ו־Range 206 לנגינה/seek **[אומת]**. סינון וידאו ל־asset ללא אינדקס מחזיר 0 + הודעה. לא שונו thresholds.

## I. ביצועי אינדוקס (נכס בדיד, 6.8 שנ׳, Server) [נמדד]

| מצב | תוצאה | זמן |
|---|---|---:|
| scene | 7 סצנות | 11.4 s (כולל טעינת מודל) |
| object (baseline) | 97 אובייקטים | 4.6 s |
| hybrid (baseline, ברירת מחדל) | 7 / 97 | 3.6 s |
| hybrid (efficient, ניסיוני) | 7 / 59 (‏−39% אובייקטים) | 3.1 s |
| cancel | חלקי נשמר: 5 / 65 | 2.6 s |
| reindex | 7 / 97 (דטרמיניסטי) | — |
| delete | הסרת 104 וקטורים + 103 thumbnails; חזרה ל־54/892 | — |

Baseline נשאר ברירת המחדל; efficient נשאר ניסיוני. הוכחות lifecycle בוצעו על נכסים מבודדים בלבד.

## J. חיפוש במקביל לאינדוקס [נמדד]

אינדוקס hybrid של 16 שנ׳ (`vlab_6ccec2e61905`, 32 סצנות/637 אובייקטים, ‏27.8 s, 0 gaps) במקביל לחיפושים:

| מדד | idle | בזמן אינדוקס |
|---|---:|---:|
| חיפוש סדרתי p50 | 34 ms | 72 ms |
| חיפוש ×4 מקבילי p50 / throughput | 227 ms (×8) / 20.6 rps | 334 ms / 5.6 rps |
| Qdrant raw (keep-alive) p50 | 1.8 ms | 5.3 ms |
| `/health` p50 | ~12–30 ms | ~190 ms (p95 656 ms) |
| שגיאות | 0 | 0 |

**מסקנה:** חוצץ ה־DB זניח (Qdrant 2–5 ms, CPU container < 11%); ההאטה נובעת מהתחרות על GPU/CPU ו־GIL של SigLIP+YOLOX בתהליך אחד. **המיגרציה אינה פותרת את צוואר הבקבוק של תור ה־inference הסמנטי** ואינה נטענת ככזו.

## K. CPU / RAM / GPU / VRAM [נמדד]

| ריצה | משך | RAM מערכת מקס׳ | RAM פנוי מינ׳ | RSS בקאנד (תחילה/סוף/מקס׳) | VRAM מקס׳ | GPU ממוצע/מקס׳ |
|---|---:|---:|---:|---|---:|---|
| משולבת (CARS2 + semantic shared) | 371 s | **99.1%** | **149 MB** | 101 / 1266 / **2568 MB** | 2648 MB | 28% / 71% |
| חוקים+אירועים (כביש ראשי) | 74 s | 87.5% | 2003 MB | 662 / 800 / 891 MB | 2446 MB | 31% / 52% |

- Qdrant container: **~29–72 MiB** מתוך 1 GiB, CPU 0.1–11% (נמדד בריצות concurrency וחוקים; בריצה המשולבת הדגימה נכשלה טכנית — לא נטען).
- **אזהרה:** בריצה המשולבת המכונה כמעט נגמר לה ה־RAM (149 MB פנוי). הגורם: המכונה עמוסה (דפדפנים, Cursor, WSL, Dropbox) + שיא RSS של הבקאנד 2.5 GB בעת טעינת SigLIP/YOLOX. מעמד Qdrant בכך זניח; זו מגבלת סביבה קיימת, לא רגרסיית מיגרציה **[נמדד; הסיבה — הערכה]**.

## L. שימוש בדיסק של Server [נמדד, מדידה אדמיניסטרטיבית]

`scripts/qdrant_server_disk_usage.ps1` (`du` בתוך ה־container; ה־API אינו חושף גודל דיסק):

| מדד | ערך |
|---|---:|
| נתונים לוגיים (טלמטריה: וקטורים+payload) | **3.25 MiB** |
| דיסק מוקצה בפועל (`du -sk`) | **~24.4 MiB** (scene 3.5, object 20.3, mock 0.6) |
| גודל לכאורה (apparent, sparse/prealloc) | 525 MiB (מופיע גם ב־`docker system df`: 551 MB) |
| Local DB שלפני כן | 7.56 MiB |

הפער הלכאורי נובע מקבצי WAL/segment שמוקצים מראש (2×32 MiB WAL + mmap chunks לכל collection, גם ריק); **הוא אינו שימוש דיסק אמיתי**, אך נספר כך ב־VHDX/`docker system df`. ה־app מציג רק נתון לוגי עם תווית מקור, ולא מסיק גודל מתיקיית ה־Local.

**בדיקת reclamation על collection מבודד (eval, 20,000 וקטורי 768d, 58.6 MiB לוגי) [נמדד]:**

| שלב | מוקצה | סגמנטים |
|---|---:|---:|
| ריק | 0.4 MiB | 2 |
| אחרי הכנסה | 171.8 MiB | 3 |
| מחיקת 90% מהנקודות — מיידית ואחרי 15 שנ׳ | 171.8 MiB (**לא שוחרר**) | 3 |
| אחרי ~45 שנ׳ (optimizer ברקע) | **53.6 MiB** | 2 |
| מחיקת ה־collection | 0 (שוחרר במלואו) | — |

מסקנה: מחיקת נקודות משחררת מקום באיחור (דחיסה ברקע); מחיקת collection משחררת מיד. Retention אוטומטי נשאר **כבוי**.

## M. הפעלה מחדש והתאוששות מכשלים [אומת/נמדד]

| תרחיש | תוצאה |
|---|---|
| Server למטה בזמן ריצה | `/health` 200 (`reachable:false`), `/ready` 200 עם `checks.vector_db=false` (לא מוריד readiness), חיפוש 503 `vector_db_unavailable` + הודעה בעברית; rules/events/cameras/video-lab ממשיכים לעבוד; Local DB לא נגע (hash זהה) |
| זמני תגובה כש־Server למטה | status ~4 s, חיפוש ראשון עד ~14–20 s (כולל ניסיונות) ואז ~4 s, התחלת אינדוקס 2 s (נדחית 503) — מוגבל אך איטי |
| התאוששות | חיפוש מצליח מיד אחרי `docker start`, ללא restart לאפליקציה; healthy תוך ~5.6 s |
| `docker restart` באמצע אינדוקס | ה־job נכשל עם הודעה פעילה; נשמר חלקי (2/20); `reindex` השלים 7/97 |
| `docker kill` (SIGKILL) | אחרי עלייה: 61/989 לפני ואחרי — **ללא אובדן נתונים** (WAL) |
| אין כתיבה שקטה למסד אחר | **אומת** (אין תיקיית Local חדשה; hash של ה־Local ללא שינוי) |
| Qdrant למטה בהפעלת האפליקציה | האפליקציה עולה (נבדק בבדיקות `client` מול פורט סגור; יצירת ה־store לא מבצעת I/O). סימון jobs תקועים כ־failed בהפעלה — מומש ב־`main.py`, לא נבדק בנפרד |
| shared consumer כש־Server למטה | נספרים coverage gaps, לא קורס, מנסה init מחדש כל 10 שנ׳ |

## N. אימות Video Lab ו־Rules Engine [נמדד]

**ריצה משולבת (CARS2.mp4, simulation realtime, `enable_semantic_shared`, baseline):** 371 שנ׳ (≥5 דק׳), 11 לולאות, 6358 פריימים, `yolox_inferences = frames_decoded = 6358`, **duplicate YOLOX = 0**, detector_session אחד לכל ריצה, 246 embeddings סצנה נשמרו ב־Server, throughput ממוצע 19.6 fps, queue depth מקס׳ 0, אף פעם לא behind-realtime, 0 כשלי סשן, חיפושים: 172 / **0 שגיאות** (p50 121 ms, p95 3.2 s, מקס׳ 14.5 s — קור־סטארט של SigLIP בחיפוש הראשון), health: 181 / 0 שגיאות. **coverage gaps: 207 — כולם בלולאה הראשונה** (חימום מודל; הלולאות 2–11: 0). נמחק האינדקס הזמני של הנכס אחרי הריצה.

**מגבלה גלויה:** CARS2 החזיר **0 detections** (בכל 578 פריימים), ולכן בריצה זו לא נוצרו אירועי חוקים ולא אינדוקס אובייקטים. כדי לאמת חוקים/אירועים בוצעה ריצה נפרדת על "כביש ראשי" (ללא semantic): 3 לולאות × 462 פריימים, **10,330 detections ו־114 אירועים בכל לולאה (זהה — דטרמיניסטי)**, duplicate YOLOX 0, 0 שגיאות חיפוש/health (queue depth מקס׳ 96 ו־21/65 דגימות behind-realtime בזמן חיפושים מקבילים — עומס GPU קיים). האינדקס התפעולי של "כביש ראשי" נשאר ללא שינוי (19 סצנות). **נוצרו 342 אירועי סימולציה מתויגים ב־DB** (כמו בשלבים קודמים).

הערה קיימת מראש: בכל לולאה של ה־shared consumer ממשיכים להתווסף סצנות לאותו נכס (246 אחרי 11 לולאות) — אין מחיקה לפני כל סימולציה.

## O. תוצאות רגרסיה

| Suite | בסיס | תוצאה |
|---|---:|---|
| edge-api | 210 passed / 2 skipped | **244 passed / 7 skipped** (+34 חדשים; 5 ה־skip הנוספים = בדיקות Server אופציונליות) |
| vision | 33 | **31 passed** (+ 2 GPU = 33) |
| vision GPU hardware (`test_gpu_inference_hardware.py`) | 2 | **2 passed** |
| web (vitest) | 175 | **180 passed** (+5 חדשים) · `tsc --noEmit` נקי |
| Server integration (אופציונלי, `VL_TEST_QDRANT_URL=:6335`) | — | **5 passed** |

לא שונו בדיקות קיימות כדי לעבור. בדיקות היחידה אינן דורשות Docker. בדיקות Server דורשות `VL_TEST_QDRANT_URL` ומסרבות לרוץ מול :6333.

## P. קבצים שהשתנו / נוספו (Phase 3.1)

**Backend:** `core/config.py` · `domain/semantic/`: `vector_config.py`*, `vector_store.py`, `vector_migration.py`*, `vector_diagnostics.py`*, `storage_diagnostics.py`*, `shared_consumer.py`*, `indexer.py` · `api/semantic.py`, `api/health.py`, `api/dev_runtime.py`* · `main.py`
**Infra/scripts:** `infra/docker/docker-compose.qdrant.yml`*, `docker-compose.qdrant-eval.yml`* · `scripts/migrate_qdrant_local_to_server.py`*, `dev_qdrant_start.ps1`*, `dev_qdrant_stop.ps1`*, `dev_edge_start.ps1`*, `dev_edge_stop.ps1`*, `qdrant_server_disk_usage.ps1`*
**Frontend:** `lib/semantic-vector-db.ts`* (+test), `lib/types-semantic.ts`, `app/(shell)/dev/semantic-lab/page.tsx`
**Tests:** `tests/test_vector_db_phase31.py`* (34), `tests/test_vector_db_server_integration.py`* (5)
**נתונים:** `data/backups/qdrant-local-pre-p31`, `qdrant-local-migration-20261211-112932`, `data/migrations/*.json`, `data/semantic/vector_db_primary.json`
(* = חדש. שאר הקבצים ב־`git status` הם עבודת שלבים קודמים ואינם חלק מ־3.1.)

**תיקון סטטוס אינדקס (נדרש בסבב הסיום):** `resolve_index_status` ב־`indexer.py`; `/semantic/indexes` מחזיר כעת `index_status` ∈ `not_indexed | pending | indexing | completed | partial | failed | cancelled | stale`, עם `partial_reason` (`failed`/`cancelled`) ו־`last_job_error_he`. job שנכשל או בוטל **לא מוצג כ־completed**; וקטורים שנכתבו נשמרים (אין מחיקה) ומוצגים כ־`partial`; ללא וקטורים — `failed`/`cancelled`. המצב נגזר מה־job בזיכרון ומה־row הנשמר ב־SQLite (שורד restart). ה־UI מציג "חלקי (בוטל באמצע / נכשל באמצע)". נבדק ב־unit, ב־API (שורה נשמרת) ובמצב חי (cancel → `cancelled`; reindex → `completed 7/97`; delete → `not_indexed`).

## Q. הוראות הפעלה וכיבוי

```powershell
cd C:\VISIONLAYER\services\edge-api
.\scripts\dev_edge_start.ps1 -Web         # בודק Docker → מרים Qdrant → ממתין (מוגבל) → בקאנד :8024 → מציג גרסה/PID/מצב
.\scripts\dev_edge_stop.ps1               # כיבוי graceful (Ctrl+C) של בקאנד VisionLayer בלבד
.\scripts\dev_qdrant_stop.ps1             # עוצר את Qdrant (volume נשמר)
.\scripts\qdrant_server_disk_usage.ps1    # מדידת דיסק אדמיניסטרטיבית
```

- הסקריפטים לא עוצרים containers או תהליכי Python שאינם של VisionLayer, ולא יוצרים כפילויות; הפורט נשאר 8024; הפרונט (:3000) נשמר אם כבר רץ.
- **ללא Docker (Local מפורש):** `.\scripts\dev_edge_start.ps1 -VectorDb local [-LocalPath <dir>]`. שימו לב: אחרי מיגרציה, Local מכיל רק נתונים שלפני המעבר.
- בדיקות אופציונליות מול Server: `docker compose -f infra/docker/docker-compose.qdrant-eval.yml up -d` ואז `$env:VL_TEST_QDRANT_URL="http://127.0.0.1:6335"`.

## R. הוראות Rollback [אומת בתרגיל על עותק]

1. עצירת הבקאנד: `.\scripts\dev_edge_stop.ps1`.
2. ייצוא/השוואה והחזרת ה־primary ל־Local (לא מוחק דבר מה־Server):
   `.venv\Scripts\python.exe scripts\migrate_qdrant_local_to_server.py --rollback --compare-backup data\backups\qdrant-local-pre-p31`
   (נתונים שנכתבו ל־Server אחרי המיגרציה מיוצאים ל־JSONL; להחזרתם ל־Local הוסיפו `--apply-to-local`.)
3. הפעלה: `.\scripts\dev_edge_start.ps1 -VectorDb local`.
4. ה־volume של Server **נשמר**; אין לבצע `down -v`.

תרגיל בפועל: עותק של ה־backup הורץ במצב Local → 54/892, `local_unchanged_vs_backup=True`, "server-only points: 0", חיפושים זהים. נתונים שנכתבו ל־Server אחרי המעבר אינם נמחקים בשום שלב.

## S. מגבלות שנותרו (ידועות — לא טופלו, בכוונה)

1. **עברית "כביש ריק" [תועד, לא תוקן]:** `empty road` מחזיר 6 תוצאות ו־`כביש ריק` מחזיר 0 (10 נדחו). קיים זהה ב־Local וב־Server (לא קשור למיגרציה) — כנראה מיפוי/יחס ציוני טקסט עברי ב־SigLIP/ה־threshold של סצנות. לא הורחב scope החיפוש; לא שונו thresholds.
2. **טקסונומיית צבע [תועד, לא תוקן]:** צבעים שאינם נתמכים (למשל `pink`) אינם נדחים כצבע — `pink motorcycle` מחזיר 20 תוצאות מקובלות (לפי class בלבד). צבע נתמך נבדק ב־HSV (red/white/black וכו׳); צבע לא נתמך אינו מייצר דחייה.
3. **אינדוקס חלקי:** תוקן תצוגת הסטטוס (סעיף P). הוקטורים החלקיים נשמרים בכוונה; ניקוי = `reindex` או `delete`.
4. **צוואר בקבוק inference סמנטי:** קיים ואינו נפתר על ידי המיגרציה; coverage gaps מופיעים בחימום קר (207 בלולאה ראשונה).
5. **לחץ RAM במכונה:** 90–99% בשיא; ה־guard (93%) עלול לדחות אינדוקס. נדרש לסגור יישומים או לרוץ עם פחות עומס; לא שונו ה־thresholds.
6. **זמני תגובה כש־Qdrant למטה:** מוגבלים אך עד כ־4–20 s לקריאה (timeout חיבור של Docker Desktop); `/health` חוזר תוך ~1.5 s.
7. **דיסק:** גודל מוקצה אמיתי ~24 MiB אך גודל לכאורה גדול (~525 MiB) בגלל הקצאה מראש של Qdrant; ה־API אינו חושף גודל דיסק אמיתי.
8. **CARS2 ללא detections** בסימולציה (קיים מראש; לא נחקר כאן). תוצאת ה־rules נבדקה על "כביש ראשי".
9. **סימולציות מצטברות** ל־asset אחד מוסיפות סצנות כפולות (קיים מראש).
10. ה־Local DB המקורי והגיבויים נשמרים לשימוש rollback **עד שהמשתמש יאשר מחיקה במשימה נפרדת**. אחרי המעבר ה־Local אינו מתעדכן; החזרת נתונים מ־Server ל־Local דורש `--rollback --apply-to-local`.
11. Docker `stats` לא נדגם בריצה המשולבת עקב טעות ציטוט (נמדד בריצות אחרות).

## T. סטטוס קבלה — Phase 3.1

| קריטריון | סטטוס |
|---|---|
| Server נעוץ, localhost, volume ייעודי, healthcheck, restart, limits | ✔ אומת |
| מיגרציה מלאה בלי אי־התאמות, ללא re-embedding, אידמפוטנטית | ✔ אומת |
| איכות חיפוש זהה Local↔Server (EN+HE) | ✔ אומת |
| lifecycle: scene/object/hybrid/baseline/efficient/cancel/reindex/delete/sync | ✔ אומת |
| מקביליות (חיפוש+אינדוקס) ללא שגיאות; DB מול GPU הובחנו | ✔ נמדד |
| כשלים: down/restart/kill/הפסקת אינדוקס, התאוששות, ללא fallback | ✔ אומת |
| health/status/UI: mode, חיבור, collections, ספירות, מקור אחסון, שגיאה אחרונה | ✔ אומת |
| אחסון Server לא נמדד מ־Local; ללא ערכים מפוברקים | ✔ אומת |
| רגרסיה: edge-api / vision / GPU / web | ✔ 244 / 31+2 / 2 / 180 |
| ריצה משולבת ≥5 דק׳ ללא כפילות YOLOX וללא שגיאות | ✔ נמדד (עם הסתייגות RAM) |
| RAM guard מקורי הוחזר | ✔ אומת |
| סטטוס אינדקס חלקי/מבוטל/נכשל מתוקן | ✔ אומת |
| Server הופעל כ־primary קבוע רק אחרי קבלה | ✔ |
| ה־Local DB והגיבויים שלמים | ✔ אומת |
| eval container נעצר (נתונים נשמרו) | ✔ |

**מוכן (Accepted) — עם המגבלות בסעיף S.** לא בוצעו: RTSP, ONVIF, MediaMTX, DeepStream, מודלים חדשים, שירותי ענן, commit/reset/stash.

## U. מוכנות ל־Phase 3.2 (MediaMTX Virtual Camera Infrastructure)

- **מוכן מבחינת וקטורים:** Qdrant Server יציב, מקומי, עם התאוששות ומדידות; ה־pipeline המשותף (YOLOX+ByteTrack+Rules) לא שונה.
- **שיקולים לפני 3.2:** (1) תקציב RAM — נוסיף container נוסף (MediaMTX) על מכונה שכבר ב־90–99%; מומלץ לסגור יישומים/להעלות זיכרון; (2) תחרות GPU בין SigLIP ל־YOLOX תחת עומס זרמים חיים; (3) חיבור חדש ל־localhost ב־Windows/Docker Desktop עולה ~150 ms — יש להשתמש בחיבורי keep-alive גם בשכבות חדשות; (4) ההחלטה על retention אוטומטי נשארת פתוחה (כבוי).
- אין חסימה טכנית ממיגרציית ה־DB. Phase 3.2 **לא התחיל**.
