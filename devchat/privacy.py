import re


SENSITIVE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"\b(?:sk-or-v1-|sk-|gsk_|ghp_|github_pat_|AIza|AKIA)[\w-]{12,}|"
    r"\b(?:password|api[_ -]?key|secret|пароль|токен)\s*[:=]\s*\S{4,}|"
    r"\b(?:иин|бин|iin|номер\s+(?:карты|паспорта))\s*[:=]?\s*[a-zа-я0-9-]*\d{4,}|"
    r"[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?:\+7|(?<!\d)8)[\s(-]*\d(?:[\s()-]*\d){9}(?!\d)",
    re.I,
)
API_KEY = re.compile(
    r"\b(?:gsk_|sk-|AIza|ghp_|github_pat_|AKIA)[\w-]{12,}"
    r"|[?&](?:api[_-]?key|access_token|auth_token|password|client_secret|signature)=[^\s&#]+",
    re.I,
)


def contains_api_key(text, keys):
    return API_KEY.search(text) is not None or any(key in text for key in keys.values() if key)


def redact_api_keys(text, keys):
    text = API_KEY.sub("[секрет скрыт]", text)
    for key in sorted((key for key in keys.values() if key), key=len, reverse=True):
        text = text.replace(key, "[секрет скрыт]")
    return text
