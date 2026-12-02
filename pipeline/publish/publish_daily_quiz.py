#!/usr/bin/env python3
"""
pipeline/daily_quiz.csv  ->  <repo root>/{daily/<date>.json, weekly/<week>.json, manifest.json}

Copy of tools/publish/publish_daily_quiz.py adapted to live inside the content repo itself
(stet-englidsh-meduim), so the scheduled cloud agent needs only this one repo. Run from anywhere:

    python3 pipeline/publish/publish_daily_quiz.py                  # every PUBLISHED date in the CSV
    python3 pipeline/publish/publish_daily_quiz.py --date 2026-12-01

Output layout matches docs/DAILY_QUIZ_HOSTING.md — the content-feed/ folder is what gets pushed
to the dedicated GitHub-Pages content repo (git add/commit/push from there, not done by this script).

Validation per date (docs/DAILY_QUIZ_HOSTING.md §6): exactly QUIZ_SIZE questions, unique
question_id, non-empty question/options, answer matches a non-empty option, explanation present,
status == PUBLISHED. A date that fails validation is skipped (not written, left out of the
manifest) and reported; the run still publishes every date that does pass, but exits non-zero if
any date failed, so an automated caller can flag it.
"""
import argparse, csv, hashlib, json, os, sys
from collections import defaultdict
from datetime import date as date_cls, datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))   # repo root (pipeline/publish/ -> ../..)
SRC_CSV = os.path.join(ROOT, 'pipeline', 'daily_quiz.csv')
QUIZ_SIZE = 20
LETTERS = ['A', 'B', 'C', 'D']


def load_rows(path):
    with open(path, encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def iso_week(d: date_cls) -> str:
    y, w, _ = d.isocalendar()
    return f'{y}-W{w:02d}'


def week_dates(week: str) -> list[str]:
    y, w = week.split('-W')
    return [date_cls.fromisocalendar(int(y), int(w), i).isoformat() for i in range(1, 8)]


def validate_date(d, rows):
    """Returns (ok, questions, errors) for one date's rows."""
    errors = []
    rows = [r for r in rows if (r.get('status') or 'PUBLISHED').upper() == 'PUBLISHED']
    if len(rows) != QUIZ_SIZE:
        errors.append(f'expected exactly {QUIZ_SIZE} published questions, found {len(rows)}')
    seen_ids = set()
    questions = []
    for r in rows:
        qid = (r.get('question_id') or '').strip()
        if not qid:
            errors.append('a row is missing question_id'); continue
        if qid in seen_ids:
            errors.append(f'duplicate question_id {qid}'); continue
        seen_ids.add(qid)
        opts = [(r.get(f'option_{c}') or '').strip() for c in ('a', 'b', 'c', 'd')]
        if not (r.get('question') or '').strip():
            errors.append(f'{qid}: empty question text')
        if any(not o for o in opts):
            errors.append(f'{qid}: one or more options are empty')
        ans = (r.get('answer') or '').strip().upper()
        if ans not in LETTERS:
            errors.append(f'{qid}: answer "{ans}" is not A-D'); continue
        ai = LETTERS.index(ans)
        if not opts[ai]:
            errors.append(f'{qid}: answer {ans} points to an empty option')
        if not (r.get('explanation') or '').strip():
            errors.append(f'{qid}: missing explanation')
        questions.append({
            'question_id': qid, 'question': r.get('question') or '',
            'options': opts, 'answer': ans, 'explanation': r.get('explanation') or '',
            'seq': int(r.get('sequence') or 0),
        })
    questions.sort(key=lambda q: q['seq'])
    for q in questions:
        del q['seq']
    return (not errors), questions, errors


def content_version(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()[:12]


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write('\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--date', help='publish only this date (YYYY-MM-DD); default is every date in the CSV')
    ap.add_argument('--out', default=ROOT)
    ap.add_argument('--csv', default=SRC_CSV)
    a = ap.parse_args()

    rows = load_rows(a.csv)
    by_date = defaultdict(list)
    for r in rows:
        by_date[r['date']].append(r)
    dates = sorted([a.date] if a.date else by_date.keys())

    had_error = False
    published_dates = []
    for d in dates:
        group = by_date.get(d, [])
        ok, questions, errors = validate_date(d, group)
        if not ok:
            had_error = True
            print(f'✗ {d}: SKIPPED — ' + '; '.join(errors))
            continue
        sample = group[0]
        quiz = {
            'quiz_id': sample.get('quiz_id') or f'DAILY_{d}', 'date': d,
            'title': sample.get('title') or 'Daily Quiz', 'subject_id': sample.get('subject_id') or '',
            'duration_minutes': int(sample.get('duration_minutes') or 10), 'questions': questions,
        }
        write_json(os.path.join(a.out, 'daily', f'{d}.json'), quiz)
        published_dates.append(d)
        print(f'✓ {d}: {len(questions)} questions published')

    # ---- weekly files: reference the daily files, never duplicate question content
    weeks = defaultdict(list)
    for d in published_dates:
        weeks[iso_week(date_cls.fromisoformat(d))].append(d)
    weekly_entries = []
    for week, have in sorted(weeks.items()):
        all_seven = week_dates(week)
        weekly = {
            'week': week, 'complete': sorted(have) == all_seven,
            'days': [{'date': d, 'file': f'daily/{d}.json'} for d in sorted(have)],
            'question_count': len(have) * QUIZ_SIZE,
        }
        write_json(os.path.join(a.out, 'weekly', f'{week}.json'), weekly)
        weekly_entries.append((week, weekly))
        print(f"{'✓' if weekly['complete'] else '…'} week {week}: {len(have)}/7 days, {weekly['question_count']} questions"
              + ('' if weekly['complete'] else ' (incomplete so far)'))

    # ---- manifest: every daily/weekly file + a content-hash version so the app only re-downloads what changed
    manifest = {
        'content_version': datetime.now(timezone.utc).isoformat(),
        'daily': [],
        'weekly': [],
    }
    daily_dir = os.path.join(a.out, 'daily')
    if os.path.isdir(daily_dir):
        for fn in sorted(os.listdir(daily_dir)):
            if not fn.endswith('.json'):
                continue
            obj = json.load(open(os.path.join(daily_dir, fn), encoding='utf-8'))
            manifest['daily'].append({'date': obj['date'], 'file': f'daily/{fn}', 'version': content_version(obj)})
    weekly_dir = os.path.join(a.out, 'weekly')
    if os.path.isdir(weekly_dir):
        for fn in sorted(os.listdir(weekly_dir)):
            if not fn.endswith('.json'):
                continue
            obj = json.load(open(os.path.join(weekly_dir, fn), encoding='utf-8'))
            manifest['weekly'].append({'week': obj['week'], 'file': f'weekly/{fn}', 'version': content_version(obj)})
    write_json(os.path.join(a.out, 'manifest.json'), manifest)
    print(f"\nmanifest.json: {len(manifest['daily'])} daily file(s), {len(manifest['weekly'])} weekly file(s)")

    if had_error:
        print('\nOne or more dates failed validation and were NOT published (see ✗ lines above).')
    sys.exit(1 if had_error else 0)


if __name__ == '__main__':
    main()
