"""Chat memory in SQLite, one space per chat: sliding window, rolling summary, saved preferences and the last
question's slots. Reused from the owner's earlier bot."""
import json, re, sqlite3

WINDOW, MAX_FACTS, FACT_CHARS = 12, 100, 200
SCHEMA = """CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, chat_id TEXT, role TEXT, text TEXT, at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS facts(id INTEGER PRIMARY KEY, chat_id TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS summaries(chat_id TEXT PRIMARY KEY, text TEXT, upto INTEGER);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS slots(chat_id TEXT PRIMARY KEY, data TEXT);"""

SECRET = re.compile(r"(sk-[A-Za-z0-9_-]{16,}|\b\d{8,10}:AA[A-Za-z0-9_-]{20,}|\b(?:EAA|IGAA)[A-Za-z0-9]{20,}|(?=[A-Za-z_-]*\d)(?=[\d_-]*[A-Za-z])[A-Za-z0-9_-]{32,}"
                    r"|(?i:pass(?:word|wd)?|pwd|token|secret|api[ _-]?key)\s*(?:[:=]|is)\s*\S{6,}"
                    r"|(?i:\b(?:pin|otp|cvv|passcode|(?:confirmation|verification)\s+code|code)\b\s*(?:is|:|=)?\s*\d{3,}))")

def has_secret(text):
    return bool(SECRET.search(text or ""))

def connect(path="state/memory.db"):
    db = sqlite3.connect(path, check_same_thread=False)
    db.executescript("PRAGMA journal_mode=WAL;" + SCHEMA)
    return db

def add_message(db, chat_id, role, text):
    text = SECRET.sub("[secret removed]", text or "")       # a pasted key is never stored or sent to the model
    with db:
        return db.execute("INSERT INTO messages(chat_id,role,text) VALUES(?,?,?)", (str(chat_id), role, text)).lastrowid

def window(db, chat_id, n=WINDOW):
    rows = db.execute("SELECT role,text FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT ?", (str(chat_id), n)).fetchall()
    return rows[::-1]

def facts(db, chat_id):
    return db.execute("SELECT id,text FROM facts WHERE chat_id=? ORDER BY id", (str(chat_id),)).fetchall()

def remember(db, chat_id, text):
    text = " ".join((text or "").split())[:FACT_CHARS]
    if not text or has_secret(text) or any(t.casefold() == text.casefold() for _, t in facts(db, chat_id)):
        return
    with db:
        db.execute("INSERT INTO facts(chat_id,text) VALUES(?,?)", (str(chat_id), text))
        db.execute("DELETE FROM facts WHERE chat_id=? AND id NOT IN (SELECT id FROM facts WHERE chat_id=? ORDER BY id DESC LIMIT ?)",
                   (str(chat_id), str(chat_id), MAX_FACTS))

def replace_fact(db, chat_id, fact_id, text):
    """'fact <id> is now <text>': update in place; a secret, an unknown id or another chat's id is ignored."""
    text = " ".join((text or "").split())[:FACT_CHARS]
    if not text or has_secret(text):
        return False
    with db:
        if not db.execute("UPDATE facts SET text=? WHERE id=? AND chat_id=?", (text, fact_id, str(chat_id))).rowcount:
            return False
        db.execute("DELETE FROM facts WHERE chat_id=? AND id<>? AND lower(text)=lower(?)", (str(chat_id), fact_id, text))
    return True

def forget(db, chat_id, fact_id):
    with db:
        return db.execute("DELETE FROM facts WHERE id=? AND chat_id=?", (fact_id, str(chat_id))).rowcount > 0

def _summary_row(db, chat_id):
    return db.execute("SELECT text,upto FROM summaries WHERE chat_id=?", (str(chat_id),)).fetchone() or ("", 0)

def summary(db, chat_id):
    return _summary_row(db, chat_id)[0]

def overflow(db, chat_id, n=WINDOW):
    return db.execute("SELECT id,role,text FROM messages WHERE chat_id=? AND id>? AND id NOT IN "
                      "(SELECT id FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT ?) ORDER BY id",
                      (str(chat_id), _summary_row(db, chat_id)[1], str(chat_id), n)).fetchall()

def save_summary(db, chat_id, text, upto_id):
    with db:
        db.execute("INSERT INTO summaries VALUES(?,?,?) ON CONFLICT(chat_id) DO UPDATE SET text=excluded.text, upto=excluded.upto",
                   (str(chat_id), text, upto_id))


def slots(db, chat_id):
    """What the last question was about (tool and arguments). Never any figures."""
    row = db.execute("SELECT data FROM slots WHERE chat_id=?", (str(chat_id),)).fetchone()
    return json.loads(row[0]) if row else {}


def save_slots(db, chat_id, data):
    with db:
        db.execute("INSERT OR REPLACE INTO slots VALUES(?,?)", (str(chat_id), json.dumps(data)))
