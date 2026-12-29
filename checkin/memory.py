"""Remembers patients who made an ID, so the chat can ask "is it still the same?". Plain code, no AI.

A small SQLite database with linked tables:
    patients  <-  checkins  <-  answers, care_questions
Answers are one row per question, so a question added to questions.json is remembered too.
Guests never reach this file. An ID is a random number. The name is whatever the patient asks to be
called, and it is only read after the password is right. Only a scrambled (salted scrypt) form of the
password is kept.
"""
import hashlib
import hmac
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

TABLES = """
CREATE TABLE IF NOT EXISTS patients (
    id TEXT PRIMARY KEY, salt BLOB NOT NULL, password_hash BLOB NOT NULL, created_at TEXT NOT NULL,
    name TEXT);  -- NULL: not asked yet, empty: they chose not to say
CREATE TABLE IF NOT EXISTS checkins (
    id INTEGER PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES patients(id),
    started_at TEXT NOT NULL, finished_at TEXT NOT NULL, language TEXT NOT NULL,
    stage TEXT NOT NULL, stop_kind TEXT, stop_words TEXT);
CREATE TABLE IF NOT EXISTS answers (
    checkin_id INTEGER NOT NULL REFERENCES checkins(id), question TEXT NOT NULL, value, patient_words TEXT,
    PRIMARY KEY (checkin_id, question));
CREATE TABLE IF NOT EXISTS care_questions (
    id INTEGER PRIMARY KEY, checkin_id INTEGER NOT NULL REFERENCES checkins(id), question TEXT NOT NULL);
"""


def find_id(text):
    """The ID in a reply such as "P-4821", "p 4821" or "it's 4 8 2 1", or None."""
    text = re.sub(r"[-,]", " ", text.lower())
    digits = re.search(r"(?<!\d)(?<!\d[ .])(\d ?\d ?\d ?\d)(?![ .]?\d)", text)
    # "I was born in 1950" is not an ID: there is no P, no "ID", and too many other words.
    if digits and not re.search(r"\bp ?\d|\bid", text) and len(re.findall(r"[^\W\d]+", text)) > 3:
        return None
    return "P-" + "".join(str(int(d)) for d in digits[1] if d != " ") if digits else None


def _scramble(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


class Memory:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._open()) as db:
            db.executescript(TABLES)

    def _open(self):
        db = sqlite3.connect(self.path)
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def create(self, password):
        """Make a new patient and return their ID."""
        salt = secrets.token_bytes(16)
        row = (salt, _scramble(password, salt), datetime.now().astimezone().isoformat(timespec="seconds"))
        with closing(self._open()) as db, db:
            while True:
                pid = f"P-{1000 + secrets.randbelow(9000)}"
                if db.execute("INSERT OR IGNORE INTO patients (id, salt, password_hash, created_at) VALUES (?, ?, ?, ?)", (pid, *row)).rowcount:
                    return pid

    def exists(self, pid):
        with closing(self._open()) as db:
            return db.execute("SELECT 1 FROM patients WHERE id = ?", (pid,)).fetchone() is not None

    def password_ok(self, pid, password):
        with closing(self._open()) as db:
            row = db.execute("SELECT salt, password_hash FROM patients WHERE id = ?", (pid,)).fetchone()
        return bool(row) and hmac.compare_digest(_scramble(password, row[0]), row[1])

    def name(self, pid):
        with closing(self._open()) as db:
            return db.execute("SELECT name FROM patients WHERE id = ?", (pid,)).fetchone()[0]

    def set_name(self, pid, name):
        with closing(self._open()) as db, db:
            db.execute("UPDATE patients SET name = ? WHERE id = ?", (name, pid))

    def last(self, pid):
        """The answers from the latest check-in this patient confirmed, or {}."""
        with closing(self._open()) as db:
            return dict(db.execute(
                "SELECT question, value FROM answers WHERE checkin_id = "
                "(SELECT id FROM checkins WHERE patient_id = ? AND stage = 'done' ORDER BY id DESC LIMIT 1)", (pid,)))

    def save(self, report, answers, words):
        """Keep one finished or stopped check-in."""
        stop = report["stop"] or {}
        with closing(self._open()) as db, db:
            checkin = db.execute(
                "INSERT INTO checkins (patient_id, started_at, finished_at, language, stage, stop_kind, stop_words) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (report["patient"], report["started_at"], report["finished_at"], report["language"], report["stage"],
                 stop.get("kind"), stop.get("patient_words"))).lastrowid
            db.executemany("INSERT INTO answers VALUES (?, ?, ?, ?)", [(checkin, k, v, words.get(k)) for k, v in answers.items()])
            db.executemany("INSERT INTO care_questions (checkin_id, question) VALUES (?, ?)",
                           [(checkin, q) for q in report["for_care_team"]])
