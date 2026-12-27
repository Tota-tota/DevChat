import email.utils
import re
import threading
import time

from .models import (
    CODE, COMPLEX_CODE, FAST, GEMINI, GEMINI_FREE_MODELS, GLM, MODES,
    OPENROUTER_FREE_MODELS, RESERVE, SMART,
)
from .privacy import SENSITIVE, contains_api_key
from .upstream import ChatError, UpstreamError, complete


def retry_seconds(value):
    if value:
        try:
            return max(1, int(value))
        except ValueError:
            try:
                return max(1, email.utils.parsedate_to_datetime(value).timestamp() - time.time())
            except (ValueError, TypeError, OverflowError):
                return 60
    return 60


def request_reset_seconds(value):
    units = {"d": 86400, "h": 3600, "m": 60, "s": 1, "ms": 0.001}
    if not value or len(value) > 64:
        return None
    parts = re.findall(r"(\d{1,8}(?:\.\d{1,6})?)(ms|[dhms])", value)
    if parts and "".join(number + unit for number, unit in parts) == value:
        return sum(float(number) * units[unit] for number, unit in parts)
    return None


class Router:
    def __init__(self, send=None):
        self.send = send
        self.paused = {}
        self.groq_limits = {}
        self.lock = threading.Lock()

    def record_limits(self, model, headers, status):
        remaining = headers.get("x-ratelimit-remaining-requests", "").strip()
        remaining = int(remaining) if re.fullmatch(r"[0-9]{1,9}", remaining) else None
        reset = request_reset_seconds(headers.get("x-ratelimit-reset-requests", "").strip())
        retry = headers.get("Retry-After") if status == 429 else None
        if remaining is None and reset is None and retry is None:
            return
        now = time.time()
        with self.lock:
            self.groq_limits[model] = {
                "remaining": remaining,
                "reset_at": now + reset if reset is not None else None,
                "retry_at": now + retry_seconds(retry) if retry else None,
                "updated_at": now,
            }

    def limits(self):
        with self.lock:
            return [{"model": model, **self.groq_limits.get(model, {})} for _, model in (FAST, SMART, CODE)]

    def clear_groq_limits(self):
        with self.lock:
            self.groq_limits.clear()
            for route in (FAST, SMART, CODE):
                self.paused.pop(route, None)

    def answer(self, mode, keys, messages, reserve_model=RESERVE[1], on_gemini_attempt=None,
               gemini_model=GEMINI[1], image=None, online_check=None):
        messages = _prepare_messages(mode, keys, messages, image)
        _, primary, _, _ = MODES[mode]
        if image:
            primary = CODE
        fast = primary == FAST
        routes, gemini = _model_routes(mode, primary, keys, reserve_model, gemini_model, image)
        errors = []
        failed_keys = set()
        deadline = time.monotonic() + (30 if fast else 60)
        for route in routes:
            if not _route_available(route, gemini, errors, failed_keys):
                continue
            remaining = deadline - time.monotonic()
            if remaining < 1:
                break
            if self._route_paused(route):
                errors.append((route, UpstreamError(429)))
                continue
            try:
                _require_online(online_check)
                if not _allow_gemini_attempt(route, gemini, on_gemini_attempt):
                    continue
                timeout = min(remaining, 12 if fast else 25)
                answer = self._send_answer(route, keys[route[0]], messages, timeout)
                return answer, f"{route[0]} · {route[1]}", route != primary
            except UpstreamError as error:
                errors.append((route, error))
                if not self._can_try_next(mode, route, error, failed_keys):
                    break
        raise _unavailable_error(mode, keys, errors)

    def _route_paused(self, route):
        with self.lock:
            pause = self.paused.get(route, 0)
        return pause > time.monotonic()

    def _send_answer(self, route, key, messages, timeout):
        if self.send is None:
            return complete(route, key, messages, timeout, self.record_limits)
        return self.send(route, key, messages, timeout)

    def _can_try_next(self, mode, route, error, failed_keys):
        if mode == COMPLEX_CODE and route == GLM:
            _require_glm_fallback(error, route)
        if error.status in {400, 413, 422} and not error.code:
            return False
        if error.status == 401:
            failed_keys.add(route[0])
        if error.status == 429:
            with self.lock:
                self.paused[route] = time.monotonic() + retry_seconds(error.retry)
        return True


def _prepare_messages(mode, keys, messages, image):
    if any(SENSITIVE.search(message["content"]) or contains_api_key(message["content"], keys)
           for message in messages):
        raise ChatError("В истории найден контакт или возможный секрет. "
                        "Начни новый чат и убери эти данные перед отправкой.")
    if not image:
        return messages
    if mode == COMPLEX_CODE:
        raise ChatError("Для вложения выбери режим «Фото» или «Авто».")
    if not keys.get("groq"):
        raise ChatError("Для чтения фото добавь ключ Groq в настройках.")
    return [*messages[:-1], {**messages[-1], "content": [
        {"type": "text", "text": messages[-1]["content"]},
        {"type": "image_url", "image_url": {"url": image}},
    ]}]


def _model_routes(mode, primary, keys, reserve_model, gemini_model, image):
    if reserve_model not in OPENROUTER_FREE_MODELS:
        raise ChatError("Выбери бесплатную модель OpenRouter в настройках.")
    if gemini_model not in GEMINI_FREE_MODELS:
        raise ChatError("Выбери бесплатную модель Gemini в настройках.")
    gemini = ("gemini", gemini_model)
    reserve = ("openrouter", reserve_model)
    _, _, other, _ = MODES[mode]
    candidates = (primary, other) if mode == COMPLEX_CODE else (primary, gemini, reserve, other)
    routes = [route for route in candidates
              if keys.get(route[0]) and (route != gemini or keys.get("groq"))]
    if image:
        routes = [CODE]
    if not routes:
        raise ChatError("Добавь бесплатный ключ Groq или OpenRouter в настройках.")
    return routes, gemini


def _route_available(route, gemini, errors, failed_keys):
    if route[0] in failed_keys:
        return False
    if route == gemini:
        return any(previous[0] == "groq" and error.status == 429 for previous, error in errors)
    return True


def _require_online(online_check):
    if online_check is not None and not online_check():
        raise ChatError("Настройки онлайн-ответов изменились. Проверь разрешения и повтори запрос.")


def _allow_gemini_attempt(route, gemini, callback):
    return route != gemini or callback is None or callback(gemini[1]) is not False


def _require_glm_fallback(error, route):
    unavailable = error.status == 400 and error.code in {"model_not_found", "model_decommissioned"}
    if error.status in {404, 408, 429} or 500 <= error.status <= 599 or unavailable:
        return
    summary = ("OpenRouter отклонил запрос. При таком отказе резерв не используется."
               if error.status != 422 else "Запрос остановлен правилами содержимого.")
    raise ChatError(f"{summary} {error.describe(route)}") from None


def _unavailable_error(mode, keys, errors):
    complex_code = mode == COMPLEX_CODE
    summary = "Бесплатные модели сейчас недоступны."
    if errors and all(error.status == 429 for _, error in errors):
        summary = "Доступные бесплатные варианты исчерпали лимит. Попробуй позже."
    details = "; ".join(error.describe(route) for route, error in errors)
    if complex_code and not keys.get("groq"):
        details += " Для резерва добавь ключ Groq в настройках."
    elif complex_code and not keys.get("openrouter"):
        details += " Для основной модели добавь ключ OpenRouter в настройках."
    return ChatError(f"{summary} {details}".strip())
