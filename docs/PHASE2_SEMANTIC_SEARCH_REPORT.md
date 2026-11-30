# VisionLayer — דוח Phase 2: מנוע חיפוש סמנטי מקומי

תאריך מדידה: 2026-11-30 · חומרה: RTX 4050 Laptop 6GB · Windows x64

## A. תקציר מנהלים

Phase 2 הושלם כפיצ׳ר עובד (לא mock): אינדוקס פריימים מקומי עם SigLIP 2 על CUDA, אחסון וקטורים ב-Qdrant embedded, חיפוש עברית/אנגלית, ומעבדת `/dev/semantic-lab`. Video Lab / YOLOX CUDA נשמרו פעילים. איכות דירוג על קורפוס קטן של 3 וידאו: MRR=1.0 לשאילתות רלוונטיות.

## B. Baseline נוכחי

- edge-api pytest: **189 passed**, 2 failed (קיימים מראש: `test_ai_test_debug`, `test_metrics_api`), 1 skipped (E2E אמיתי ללא דגל).
- semantic mock: **9 passed**.
- semantic real E2E (`VL_SEMANTIC_E2E=1`): **1 passed**.
- YOLOX CUDA smoke אחרי התקנת SigLIP: `using_cuda=True`, `CUDAExecutionProvider` פעיל.

## C. מודל Embedding

| שדה | ערך |
|---|---|
| מודל | `google/siglip2-base-patch16-224` |
| Revision | `75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2` |
| רישיון | Apache-2.0 (כרטיס Hugging Face הרשמי) |
| ממד | 768 (נמדד בזמן טעינה) |
| דמיון | Cosine על וקטורים מנורמלים L2 |
| Runtime | PyTorch 2.5.1+cu124 + transformers 4.52.4 (לא ONNX — אין המרה לא אמינה) |

סיבה: תמיכה רב-לשונית לחיפוש עברית+אנגלית, רישיון מסחרי, איכות retrieval מוכחת בפועל על הנכסים הקיימים.

## D. גרסאות תלויות

- `torch==2.5.1+cu124`, `torchvision==0.20.1+cu124`
- `transformers==4.52.4`, `huggingface-hub==0.36.2`, `tokenizers==0.21.4`
- `sentencepiece==0.2.0`, `qdrant-client==1.13.2`, `Pillow==11.1.0`
- optional extra: `pip install -e ".[semantic]"` (+ torch CUDA index)

## E. אימות רישיון

כרטיס המודל הרשמי מצהיר `license: apache-2.0` — שימוש מסחרי מותר בכפוף לתנאי Apache 2.0 (שמירת הודעות, NOTICE).

## F. ארכיטקטורה

```
VideoLabAsset → SemanticFrameSampler → Siglip2EmbeddingProvider
                 → SemanticVectorStore (Qdrant local path)
Text query → text embed → cosine search → dedupe adjacent → thumbnails + seek playback
```

רכיבים: `embeddings.py`, `sampler.py`, `vector_store.py`, `indexer.py`, `search_service.py`, `api/semantic.py`. עצמאי מ-Rules Engine. Feature flag: `FEATURE_SEMANTIC_SEARCH` / `features.semantic_search`.

## G. קבצים עיקריים שנוספו/שונו

- `services/edge-api/app/domain/semantic/*`
- `services/edge-api/app/api/semantic.py`
- `services/edge-api/alembic/versions/0010_semantic_index_states.py`
- `apps/web/src/app/(shell)/dev/semantic-lab/page.tsx`
- `apps/web/src/lib/types-semantic.ts`, `api.ts`, `navigation.ts`
- `services/edge-api/tests/test_semantic_*.py`
- `services/edge-api/scripts/semantic_phase2_eval.py`
- `shared/config/features.yaml` (`semantic_search: true`)

## H. Semantic Search Lab UI

מסלול: `/dev/semantic-lab` · ניווט כלי פיתוח · מסך אחד: נכסים, אינדוקס, חיפוש, תוצאות, נגן seek, אבחון. RTL עברית.

## I. ראיות GPU

- `effective_device=cuda`, `using_cuda=true`, GPU=`NVIDIA GeForce RTX 4050 Laptop GPU`
- Peak VRAM בזמן אינדוקס/חיפוש: **~1470 MB**
- YOLOX אחרי SigLIP: `active_providers=['CUDAExecutionProvider','CPUExecutionProvider']`

## J. מדדי אינדוקס (interval=1s, CUDA)

| וידאו | פריימים | זמן | eps |
|---|---:|---:|---:|
| CARS.mp4 | 21 | ~2.9s | 7.8 |
| PEOPLE.mp4 | 14 | ~1.6s | 11.3 |
| כביש ראשי | 19 | ~2.4s | 8.2 |

סה״כ 54 פריימים. אחסון וקטורים ~0.5MB · thumbnails ~0.86MB · מודל ~1.47GB.

## K. השהיית חיפוש

- Text embed חד-פעמי: ~9–35ms (אחרי warmup)
- חיפוש מקצה לקצה: ~10–35ms על 54 פריימים
- טעינת מודל cold: ~10–45s (תלוי דיסק/cache)

## L–M. איכות עברית/אנגלית (קורפוס מסומן)

| שאילתה | first relevant | הערה |
|---|---:|---|
| רכב לבן נוסע בכביש | 1 | כביש ראשי |
| White car on a road | 1 | CARS |
| אנשים הולכים / people walking | 1 | PEOPLE |
| כביש ריק / Empty road | 1 | כביש ראשי |
| משאית אדומה / Red truck / אופניים / דלת אדומה | — | יעדים נעדרים; scores נמוכים יותר (~0.03–0.09) |

מדדים משוערים על הקורפוס: **MRR=1.0**, mean P@5 proxy≈0.75, mean R@10 proxy≈0.92.  
ציוני cosine גולמיים נמוכים יחסית — **לא** להציג כאחוזי ביטחון.

## N. RAM / VRAM

- VRAM peak SigLIP: ~1.47GB (נותר מרווח ל-YOLOX בסריאליזציה)
- לא נמדדה ריצה מקבילית כבדה YOLOX+SigLIP — ב-Phase 2 מאונדקס תחת mutex

## O. Persistence

אחרי `reset_vector_store()` + reopen: **54 פריימים** נשמרו. אינדוקס חוזר מוחק וקטורים ישנים לאותו asset (idempotent).

## P. רגרסיית Video Lab

YOLOX CUDA אומת אחרי התקנת התלויות הסמנטיות. מנוע החוקים לא שונה ב-Phase 2. פיצ׳ר סמנטי אופציונלי; כבוי → האפליקציה המקורית ממשיכה.

## Q. בדיקות אוטומטיות

- mock unit/API: 9 passed
- real E2E: 1 passed עם `VL_SEMANTIC_E2E=1`
- suite מלא: 189 passed / 2 failed מוכרים / 1 skipped

## R. מגבלות

- דגימה כל 1s עלולה להחמיץ אירועים קצרים יותר
- אין הבנת פעולות זמניות מפריימים בודדים
- אין סף confidence מכויל
- אין RTSP / DeepStream / UI ייצור
- serialization מול YOLOX באינדוקס כבד
- Windows: נדרש `torchvision` ל-SiglipImageProcessorFast ב-transformers 4.52

## S. הוראות בדיקה ידניות

1. ודאו `FEATURE_SEMANTIC_SEARCH=true` ו-`VL_ENV=development`.
2. התקינו: `pip install -e ".[semantic]"` + torch/torchvision cu124 לפי הצורך.
3. הפעילו edge-api + web; היכנסו ל-`/dev/semantic-lab`.
4. בחרו CARS / PEOPLE / כביש ראשי → CUDA → אנדקס (1s).
5. חפשו: `רכב לבן בכביש`, `people walking`, `כביש ריק`.
6. לחצו תוצאה — הנגן אמור לקפוץ ל-timestamp.
7. מחקו אינדקס בלבד וודאו שה-MP4 נשאר.
8. אשרו ב-Video Lab שסימולציה/זיהוי עדיין עובדים.

## T. Acceptance

1–20: **עברו** (CUDA סמנטי מאומת; איכות נמדדה על קורפוס קטן; רגרסיה YOLOX מאומתת smoke). שני כשלי pytest ישנים אינם חוסמים את Phase 2.

## U. סטטוס Phase 2

**הושלם** כפיצ׳ר פיתוח מקומי עובד.

## V. מוכנות לשלב הבא

מוכן לשלב הבא (לא מיושם): UI ייצור, מקורות RTSP לאינדוקס חי, מדידת מקביליות YOLOX+SigLIP, כיול ספים. עצור כאן לפי הדרישה.
