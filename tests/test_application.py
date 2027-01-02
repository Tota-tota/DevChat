import base64
import http.client
import tempfile
import threading
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import ANY, Mock, patch

from devchat.application import App
from devchat.context import REQUEST_BYTES, json_size
from devchat.export import format_chat_markdown, safe_export_filename
from devchat.http_server import DevChatServer, handler_for
from devchat.quota import pacific_quota_window
from devchat.models import CODE, COMPLEX_CODE, FAST, GEMINI, GLM, RESERVE, SMART
from devchat.router import Router
from devchat.upstream import ChatError, UpstreamError


class AppTests(unittest.TestCase):
    def test_disabled_auto_search_does_not_open_official_catalog(self):
        with tempfile.TemporaryDirectory() as folder:
            upstream = Mock(return_value="Версия не проверена.")
            app = App(Path(folder) / "test.sqlite3", Router(upstream))
            app.update_keys({"groq": "fake"})
            app.post("/api/projects/1/cloud", {"cloud": True})
            chat = app.post("/api/chats", {"project": 1})["id"]
            with (patch("devchat.conversation.search") as search,
                  patch("devchat.web_search.read_page") as read):
                app.post_message(chat, "Какая последняя стабильная версия Python?", "auto")
            search.assert_not_called()
            read.assert_not_called()
            self.assertIn("Веб-поиск для этого вопроса не выполнялся", upstream.call_args.args[2][0]["content"])

    def test_fresh_question_reads_explicit_link_with_auto_search_off(self):
        with tempfile.TemporaryDirectory() as folder:
            upstream = Mock(return_value="Обновление Rust указано в [1].")
            app = App(Path(folder) / "test.sqlite3", Router(upstream))
            app.update_keys({"groq": "fake"})
            app.post("/api/projects/1/cloud", {"cloud": True})
            app.post("/api/projects/1/auto-search", {"enabled": False})
            chat = app.post("/api/chats", {"project": 1})["id"]
            url = "https://blog.rust-lang.org/"
            page = "Rust release notes from the supplied page."
            with (patch("devchat.conversation.search") as search,
                  patch("devchat.web_search.read_page", return_value=page) as read):
                answer = app.post_message(chat, f"Что сегодня нового в Rust? {url}", "auto")[-1]
            search.assert_not_called()
            read.assert_called_once_with(url)
            self.assertIn(page, upstream.call_args.args[2][-1]["content"])
            self.assertEqual(answer["sources"][0]["url"], url)

    def test_permission_revoked_before_photo_search_sends_nothing(self):
        from devchat.conversation import _photo_search_query
        with tempfile.TemporaryDirectory() as folder:
            upstream = Mock()
            app = App(Path(folder) / "test.sqlite3", Router(upstream))
            app.update_keys({"groq": "fake"})
            app.post("/api/projects/1/cloud", {"cloud": True})
            chat = app.post("/api/chats", {"project": 1})["id"]

            def revoke_then_generate(*args):
                app.post("/api/projects/1/cloud", {"cloud": False})
                return _photo_search_query(*args)

            with (patch("devchat.conversation._photo_search_query", side_effect=revoke_then_generate),
                  patch("devchat.web_search.duckduckgo_results") as search):
                with self.assertRaises(ChatError):
                    app.post_message(chat, "/поиск Что на фото?", "auto", "photo-test")
            upstream.assert_not_called()
            search.assert_not_called()

    def test_disabling_auto_search_during_photo_request_stops_search(self):
        with tempfile.TemporaryDirectory() as folder:
            def generate_query(*args):
                app.post("/api/projects/1/auto-search", {"enabled": False})
                return "Current weather"

            upstream = Mock(side_effect=generate_query)
            app = App(Path(folder) / "test.sqlite3", Router(upstream))
            app.update_keys({"groq": "fake"})
            app.post("/api/projects/1/cloud", {"cloud": True})
            app.post("/api/projects/1/auto-search", {"enabled": True})
            chat = app.post("/api/chats", {"project": 1})["id"]
            with patch("devchat.web_search.duckduckgo_results") as search:
                with self.assertRaisesRegex(ChatError, "Веб-поиск остановлен"):
                    app.post_message(chat, "Какая погода сегодня на фото?", "auto", "photo-test")
            upstream.assert_called_once()
            search.assert_not_called()

    def test_revocation_after_search_blocks_next_provider_and_page_fetch(self):
        for found in ([], [{"url": "https://example.org", "title": "Test", "snippet": "Test"}]):
            with self.subTest(found=bool(found)), tempfile.TemporaryDirectory() as folder:
                upstream = Mock()
                app = App(Path(folder) / "test.sqlite3", Router(upstream))
                app.update_keys({"groq": "fake"})
                app.post("/api/projects/1/cloud", {"cloud": True})
                app.post("/api/projects/1/auto-search", {"enabled": True})
                chat = app.post("/api/chats", {"project": 1})["id"]

                def revoke(*args):
                    app.post("/api/projects/1/auto-search", {"enabled": False})
                    return found

                with (patch("devchat.web_search.duckduckgo_results", side_effect=revoke),
                      patch("devchat.web_search.rss_results") as fallback,
                      patch("devchat.web_search.read_page") as read):
                    with self.assertRaisesRegex(ChatError, "Веб-поиск остановлен"):
                        app.post_message(chat, "Какая погода сегодня?", "auto")
                fallback.assert_not_called()
                read.assert_not_called()
                upstream.assert_not_called()

    def test_project_search_matches_cyrillic_and_excludes_other_projects(self):
        with tempfile.TemporaryDirectory() as folder:
            app = App(Path(folder) / "history.sqlite3")
            other = app.post("/api/projects", {"title": "Другой"})["id"]
            chats = []
            for project in (1, 1, other):
                chat = app.post("/api/chats", {"project": project})["id"]
                app.post(f"/api/chats/{chat}/messages", {"mode": "auto", "text": "Тестовая БЕРЁЗА"})
                chats.append(chat)
            matches = app.post("/api/projects/1/search", {"query": "берёза"})["results"]
            self.assertEqual([match["chat_id"] for match in matches], chats[:2][::-1])
            self.assertEqual(matches[0]["id"], app.messages(chats[1])[0]["id"])
            self.assertIn("БЕРЁЗА", matches[0]["snippet"])
            with self.assertRaises(ChatError):
                app.post("/api/projects/1/search", {"query": " "})

    def test_complex_code_message_endpoint_respects_online_setting(self):
        upstream = Mock(side_effect=[UpstreamError(429), "Готово"])
        with tempfile.TemporaryDirectory() as folder:
            app = App(Path(folder) / "history.sqlite3", Router(upstream))
            app.keys = {"groq": "fake", "openrouter": "fake"}
            project = app.post("/api/projects", {"title": "Сложный код"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            for project_id in (1, project):
                chat = app.post("/api/chats", {"project": project_id})["id"]
                app.post(f"/api/chats/{chat}/messages", {"mode": COMPLEX_CODE, "text": "Публичная задача"})
                row = app.messages(chat)[-1]
                self.assertEqual(row["mode"], COMPLEX_CODE)
                if project_id == 1:
                    self.assertEqual(row["model"], "Демо")
                    self.assertFalse(row["fallback"])
                    upstream.assert_not_called()
                else:
                    self.assertEqual(row["model"], " · ".join(SMART))
                    self.assertTrue(row["fallback"])
                    self.assertEqual([call.args[0] for call in upstream.call_args_list], [GLM, SMART])

    def test_empty_search_retries_with_short_local_query(self):
        from devchat.web_search import search

        original = "посмотри какие классные аниме мог бы сегодня посмотреть"
        item = {"url": "https://example.org/anime", "title": "Аниме", "snippet": "Подборка"}
        with (patch("devchat.web_search.duckduckgo_results", return_value=[]),
              patch("devchat.web_search.rss_results", side_effect=[[], [item]]) as rss):
            self.assertEqual(search("/поиск " + original), [item])
            self.assertEqual([call.args[0] for call in rss.call_args_list], [
                original, "аниме рекомендации что посмотреть",
            ])
    def test_empty_search_still_answers_and_marks_unverified_recommendations(self):
        with tempfile.TemporaryDirectory() as folder:
            send = Mock(return_value="Для уютного вечера подойдёт «Мой сосед Тоторо».")
            app = App(Path(folder) / "test.sqlite3", Router(send))
            app.update_keys({"groq": "fake"})
            project = app.post("/api/projects", {"title": "Рекомендации"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            chat = app.post("/api/chats", {"project": project})["id"]
            query = "/поиск посоветуй аниме на сегодня"
            with patch("devchat.conversation.search", return_value=[]) as search:
                answer = app.post_message(chat, query, "auto")[-1]
            search.assert_called_once_with(query, before_request=ANY)
            self.assertIn("без проверки в интернете", answer["content"])
            self.assertIn("Мой сосед Тоторо", answer["content"])
            self.assertEqual(answer["sources"], [])
            self.assertIn("Не приписывай себе реальный личный опыт", send.call_args.args[2][0]["content"])

    def test_permanent_rules_are_sent_even_when_memory_is_off(self):
        with tempfile.TemporaryDirectory() as folder:
            sent = Mock(return_value="Пример ответа")
            app = App(Path(folder) / "test.sqlite3", Router(sent))
            app.update_keys({"groq": "fake"})
            project = app.post("/api/projects", {"title": "Постоянные правила"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            chat = app.post("/api/chats", {"project": project})["id"]
            app.post(f"/api/chats/{chat}/messages", {
                "mode": "auto", "text": "/запомни Мой любимый тестовый цвет — яшмовый",
            })
            app.post_message(chat, "Что такое цикл?", "python")
            prompt = sent.call_args.args[2][0]["content"]
            for rule in ("Не выдумывай", "личный опыт", "Не проси пароли", "версию и среду",
                         "не утверждай, что запускал код", "официальные", "Не придумывай ссылки"):
                self.assertIn(rule.casefold(), prompt.casefold())
            self.assertNotIn("яшмовый", prompt)

    def test_memory_panel_can_manage_notes_without_calling_model(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "test.sqlite3"
            send = Mock()
            app = App(filename, Router(send))
            project = app.post("/api/projects", {"title": "Панель памяти"})["id"]
            base = f"/api/projects/{project}/memory"
            self.assertEqual(app.project_notes(project), [])
            self.assertEqual(app.state()["projects"][-1]["share_memory"], 0)
            note, = app.post(base + "/add", {"note": "Учусь Python."})["notes"]
            other = "/api/projects/1/memory"
            for action in ("edit", "delete"):
                with self.assertRaisesRegex(ChatError, "нет такой заметки"):
                    app.post(other + "/" + action, {"id": note["id"], "note": "Чужая запись"})
            with self.assertRaisesRegex(ChatError, "контакт или секрет"):
                app.post(base + "/edit", {"id": note["id"], "note": "gsk_test_secret_123456"})
            updated, = app.post(base + "/edit", {"id": note["id"], "note": "Учусь Python и C#."})["notes"]
            self.assertEqual(updated, {"id": note["id"], "note": "Учусь Python и C#."})
            reopened = App(filename)
            self.assertEqual(reopened.project_notes(project), [updated])
            self.assertEqual(reopened.post(base + "/delete", {"id": note["id"]})["notes"], [])
            send.assert_not_called()

    def test_lan_requires_auth_and_blocks_pc_only_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            app = App(Path(folder) / "test.sqlite3")
            with DevChatServer(("127.0.0.1", 0), handler_for(app, "127.0.0.1", "test-password")) as server:
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                port = server.server_port
                token = base64.b64encode(b"devchat:test-password").decode()
                auth = {"Authorization": "Basic " + token}
                headers = {**auth, "Origin": f"https://127.0.0.1:{port}", "Content-Type": "application/json"}

                def request(method, path, headers=None, body=None):
                    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    try:
                        connection.request(method, path, body=body, headers=headers or {})
                        response = connection.getresponse()
                        response.read()
                        return response.status
                    finally:
                        connection.close()

                try:
                    self.assertEqual(request("GET", "/api/state"), 401)
                    self.assertEqual(request("GET", "/api/state", {**auth, "Host": "external.example"}), 403)
                    self.assertEqual(request("GET", "/api/state", auth), 200)
                    self.assertEqual(request("POST", "/api/chats", {**headers, "Origin": "https://external.example"},
                                             '{"project":1}'), 403)
                    for path in ("/api/keys", "/api/gemini/model", "/api/openrouter/model",
                                 "/api/projects/1/cloud", "/api/projects/1/gemini-reserve",
                                 "/api/projects/1/share-history", "/api/projects/1/auto-search",
                                 "/api/projects/1/share-memory"):
                        self.assertEqual(request("POST", path, headers, "{}"), 403)
                    self.assertEqual(request("POST", "/api/chats", {**headers, "Transfer-Encoding": "chunked"},
                                             '{"project":1}'), 400)
                    self.assertEqual(request("POST", "/api/chats", headers, '{"project":1}'), 200)
                finally:
                    server.shutdown()
                    worker.join()

    def test_project_memory_is_explicit_local_and_permission_gated_across_chats(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "test.sqlite3"
            note = "Учебные примеры делай на Python."
            sent = Mock(return_value=note)
            app = App(filename, Router(sent))
            app.update_keys({"groq": "fake"})
            project = app.post("/api/projects", {"title": "Память"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            first = app.post("/api/chats", {"project": project})["id"]
            second = app.post("/api/chats", {"project": project})["id"]
            def command(app, chat, text):
                return app.post(f"/api/chats/{chat}/messages", {"mode": "auto", "text": text})

            saved = command(app, first, "/запомни " + note)
            self.assertEqual(saved["messages"], [])
            self.assertIn(note, command(app, second, "/память")["notice"])
            outside = app.post("/api/chats", {"project": 1})["id"]
            self.assertNotIn(note, command(app, outside, "/память")["notice"])
            sent.assert_not_called()

            sent.return_value = "Обычный ответ"
            command(app, second, "Покажи пример")
            self.assertNotIn(note, str(sent.call_args.args[2]))
            app.post(f"/api/projects/{project}/share-memory", {"enabled": True})
            reopened = App(filename, Router(sent))
            reopened.update_keys({"groq": "fake"})
            sent.return_value = note
            reply = command(reopened, second, "Какой язык выбрать?")["messages"][-1]
            self.assertIn(note, sent.call_args.args[2][0]["content"])
            self.assertEqual(reply["used_memory"], 1)

            reopened.post(f"/api/projects/{project}/share-memory", {"enabled": False})
            reopened.post(f"/api/projects/{project}/share-history", {"enabled": True})
            sent.return_value = "Другой ответ"
            command(reopened, second, "Теперь другой вопрос")
            self.assertNotIn(note, str(sent.call_args.args[2]))
            self.assertIn(note, reopened.messages(second)[-3]["content"])
            command(reopened, first, "/забудь 1")
            self.assertNotIn(note, command(reopened, second, "/память")["notice"])

    def test_secrets_are_rejected_in_titles_and_redacted_from_model_output(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "test.sqlite3"
            fake = "gsk_test_output_should_be_hidden_123"
            upstream = Mock(return_value="Example: " + fake)
            app = App(filename, Router(upstream))
            with self.assertRaisesRegex(ChatError, "API-ключ"):
                app.post("/api/projects", {"title": fake})
            app.update_keys({"groq": "fake"})
            project = app.post("/api/projects", {"title": "Тест"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            chat = app.post("/api/chats", {"project": project})["id"]
            result = app.post_message(chat, "Обычный вопрос", "auto")
            self.assertIn("[секрет скрыт]", result[-1]["content"])
            self.assertNotIn(fake.encode(), filename.read_bytes())

    def test_photo_is_sent_only_to_vision_route_and_not_stored(self):
        from base64 import b64encode

        image = "data:image/png;base64," + b64encode(b"\x89PNG\r\n\x1a\nfixture").decode()
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "test.sqlite3"
            upstream = Mock(return_value="На фото текст.")
            app = App(filename, Router(upstream))
            app.update_keys({"groq": "fake", "gemini": "fake"})
            project = app.post("/api/projects", {"title": "Фото"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            chat = app.post("/api/chats", {"project": project})["id"]
            response = app.post(f"/api/chats/{chat}/messages", {
                "text": "Прочитай фото", "mode": "auto", "image": image,
            })
            self.assertEqual(response["messages"][-1]["mode"], "photo")
            self.assertEqual(upstream.call_args.args[0], CODE)
            self.assertEqual(upstream.call_args.args[2][-1]["content"][-1]["image_url"]["url"], image)
            self.assertNotIn(image.encode(), filename.read_bytes())

    def test_photo_and_web_search_combine_page_text_with_image(self):
        with tempfile.TemporaryDirectory() as folder:
            upstream = Mock(side_effect=["Python official release", "Вот результат [1]."])
            app = App(Path(folder) / "test.sqlite3", Router(upstream))
            app.update_keys({"groq": "fake"})
            project = app.post("/api/projects", {"title": "Фото и поиск"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            chat = app.post("/api/chats", {"project": project})["id"]
            source = {"title": "Python", "url": "https://www.python.org/downloads/", "snippet": "Versions"}
            with (patch("devchat.conversation.search", return_value=[source]) as search,
                  patch("devchat.web_search.read_page", return_value="Latest stable release")):
                answer = app.post_message(chat, "Найди в интернете информацию об этом фото", "auto", "photo-test")[-1]
            search.assert_called_once_with("Python official release", before_request=ANY)
            self.assertEqual([call.args[0] for call in upstream.call_args_list], [CODE, CODE])
            self.assertIn("Latest stable release", upstream.call_args.args[2][-1]["content"][0]["text"])
            self.assertEqual(answer["sources"][0]["url"], source["url"])

    def test_gemini_count_increments_only_on_gemini_and_survives_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "test.sqlite3"
            send = Mock(side_effect=["Ответ Groq", UpstreamError(429), "Ответ Gemini"])
            app = App(filename, Router(send))
            app.update_keys({"groq": "fake", "gemini": "fake"})
            project = app.post("/api/projects", {"title": "Квоты"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            app.post(f"/api/projects/{project}/gemini-reserve", {"enabled": True})
            chat = app.post("/api/chats", {"project": project})["id"]
            winter_reset = datetime(2026, 12, 18, 8, tzinfo=timezone.utc).timestamp()
            with patch("devchat.application.pacific_quota_window", return_value=("2026-12-17", winter_reset)):
                app.post_message(chat, "Первый вопрос", "daily")
                self.assertEqual(app.state()["gemini_usage"]["used"], 0)
                app.post_message(chat, "Второй вопрос", "daily")
                reopened = App(filename)
                self.assertEqual(reopened.state()["gemini_usage"], {
                    "limit": 500, "used": 1, "remaining": 499, "reset_at": winter_reset,
                })
                self.assertEqual([call.args[0] for call in send.call_args_list], [FAST, FAST, GEMINI])
            with patch("devchat.application.pacific_quota_window", return_value=("2026-12-18", winter_reset + 86400)):
                self.assertEqual(reopened.state()["gemini_usage"]["used"], 0)

    def test_selected_gemini_is_used_and_has_its_own_quota(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "test.sqlite3"
            custom = "gemini-3.8-flash"
            day, _ = pacific_quota_window()
            app = App(filename)
            with app.db() as db:
                db.execute("INSERT INTO gemini_daily_usage VALUES (?, 3)", (day,))
            with self.assertRaisesRegex(ChatError, "бесплатную"):
                app.post("/api/gemini/model", {"model": "gemini-4-carbon"})
            app.post("/api/gemini/model", {"model": custom})
            send = Mock(side_effect=[UpstreamError(429), "Ответ Gemini"])
            app = App(filename, Router(send))
            self.assertEqual(app.state()["gemini_model"], custom)
            app.update_keys({"groq": "fake", "gemini": "fake"})
            project = app.post("/api/projects", {"title": "Квоты по моделям"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            app.post(f"/api/projects/{project}/gemini-reserve", {"enabled": True})
            chat = app.post("/api/chats", {"project": project})["id"]
            answer = app.post_message(chat, "Короткий вопрос", "daily")[-1]
            self.assertEqual(answer["model"], f"gemini · {custom}")
            self.assertEqual([call.args[0] for call in send.call_args_list], [FAST, ("gemini", custom)])
            self.assertEqual(app.state()["gemini_usage"]["remaining"], 19)
            app.post("/api/gemini/model", {"model": GEMINI[1]})
            self.assertEqual(app.state()["gemini_usage"]["used"], 3)

    def test_gemini_permission_is_per_project_and_default_off(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "test.sqlite3"
            send = Mock(side_effect=["Первый ответ Groq", UpstreamError(429), "Второй ответ Groq"])
            app = App(filename, Router(send))
            app.update_keys({"groq": "fake", "gemini": "fake"})
            self.assertEqual(app.state()["projects"][0]["gemini_reserve"], 0)
            blocked = app.post("/api/projects", {"title": "Без разрешения"})["id"]
            permitted = app.post("/api/projects", {"title": "Разрешённый резерв"})["id"]
            for project in (blocked, permitted):
                app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            app.post(f"/api/projects/{blocked}/share-history", {"enabled": True})
            app.post(f"/api/projects/{permitted}/gemini-reserve", {"enabled": True})
            chat = app.post("/api/chats", {"project": blocked})["id"]
            app.post_message(chat, "Предыдущее сообщение", "daily")
            answer = app.post_message(chat, "Новый вопрос", "daily")[-1]
            self.assertEqual([call.args[0] for call in send.call_args_list], [FAST, FAST, SMART])
            self.assertIn("Предыдущее сообщение", [item["content"] for item in send.call_args.args[2]])
            self.assertEqual(answer["model"], " · ".join(SMART))
            self.assertEqual(app.state()["gemini_usage"]["used"], 0)
            allowed = Mock(side_effect=[UpstreamError(429), "Ответ Gemini"])
            app = App(filename, Router(allowed))
            app.update_keys({"groq": "fake", "gemini": "fake"})
            chat = app.post("/api/chats", {"project": permitted})["id"]
            app.post_message(chat, "Публичный вопрос", "daily")
            self.assertEqual([call.args[0] for call in allowed.call_args_list], [FAST, GEMINI])

    def test_online_project_minimizes_data_until_explicitly_allowed(self):
        with tempfile.TemporaryDirectory() as folder:
            send = Mock(return_value="Тест")
            app = App(Path(folder) / "test.sqlite3", Router(send))
            app.update_keys({"groq": "fake"})
            project = app.post("/api/projects", {"title": "Минимум данных"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            chat = app.post("/api/chats", {"project": project})["id"]
            app.post_message(chat, "Прошлый вопрос", "daily")
            fresh = "Какая последняя стабильная версия Rust?"
            with patch("devchat.conversation.search") as search:
                app.post_message(chat, fresh, "auto")
                search.assert_not_called()
            sent = send.call_args.args[2]
            self.assertEqual([message["content"] for message in sent[1:]], [fresh])
            self.assertEqual(len(app.messages(chat)), 4)
            with self.assertRaisesRegex(ChatError, "личные данные"):
                app.post_message(chat, "ИИН: 123456789012", "auto")
            self.assertEqual(send.call_count, 2)
            self.assertEqual(len(app.messages(chat)), 4)

    def test_gemini_permission_revoked_before_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            def send(route, *_args):
                if route == FAST:
                    app.post(f"/api/projects/{project}/gemini-reserve", {"enabled": False})
                    raise UpstreamError(429)
                self.assertEqual(route, SMART)
                return "Запасная Groq"

            app = App(Path(folder) / "test.sqlite3", Router(send))
            app.update_keys({"groq": "fake", "gemini": "fake"})
            project = app.post("/api/projects", {"title": "Отзыв разрешения"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            app.post(f"/api/projects/{project}/gemini-reserve", {"enabled": True})
            chat = app.post("/api/chats", {"project": project})["id"]
            self.assertEqual(app.post_message(chat, "Вопрос", "daily")[-1]["model"], " · ".join(SMART))
            self.assertEqual(app.state()["gemini_usage"]["used"], 0)

    def test_gemini_reset_uses_pacific_summer_and_winter_midnight(self):
        for month, hour in ((7, 7), (12, 8)):
            with self.subTest(month=month):
                now = datetime(2026, month, 18, hour - 1, tzinfo=timezone.utc)
                day, reset = pacific_quota_window(now)
                self.assertEqual(day, f"2026-{month:02d}-17")
                self.assertEqual(reset, datetime(2026, month, 18, hour, tzinfo=timezone.utc).timestamp())

    def test_saved_free_openrouter_model_is_used_after_groq_429(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "test.sqlite3"
            model = "z-ai/glm-5.3:free"
            app = App(filename)
            with self.assertRaisesRegex(ChatError, "бесплатную"):
                app.post("/api/openrouter/model", {"model": "z-ai/glm-5.3"})
            app.post("/api/openrouter/model", {"model": model})
            upstream = Mock(side_effect=[UpstreamError(429), "Ответ резерва"])
            app = App(filename, Router(upstream))
            app.update_keys({"groq": "fake", "openrouter": "fake"})
            project = app.post("/api/projects", {"title": "Резерв"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            chat = app.post("/api/chats", {"project": project})["id"]
            answer = app.post_message(chat, "Переведи: Начать урок", "auto")[-1]
            self.assertEqual([call.args[0] for call in upstream.call_args_list], [FAST, ("openrouter", model)])
            self.assertEqual(answer["model"], f"openrouter · {model}")
            self.assertEqual(answer["fallback"], 1)

    def test_official_catalogs_and_explicit_url_bypass_search_engine(self):
        from devchat.web_search import DOTNET_DOWNLOADS, PYTHON_DOWNLOADS

        with tempfile.TemporaryDirectory() as folder:
            upstream = Mock(return_value="Версия .NET указана в [1].")
            app = App(Path(folder) / "test.sqlite3", Router(upstream))
            app.update_keys({"groq": "fake"})
            project = app.post("/api/projects", {"title": "Источники"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            for query, url in (
                ("Какая последняя стабильная версия .NET?", DOTNET_DOWNLOADS),
                ("Какая последняя стабильная версия Python?", PYTHON_DOWNLOADS),
                ("Прочитай https://example.org/release и объясни.", "https://example.org/release"),
            ):
                with self.subTest(query=query):
                    app.post(f"/api/projects/{project}/auto-search", {"enabled": not query.startswith("Прочитай")})
                    chat = app.post("/api/chats", {"project": project})["id"]
                    with (patch("devchat.conversation.search") as search,
                          patch("devchat.prompts.date") as clock,
                          patch("devchat.web_search.read_page", return_value="Stable release: 99.1.0") as read):
                        clock.today.return_value = date(2026, 12, 18)
                        answer = app.post_message(chat, query, "auto")[-1]
                        search.assert_not_called()
                        read.assert_called_once_with(url)
                    self.assertIn("Stable release: 99.1.0", upstream.call_args.args[2][-1]["content"])
                    self.assertIn("Текущая локальная дата компьютера: 2026-12-18.", upstream.call_args.args[2][0]["content"])
                    self.assertEqual(answer["sources"][0]["url"], url)

    def test_fresh_query_searches_only_current_text_and_saves_source_links(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "test.sqlite3"
            upstream = Mock(return_value="Проверь [1].")
            app = App(filename, Router(upstream))
            app.update_keys({"groq": "fake"})
            project = app.post("/api/projects", {"title": "Поиск"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            app.post(f"/api/projects/{project}/auto-search", {"enabled": True})
            chat = app.post("/api/chats", {"project": project})["id"]
            query = "Какая последняя стабильная версия Rust?"
            sources = [{"title": "Rust", "url": "https://www.rust-lang.org/", "snippet": "Versions"}]
            with (patch("devchat.conversation.search", return_value=sources) as search,
                  patch("devchat.web_search.read_page", return_value="Latest Rust release: Rust 1.99.1. Contact admin@example.org") as read):
                app.post_message(chat, "Что такое функция?", "auto")
                search.assert_not_called()
                app.post_message(chat, query, "auto")
                search.assert_called_once_with(query, before_request=ANY)
                read.assert_called_once_with(sources[0]["url"])
            self.assertIn("[1] Rust", upstream.call_args.args[2][-1]["content"])
            self.assertIn("Latest Rust release: Rust 1.99.1", upstream.call_args.args[2][-1]["content"])
            self.assertNotIn("admin@example.org", upstream.call_args.args[2][-1]["content"])
            self.assertEqual(App(filename).messages(chat)[-1]["sources"], [
                {"title": sources[0]["title"], "url": sources[0]["url"]},
            ])

    def test_page_reader_does_not_connect_to_private_address(self):
        from devchat.web_search import read_page

        with (patch("devchat.web_search.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("192.168.1.10", 443))]),
              patch("devchat.web_search.http.client.HTTPSConnection") as connect):
            self.assertEqual(read_page("https://public.example/"), "")
            connect.assert_not_called()
        with (patch("devchat.web_search.socket.getaddrinfo", return_value=[(10, 1, 6, "", ("64:ff9b::7f00:1", 443))]),
              patch("devchat.web_search.http.client.HTTPSConnection") as connect):
            self.assertEqual(read_page("https://public.example/"), "")
            connect.assert_not_called()

    def test_delete_removes_only_selected_chat_and_never_reuses_id(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "test.sqlite3"
            app = App(filename)
            keep = app.post("/api/chats", {"project": 1})["id"]
            remove = app.post("/api/chats", {"project": 1})["id"]
            app.post_message(keep, "Сохранить", "fast")
            app.post_message(remove, "Удалить", "fast")
            app.active.add(remove)
            with self.assertRaisesRegex(ChatError, "Дождись ответа"):
                app.post(f"/api/chats/{remove}/delete", {})
            self.assertEqual(len(app.messages(remove)), 2)
            app.active.remove(remove)
            self.assertEqual(app.post(f"/api/chats/{remove}/delete", {}), {"ok": True})
            app = App(filename)
            self.assertEqual(app.messages(remove), [])
            self.assertEqual(len(app.messages(keep)), 2)
            self.assertEqual([chat["id"] for chat in app.state()["chats"]], [keep])
            self.assertGreater(app.post("/api/chats", {"project": 1})["id"], remove)

    def test_auto_selects_profile_and_reports_answering_model(self):
        with tempfile.TemporaryDirectory() as folder:
            upstream = Mock(return_value="Ответ модели")
            app = App(Path(folder) / "test.sqlite3", Router(upstream))
            app.update_keys({"groq": "fake"})
            project = app.post("/api/projects", {"title": "Авто"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            for prompt, mode, route in (
                ("Напиши функцию сложения на Python", "python", CODE),
                ("Напиши функцию сложения на C#", "csharp", CODE),
                ("Переведи на казахский: Начать урок", "daily", FAST),
                ("Объясни рекурсию простыми словами", "explain", SMART),
            ):
                with self.subTest(mode=mode):
                    chat = app.post("/api/chats", {"project": project})["id"]
                    response = app.post(f"/api/chats/{chat}/messages", {"text": prompt, "mode": "auto"})
                    self.assertEqual(upstream.call_args.args[0], route)
                    self.assertEqual(response["messages"][-1]["mode"], mode)
                    self.assertEqual(response["messages"][-1]["model"], " · ".join(route))

    def test_api_key_rejected_before_history_and_upstream(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "test.sqlite3"
            upstream = Mock()
            app = App(filename, Router(upstream))
            configured_key = "fake-configured-secret-without-prefix"
            app.update_keys({"groq": configured_key})
            project = app.post("/api/projects", {"title": "Тест"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            for project_id in (1, project):
                chat = app.post("/api/chats", {"project": project_id})["id"]
                for key in ("gsk_fake_test_only_123", "AIza_fake_test_only_123", configured_key):
                    with self.subTest(project=project_id):
                        with self.assertRaisesRegex(ChatError, "API-ключ"):
                            app.post_message(chat, f"Проверка: {key}", "auto")
                        self.assertEqual(app.messages(chat), [])
                        self.assertNotIn(key.encode(), filename.read_bytes())
            upstream.assert_not_called()

    def test_key_format_does_not_depend_on_provider_prefix(self):
        with tempfile.TemporaryDirectory() as folder:
            app = App(Path(folder) / "test.sqlite3")
            key = "new.format~sample/only+123="
            self.assertEqual(app.update_keys({"groq": f"  {key}  "})["providers"], ["groq"])
            self.assertEqual(app.keys["groq"], key)
            with self.assertRaisesRegex(ChatError, "пробелов"):
                app.update_keys({"groq": "first\r\nsecond"})
            self.assertEqual(app.keys["groq"], key)

    def test_project_history_survives_restart_and_stays_separate(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "test.sqlite3"
            upstream = Mock(return_value="Ответ модели")
            app = App(filename, Router(upstream))
            first = app.post("/api/chats", {"project": 1})["id"]
            project = app.post("/api/projects", {"title": "Unity"})["id"]
            second = app.post("/api/chats", {"project": project})["id"]
            app.post_message(first, "Мой закрытый пример", "auto")
            app.post_message(second, "Проверить переключение", "auto")
            app = App(filename, Router(upstream))
            self.assertEqual(app.messages(first)[0]["content"], "Мой закрытый пример")
            self.assertEqual(app.messages(second)[-1]["fallback"], 1)
            upstream.assert_not_called()
            app.update_keys({"groq": "fake"})
            app.post(f"/api/projects/{project}/share-history", {"enabled": True})
            app.post(f"/api/projects/{project}/memory/add", {"note": "Локальная заметка проекта"})
            app.post(f"/api/projects/{project}/share-memory", {"enabled": True})
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            app.post_message(second, "Продолжим работу", "daily")
            messages = upstream.call_args.args[2]
            self.assertEqual([message["role"] for message in messages], ["system", "user"])
            self.assertNotIn("Локальная заметка проекта", messages[0]["content"])
            self.assertEqual(messages[-1]["content"], "Продолжим работу")

            app.post(f"/api/projects/{project}/share-history", {"enabled": True})
            app.post_message(second, "Следующий шаг", "daily")
            sent = [message["content"] for message in upstream.call_args.args[2]]
            self.assertIn("Проверить переключение", sent)
            self.assertNotIn(app.messages(second)[1]["content"], sent)
            self.assertNotIn("Мой закрытый пример", sent)

    def test_delete_project_removes_only_its_chats_and_notes_and_never_reuses_id(self):
        with tempfile.TemporaryDirectory() as folder:
            filename = Path(folder) / "test.sqlite3"
            app = App(filename)
            other = app.post("/api/projects", {"title": "Второй проект"})["id"]
            chats = [app.post("/api/chats", {"project": project})["id"] for project in (1, other)]
            for project, chat in zip((1, other), chats):
                app.post_message(chat, "Пример сообщения", "daily")
                app.post(f"/api/projects/{project}/memory/add", {"note": "Заметка"})
            app.active.add(chats[0])
            with self.assertRaisesRegex(ChatError, "Дождись ответа"):
                app.post("/api/projects/1/delete", {})
            self.assertEqual(len(app.messages(chats[0])), 2)
            app.active.clear()

            self.assertEqual(app.post("/api/projects/1/delete", {}), {"ok": True})
            self.assertIsNone(app.project_notes(1))
            self.assertIsNone(app.export_chat(chats[0]))
            self.assertEqual(len(app.project_notes(other)), 1)
            self.assertEqual(len(app.messages(chats[1])), 2)
            app.post(f"/api/projects/{other}/delete", {})
            app = App(filename)
            self.assertEqual(app.state()["projects"], [])
            self.assertEqual(app.state()["chats"], [])
            replacement = app.post("/api/projects", {"title": "Новый проект"})["id"]
            self.assertGreater(replacement, other)

    def test_history_excerpts_are_bounded_and_filter_private_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            upstream = Mock(return_value="Ответ")
            app = App(Path(folder) / "test.sqlite3", Router(upstream))
            app.update_keys({"groq": "fixture-key"})
            project = app.post("/api/projects", {"title": "Длинный диалог"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            app.post(f"/api/projects/{project}/share-history", {"enabled": True})
            chat = app.post("/api/chats", {"project": project})["id"]
            other = app.post("/api/chats", {"project": project})["id"]
            long_text = "Обсудили реализацию. " + "Очень длинный текст. " * 1200
            with app.db() as db:
                db.executemany(
                    "INSERT INTO messages (chat_id, role, content, used_memory) VALUES (?, 'user', ?, ?)",
                    [(chat, f"Обычный вопрос {n}", 0) for n in range(10)] + [
                        (chat, long_text, 0),
                        (chat, "Личная почта private@example.org", 0),
                        (chat, "Значение fixture-key", 0),
                        (chat, "Ответ с памятью проекта", 1),
                        (chat, "Последнее короткое сообщение", 0),
                        (other, "Отдельный чат", 0),
                    ],
                )
            self.assertEqual(app.state()["chats"][0]["id"], other)
            request = "Новый вопрос"
            app.post_message(chat, request, "daily")
            outgoing = upstream.call_args.args[2]
            self.assertLessEqual(json_size(outgoing), REQUEST_BYTES)
            self.assertIn("Выдержки из ранней переписки", outgoing[1]["content"])
            self.assertIn("Обсудили реализацию.", outgoing[1]["content"])
            self.assertIn("Последнее короткое сообщение", [item["content"] for item in outgoing])
            self.assertEqual(outgoing[-1]["content"], request)
            for excluded in ("private@example.org", "fixture-key", "с памятью проекта", "Отдельный чат"):
                self.assertNotIn(excluded, str(outgoing))
            self.assertIn(long_text, [message["content"] for message in app.messages(chat)])
            chat_states = {item["id"]: item for item in app.state()["chats"]}
            self.assertGreater(chat_states[chat]["last_message_id"], chat_states[other]["last_message_id"])

    def test_online_request_passes_only_own_chat_history(self):
        with tempfile.TemporaryDirectory() as folder:
            upstream = Mock(return_value="Ответ модели")
            app = App(Path(folder) / "test.sqlite3", Router(upstream))
            app.update_keys({"groq": "gsk_fake_test_only_123"})
            first = app.post("/api/chats", {"project": 1})["id"]
            app.post_message(first, "Закрытая задача", "auto")
            project = app.post("/api/projects", {"title": "Публичное"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            second = app.post("/api/chats", {"project": project})["id"]
            result = app.post_message(second, "Переведи: Начать урок", "auto")
            upstream.assert_called_once()
            self.assertEqual(upstream.call_args.args[0], FAST)
            self.assertEqual(len(upstream.call_args.args[2]), 2)
            self.assertEqual(result[-1]["content"], "Ответ модели")

    def test_export_markdown_preserves_order_code_tables_sources_and_privacy(self):
        with tempfile.TemporaryDirectory() as folder:
            long_reply = (
                "Вот длинный разбор на кириллице.\n\n"
                "```python\n"
                "def greet(name: str) -> str:\n"
                "    return f'Привет, {name}!'\n"
                "```\n\n"
                "| Этап | Статус |\n"
                "| --- | --- |\n"
                "| Проверка | Готово |\n\n"
                + ("Дополнительная строка описания.\n" * 40)
            ).strip()
            upstream = Mock(side_effect=[long_reply, "Второй ответ по резерву.", "Ответ второго чата"])
            app = App(Path(folder) / "test.sqlite3", Router(upstream))
            app.update_keys({
                "groq": "gsk_export_secret_1234567890",
                "openrouter": "sk-or-v1-export-secret-123456",
                "gemini": "AIzaExportSecret1234567890",
            })
            app.post("/api/openrouter/model", {"model": "z-ai/glm-5.3:free"})
            app.post("/api/gemini/model", {"model": "gemini-3.8-flash"})
            project = app.post("/api/projects", {"title": "Экспорт"})["id"]
            app.post(f"/api/projects/{project}/cloud", {"cloud": True})
            app.post(f"/api/projects/{project}/memory/add", {"note": "Секретная заметка проекта"})

            empty_chat = app.post("/api/chats", {"project": project})["id"]
            empty_title, empty_md = app.export_chat(empty_chat)
            self.assertEqual(empty_title, "Новый чат")
            self.assertIn("# Новый чат", empty_md)
            self.assertIn("Сообщений пока нет", empty_md)

            first_chat = app.post("/api/chats", {"project": project})["id"]
            sources = [
                {"title": "Документация [Python]", "url": "https://docs.python.org/3/"},
                {"title": "Опасная ссылка", "url": "javascript:alert(1)"},
                {"title": "С паролем", "url": "https://user:pass@example.org/"},
            ]
            with (patch("devchat.conversation.search", return_value=sources),
                  patch("devchat.web_search.read_page", return_value="Python docs")):
                app.post_message(first_chat, "/поиск Разбор кода на кириллице: таблица и функция?", "python")
            app.post_message(first_chat, "Уточни второй шаг", "python")

            second_chat = app.post("/api/chats", {"project": project})["id"]
            app.post_message(second_chat, "Сообщение второго чата", "daily")

            calls_before_export = upstream.call_count
            title_one, md_one = app.export_chat(first_chat)
            title_two, md_two = app.export_chat(second_chat)
            self.assertEqual(upstream.call_count, calls_before_export)

            self.assertTrue(title_one.startswith("/поиск Разбор кода на кириллице"))
            self.assertIn(f"# {title_one}", md_one)
            self.assertIn("## Пользователь", md_one)
            self.assertIn("## Ассистент", md_one)
            self.assertIn("```python\ndef greet(name: str) -> str:\n    return f'Привет, {name}!'\n```", md_one)
            self.assertIn("| Этап | Статус |\n| --- | --- |\n| Проверка | Готово |", md_one)
            self.assertIn("1. [Документация \\[Python\\]](https://docs.python.org/3/)", md_one)
            self.assertNotIn("javascript:alert", md_one)
            self.assertNotIn("user:pass", md_one)
            self.assertLess(md_one.index("Разбор кода на кириллице: таблица и функция?"), md_one.index("Вот длинный разбор"))
            self.assertLess(md_one.index("Вот длинный разбор"), md_one.index("Уточни второй шаг"))
            self.assertLess(md_one.index("Уточни второй шаг"), md_one.index("Второй ответ по резерву."))

            for leaked in (
                "gsk_export_secret_1234567890",
                "sk-or-v1-export-secret-123456",
                "AIzaExportSecret1234567890",
                "z-ai/glm-5.3:free",
                "gemini-3.8-flash",
                "Не приписывай себе реальный личный опыт",
                "Секретная заметка проекта",
                "Сообщение второго чата",
                "Ответ второго чата",
            ):
                self.assertNotIn(leaked, md_one)

            self.assertIn(f"# {title_two}", md_two)
            self.assertIn("Сообщение второго чата", md_two)
            self.assertNotIn("Вот длинный разбор", md_two)
            self.assertNotIn("Уточни второй шаг", md_two)

    def test_export_markdown_closes_unclosed_fence_and_sanitizes_filenames(self):
        md = format_chat_markdown("Тест", [
            {"role": "assistant", "content": "```python\nprint('hi')", "mode": "python", "model": "Демо", "fallback": 0, "sources": []},
            {"role": "user", "content": "Следующий вопрос", "sources": []},
        ])
        self.assertIn("```python\nprint('hi')\n```", md)
        self.assertIn("## Пользователь\n\nСледующий вопрос", md)
        self.assertEqual(safe_export_filename('Кириллица: тест? / 1*2'), "Кириллица тест 1 2.md")
        for title in ("CON", "CON.txt", "LPT1.log", "AUX .заметка", "COM¹.note", "CONOUT$.txt"):
            with self.subTest(title=title):
                self.assertEqual(safe_export_filename(title), "devchat-chat.md")

    def test_export_endpoint_returns_utf8_markdown_and_respects_lan_auth(self):
        with tempfile.TemporaryDirectory() as folder:
            app = App(Path(folder) / "test.sqlite3")
            chat = app.post("/api/chats", {"project": 1})["id"]
            app.post_message(chat, "Привет из кириллицы", "auto")
            with DevChatServer(("127.0.0.1", 0), handler_for(app, "127.0.0.1", "test-password")) as server:
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                port = server.server_port
                auth = {"Authorization": "Basic " + base64.b64encode(b"devchat:test-password").decode()}

                def get(path, headers=None):
                    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    try:
                        connection.request("GET", path, headers=headers or {})
                        response = connection.getresponse()
                        body = response.read()
                        return response.status, dict(response.getheaders()), body
                    finally:
                        connection.close()

                try:
                    self.assertEqual(get(f"/api/chats/{chat}/export")[0], 401)
                    self.assertEqual(get("/api/chats/999999/export", auth)[0], 404)
                    status, headers, body = get(f"/api/chats/{chat}/export", auth)
                    self.assertEqual(status, 200)
                    self.assertEqual(headers["Content-Type"], "text/markdown; charset=utf-8")
                    self.assertIn("filename*=UTF-8''", headers["Content-Disposition"])
                    text = body.decode("utf-8")
                    self.assertIn("# Привет из кириллицы", text)
                    self.assertIn("## Пользователь", text)
                    self.assertIn("## Ассистент", text)

                    with app.db() as db:
                        db.execute("UPDATE chats SET title = ? WHERE id = ?", ("CON.txt", chat))
                    status, headers, body = get(f"/api/chats/{chat}/export", auth)
                    self.assertEqual(status, 200)
                    self.assertIn("filename*=UTF-8''devchat-chat.md", headers["Content-Disposition"])
                    self.assertTrue(body.decode("utf-8").startswith("# CON.txt\n"))
                finally:
                    server.shutdown()
                    worker.join()


if __name__ == "__main__":
    unittest.main()
