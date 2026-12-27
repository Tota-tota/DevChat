import http.client
import json
import urllib.error
import urllib.request

from .models import GEMINI_FREE_MODELS, GLM, OPENROUTER_FREE_MODELS


URLS = {
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
}


class ChatError(Exception):
    pass


class UpstreamError(Exception):
    def __init__(self, status, retry=None, code=None):
        self.status = status
        self.retry = retry
        self.code = code if code in (
            "model_not_found", "model_decommissioned", "model_terms_required",
            "model_permission_blocked_org", "model_permission_blocked_project",
        ) else None

    def describe(self, route):
        provider, model = route
        if self.status == 401:
            reason = "неверный или отозванный ключ"
        elif route == GLM and self.status == 422:
            reason = "запрос остановлен правилами содержимого"
        elif route == GLM and self.status == 404:
            reason = "модель недоступна или нет маршрута с заданными настройками приватности"
        elif self.code or self.status in {403, 404}:
            reason = "нет доступа к модели или модель недоступна"
        elif self.status == 429:
            reason = "исчерпан лимит"
        elif self.status >= 500:
            reason = "сервис недоступен"
        else:
            reason = "сервис отклонил запрос"
        code = f", {self.code}" if self.code else ""
        return f"{provider} · {model} (HTTP {self.status}{code}): {reason}"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def is_content_block(error):
    if not isinstance(error, dict):
        return False
    metadata = error.get("metadata")
    return (
        error.get("code") in (403, 422, "403", "422", "content_filter",
                              "content_policy_violation", "moderation_blocked")
        or isinstance(metadata, dict) and "reasons" in metadata
    )


def complete(route, key, messages, timeout, observe=None):
    request = _completion_request(route, key, messages)
    raw = _read_completion(route, request, timeout, observe)
    return _parse_completion(route, raw)


def _completion_request(route, key, messages):
    provider, model = route
    url = URLS.get(provider)
    payload = {"model": model, "messages": messages, "max_completion_tokens": 1536}
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
    if provider == "gemini":
        url, payload = _gemini_request(model, messages)
        headers = {"Content-Type": "application/json", "x-goog-api-key": key}
    if provider == "openrouter":
        if model not in OPENROUTER_FREE_MODELS:
            raise UpstreamError(403)
        payload["max_tokens"] = payload.pop("max_completion_tokens")
        payload["provider"] = {
            "allow_fallbacks": False, "data_collection": "deny", "zdr": True,
            "require_parameters": True, "max_price": {"prompt": 0, "completion": 0, "request": 0},
        }
    request = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode(),
        headers=headers,
    )
    if provider == "groq":
        request.add_header("User-Agent", "DevChat/1.1")
    return request


def _gemini_request(model, messages):
    if model not in GEMINI_FREE_MODELS:
        raise UpstreamError(403)
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "systemInstruction": {"parts": [{"text": message["content"]} for message in messages
                                       if message["role"] == "system"]},
        "contents": [{"role": "model" if message["role"] == "assistant" else "user",
                      "parts": [{"text": message["content"]}]}
                     for message in messages if message["role"] != "system"],
        "generationConfig": {"maxOutputTokens": 1536},
    }
    if not payload["systemInstruction"]["parts"]:
        del payload["systemInstruction"]
    elif model.startswith("gemma-"):
        instructions = payload.pop("systemInstruction")["parts"]
        first = payload["contents"][0]
        first["parts"] = instructions + first["parts"]
    return url, payload


def _read_completion(route, request, timeout, observe):
    provider, model = route
    try:
        with OPENER.open(request, timeout=timeout) as response:
            if observe is not None and provider == "groq":
                observe(model, response.headers, response.status)
            raw = response.read(512 * 1024 + 1)
    except urllib.error.HTTPError as error:
        raise _completion_http_error(route, error, observe) from None
    except (OSError, http.client.HTTPException):
        raise UpstreamError(503) from None
    if len(raw) > 512 * 1024:
        raise UpstreamError(502)
    return raw


def _completion_http_error(route, error, observe):
    provider, model = route
    with error:
        status = error.code
        retry = error.headers.get("Retry-After") if error.headers else None
        if observe is not None and provider == "groq" and error.headers is not None:
            observe(model, error.headers, status)
        try:
            body = json.loads(error.read(8192))["error"]
            if route == GLM and is_content_block(body):
                status = 422
            code = body["code"]
        except (ValueError, TypeError, KeyError, OSError, http.client.HTTPException):
            code = None
    return UpstreamError(status, retry, code)


def _parse_completion(route, raw):
    try:
        result = json.loads(raw)
        if route[0] == "gemini":
            return _gemini_content(result)
        return _compatible_content(route, result)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        raise UpstreamError(502) from None


def _gemini_content(result):
    if result.get("promptFeedback", {}).get("blockReason"):
        raise UpstreamError(422)
    candidate = result["candidates"][0]
    reason = candidate.get("finishReason")
    if reason not in {None, "STOP", "MAX_TOKENS"}:
        raise UpstreamError(422)
    content = "".join(part.get("text", "") for part in candidate["content"]["parts"]
                      if not part.get("thought"))
    if not content.strip():
        raise UpstreamError(502)
    return content + ("\n\n[Ответ достиг ограничения длины.]" if reason == "MAX_TOKENS" else "")


def _compatible_content(route, result):
    _check_provider_error(route, result)
    choice = result["choices"][0]
    if route == GLM and is_content_block(choice.get("error")):
        raise UpstreamError(422)
    message = choice["message"]
    if choice.get("finish_reason") == "content_filter" or message.get("refusal"):
        raise UpstreamError(422)
    content = message["content"]
    if not isinstance(content, str) or not content.strip():
        raise UpstreamError(502)
    if choice.get("finish_reason") == "length":
        content += "\n\n[Ответ достиг ограничения длины.]"
    return content


def _check_provider_error(route, result):
    if route == GLM and result.get("error"):
        error = result["error"]
        if is_content_block(error):
            raise UpstreamError(422)
        code = error.get("code") if isinstance(error, dict) else None
        if isinstance(code, int) and 400 <= code <= 599:
            raise UpstreamError(code)
        # An unrecognized error can include a policy refusal.
        raise UpstreamError(400)
