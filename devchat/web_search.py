"""Search public snippets without sending chat history or provider credentials."""

import re
import http.client
import ipaddress
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from xml.etree import ElementTree
from concurrent.futures import ThreadPoolExecutor

from .upstream import NoRedirect


OPENER = urllib.request.build_opener(NoRedirect)
FRESH_QUERY = re.compile(
    r"\b(?:сегодн\w*|актуальн\w*|новост\w*|новейш\w*|свеж\w*|latest|current|today)\b"
    r"|последн\w*\s+(?:(?:стабильн\w*|доступн\w*)\s+)?(?:верс\w*|релиз\w*|новост\w*)"
    r"|(?:цен\w*|курс\w*|погод\w*|верси\w*|релиз\w*)[^.!?\n]{0,50}\bсейчас\b"
    r"|\bсейчас\b[^.!?\n]{0,50}(?:цен\w*|курс\w*|погод\w*|верси\w*|релиз\w*)"
    r"|(?:найди|поищи|проверь)\s+(?:(?:в\s+)?(?:интернет\w*|вебе|онлайн)|на\s+\S+\.[a-zа-я]{2,})"
    r"|^\s*/поиск\s+",
    re.I,
)
DOTNET_DOWNLOADS = "https://dotnet.microsoft.com/en-us/download/dotnet"
PYTHON_DOWNLOADS = "https://www.python.org/downloads/"
HTTPS_LINK = re.compile(r'https://[^\s<>"\x27]+', re.I)
OPEN_LINK = re.compile(r"\b(?:открой|прочитай|посмотри|проверь|изучи|open|read|check)\b", re.I)
EXPLICIT_SEARCH = re.compile(
    r"^\s*/поиск\s+|\b(?:найди|поищи|проверь)\s+(?:в\s+)?(?:интернет\w*|вебе|онлайн)\b",
    re.I,
)


def direct_sources(query, *, automatic=True):
    matches = HTTPS_LINK.findall(query)
    if matches and ((automatic and FRESH_QUERY.search(query)) or OPEN_LINK.search(query)
                    or HTTPS_LINK.fullmatch(query.strip())):
        entries = {}
        for match in matches[:3]:
            url = result_url(match.rstrip(".,;!?)\u005d}"))
            if url and urllib.parse.urlsplit(url).scheme == "https":
                entries[url] = {"title": url, "url": url, "snippet": ""}
        return list(entries.values())
    entries = []
    if automatic and FRESH_QUERY.search(query):
        if (re.search(r"(?<!\w)\.net\b|\bdotnet\b", query, re.I)
                and re.search(r"верс\w*|релиз\w*|\brelease\b|\bversion\b", query, re.I)):
            entries.append({"title": "Microsoft — официальный каталог .NET", "url": DOTNET_DOWNLOADS, "snippet": ""})
        if re.search(
            r"\b(?:верси\w*|релиз\w*)\s+(?:python|питон\w*|пайтон\w*)\b"
            r"|\bpython\s+(?:(?:stable|latest|current)\s+)*(?:version|release)\b"
            r"|\b(?:version|release)\s+(?:of\s+)?python\b",
            query, re.I,
        ):
            entries.append({"title": "Python.org — официальный каталог релизов", "url": PYTHON_DOWNLOADS, "snippet": ""})
    return entries


def result_url(href):
    try:
        parsed = urllib.parse.urlsplit(href)
        if parsed.path == "/l/" and parsed.hostname in {None, "duckduckgo.com", "html.duckduckgo.com"}:
            parsed = urllib.parse.urlsplit(urllib.parse.parse_qs(parsed.query).get("uddg", [""])[0])
        if (parsed.scheme in {"https", "http"} and parsed.hostname and not parsed.username
                and not parsed.password and len(parsed.geturl()) <= 2048):
            return parsed.geturl()
    except ValueError:
        return None
    return None


class Results(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items = []
        self.field = None
        self.parts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "a" and "result__a" in classes:
            self.field = "title"
            self.parts = []
            self.items.append({"url": result_url(attrs.get("href", "")), "title": "", "snippet": ""})
        elif self.items and tag == "a" and "result__snippet" in classes:
            self.field = "snippet"
            self.parts = []

    def handle_data(self, data):
        if self.field:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.field:
            limit = 220 if self.field == "title" else 520
            self.items[-1][self.field] = " ".join("".join(self.parts).split())[:limit]
            self.field = None


def duckduckgo_results(query):
    url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query, "kl": "ru-ru"})
    request = urllib.request.Request(url, headers={"User-Agent": "DevChat/1.1"})
    try:
        with OPENER.open(request, timeout=8) as response:
            parser = Results()
            parser.feed(response.read(512 * 1024).decode("utf-8", errors="replace"))
    except (OSError, ValueError):
        parser = Results()
    return parser.items


def usable_results(entries):
    found = {}
    for entry in entries:
        if entry["url"] and entry["title"] and entry["snippet"]:
            found.setdefault(entry["url"], entry)
    return list(found.values())[:5]


def keyword_query(query):
    if re.search(r"верс\w*|релиз\w*", query, re.I):
        identifiers = re.findall(r"[A-Za-z][A-Za-z0-9.+#-]*", query)
        if identifiers:
            return " ".join(identifiers[:8]) + " latest stable release"
    filler = set(
        "а бы в где дай для должен есть и или как какая какие какой классные могу мог мне на "
        "найди о об пожалуйста поищи посмотри посоветуй сегодня чтобы это я хороший хорошие "
        "интернете вебе онлайн можно проверить расскажи узнать подскажи что посмотреть".split()
    )
    words = re.findall(r"[\w]+(?:[.+#-][\w.+#-]*)?", query.casefold())
    keywords = list(dict.fromkeys(word.strip(".") for word in words if word.strip(".") not in filler))[:8]
    if set(keywords).intersection({"аниме", "фильм", "фильмы", "сериал", "сериалы"}):
        if re.search(r"посмотр\w*|посовет\w*|порекоменд\w*", query, re.I):
            keywords.extend(word for word in ("рекомендации", "что", "посмотреть") if word not in keywords)
    return " ".join(keywords)


def search(text, *, before_request=None):
    query = re.sub(r"^\s*/поиск\s+", "", text, flags=re.I).strip()[:350]
    def lookup(provider, phrase):
        if before_request is not None:
            before_request()
        return usable_results(provider(phrase))

    found = lookup(duckduckgo_results, query) or lookup(rss_results, query)
    if found:
        return found
    shorter = keyword_query(query)
    if shorter and shorter.casefold() != query.casefold():
        return lookup(rss_results, shorter)
    return []


def rss_results(query):
    url = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": query, "format": "rss"})
    request = urllib.request.Request(url, headers={"User-Agent": "DevChat/1.1"})
    try:
        with OPENER.open(request, timeout=8) as response:
            raw = response.read(256 * 1024).decode("utf-8-sig")
        if "<!DOCTYPE" in raw.upper() or "<!ENTITY" in raw.upper():
            return []
        root = ElementTree.fromstring(raw)
    except (OSError, ValueError, ElementTree.ParseError):
        return []
    return [
        {
            "url": result_url(item.findtext("link", "")),
            "title": " ".join(item.findtext("title", "").split())[:220],
            "snippet": " ".join(item.findtext("description", "").split())[:520],
        }
        for item in root.findall("./channel/item")
    ]


class PageText(HTMLParser):
    ignored = {"script", "style", "noscript", "template", "svg", "nav", "footer"}

    def __init__(self):
        super().__init__()
        self.skipped = []
        self.main = None
        self.body = []
        self.primary = []

    def handle_starttag(self, tag, attrs):
        if tag in self.ignored:
            self.skipped.append(tag)
        if not self.skipped:
            if tag in {"main", "article"} and self.main is None:
                self.main = tag
            if tag in {"p", "li", "br", "tr", "div", "h1", "h2", "h3"}:
                self.handle_data("\n")

    def handle_endtag(self, tag):
        if self.skipped:
            if tag == self.skipped[-1]:
                self.skipped.pop()
            return
        if tag == self.main:
            self.main = None

    def handle_data(self, data):
        if not self.skipped:
            self.body.append(data)
            if self.main:
                self.primary.append(data)

    def text(self):
        raw = "".join(self.primary).strip() or "".join(self.body)
        return "\n".join(line for part in raw.splitlines() if (line := " ".join(part.split())))[:2600]


def public_address(host):
    for entry in socket.getaddrinfo(host, 443, family=socket.AF_INET, type=socket.SOCK_STREAM):
        address = ipaddress.ip_address(entry[4][0])
        address = getattr(address, "ipv4_mapped", None) or address
        if address.version == 4 and address.is_global and not address.is_multicast and not address.is_reserved:
            return str(address)
    return None


def read_page(url):
    connection = None
    try:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https" or parsed.port not in (None, 443) or parsed.username or parsed.password:
            return ""
        host = parsed.hostname
        if not host or host.endswith((".local", ".localhost", ".internal")) or "." not in host:
            return ""
        address = public_address(host)
        if address is None:
            return ""
        # Connect to the checked address while TLS still verifies the original hostname.
        connection = http.client.HTTPSConnection(host, timeout=4)
        connection._create_connection = lambda _destination, timeout, *args: socket.create_connection(
            (address, 443), timeout, *args
        )
        target = urllib.parse.urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
        connection.request("GET", target, headers={"User-Agent": "DevChat/1.1", "Accept": "text/html,text/plain"})
        with connection.getresponse() as response:
            return _read_page_response(response)
    except (OSError, ValueError, LookupError, http.client.HTTPException):
        return ""
    finally:
        if connection is not None:
            connection.close()


def _read_page_response(response):
    content_type = response.headers.get_content_type()
    if response.status != 200 or content_type not in {"text/html", "application/xhtml+xml", "text/plain"}:
        return ""
    deadline = time.monotonic() + 5
    chunks = bytearray()
    while len(chunks) < 384 * 1024 and time.monotonic() < deadline:
        chunk = response.read1(min(16384, 384 * 1024 - len(chunks)))
        if not chunk:
            break
        chunks.extend(chunk)
    contents = chunks.decode(response.headers.get_content_charset() or "utf-8", errors="replace")
    if content_type == "text/plain":
        return contents.strip()[:2600]
    parser = PageText()
    parser.feed(contents)
    return parser.text()


def read_sources(results, query, *, before_request=None):
    sites = {name.casefold().removeprefix("www.") for name in re.findall(
        r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b", query, flags=re.I
    )}

    def priority(entry):
        url = urllib.parse.urlsplit(entry["url"])
        host = (url.hostname or "").removeprefix("www.")
        return (host not in sites, url.path in {"", "/"})

    selected = sorted(results, key=priority)[:3]
    if not selected:
        return results
    def load_page(url):
        if before_request is not None:
            before_request()
        return read_page(url)

    with ThreadPoolExecutor(max_workers=len(selected)) as executor:
        pages = list(executor.map(load_page, (entry["url"] for entry in selected)))
    page_texts = {entry["url"]: page for entry, page in zip(selected, pages) if page}
    return [{**entry, "page": page_texts.get(entry["url"], "")} for entry in results]
