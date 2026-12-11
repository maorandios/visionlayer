# VisionLayer — Phase 2.4: אימות סופי, ייצוב Runtime וצינור משותף אמיתי

תאריך: 2026-12-01 · חומרה: i7-13620H · RTX 4050 6GB · 16GB RAM · Windows x64  
אילוצים שנשמרו: ללא RTSP/ONVIF/MediaMTX/DeepStream, ללא מחיקת אינדקס תפעולי, ללא קומיט.

מקרא: **[נמדד]** · **[מאומת בקוד/בדיקות]** · **[סימולציה]** · **[חסום]** · **[תאורטי]**

---

## A. תקציר מנהלים

Phase 2.4 סגר את הפערים הקריטיים מ־2.3: ייצוב runtime על פורט **8024** עם `build_id`/`pid`, צינור משותף אמיתי (פענוח+YOLOX פעם אחת → חוקים + צרכן סמנטי), מדידת reindex מבודד baseline מול efficient, ופרופילינג צבע על מימוש מעודכן.

**חיפוש צבע חם:** p50 ≈ **10–14ms** (in-process) / ≈ **5ms** (HTTP על שרת מאומת) — **מתחת ליעד 300ms** **[נמדד]**.  
**כפילויות YOLOX בצינור משותף:** **0** ב־rules-only וב־combined, וגם ב־15 דקות סימולציה **[נמדד]**.  
**Efficient מול baseline (נכס מכוניות בלבד):** 43 → 28 וקטורים (**−35%**) — מתחת ליעד 50%, ללא רגרסיית person **[נמדד]**.  
**Qdrant Server:** Compose מוכן ומסומן בגרסה; **לא הורד דימוי** — ממתין לאישור. ההחלטה נשארת **Local כברירת מחדל** עד למדידה.

**מוכנות ל־MediaMTX:** **לא מוכן**. חסרים: מדידת Server, עומס משולב מלא (חוקים+SigLIP) ≥15דק׳ תחת לחץ RAM, והוכחת איכות צבע (0 תוצאות מאושרות ל־red/white בקורפוס הקצר).

---

## B. תוצאות ייצוב Runtime

| פריט | תוצאה |
|---|---|
| סקריפטים | `services/edge-api/scripts/dev_edge_start.ps1` / `dev_edge_stop.ps1` |
| פורט סמכותי | **8024** (ממשיך לעקוף sockets יתומים על :8000) |
| התחלה/עצירה חוזרת | הצליחה פעמיים ברצף; אחרי stop אין מאזין על 8024 **[נמדד]** |
| זהות תהליך | `/health` ו־`/api/v1/dev/runtime` מחזירים `version=0.2.4`, `build_id`, `pid` |
| ניקוי | נסגרו יתומי `multiprocessing.spawn` עם הורה מת מ־:8000 (שחררו ~1.7GB VRAM) |
| כיבוי חינני | lifespan מבטל jobs, `reset_tracker/detector/embeddings/vector_store` |
| Sockets יתומים :8000 | PIDs 29964/44568/51888 **לא קיימים** אך LISTENING נשאר — דורש reboot OS **[חסום חלקית]** |

---

## C. Qdrant Local מול Server

| מצב | סטטוס |
|---|---|
| Local (קיים) | בשימוש; נעילת תיקייה בלעדית; reclaim חלש (מ־2.3) |
| Server | `infra/docker/docker-compose.qdrant.yml` — `qdrant/qdrant:v1.13.2`, bind `127.0.0.1:6333`, volume מבודד, mem 1g |
| הורדת דימוי | **לא בוצעה** — ממתין לאישור מפורש |
| Abstraction | `VL_QDRANT_URL` → מצב `server` ב־`SemanticVectorStore`; ברירת מחדל Local |
| המלצה | **להישאר ב־Local לפיתוח** עד להשלמת מדידת Server מבודדת. לקראת לינוקס/ריבוי תהליכים — Server צפוי עדיף **[תאורטי]** |

---

## D. Baseline מול Efficient — תוצאות reindex אמיתי

אינדקסים מבודדים תחת `data/audit-phase24/semantic-bench/{baseline,efficient}` — **ללא מגע באינדקס התפעולי**.

### נכס מכוניות (`vlab_95cd69b5750b`) — השוואה הוגנת **[נמדד]**

| מדד | baseline | efficient | Δ |
|---|---:|---:|---:|
| סצנות | 21 | 13 | −38% |
| אובייקטים | 22 | 15 | −32% |
| סה״כ | 43 | 28 | **−35%** |
| סטטוס job | completed | completed | |

יעד ≥50% פחות וקטורים מיותרים: **לא הושג** על קורפוס קצר זה (−35%).

### נכס אנשים (`vlab_3a278782bcc3`) — אסימטרי בגלל RAM

| | baseline | efficient |
|---|---|---|
| סטטוס | **failed** באמצע (RAM פנוי 690MB) אחרי 3 סצנות / 85 אובייקטים | **completed** 14 סצנות / 182 אובייקטים |

לא להסיק חיסכון דיסק גלובלי מסיכום התיקיות (efficient כולל אנשים מלא; baseline חלקי).

מקור: `data/audit-phase24/phase24_bench.json`.

---

## E. חיסכון באחסון

**[נמדד על תיקיות מבודדות — לא תפעולי]**

| | baseline (חלקי אנשים) | efficient (מלא) |
|---|---:|---:|
| Qdrant | 1.11 MB | 1.88 MB |
| Thumbnails | 0.80 MB | 0.95 MB |
| סה״כ דיסק אינדקס | 1.91 MB | 2.83 MB |

**Cars-only (וקטורים):** −35%. חיסכון דיסק גולמי בין התיקיות **אינו בר־השוואה** בגלל כישלון baseline על PEOPLE.

תפעולי קודם (2.2/2.3): ~946 וקטורים / ~10.83 MiB כולל thumbs — **לא שונה** בשלב זה.

---

## F. השוואת דיוק חיפוש

| שאילתה | baseline | efficient | הערות |
|---|---|---|---|
| person / אנשים | P@1=1, P@5=1, MRR=1 | זהה | **[נמדד]** |
| red car / רכב אדום | 0 hits; rejected≈19/22 | 0 hits; rejected≈12/15 | דחייה עקבית; אין קבלת צבע |
| white car | 0 hits; rejected=19 | 0 hits; rejected=12 | כנ״ל |
| blue bus | 0 / rejected=0 | 0 / rejected=0 | יעד נעדר תקין |

**מסקנה:** אין רגרסיית person. איכות שליפת צבע לרכב **לא מאושרת** על הקורפוס הקצר (0 מאושרים בשתי המדיניות). **`DEFAULT_INDEX_POLICY` הוחזר ל־`baseline`** עד הוכחת איכות efficient מלאה.

---

## G. Latency חיפוש צבע

### In-process על אינדקס efficient מבודד **[נמדד]**

| שאילתה | cold | warm p50 | warm p95 | warm max |
|---|---:|---:|---:|---:|
| red car | 4065ms | 10.3ms | 11.1ms | 26.9ms |
| רכב אדום | 36.9ms | 10.3ms | 12.9ms | 16.0ms |

### HTTP על שרת סמכותי :8024 + `build_id=phase24-20261201-131558` **[נמדד]**

| | cold | warm p50 | warm max |
|---|---:|---:|---:|
| red car | 112ms | 5.3ms | 7ms |

**יעד &lt;300ms warm: הושג.** צוואר בקבוק שנותר ל־cold ראשון: טעינת SigLIP (~4s in-process).

מטמון prompts: פעיל (18 ערכים אחרי סבב השאילתות).

---

## H. ארכיטקטורת עיבוד משותף

```
Frame Source
 → Shared Video Decoder
 → Shared YOLOX Inference
 → Video-Local ByteTrack
 → FrameAnalysisPacket / on_frame_analysis
 → Rules Consumer (on_detection)
 → SharedSemanticConsumer (תור חסום 32, ללא חסימת חוקים)
```

- Video Lab: Checkbox «אינדוקס סמנטי משותף» + מדיניות baseline/efficient.
- API: `enable_semantic_shared`, `semantic_index_policy`.
- צרכן סמנטי **לא** פותח YOLOX מחדש על אותו מקור פעיל.
- אינדוקס עצמאי נשאר זמין דרך indexer הקיים.

---

## I. הפחתת כפילויות Inference **[נמדד]**

אותו MP4 (`vlab_95cd69b5750b`), stride=3:

| מצב | frames_decoded | yolox_inferences | duplicate_yolox | callbacks סמנטיים |
|---|---:|---:|---:|---:|
| Rules only | 615 | 205 | 0 | 0 |
| Combined shared | 615 | 205 | **0** | 205 |

שיתוף session בלבד אינו מספיק — כאן מוכח גם **אותו מספר YOLOX** עם callback סמנטי.

---

## J. ביצועי חוקים בזמן עיבוד סמנטי

- תור סמנטי חסום; `submit_frame` מחזיר False בלי לחסום → `coverage_gaps++` **[בדיקה]**.
- עדיפות מוגדרת ב־`resource_guards`: rules → search → indexing.
- סימולציית 15דק׳ מדדה decode/YOLOX משותף ללא מנוע חוקים חי + SigLIP במקביל (מגבלת RAM).  
  **לא נמדדו** missed rule events תחת SigLIP כבד במשך 15דק׳ — **[חלקי]**.

---

## K. מדידות RAM ו־VRAM

| שלב | RAM | VRAM |
|---|---|---|
| לפני ניקוי יתום VL | ~0.76GB פנוי; GPU ~3000MiB | |
| אחרי הריגת spawn יתום | ~1.4–3.3GB פנוי; GPU ~1200MiB | |
| Sustained 5דק׳ (תהליך) | 35 → 125 MB RSS | 1276 → 1198 MiB |
| Sustained 15דק׳ (תהליך) | 35 → 114 MB RSS | 1264 → 1172 MiB |
| Reindex עם 2 jobs במקביל | נכשל ב־94% RAM | — |
| Reindex סדרתי | cars הושלם; people baseline נכשל ב־690MB פנוי | |

אין טענת preemption GPU — לא נתמך בזמן הריצה.

---

## L. תוצאות פעולה מתמשכת

תווית: **סימולציה** — לולאה על אותו MP4 מורשה.

| משך | לולאות | decode | YOLOX | duplicates | שגיאות | הערות |
|---|---:|---:|---:|---:|---:|---|
| 5 דק׳ | 210 | 129,150 | 43,050 | 0 | 0 | `sustained_5min.json` |
| 15 דק׳ | 620 | 381,300 | 127,100 | 0 | 0 | `sustained_15min.json` |

יציבות נמדדה ל־**15 דקות** לצינור משותף decode/detect.  
**לא נמדד** 30 דק׳ ולא עומס SigLIP+חוקים מלא במשך 15דק׳ (חוסם: 16GB RAM + אפליקציות רקע).

---

## M. תוצאות רגרסיה

| Suite | תוצאה |
|---|---|
| edge-api | **210 passed**, 2 skipped |
| vision (לא hardware) | **33 passed** |
| vision hardware (`test_gpu_inference_hardware.py`) | **2 passed** |
| web | **175 passed** |
| phase23 focused | 9 passed (בתוך edge-api) |
| phase24 focused | 4 passed |

לא התעלמנו מכשלים: vision suite הכללי עם `-m hardware` החזיר deselected (אין marker רשום) — הורץ הקובץ במפורש.

---

## N. קבצים שהשתנו (עיקריים)

**חדשים:**  
`runtime_identity.py`, `api/dev_runtime.py`, `shared_consumer.py`, `pipeline/shared_frame.py`, `scripts/dev_edge_*.ps1`, `infra/docker/docker-compose.qdrant.yml`, `tests/test_semantic_phase24.py`, `data/audit-phase24/*`, דוח זה.

**עודכנו:**  
`simulation.py`, `video_lab.py` (API+UI), `video_analyzer.py`, `boundary.py`, `lab_api.py`, `vector_store.py` (`VL_QDRANT_URL`), `resource_guards.py`, `main.py` lifespan, `health.py`, `config.py` (0.2.4 + qdrant_url), ועוד מקבצי 2.3.

---

## O. חוסמים שנותרו

1. **אישור להורדת** `qdrant/qdrant:v1.13.2` לפני מדידת Server.  
2. Sockets יתומים על `:8000` עד reboot.  
3. לחץ **16GB RAM** — מונע reindex מקבילי ועומס SigLIP+חוקים ארוך.  
4. איכות שליפת **צבע רכב** — 0 מאושרים בקורפוס הקצר; דרוש קורפוס עם GT צבע ברור.  
5. Efficient: −35% בלבד על מכוניות; לא לאמץ כברירת מחדל תפעולית עדיין.  
6. מדידת missed-events תחת SigLIP חי במשך ≥15דק׳ — טרם בוצעה.

---

## P. תחזיות אחסון מעודכנות

### בסיס נמדד (cars efficient) **[נמדד]**
28 וקטורים / ~20.5 שנ׳ וידאו ≈ **1.37 וקטורים/שנייה פעילות** בקליפ צפוף־בינוני קצר.

### אקסטרפולציה זהירה **[תאורטי]** — לא להכליל קליפ קצר ל־24 שעות מצלמה

הנחות medium: 0.3× צפיפות הקליפ לאורך היממה; raw 768-d float32; overhead Qdrant ≈2.7× (מ־2.2); thumbs ≈0.8× גודל Qdrant.

| מקורות | 7 ימים | 14 ימים | 30 ימים |
|---|---:|---:|---:|
| 1 | ~0.4 GB | ~0.8 GB | ~1.7 GB |
| 4 | ~1.6 GB | ~3.2 GB | ~6.8 GB |
| 8 | ~3.2 GB | ~6.4 GB | ~14 GB |
| 16 | ~6.4 GB | ~13 GB | ~27 GB |
| 40 | ~16 GB | ~32 GB | ~68 GB |

Low ≈ 0.4× medium; High ≈ 2.5× medium.  
לא כולל הקלטות וידאו מלאות / event media.  
תפעולי נוכחי נמדד נפרד (~10.8 MiB ל־3 נכסים קצרים).

---

## Q. החלטת מוכנות לאינטגרציית MediaMTX

**לא מוכן ל־Phase 3 / MediaMTX.**

נימוק קצר: runtime יציב מספיק לפיתוח על 8024; צינור משותף וה־latency צבע הוכחו; אך החלטת Qdrant Server חסרה מדידה, איכות צבע/efficient לא סגורות לאימוץ תפעולי, ועומס משולב מלא ארוך חסום ב־RAM.

**פעולה הבאה:** (1) אישור משיכת דימוי Qdrant Server → מדידה מבודדת; (2) reboot לניקוי :8000; (3) קורפוס GT צבע + השלמת PEOPLE baseline; (4) סימולציית Video Lab משולבת עם SigLIP תחת ניטור RAM ל־15דק׳.

---

*סוף דוח Phase 2.4 — עצירה לפני Phase 3.*
