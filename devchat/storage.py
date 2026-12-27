import sqlite3
from contextlib import contextmanager

from .models import GEMINI


@contextmanager
def connect(filename):
    connection = sqlite3.connect(filename)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        with connection:
            yield connection
    finally:
        connection.close()


def initialize(filename):
    with connect(filename) as db:
        db.executescript("""
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY, title TEXT NOT NULL, cloud INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS project_sequence (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                last_id INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chats (
                id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
                title TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY, chat_id INTEGER NOT NULL REFERENCES chats(id),
                role TEXT NOT NULL, content TEXT NOT NULL, mode TEXT, model TEXT,
                fallback INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS messages_by_chat ON messages(chat_id, id);
            CREATE TABLE IF NOT EXISTS chat_sequence (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                last_id INTEGER NOT NULL
            );
            INSERT OR IGNORE INTO chat_sequence (singleton, last_id)
            SELECT 1, COALESCE(MAX(id), 0) FROM chats;
            CREATE TABLE IF NOT EXISTS app_settings (
                name TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS project_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL REFERENCES projects(id),
                note TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS gemini_daily_usage (
                pacific_day TEXT PRIMARY KEY,
                requests INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS gemini_usage_by_model (
                pacific_day TEXT NOT NULL,
                model TEXT NOT NULL,
                requests INTEGER NOT NULL,
                PRIMARY KEY (pacific_day, model)
            );
        """)
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            INSERT INTO projects (id, title)
            SELECT 1, 'Мой проект'
            WHERE NOT EXISTS (SELECT 1 FROM projects)
              AND NOT EXISTS (SELECT 1 FROM project_sequence)
        """)
        db.execute("""
            INSERT OR IGNORE INTO project_sequence (singleton, last_id)
            SELECT 1, COALESCE(MAX(id), 0) FROM projects
        """)
        db.execute("""
            UPDATE project_sequence SET last_id = MAX(last_id, COALESCE((SELECT MAX(id) FROM projects), 0))
            WHERE singleton = 1
        """)
        if not any(row["name"] == "sources" for row in db.execute("PRAGMA table_info(messages)")):
            db.execute("ALTER TABLE messages ADD COLUMN sources TEXT NOT NULL DEFAULT '[]'")
        if not any(row["name"] == "used_memory" for row in db.execute("PRAGMA table_info(messages)")):
            db.execute("ALTER TABLE messages ADD COLUMN used_memory INTEGER NOT NULL DEFAULT 0")
        fields = {row["name"] for row in db.execute("PRAGMA table_info(projects)")}
        for field in ("gemini_reserve", "share_history", "auto_search", "share_memory"):
            if field not in fields:
                db.execute(f"ALTER TABLE projects ADD COLUMN {field} INTEGER NOT NULL DEFAULT 0")
        db.execute("""
            INSERT OR IGNORE INTO gemini_usage_by_model (pacific_day, model, requests)
            SELECT pacific_day, ?, requests FROM gemini_daily_usage
        """, (GEMINI[1],))
        settings = dict(db.execute("SELECT name, value FROM app_settings"))
    return settings
