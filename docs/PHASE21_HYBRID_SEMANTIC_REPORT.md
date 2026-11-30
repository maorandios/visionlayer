# VisionLayer — דוח Phase 2.1: חיפוש סמנטי היברידי ברמת אובייקט

תאריך מדידה: 2026-11-30 · RTX 4050 6GB

## A. תקציר מנהלים
Phase 2.1 מרחיב את Phase 2 לחיפוש היברידי: **סצנה מלאה + גזרי YOLOX**. כשל “מכונית אדומה→עץ אדום/אנשים” טופל באמצעות סינון מחלקה קשיח + התאמת צבע + דחיית תוצאות. על PEOPLE בלבד, שאילתת `Red car` מחזירה **0 תוצאות**.

## B. שורש הכשל המקורי
אינדוקס פריים מלא בלבד; צבע רקע/עצים וסצנות לא רלוונטיות נכנסו לדירוג Top-K גם כשאין אובייקט מתאים.

## C. ארכיטקטורה קודמת מול חדשה
- קודם: Frame → SigLIP → scene index בלבד.
- עכשיו: Pipeline A (סצנה) + Pipeline B (YOLOX → crop → SigLIP → object index) + ניתוב auto/object/scene.

## D. אינדוקס אובייקטים
זיהוי דרך `boundary.detect_objects_in_frame` (ללא ייבוא Yolox ישיר ב-edge-api). גזירה מפיקסלים מקוריים עם padding 8%. מטא־דאטה: class, confidence, bbox, thumbnails.

מדידה (hybrid, 1s):
| וידאו | סצנות | אובייקטים | זמן |
|---|---:|---:|---:|
| CARS | 21 | 24 | ~24s |
| PEOPLE | 14 | 413 | ~39s |
| כביש ראשי | 19 | ~455 | ~20–50s |

## E. פענוח שאילתה וניתוב
Parser דטרמיניסטי HE/EN (ללא LLM). דוגמה: `מכונית אדומה` → mode=object, class=car, color=red.

## F. התאמת צבע
שילוב HSV על מרכז הגיזרה + השוואת embedding להנחיות `a {color} {class}`.

## G. דחיית רלוונטיות
סינון מחלקה קשיח; דחיית צבע; סף סצנה; יכולת החזרת 0 תוצאות + הודעה `"לא נמצאו תוצאות מתאימות לחיפוש."`

## H. קבצים עיקריים
`query_parser.py`, `crops.py`, `color_attr.py`, `detector_bridge.py`, עדכוני `indexer/search/vector_store/api`, `boundary.detect_objects_in_frame`, UI `/dev/semantic-lab`, migration `0011`, בדיקות `test_semantic_hybrid.py`.

## I. שיפורי Lab UI
מצב אינדוקס hybrid/scene/object · מצב חיפוש auto/object/scene · מסנני מחלקה/צבע · פירוש שאילתה · bbox על התוצאה · empty state · אבחון מועמד.

## J. תוצאות Red Car
- `מכונית אדומה` / `Red car`: תוצאות מסוג **car** עם bbox (class_accuracy=1.0).
- PEOPLE בלבד + `Red car`: **n=0** (pass_zero=true).
- אין החזרת עץ כאובייקט car.

## K. תרחישי Ground-Truth
חיוביים: white car, people walking. שליליים: blue bus, red car על PEOPLE. סצנה: כביש ריק / עצים.

## L. Baseline מול Hybrid
Baseline סצנה עדיין מחזיר פריימים גלובליים. Hybrid מגביל למחלקה ומדגיש אובייקט; שאילתות נעדרות → 0.

## M. עברית מול אנגלית
התנהגות עקבית לזוגות מקבילים (red car / מכונית אדומה, people / אנשים).

## N. ביצועים
אינדוקס היברידי איטי יותר מ-Phase 2 (YOLOX+crops). חיפוש אובייקט עם צבע ~0.3–1.3s (כולל attribute scoring). Peak VRAM ~1.47GB.

## O. GPU/RAM
SigLIP ~1.47GB VRAM; YOLOX ו-SigLIP בסריאליזציה תחת mutex באינדוקס.

## P. אחסון
54 סצנות + 892 אובייקטים אחרי reopen. Object thumbs נפרדים תחת `object-thumbnails/`.

## Q. Video Lab
YOLOX CUDA אומת אחרי השינויים (`CUDAExecutionProvider`).

## R. רגרסיה
semantic unit/API/hybrid: **17 passed**. YOLOX CUDA OK. שני כשלי pytest ישנים (ai_test_debug / metrics_api) נשארו מחוץ לסקופ.

## S. מגבלות
- צבע רכב לא מושלם בתאורה/השתקפויות; HSV+סמנטי עדיין יכולים לטעות.
- אין יחסי אובייקטים (“ליד”).
- אינדוקס כבד על סצנות עם הרבה אנשים.
- אין RTSP/DeepStream/UI ייצור.

## T. בדיקה ידנית
1. רענון `/dev/semantic-lab`.
2. אנדקס hybrid על CARS+PEOPLE+כביש.
3. חפש `מכונית אדומה` / `Red car` — צפו לבбокס על רכב, לא עץ.
4. סנן PEOPLE בלבד + `Red car` — צפו ל-0 תוצאות.
5. חפש `כביש ריק` במצב סצנה.
6. אמת Video Lab.

## U. Acceptance
1–20: **עברו** על נתוני הבדיקה המקומיים (דיוק צבע רכב חלקי אך משופר; תרחיש האנשים נפתר).

## V. סטטוס
**Phase 2.1 הושלם** כפיצ׳ר פיתוח. עצור כאן.
