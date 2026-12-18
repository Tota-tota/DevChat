import json
import unittest
from io import BytesIO
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError

from devchat.models import CODE, COMPLEX_CODE, FAST, GEMINI, GLM, RESERVE, SMART, choose_mode
from devchat.router import Router
from devchat.upstream import ChatError, UpstreamError, complete


class RouterTests(unittest.TestCase):
    messages = [{"role": "user", "content": "Публичная задача"}]
    keys = {"groq": "fake", "openrouter": "fake"}

    def test_quota_headers_follow_normal_attempts_and_reserve(self):
        upstream_ok = MagicMock()
        upstream_ok.__enter__.return_value = upstream_ok
        upstream_ok.status = 200
        upstream_ok.headers = {
            "x-ratelimit-remaining-requests": "87",
            "x-ratelimit-reset-requests": "2m59.56s",
        }
        upstream_ok.read.return_value = b'{"choices":[{"message":{"content":"OK"}}]}'
        upstream_limited = HTTPError(
            "https://api.groq.com", 429, "Too Many Requests",
            {"Retry-After": "12", "x-ratelimit-remaining-requests": "0",
             "x-ratelimit-reset-requests": "1h2m3s"}, BytesIO(b"{}"),
        )
        router = Router()
        with patch("devchat.upstream.OPENER.open", side_effect=[upstream_limited, upstream_ok]) as send:
            with patch("devchat.router.time.time", return_value=1000):
                self.assertTrue(router.answer("daily", {"groq": "fake"}, self.messages)[2])
            fast, smart, code = router.limits()
            self.assertEqual((fast["remaining"], fast["reset_at"], fast["retry_at"]), (0, 4723, 1012))
            self.assertEqual(smart["remaining"], 87)
            self.assertAlmostEqual(smart["reset_at"], 1179.56)
            self.assertEqual(code, {"model": CODE[1]})
            self.assertEqual(send.call_count, 2)
        router.clear_groq_limits()
        self.assertTrue(all("remaining" not in entry for entry in router.limits()))

    def test_task_profiles_and_coding_fallback(self):
        for mode, primary, reserve in (
            ("python", CODE, SMART), ("csharp", CODE, SMART),
            ("daily", FAST, SMART), ("explain", SMART, FAST),
        ):
            with self.subTest(mode=mode):
                upstream = Mock(side_effect=[UpstreamError(429), "Готово"])
                _, _, fallback = Router(upstream).answer(mode, {"groq": "fake"}, self.messages)
                self.assertEqual([call.args[0] for call in upstream.call_args_list], [primary, reserve])
                self.assertTrue(fallback)

    def test_automatic_model_and_follow_up(self):
        self.assertEqual(choose_mode("Переведи: Начать урок", None, "auto"), "daily")
        self.assertEqual(choose_mode("Разбери архитектуру проекта", None, "auto"), "smart")
        self.assertEqual(choose_mode("А почему?", "smart", "auto"), "smart")
        self.assertEqual(choose_mode("Разбери ошибку", None, "fast"), "fast")
        self.assertEqual(choose_mode("А как исправить?", "python", "auto"), "python")
        self.assertEqual(choose_mode("Напиши пример на C#", "python", "auto"), "csharp")
        self.assertEqual(choose_mode("Напиши пример на Python", None, "explain"), "explain")

    def test_rate_limit_then_free_reserve_and_cooldown(self):
        upstream = Mock(side_effect=[UpstreamError(429, "60"), "Резерв", "Снова резерв"])
        router = Router(upstream)
        result = router.answer("fast", self.keys, self.messages)
        self.assertEqual(result[0], "Резерв")
        self.assertTrue(result[2])
        router.answer("fast", self.keys, self.messages)
        self.assertEqual([call.args[0] for call in upstream.call_args_list], [FAST, RESERVE, RESERVE])

    def test_groq_only_can_switch_models(self):
        upstream = Mock(side_effect=[UpstreamError(429), "Готово"])
        Router(upstream).answer("smart", {"groq": "fake"}, self.messages)
        self.assertEqual([call.args[0] for call in upstream.call_args_list], [SMART, FAST])

    def test_quotas_exhausted(self):
        upstream = Mock(side_effect=UpstreamError(429))
        with self.assertRaisesRegex(ChatError, "исчерпали лимит"):
            Router(upstream).answer("fast", self.keys, self.messages)
        self.assertEqual(upstream.call_count, 3)

    def test_openrouter_checks_free_allowlist_and_zero_price(self):
        import json

        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b'{"choices":[{"message":{"content":"OK"}}]}'
        with patch("devchat.upstream.OPENER.open", return_value=response) as send:
            with self.assertRaises(UpstreamError):
                complete(("openrouter", "z-ai/glm-5.3"), "fake", self.messages, 5)
            send.assert_not_called()
            self.assertEqual(complete(RESERVE, "fake", self.messages, 5), "OK")
            payload = json.loads(send.call_args.args[0].data)
            self.assertEqual(payload["model"], RESERVE[1])
            self.assertEqual(payload["provider"]["max_price"], {"prompt": 0, "completion": 0, "request": 0})
            self.assertTrue(payload["provider"]["zdr"])

    def test_gemini_answers_after_groq_429_with_separate_key(self):
        import json

        limited = HTTPError("https://api.groq.com", 429, "Too Many Requests", {}, BytesIO(b"{}"))
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b'{"candidates":[{"content":{"parts":[{"text":"OK"}]},"finishReason":"STOP"}]}'
        messages = [{"role": "system", "content": "Reply briefly."}, *self.messages]
        with patch("devchat.upstream.OPENER.open", side_effect=[limited, response]) as send:
            result = Router().answer("daily", {"groq": "fake-groq", "gemini": "fake-gemini"}, messages)
        self.assertEqual(result, ("OK", " · ".join(GEMINI), True))
        groq, gemini = [call.args[0] for call in send.call_args_list]
        self.assertEqual(groq.get_header("Authorization"), "Bearer fake-groq")
        self.assertIsNone(gemini.get_header("Authorization"))
        self.assertEqual(gemini.get_header("X-goog-api-key"), "fake-gemini")
        self.assertEqual(gemini.full_url, "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent")
        payload = json.loads(gemini.data)
        self.assertEqual(payload["systemInstruction"]["parts"][0]["text"], "Reply briefly.")
        self.assertNotIn("tools", payload)

    def test_gemini_is_not_used_after_a_non_limit_error(self):
        upstream = Mock(side_effect=[UpstreamError(503), "Ответ Groq"])
        Router(upstream).answer("daily", {"groq": "fake", "gemini": "fake"}, self.messages)
        self.assertEqual([call.args[0] for call in upstream.call_args_list], [FAST, SMART])

    def test_policy_denial_stops_attempts(self):
        upstream = Mock(side_effect=UpstreamError(422))
        with self.assertRaisesRegex(ChatError, "отклонил"):
            Router(upstream).answer("fast", self.keys, self.messages)
        self.assertEqual(upstream.call_count, 1)

    def test_contact_never_reaches_upstream(self):
        upstream = Mock()
        with self.assertRaisesRegex(ChatError, "контакт"):
            Router(upstream).answer("fast", self.keys, [{"role": "user", "content": "user@example.org"}])
        upstream.assert_not_called()


    def test_complex_code_http_routing_and_privacy(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.headers = {}
        response.read.return_value = b'{"choices":[{"message":{"content":"OK"}}]}'
        cases = (
            (None, self.keys, (GLM,)),
            (429, self.keys, (GLM, SMART)),
            (404, self.keys, (GLM, SMART)),
            (503, self.keys, (GLM, SMART)),
            (TimeoutError(), self.keys, (GLM, SMART)),
            (None, {"groq": "fake-groq", "gemini": "fake-google"}, (SMART,)),
            (403, self.keys, (GLM,)),
            (422, self.keys, (GLM,)),
        )
        for status, keys, expected in cases:
            with self.subTest(status=status, routes=expected):
                first = status
                if isinstance(status, int):
                    body = {"error": {"code": status}}
                    if status == 404:
                        body["error"]["message"] = "No endpoints found matching your data policy"
                    first = HTTPError("https://openrouter.ai", status, "", {},
                                      BytesIO(json.dumps(body).encode()))
                with patch("devchat.upstream.OPENER.open", side_effect=(
                    [response] if first is None else [first, response]
                )) as send:
                    if status in (403, 422):
                        with self.assertRaises(ChatError):
                            Router().answer(COMPLEX_CODE, keys, self.messages)
                    else:
                        self.assertEqual(Router().answer(COMPLEX_CODE, keys, self.messages),
                                         ("OK", " · ".join(expected[-1]), expected[-1] != GLM))
                payloads = [json.loads(call.args[0].data) for call in send.call_args_list]
                self.assertEqual([p["model"] for p in payloads], [r[1] for r in expected])
                if expected[0] == GLM:
                    self.assertEqual(payloads[0]["provider"], {
                        "data_collection": "deny", "zdr": True, "allow_fallbacks": False,
                        "require_parameters": True,
                        "max_price": {"prompt": 0, "completion": 0, "request": 0},
                    })

    def test_complex_code_never_retries_groq_or_sends_sensitive_history(self):
        upstream = Mock(side_effect=[UpstreamError(429), UpstreamError(503)])
        with self.assertRaisesRegex(ChatError, r"groq .*HTTP 503"):
            Router(upstream).answer(COMPLEX_CODE, self.keys, self.messages)
        self.assertEqual([call.args[0] for call in upstream.call_args_list], [GLM, SMART])
        upstream.reset_mock()
        with self.assertRaisesRegex(ChatError, "контакт"):
            Router(upstream).answer(COMPLEX_CODE, self.keys,
                [{"role": "assistant", "content": "example@example.com"}, *self.messages])
        upstream.assert_not_called()
        upstream.side_effect = UpstreamError(404)
        with self.assertRaisesRegex(ChatError, "добавь ключ Groq"):
            Router(upstream).answer(COMPLEX_CODE, {"openrouter": "fake"}, self.messages)
        upstream.assert_called_once()
