#!/usr/bin/env python3
"""Post a day's quiz (daily/<date>.json) to a Telegram channel as quiz polls.

Settings come from environment variables:
  TELEGRAM_TOKEN      bot token (required unless DRY_RUN)
  CHANNEL_ID          channel to post in, e.g. -1005934711947 (required unless DRY_RUN)
  ADMIN_CHAT_ID       your own chat ID, for "posted" / "missing" alerts (optional)
  APP_LINK            Play Store link for the button under the intro (optional)
  MAX_QUESTIONS       how many questions to post, default 10
  QUIZ_DATE           YYYY-MM-DD to post; default is today in India time
  POST_AT             HH:MM (India time) to wait for before posting, e.g. 06:00
  WAIT_FOR_POST_TIME  "true" to wait until POST_AT (used by the scheduled run)
  DRY_RUN             "1" to print what would be sent, without contacting Telegram
  CONTENT_DIR         folder that holds daily/, default "."

Telegram limits a poll's question to 300 characters, each option to 100 and the
explanation to 200. A question or option that does not fit is sent as a normal
message first, and the poll then offers A, B, C, D.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
LETTERS = "ABCD"
QUESTION_MAX, OPTION_MAX, EXPLANATION_MAX, MESSAGE_MAX = 300, 100, 200, 4096
GAP_SECONDS = 3


def setting(name, default=""):
    return (os.environ.get(name) or default).strip()


DRY_RUN = setting("DRY_RUN") in ("1", "true", "yes")
TOKEN = setting("TELEGRAM_TOKEN")
CHANNEL_ID = setting("CHANNEL_ID")
ADMIN_CHAT_ID = setting("ADMIN_CHAT_ID")
APP_LINK = setting("APP_LINK")
CONTENT_DIR = setting("CONTENT_DIR", ".")


def tg(method, payload):
    """Call the Telegram Bot API, retrying on rate limits and network errors."""
    if DRY_RUN:
        print(f"[dry run] {method}: {json.dumps(payload, ensure_ascii=False)}")
        return {}
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{TOKEN}/{method}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    last_error = "unknown error"
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                data = json.load(response)
        except urllib.error.HTTPError as error:
            data = json.load(error)
        except (urllib.error.URLError, TimeoutError) as error:
            last_error = str(error)
            time.sleep(5 * (attempt + 1))
            continue
        if data.get("ok"):
            return data["result"]
        last_error = data.get("description", "no description")
        retry_after = data.get("parameters", {}).get("retry_after")
        if retry_after:
            time.sleep(int(retry_after) + 1)
            continue
        break
    raise RuntimeError(f"{method} failed: {last_error}")


def alert(text):
    """Send a note to the owner; never let a failed alert stop the run."""
    if not ADMIN_CHAT_ID:
        print(f"(no ADMIN_CHAT_ID) {text}")
        return
    try:
        tg("sendMessage", {"chat_id": ADMIN_CHAT_ID, "text": text})
    except RuntimeError as error:
        print(f"Could not alert the owner: {error}")


def one_line(text, limit):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def build_question(item, number):
    """Return (message_before_poll_or_None, poll_payload) for one question."""
    question = str(item.get("question", "")).strip()
    options = [str(o).strip() for o in item.get("options", [])]
    answer = str(item.get("answer", "")).strip().upper()
    if not question or len(options) != 4 or not all(options):
        raise ValueError("needs a question and exactly 4 non-empty options")
    if answer not in LETTERS:
        raise ValueError(f"answer must be A, B, C or D, not {answer!r}")

    numbered = f"Q{number}. {question}"
    fits = len(numbered) <= QUESTION_MAX and all(len(o) <= OPTION_MAX for o in options)
    if fits:
        before, poll_question, poll_options = None, numbered, options
    else:
        lines = [numbered, ""] + [f"({letter}) {option}" for letter, option in zip(LETTERS, options)]
        before = "\n".join(lines)[:MESSAGE_MAX]
        poll_question = f"Q{number}. Choose the correct option for the question above."
        poll_options = list(LETTERS)

    poll = {
        "chat_id": CHANNEL_ID,
        "question": poll_question,
        "options": [{"text": o} for o in poll_options],
        "type": "quiz",
        "correct_option_id": LETTERS.index(answer),
        "is_anonymous": True,
    }
    explanation = one_line(item.get("explanation", ""), EXPLANATION_MAX)
    if explanation:
        poll["explanation"] = explanation
    return before, poll


def wait_until(quiz_date, post_at):
    hour, minute = (int(part) for part in post_at.split(":"))
    target = datetime.strptime(quiz_date, "%Y-%m-%d").replace(hour=hour, minute=minute, tzinfo=IST)
    seconds = (target - datetime.now(IST)).total_seconds()
    if seconds > 0:
        print(f"Waiting {int(seconds)} s until {post_at} IST")
        time.sleep(seconds)


def main():
    if not DRY_RUN and not (TOKEN and CHANNEL_ID):
        print("TELEGRAM_TOKEN and CHANNEL_ID must be set (or use DRY_RUN=1).")
        return 2

    quiz_date = setting("QUIZ_DATE") or datetime.now(IST).strftime("%Y-%m-%d")
    max_questions = int(setting("MAX_QUESTIONS", "10"))
    post_at = setting("POST_AT")
    if post_at and setting("WAIT_FOR_POST_TIME") == "true" and not DRY_RUN:
        wait_until(quiz_date, post_at)

    path = os.path.join(CONTENT_DIR, "daily", f"{quiz_date}.json")
    if not os.path.exists(path):
        alert(f"⚠️ No quiz file for {quiz_date} ({path}). Nothing was posted.")
        print(f"No quiz file at {path}")
        return 0

    with open(path, encoding="utf-8") as handle:
        quiz = json.load(handle)

    prepared, skipped = [], []
    for item in quiz.get("questions", []):
        if len(prepared) >= max_questions:
            break
        try:
            prepared.append(build_question(item, len(prepared) + 1))
        except ValueError as error:
            skipped.append(f"{item.get('question_id', '?')}: {error}")

    if not prepared:
        alert(f"⚠️ Quiz {quiz_date} has no valid questions. Nothing was posted.")
        return 1

    title = quiz.get("title", "Daily Quiz")
    intro = {
        "chat_id": CHANNEL_ID,
        "text": f"📝 {title} · {quiz_date}\n{len(prepared)} questions. Answer all, then check the explanations!",
    }
    if APP_LINK:
        intro["reply_markup"] = {"inline_keyboard": [[{"text": "Practise all questions in our app", "url": APP_LINK}]]}
    tg("sendMessage", intro)

    posted = 0
    for before, poll in prepared:
        if before:
            tg("sendMessage", {"chat_id": CHANNEL_ID, "text": before})
        tg("sendPoll", poll)
        posted += 1
        if not DRY_RUN:
            time.sleep(GAP_SECONDS)

    closing = {"chat_id": CHANNEL_ID, "text": "✅ That's today's quiz. Come back tomorrow at the same time!"}
    if APP_LINK:
        closing["reply_markup"] = {"inline_keyboard": [[{"text": "Practise more in our app", "url": APP_LINK}]]}
    tg("sendMessage", closing)

    report = f"✅ Posted {posted} quiz polls for {quiz_date}."
    if skipped:
        report += "\nSkipped:\n" + "\n".join(skipped)
    alert(report)
    print(report)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as error:
        alert(f"❌ Daily quiz failed: {error}")
        print(error)
        sys.exit(1)
