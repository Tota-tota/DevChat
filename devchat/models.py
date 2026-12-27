import re


FAST = ("groq", "openai/gpt-oss-20b")
SMART = ("groq", "openai/gpt-oss-120b")
CODE = ("groq", "qwen/qwen3.8-27b")
COMPLEX_CODE = "complex_code"
GLM = ("openrouter", "z-ai/glm-5.3:free")
MODES = {
    COMPLEX_CODE: ("Сложный код", GLM, SMART,
                   "Помогай со сложным кодом. Уточняй допущения, разбирай причины и предлагай способы проверки."),
    "fast": ("Быстрая", FAST, SMART, ""),
    "smart": ("Сильная", SMART, FAST, ""),
    "python": ("Кодинг · Python", CODE, SMART, "Помогай с Python. Объясняй причину ошибки и показывай небольшой рабочий пример."),
    "csharp": ("Кодинг · C#", CODE, SMART, "Помогай с C# и .NET. Указывай зависимости и версию платформы, когда это важно."),
    "daily": ("Повседневка", FAST, SMART, "Отвечай кратко и простыми словами. Для перевода сохраняй смысл и тон."),
    "explain": ("Объясни", SMART, FAST, "Объясняй по шагам простыми словами и приводи короткий пример."),
    "photo": ("Фото", CODE, SMART, "Описывай только то, что видно на приложенном фото. Если текст неразборчив, скажи об этом."),
}
OPENROUTER_FREE_MODELS = {
    "openrouter/free": "Автовыбор бесплатной модели",
    "recursive/flint-v1.1:free": "Flint 1.1 · бесплатно",
    GLM[1]: "GLM 5.3 · бесплатно",
    "nvidia/nemotron-3.5-lightning:free": "Nemotron 3.5 Lightning · бесплатно",
}
RESERVE = ("openrouter", "openrouter/free")
GEMINI = ("gemini", "gemini-3.5-flash-lite")
GEMINI_FREE_MODELS = {
    GEMINI[1]: ("Gemini 3.5 Flash-Lite", 500),
    "gemini-3.1-flash-lite": ("Gemini 3.1 Flash-Lite", 500),
    "gemini-4-hydrogen": ("Gemini 4 Hydrogen", 20),
    "gemini-3.8-flash": ("Gemini 3.8 Flash", 20),
    "gemini-3.6-flash": ("Gemini 3.6 Flash", 20),
    "gemini-3-flash-preview": ("Gemini 3 Flash Preview", 20),
    "gemini-2.5-flash-lite": ("Gemini 2.5 Flash-Lite", 20),
    "gemma-4-26b-a4b-it": ("Gemma 4 26B", 14400),
    "gemma-4-31b-it": ("Gemma 4 31B", 14400),
}


def choose_mode(text, previous, requested):
    if requested != "auto":
        return requested
    text = text.casefold().strip()
    if re.search(r"^\s*(?:пожалуйста[, ]+)?(?:переведи|перевод|translate|сократи|посчитай)\b", text):
        return "daily"
    if re.search(r"(?<!\w)c\s*#|\bc\s*sharp\b|\bси\s*шарп\b|\.net\b|\blinq\b|\busing\s+system\b", text):
        return "csharp"
    if re.search(r"\b(?:python\d*|питон\w*|пайтон\w*|django|pandas|traceback)\b|\bdef\s+\w+\s*\(", text):
        return "python"
    if _is_follow_up(text, previous):
        return previous
    if re.search(r"объясни|простыми словами|что такое|как работает|\bexplain\b", text):
        return "explain"
    if len(text) > 900 or re.search(r"архитектур|отлад|ошибк|рефактор|разбер|проанализ|тест|debug|exception", text):
        return "smart"
    if len(text) < 90 or re.search(r"перевед|перевод|сократи|посчитай|translate|rename", text):
        return "daily"
    return "smart"


def _is_follow_up(text, previous):
    return previous in MODES and len(text) < 160 and re.match(
        r"а\s|почему\b|как именно\b|продолж|покажи пример|объясни\s+(?:это|ещ[её])\b", text
    )
