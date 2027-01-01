import json
import re
import threading

from .api import dispatch_post
from .conversation import send_message
from .export import format_chat_markdown
from .models import GEMINI, GEMINI_FREE_MODELS, OPENROUTER_FREE_MODELS, RESERVE
from .privacy import SENSITIVE, contains_api_key
from .quota import pacific_quota_window
from .router import Router
from .storage import connect, initialize
from .upstream import ChatError


class App:
    def __init__(self, filename, router=None, credential_store=None):
        self.filename = filename
        self.router = router or Router()
        self.lock = threading.Lock()
        self.active = set()
        self.credential_store = credential_store
        self.keys = credential_store.load() if credential_store is not None else {}
        settings = initialize(filename)
        self.openrouter_model = settings.get("openrouter_model", RESERVE[1])
        if self.openrouter_model not in OPENROUTER_FREE_MODELS:
            self.openrouter_model = RESERVE[1]
        self.gemini_model = settings.get("gemini_model", GEMINI[1])
        if self.gemini_model not in GEMINI_FREE_MODELS:
            self.gemini_model = GEMINI[1]

    def db(self):
        return connect(self.filename)

    def state(self):
        day, reset_at = pacific_quota_window()
        with self.lock:
            providers = sorted(self.keys)
            gemini_model = self.gemini_model
            openrouter_model = self.openrouter_model
        with self.db() as db:
            projects = [dict(row) for row in db.execute("SELECT * FROM projects ORDER BY id")]
            chats = [dict(row) for row in db.execute("""
                SELECT c.*, (SELECT MAX(m.id) FROM messages m WHERE m.chat_id = c.id) AS last_message_id
                FROM chats c ORDER BY c.id DESC
            """)]
            count = db.execute(
                "SELECT requests FROM gemini_usage_by_model WHERE pacific_day = ? AND model = ?", (day, gemini_model),
            ).fetchone()
        used = count[0] if count else 0
        daily_limit = GEMINI_FREE_MODELS[gemini_model][1]
        return {"projects": projects, "chats": chats, "providers": providers,
                "groq_limits": self.router.limits(), "openrouter_model": openrouter_model,
                "openrouter_models": OPENROUTER_FREE_MODELS, "gemini_model": gemini_model,
                "gemini_models": GEMINI_FREE_MODELS,
                "gemini_usage": {"limit": daily_limit, "used": used,
                                 "remaining": max(0, daily_limit - used), "reset_at": reset_at}}

    def record_gemini_attempt(self, model, project):
        day, _ = pacific_quota_window()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                "SELECT 1 FROM projects WHERE id = ? AND cloud = 1 AND gemini_reserve = 1", (project,),
            ).fetchone():
                return False
            db.execute("""
                INSERT INTO gemini_usage_by_model (pacific_day, model, requests) VALUES (?, ?, 1)
                ON CONFLICT (pacific_day, model) DO UPDATE SET requests = requests + 1
            """, (day, model))
        return True

    def messages(self, chat):
        with self.db() as db:
            rows = db.execute(
                "SELECT id, role, content, mode, model, fallback, sources, used_memory FROM messages WHERE chat_id = ? ORDER BY id",
                (chat,),
            )
            return [dict(row, sources=json.loads(row["sources"])) for row in rows]

    def search_project(self, project, query):
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 120:
            raise ChatError("Введи от 1 до 120 символов для поиска.")
        term = query.strip().casefold()
        with self.db() as db:
            db.create_function("casefold", 1, str.casefold, deterministic=True)
            rows = db.execute("""
                SELECT m.id, m.chat_id, m.role, c.title, m.content
                FROM chats c JOIN messages m ON m.chat_id = c.id
                WHERE c.project_id = ? AND instr(casefold(m.content), ?) > 0
                ORDER BY m.id DESC LIMIT 51
            """, (project, term)).fetchall()
        results = []
        for row in rows[:50]:
            result = dict(row)
            content = result.pop("content")
            offset = content.casefold().index(term)
            start = max(0, offset - 55)
            end = start + 210
            result["snippet"] = ("…" if start else "") + content[start:end] + ("…" if end < len(content) else "")
            results.append(result)
        return {"results": results, "truncated": len(rows) > 50}

    def export_chat(self, chat):
        with self.db() as db:
            row = db.execute("SELECT title FROM chats WHERE id = ?", (chat,)).fetchone()
            if row is None:
                return None
            rows = db.execute(
                "SELECT role, content, mode, model, fallback, sources FROM messages WHERE chat_id = ? ORDER BY id",
                (chat,),
            )
            messages = [dict(item, sources=json.loads(item["sources"])) for item in rows]
        return row["title"], format_chat_markdown(row["title"], messages)

    @staticmethod
    def list_memory(db, project):
        return [dict(row) for row in db.execute(
            "SELECT id, note FROM project_memory WHERE project_id = ? ORDER BY id", (project,),
        )]

    def project_notes(self, project):
        with self.db() as db:
            if not db.execute("SELECT 1 FROM projects WHERE id = ?", (project,)).fetchone():
                return None
            return self.list_memory(db, project)

    def change_memory(self, db, project, action, note=None, note_id=None):
        if action in {"add", "edit"}:
            note = self._validated_memory_note(note)
        if action == "add":
            count = db.execute("SELECT COUNT(*) FROM project_memory WHERE project_id = ?", (project,)).fetchone()[0]
            if count >= 12:
                raise ChatError("В памяти уже 12 заметок. Удали ненужную, чтобы добавить новую.")
            return db.execute("INSERT INTO project_memory (project_id, note) VALUES (?, ?)",
                              (project, note)).lastrowid
        if type(note_id) is not int or not 0 < note_id < 2**63:
            raise ChatError("Некорректный номер заметки.")
        if action == "edit":
            changed = db.execute("UPDATE project_memory SET note = ? WHERE id = ? AND project_id = ?",
                                 (note, note_id, project)).rowcount
        elif action == "delete":
            changed = db.execute("DELETE FROM project_memory WHERE id = ? AND project_id = ?",
                                 (note_id, project)).rowcount
        else:
            raise ValueError
        if not changed:
            raise ChatError("В этом проекте нет такой заметки.")
        return note_id

    def _validated_memory_note(self, note):
        if not isinstance(note, str) or not 1 <= len(note.strip()) <= 400:
            raise ChatError("Заметка должна содержать от 1 до 400 символов.")
        note = note.strip()
        if SENSITIVE.search(note) or contains_api_key(note, self.keys):
            raise ChatError("В заметке найден контакт или секрет. Удали его перед сохранением.")
        return note

    def memory_command(self, chat, command, argument):
        argument = (argument or "").strip()
        with self.lock, self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            found = db.execute("SELECT project_id FROM chats WHERE id = ?", (chat,)).fetchone()
            if found is None:
                raise ChatError("Чат не найден.")
            project = found[0]
            if command == "запомни":
                note_id = self.change_memory(db, project, "add", note=argument)
                return f"Заметка №{note_id} сохранена в памяти проекта на ПК."
            if command == "забудь":
                if not re.fullmatch(r"[0-9]{1,16}", argument):
                    raise ChatError("Напиши /забудь и номер заметки из списка /память.")
                self.change_memory(db, project, "delete", note_id=int(argument))
                return "Заметка удалена из памяти проекта."
            notes = self.list_memory(db, project)
            return "\n".join(f"№{row['id']}: {row['note']}" for row in notes) or "Память проекта пока пуста."

    def update_keys(self, data):
        changes = {}
        for provider in ("groq", "openrouter", "gemini"):
            if provider in data:
                key = data[provider]
                if not isinstance(key, str):
                    raise ValueError
                key = key.strip()
                if key and not re.fullmatch(r"[A-Za-z0-9._~+/-]{1,512}={0,2}", key):
                    raise ChatError("Скопируй ключ целиком кнопкой Copy. Внутри ключа не должно быть пробелов.")
                changes[provider] = key
        with self.lock:
            updated = self.keys.copy()
            for provider, key in changes.items():
                if key:
                    updated[provider] = key
                else:
                    updated.pop(provider, None)
            if changes and self.credential_store is not None:
                try:
                    self.credential_store.save(updated)
                except OSError:
                    raise ChatError("Windows не сохранила ключ в Диспетчере учётных данных.") from None
            if self.keys.get("groq") != updated.get("groq"):
                self.router.clear_groq_limits()
            self.keys = updated
        return self.state()

    def post_message(self, chat, text, requested, image=None):
        return send_message(self, chat, text, requested, image)

    def post(self, path, data):
        return dispatch_post(self, path, data)
