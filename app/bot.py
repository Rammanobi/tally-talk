"""Telegram side: long polling, so no public address is needed. Each chat has its own memory.
    python -m app.bot
Polling, retry, saved offset and long-message splitting are reused from the owner's earlier bot."""
import json
import pathlib
import re
import time
from collections import defaultdict, deque

import httpx

from app import agent, config, memory, voice
from app.pdf import make_pdf

PER_MINUTE = 15                                   # the link is public and model calls cost money
MAX_VOICE_SECONDS = 60
recent = defaultdict(deque)


def client(token):
    """(api, download). The token is part of the URL, so errors are re-raised without it."""
    def api(method, files=None, **params):
        data = {k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in params.items()}
        try:
            r = httpx.post(f"https://api.telegram.org/bot{token}/{method}", data=data, files=files, timeout=70).json()
        except (httpx.HTTPError, ValueError) as e:
            raise ConnectionError(f"Telegram {method}: {type(e).__name__}") from None
        if not r.get("ok"):
            raise ConnectionError(f"Telegram {method}: {r.get('description')}")
        return r["result"]

    def download(file_id):
        path = api("getFile", file_id=file_id)["file_path"]
        try:
            r = httpx.get(f"https://api.telegram.org/file/bot{token}/{path}", timeout=60)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise ConnectionError(f"Telegram download: {type(e).__name__}") from None
        return r.content
    return api, download


def send_long(api, chat_id, text):
    """Telegram allows 4096 characters a message: send longer text in pieces, split at line ends."""
    text, parts = (text or "...").strip() or "...", []
    while len(text) > 4000:
        cut = text.rfind("\n", 0, 4000)
        cut = cut if cut > 0 else 4000
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    for part in parts + [text]:
        api("sendMessage", chat_id=chat_id, text=part)


def too_fast(chat_id, now=None):
    now, seen = now or time.time(), recent[chat_id]
    while seen and now - seen[0] > 60:
        seen.popleft()
    seen.append(now)
    return len(seen) > PER_MINUTE


def send_pdf(api, db, chat_id):
    history = memory.window(db, chat_id, 40)
    for i in range(len(history) - 1, 0, -1):
        if history[i][0] == "assistant" and history[i - 1][0] == "user":
            question = history[i - 1][1]
            break
    else:
        return api("sendMessage", chat_id=chat_id, text="Ask a question first, then send pdf.")
    # recalculated from the saved slots, so the file is complete and current
    last = memory.slots(db, chat_id)
    answer = history[i][1]
    if last:
        c = agent.router.Choice(**last)
        answer = agent.answer(c)                               # a file always gets the full version
    api("sendDocument", chat_id=chat_id, files={"document": ("answer.pdf", make_pdf(question, answer), "application/pdf")})


def split_questions(text):
    """Several questions typed one per line are answered one by one (two or more lines must end with "?")."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[:6] if sum(line.endswith("?") for line in lines) > 1 else [text]


def reply_to(text, db, chat_id, api, llm):
    if re.fullmatch(r"/?(send (me )?(it |that )?(as )?(a )?)?pdf( please)?[.!]?", text, re.I):
        return send_pdf(api, db, chat_id)
    send_long(api, chat_id, agent.respond(db, chat_id, text, llm=llm))
    if re.search(r"\bpdf\b", text, re.I):
        send_pdf(api, db, chat_id)


def handle(update, db, api, download, llm=None, transcribe=voice.transcribe):
    message = update.get("message") or {}
    chat_id = str(message.get("chat", {}).get("id", ""))
    if not chat_id:
        return
    if too_fast(chat_id):
        return api("sendMessage", chat_id=chat_id, text="Too many questions at once. Please wait a minute.")
    text = (message.get("text") or "").strip()
    note = message.get("voice") or message.get("audio")
    if note:
        if note.get("duration", 0) > MAX_VOICE_SECONDS:
            return api("sendMessage", chat_id=chat_id, text="Please keep voice notes under a minute.")
        try:
            text = transcribe(download(note["file_id"]))
        except Exception as e:
            print("voice failed:", type(e).__name__, flush=True)
            text = ""
        if not text:
            return api("sendMessage", chat_id=chat_id, text="I could not read that voice note. Please type the question.")
        api("sendMessage", chat_id=chat_id, text=f"Heard: {text}")
    if not text:
        return api("sendMessage", chat_id=chat_id, text="Send me a question as text or a voice note.")
    command, _, rest = text.partition(" ")
    if command in ("/start", "/help"):
        return send_long(api, chat_id, agent.HELP)
    if command == "/memory":
        return send_long(api, chat_id, "\n".join(f"[{i}] {t}" for i, t in memory.facts(db, chat_id)) or "Nothing saved yet.")
    if command == "/forget":
        done = rest.strip().isdigit() and memory.forget(db, chat_id, int(rest))
        return api("sendMessage", chat_id=chat_id, text="Forgotten." if done else "Use /forget <number from /memory>")
    for question in split_questions(text):
        reply_to(question, db, chat_id, api, llm)


def main():
    token = config.env("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing: add it to the .env file")
    api, download = client(token)
    state = pathlib.Path(__file__).resolve().parent.parent / "state"
    state.mkdir(exist_ok=True)
    db, llm = memory.connect(str(state / "memory.db")), config.llm()
    offset = int((db.execute("SELECT value FROM meta WHERE key='offset'").fetchone() or [0])[0])
    wait = 1
    print(f"bot @{api('getMe')['username']} running, AI model: {'on' if llm else 'off (keyword routing)'}", flush=True)
    while True:
        try:
            updates = api("getUpdates", offset=offset, timeout=50)
            wait = 1
        except ConnectionError as e:
            print(e, flush=True)
            time.sleep(wait)
            wait = min(wait * 2, 60)
            continue
        for u in updates:
            offset = u["update_id"] + 1
            for attempt in range(3):       # a failed send is retried, then skipped so one update cannot block the bot
                try:
                    handle(u, db, api, download, llm=llm)
                    break
                except Exception as e:
                    print("update failed:", type(e).__name__, e, flush=True)
                    time.sleep(2 ** attempt)
            with db:
                db.execute("INSERT OR REPLACE INTO meta VALUES('offset',?)", (str(offset),))


if __name__ == "__main__":
    main()
