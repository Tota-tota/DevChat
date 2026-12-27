import re
import urllib.parse

from .models import MODES


_WINDOWS_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED = re.compile(r"(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[1-9¹²³])", re.I)
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")


def safe_export_filename(title):
    cleaned = _WINDOWS_FORBIDDEN.sub(" ", str(title or ""))
    cleaned = " ".join(cleaned.split()).strip(". ")
    cleaned = cleaned[:80].rstrip(". ")
    device_name = cleaned.split(".", 1)[0].rstrip(" ")
    if not cleaned or _WINDOWS_RESERVED.fullmatch(device_name):
        return "devchat-chat.md"
    return cleaned + ".md"


def safe_source_url(raw_url):
    if not isinstance(raw_url, str):
        return None
    candidate = raw_url.strip()
    if not candidate or any(ch in candidate for ch in "\r\n\t"):
        return None
    try:
        parsed = urllib.parse.urlsplit(candidate)
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password:
        return None
    url = parsed.geturl()
    for ch, escaped in ((" ", "%20"), ("(", "%28"), (")", "%29"), ("<", "%3C"), (">", "%3E")):
        url = url.replace(ch, escaped)
    return url


def _close_unclosed_fence(text):
    open_char = None
    open_len = 0
    for line in text.split("\n"):
        match = _FENCE.match(line)
        if not match:
            continue
        marker, tail = match[1], match[2]
        if open_char is None:
            if marker[0] == "`" and "`" in tail:
                continue
            open_char = marker[0]
            open_len = len(marker)
        elif marker[0] == open_char and len(marker) >= open_len and not tail.strip():
            open_char = None
            open_len = 0
    if open_char is None:
        return text
    closing = open_char * open_len
    return f"{text}\n{closing}" if text else closing


def format_chat_markdown(title, messages):
    clean_title = " ".join(str(title or "").split()) or "Новый чат"
    lines = [f"# {clean_title}"]
    if not messages:
        lines.extend(["", "_Сообщений пока нет._"])
        return "\n".join(lines) + "\n"

    for index, message in enumerate(messages):
        if index > 0:
            lines.extend(["", "---"])
        lines.extend(_format_message(message))
    return "\n".join(lines) + "\n"


def _format_message(message):
    role = message.get("role")
    heading = "## Пользователь" if role == "user" else "## Ассистент"
    lines = ["", heading]
    meta = _assistant_metadata(message) if role != "user" else ""
    if meta:
        lines.append(f"_{meta}_")

    body = str(message.get("content") or "").replace("\r\n", "\n").replace("\r", "\n").rstrip()
    if body:
        lines.extend(["", _close_unclosed_fence(body)])
    lines.extend(_format_sources(message.get("sources") or ()))
    return lines


def _assistant_metadata(message):
    mode_key = message.get("mode")
    mode_label = MODES[mode_key][0] if mode_key in MODES else (mode_key or "")
    meta_parts = [
        part for part in (
            mode_label,
            message.get("model") or "",
            "Резерв" if message.get("fallback") else "",
        ) if part
    ]
    meta = " · ".join(meta_parts)
    return meta


def _format_sources(sources):
    lines = []
    valid_sources = []
    for source in sources:
        if not isinstance(source, dict):
            continue
        url = safe_source_url(source.get("url"))
        if not url:
            continue
        label = " ".join(str(source.get("title") or "").split()) or url
        label = label.replace("[", "\\[").replace("]", "\\]")
        valid_sources.append((label, url))

    if valid_sources:
        lines.extend(["", "### Источники веб-поиска", ""])
        for num, (label, url) in enumerate(valid_sources, 1):
            lines.append(f"{num}. [{label}]({url})")
    return lines
