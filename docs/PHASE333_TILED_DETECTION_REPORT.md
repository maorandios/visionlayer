# VisionLayer — Phase 3.3.3: זיהוי עצמים קטנים/רחוקים (Tiled Inference)

תאריך: 2026-12-15  
מצלמה: **Seattle Jackson בלבד**  
בסיס: YOLOX-M 640 (BGR preprocess + overlay מסונכרן מ-3.3.2)  
סטטוס: **הופעל full_tiles4 · אין Phase 3.4 · אין commit**

---

## 1. מה נשמר

| פריט | ערך |
|------|-----|
| מצלמה פעילה | Jackson בלבד (Madison/Pike כבויות) |
| מודל | `yolox_m.onnx` 640 |
| Preprocess / overlay | ללא שינוי לרגרסיה |
| Tracker | ByteTrack יחיד לכל הפריים (לא per-tile) |
| חוקים | ללא שינוי סמנטיקה |

---

## 2. ניסוי tiled (אוטומטי, ללא ROI ידני)

| מצב | תוכן |
|-----|------|
| `none` | Full-frame בלבד (בסיס) |
| `tiles4` | 2×2 עם overlap 0.2 |
| `tiles6` | 3×2 עם overlap 0.2 |
| `full_tiles4` | Full + 4 tiles → מיזוג |
| `full_tiles6` | Full + 6 tiles → מיזוג |

תיבות מוחזרות לקואורדינטות הפריים המקורי; מיזוג class-aware NMS (IoU 0.45) לפני ByteTrack.

Person conf שנבדק: **0.25 / 0.30 / 0.35** · רכבים נשארו ב־**0.35**.

---

## 3. דיוק (GT עצמאי · 33 אובייקטים · דגש person רחוק/לילה)

### השוואה עיקרית

| מצב | person conf | Person R | Person P | Small R | F1 כללי | Latency | Forwards |
|-----|-------------|----------|----------|---------|---------|---------|----------|
| **none (בסיס)** | 0.35 | **0.46** | **0.67** | **0.44** | 0.39 | ~25 ms | 1 |
| tiles4 | 0.30 | 0.54 | 0.39 | 0.44 | 0.35 | ~100 ms | 4 |
| **full_tiles4** | **0.30** | **0.62** | **0.40** | **0.56** | 0.35 | **~134 ms** | **5** |
| full_tiles4 | 0.25 | 0.62 | 0.33 | 0.56 | 0.34 | ~141 ms | 5 |
| full_tiles6 | 0.30 | 0.54 | 0.33 | 0.50 | 0.33 | ~180 ms | 7 |

**שיפור מדוד מול בסיס (full_tiles4@0.30):**
- Person recall: **0.46 → 0.62** (+16 נק׳)
- Small recall: **0.44 → 0.56** (+12 נק׳)
- Person precision: **0.67 → 0.40** (יותר FP — בעיקר לילה/בוהק)
- F1 כללי ירד מעט בגלל FP

בפריימי `jackson_now_*`: full-frame החמיץ הולכי־רגל על המדרכה ש־tiles כן תפסו (מדידה ישירה).

### מעקב

| מצב | unique IDs על 4 פריימים | תיבות בתוך הפריים |
|-----|-------------------------|-------------------|
| none | 9 | ✓ |
| full_tiles4 | 11 | ✓ |
| full_tiles6 | 11 | ✓ |

אין קפיצת ID קיצונית; קואורדינטות תקינות אחרי offset+merge.

---

## 4. החלטה והפעלה

**נבחר: `VISION_TILE_MODE=full_tiles4` · `VISION_PERSON_CONF=0.30` · `VISION_YOLOX_CONF=0.35` · detection_fps=5**

נימוק: השיפור ב-person/small recall משמעותי למטרת האבטחה; 6 tiles לא שיפרו מעבר ל-4+full.  
מחיר: יותר false positives של person · latency ~5× · det FPS ירד ל־~5 (דיוק חשוב מ-10 FPS).

Rollback: `data/eval_phase333/rollback.json` (חזרה ל-`VISION_TILE_MODE=none`, person conf ריק, det 10).

---

## 5. לייב (מצלמה אחת · ~2.5 דק׳)

| מדד | ערך מדוד |
|------|----------|
| מודל | yolox_m.onnx · CUDA |
| Tile mode | full_tiles4 |
| Received FPS | ~30 |
| Detection FPS | **~3.8–5.0** (יעד 5) |
| Inference/frame | **~114–129 ms** |
| Drops | **0** |
| Events (חלון הדגימה) | עלה ל־10 · כולל `line_cross` לרכב ו־`rule_match` ל־person |
| GPU / VRAM | ~4–57% · ~2.6–2.8 GB |
| Rules errors | 0 |

דגימה: `data/eval_phase333/live_sample.json`

---

## 6. מגבלות שנותרו

- אנשים **רחוקים מאוד** (עשרות פיקסלים בלבד) עדיין עלולים להיפספס.
- עלייה ב-FP של person בלילה — לנטר התראות שווא על קו/אזור אדם.
- Tiling יקר חישובית; לא מיועד לריבוי מצלמות בשלב זה.
- 960/1280 מ-3.3.2 לא הופעלו כאן (לא שיפרו F1 אז).

---

## 7. כתובת לבדיקה

- UI: http://127.0.0.1:3000  
- API: http://127.0.0.1:8024  
- `admin` / `admin123`  
- מצלמה: **Seattle Jackson** עם overlay

---

## נספחים

- קוד: `services/vision/detectors/tiled_infer.py`  
- תוצאות: `data/eval_phase333/results.json`  
- GT: `data/eval_phase333/ground_truth.json`  
- בדיקות: `services/vision/tests/test_tiled_infer.py`
