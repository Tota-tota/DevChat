import base64
import binascii
import re

from .models import GEMINI_FREE_MODELS, MODES, OPENROUTER_FREE_MODELS
from .privacy import contains_api_key
from .upstream import ChatError


MEMORY_COMMAND = re.compile(r"^/(запомни|память|забудь)(?:\s+(.*))?$", re.I | re.S)


def dispatch_post(app, path, data):
    if path == "/api/keys":
        return app.update_keys(data)
    if match := re.fullmatch(r"/api/projects/(\d+)/search", path):
        return app.search_project(int(match[1]), data.get("query"))
    if path == "/api/projects":
        return create_project(app, data)
    if path in {"/api/gemini/model", "/api/openrouter/model"}:
        return select_provider_model(app, path, data)
    if match := re.fullmatch(r"/api/projects/(\d+)/memory/(add|edit|delete)", path):
        return update_project_memory(app, int(match[1]), match[2], data)
    if match := re.fullmatch(r"/api/projects/(\d+)/delete", path):
        return delete_project(app, int(match[1]))
    if match := re.fullmatch(r"/api/chats/(\d+)/delete", path):
        return delete_chat(app, int(match[1]))
    if match := re.fullmatch(r"/api/chats/(\d+)/messages", path):
        return post_chat_message(app, int(match[1]), data)
    with app.db() as db:
        if match := re.fullmatch(r"/api/projects/(\d+)/(gemini-reserve|share-history|auto-search|share-memory)", path):
            return update_project_permission(db, int(match[1]), match[2].replace("-", "_"), data)
        if path == "/api/chats":
            return create_chat(db, data)
        if match := re.fullmatch(r"/api/projects/(\d+)/cloud", path):
            return update_project_cloud(db, int(match[1]), data)
    return None


def update_project_memory(app, project, action, data):
    with app.lock, app.db() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM projects WHERE id = ?", (project,)).fetchone():
            raise ChatError("Проект не найден.")
        app.change_memory(db, project, action, data.get("note"), data.get("id"))
        return {"notes": app.list_memory(db, project)}


def select_provider_model(app, path, data):
    model = data["model"]
    gemini = path == "/api/gemini/model"
    allowed = GEMINI_FREE_MODELS if gemini else OPENROUTER_FREE_MODELS
    setting = "gemini_model" if gemini else "openrouter_model"
    if not isinstance(model, str) or model not in allowed:
        raise ChatError("Можно выбрать только бесплатную модель из списка.")
    with app.lock:
        with app.db() as db:
            db.execute("""
                INSERT INTO app_settings (name, value) VALUES (?, ?)
                ON CONFLICT (name) DO UPDATE SET value = excluded.value
            """, (setting, model))
        if gemini:
            app.gemini_model = model
        else:
            app.openrouter_model = model
    return app.state()


def delete_chat(app, chat):
    with app.lock, app.db() as db:
        if chat in app.active:
            raise ChatError("Дождись ответа перед удалением чата.")
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM messages WHERE chat_id = ?", (chat,))
        deleted = db.execute("DELETE FROM chats WHERE id = ?", (chat,)).rowcount
        if not deleted:
            raise ChatError("Чат уже удалён.")
    return {"ok": True}


def validate_image(image):
    if image is not None:
        if not isinstance(image, str) or len(image) > 2_800_000:
            raise ChatError("Фото слишком большое.")
        prefix, _, encoded = image.partition(",")
        if prefix not in {"data:image/jpeg;base64", "data:image/png;base64"}:
            raise ChatError("Выбери фото JPEG или PNG.")
        try:
            binary = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            raise ChatError("Не удалось прочитать фото.") from None
        signature = b"\xff\xd8\xff" if prefix == "data:image/jpeg;base64" else b"\x89PNG\r\n\x1a\n"
        if not binary.startswith(signature):
            raise ChatError("Не удалось прочитать фото.")
    return image


def post_chat_message(app, chat, data):
    text = data["text"].strip()
    if not text or len(text) > 12000 or (data["mode"] != "auto" and data["mode"] not in MODES):
        raise ValueError
    if command := MEMORY_COMMAND.fullmatch(text):
        if data.get("image") is not None:
            raise ChatError("Команды памяти принимают только текст.")
        message = app.memory_command(chat, command[1].casefold(), command[2])
        return {"messages": app.messages(chat), "notice": message}
    image = validate_image(data.get("image"))
    return {"messages": app.post_message(chat, text, data["mode"], image)}


def create_project(app, data):
    title = data["title"].strip()
    if not 1 <= len(title) <= 65:
        raise ValueError
    with app.lock:
        if contains_api_key(title, app.keys):
            raise ChatError("Удали возможный API-ключ из названия проекта.")
        with app.db() as db:
            db.execute("BEGIN IMMEDIATE")
            project = db.execute(
                "UPDATE project_sequence SET last_id = last_id + 1 WHERE singleton = 1 RETURNING last_id"
            ).fetchone()[0]
            db.execute("INSERT INTO projects (id, title) VALUES (?, ?)", (project, title))
            return {"id": project}


def update_project_permission(db, project, column, data):
    enabled = data["enabled"]
    if type(enabled) is not bool:
        raise ValueError
    updated = db.execute(
        f"UPDATE projects SET {column} = ? WHERE id = ?", (int(enabled), project),
    ).rowcount
    if not updated:
        raise ChatError("Проект не найден.")
    return {"ok": True}


def create_chat(db, data):
    project = int(data["project"])
    db.execute("BEGIN IMMEDIATE")
    if not db.execute("SELECT id FROM projects WHERE id = ?", (project,)).fetchone():
        raise ChatError("Проект не найден.")
    chat = db.execute(
        "UPDATE chat_sequence SET last_id = last_id + 1 WHERE singleton = 1 RETURNING last_id"
    ).fetchone()[0]
    db.execute("INSERT INTO chats (id, project_id, title) VALUES (?, ?, 'Новый чат')", (chat, project))
    return {"id": chat}


def update_project_cloud(db, project, data):
    if type(data["cloud"]) is not bool:
        raise ValueError
    db.execute("BEGIN IMMEDIATE")
    current = db.execute("SELECT cloud FROM projects WHERE id = ?", (project,)).fetchone()
    if current is None:
        raise ChatError("Проект не найден.")
    if data["cloud"] and not current["cloud"] and db.execute("""
        SELECT 1 FROM messages m JOIN chats c ON c.id = m.chat_id
        WHERE c.project_id = ? LIMIT 1
    """, (project,)).fetchone():
        db.execute("UPDATE projects SET share_history = 0, share_memory = 0 WHERE id = ?", (project,))
    db.execute("UPDATE projects SET cloud = ? WHERE id = ?", (int(data["cloud"]), project))
    return {"ok": True}


def delete_project(app, project):
    with app.lock, app.db() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM projects WHERE id = ?", (project,)).fetchone():
            raise ChatError("Проект уже удалён.")
        chats = {row[0] for row in db.execute("SELECT id FROM chats WHERE project_id = ?", (project,))}
        if not chats.isdisjoint(app.active):
            raise ChatError("Дождись ответа перед удалением проекта.")
        db.execute("DELETE FROM messages WHERE chat_id IN (SELECT id FROM chats WHERE project_id = ?)", (project,))
        db.execute("DELETE FROM chats WHERE project_id = ?", (project,))
        db.execute("DELETE FROM project_memory WHERE project_id = ?", (project,))
        db.execute("DELETE FROM projects WHERE id = ?", (project,))
    return {"ok": True}
