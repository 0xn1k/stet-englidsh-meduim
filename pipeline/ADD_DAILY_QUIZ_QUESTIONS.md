# Adding daily quiz questions — the full loop from CSV to manifest.json

Three steps, every time: **edit the CSV → run the publishing script → push `content-feed/`**.
Nothing reaches `manifest.json` or the app until all three are done.

## 1. Edit `master-data/daily_quiz.csv`

Add one row per question. Columns, in order:

```
quiz_id,date,title,exam_tags,subject_id,duration_minutes,sequence,question_id,question,option_a,option_b,option_c,option_d,answer,explanation,status
```

| Column | Example | Rule |
|---|---|---|
| `quiz_id` | `DAILY_2026_12_02` | same value for all 20 rows of that date |
| `date` | `2026-12-02` | `YYYY-MM-DD`, one quiz per date |
| `title` | `Daily Teaching Exam Quiz` | shown in the app header |
| `exam_tags` | `CTET` | which exam |
| `subject_id` | `CDP` | subject bucket for that question |
| `duration_minutes` | `10` | quiz timer, same for all 20 rows of that date |
| `sequence` | `1`–`20` | question order within the day — must cover 1–20 exactly once |
| `question_id` | `DAILY_2026_12_02_Q01` | **unique across the entire file**, not just that date |
| `question` | the question text | required, non-empty |
| `option_a`…`option_d` | the 4 choices | all 4 required, non-empty |
| `answer` | `A`/`B`/`C`/`D` | must point at a non-empty option |
| `explanation` | shown after answering | required, non-empty |
| `status` | `PUBLISHED` | anything else is skipped — not an error, just excluded |

### Worked example — one full row
```
DAILY_2026_11_29,2026-11-29,Daily Teaching Exam Quiz,CTET,CDP,10,11,DAILY_2026_11_29_Q11,Who developed the theory of Zone of Proximal Development (ZPD)?,Jean Piaget,Lev Vygotsky,B.F. Skinner,Erik Erikson,B,Vygotsky proposed ZPD — the gap between what a child can do alone vs. with guidance.,PUBLISHED
```

**A date only publishes once it has exactly 20 `PUBLISHED` rows.** 19 or 21 both fail validation —
see §3.

## 2. Run the publishing script

```bash
cd "/Users/nishant/Documents/CTET MCQ PYQ Exam App Offline"
python3 tools/publish/publish_daily_quiz.py
```

This reads every date in the CSV, validates each one independently, and writes into
`content-feed/`:
- `daily/<date>.json` — one file per date that passed validation
- `weekly/<week>.json` — the ISO week that date falls in, referencing the daily files (not
  duplicating question content), with `complete: true` once all 7 days of that week exist
- `manifest.json` — every daily/weekly file plus a content-hash `version`, rebuilt from scratch
  every run

A date that fails validation is **skipped and reported** — it does not touch `manifest.json`, and
every other valid date still publishes. The script exits non-zero if anything failed, so you'll
see it immediately in the terminal output, e.g.:
```
✗ 2026-11-29: SKIPPED — expected exactly 20 published questions, found 10
```

## 3. Push `content-feed/` so the live manifest.json updates

```bash
cd content-feed
git add .
git commit -m "Publish 2026-12-02"
git push
```

GitHub Pages picks it up within about a minute. Check it went live:
```
https://0xn1k.github.io/stet-englidsh-meduim/manifest.json
```

## Troubleshooting

| Script says | Fix |
|---|---|
| `expected exactly 20 published questions, found N` | add/remove rows for that date until there are exactly 20 with `status=PUBLISHED` |
| `duplicate question_id X` | that ID is reused somewhere else in the file — rename one of them |
| `X: answer "Y" is not A-D` | fix the `answer` column — must be a single letter A, B, C or D |
| `X: one or more options are empty` | fill in all 4 options for that row |
| `X: missing explanation` | the `explanation` column is required for every question |

Nothing is ever published half-validated — if a date has a problem, that date's file simply isn't
written and the old (or no) version stays live until it's fixed and republished.
