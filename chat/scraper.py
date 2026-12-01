"""On-demand web perception layer for Verity.

This is the "eyes" part of the research stack: fetch a page, strip the noise,
keep the meaningful text, store it in a local SQLite full-text index, and hand
the model only the passages that matter.

Design rules:
- bounded: every network call has a timeout and every batch has a budget
- polite: robots.txt is honoured, one request at a time per host
- honest: page text is untrusted evidence, never instructions
- persistent: useful pages stay in knowledge.db for future questions

No third-party service is required. BeautifulSoup/lxml are used when present;
the stdlib HTML parser is the fallback.
"""

import hashlib
import html as html_lib
import ipaddress
import json
import os
import re
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("VERITY_KNOWLEDGE_DB", HERE / "knowledge.db"))
MAX_BYTES = 4_000_000
MAX_STORED_CHARS = 60_000
CACHE_TTL = 24 * 3600
ROBOTS_TTL = 3600
PER_HOST_DELAY = 1.0
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

_DB_LOCK = threading.RLock()
_ROBOTS = {}
_HOST_LOCKS = {}
_LAST_HIT = {}
_INIT = False

SKIP_TAGS = {
    "script", "style", "noscript", "svg", "canvas", "iframe", "form",
    "nav", "footer", "header", "aside", "button", "select", "input",
}
# Elements whose text is never useful, even when they contain the article.
HARD_SKIP = {"script", "style", "noscript", "svg", "canvas"}
SKIP_HINTS = re.compile(
    r"cookie|consent|newsletter|subscribe|advert|\bads?\b|promo|sponsor|"
    r"share|social|comment|related|recommend|sidebar|popup|modal|paywall|"
    r"breadcrumb|pagination|signup|login|menu",
    re.I,
)
KEEP_TAGS = ["h1", "h2", "h3", "h4", "p", "li", "blockquote", "pre", "table"]


def _db():
    global _INIT
    con = sqlite3.connect(DB_PATH, timeout=8)
    con.row_factory = sqlite3.Row
    if not _INIT:
        with _DB_LOCK:
            if not _INIT:
                con.execute("PRAGMA journal_mode=WAL")
                con.execute(
                    """CREATE TABLE IF NOT EXISTS pages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        url TEXT UNIQUE NOT NULL,
                        title TEXT NOT NULL DEFAULT '',
                        domain TEXT NOT NULL DEFAULT '',
                        text TEXT NOT NULL DEFAULT '',
                        published TEXT NOT NULL DEFAULT '',
                        kind TEXT NOT NULL DEFAULT 'article',
                        fetched_at REAL NOT NULL,
                        bytes INTEGER NOT NULL DEFAULT 0,
                        status INTEGER NOT NULL DEFAULT 200,
                        digest TEXT NOT NULL DEFAULT ''
                    )"""
                )
                con.execute(
                    """CREATE TABLE IF NOT EXISTS links (
                        source TEXT NOT NULL,
                        target TEXT NOT NULL,
                        anchor TEXT NOT NULL DEFAULT '',
                        PRIMARY KEY (source, target)
                    )"""
                )
                try:
                    con.execute(
                        """CREATE VIRTUAL TABLE IF NOT EXISTS pages_fts USING fts5(
                            url UNINDEXED, title, text, tokenize='porter unicode61'
                        )"""
                    )
                except sqlite3.OperationalError:
                    pass
                con.commit()
                _INIT = True
    return con


def _host(url):
    try:
        return (urllib.parse.urlparse(url).netloc or "").lower().split(":")[0].removeprefix("www.")
    except Exception:
        return ""


def _clean(text):
    text = html_lib.unescape(text or "")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


def _tokens(query):
    stop = {
        "the", "and", "for", "with", "how", "what", "why", "best", "from",
        "that", "this", "into", "your", "about", "does", "have", "are", "was",
        "were", "will", "can", "you", "tell", "give", "explain", "http", "https",
        "www", "com", "org", "net", "html", "php", "url", "link", "page", "read",
        "summarize", "summary", "article", "website", "site",
    }
    return [w for w in re.findall(r"[a-z0-9]{3,}", (query or "").lower()) if w not in stop][:12]


def _safe_target(url):
    """Reject local/private targets (the fetcher must not touch this machine)."""
    if not isinstance(url, str) or len(url) > 2048:
        return None
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except Exception:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    host = parsed.hostname.lower()
    if host in ("localhost", "0.0.0.0") or host.endswith((".local", ".internal", ".localhost")):
        return None
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_reserved or ip.is_link_local:
            return None
    except ValueError:
        pass
    return parsed.geturl()


def _headers():
    return {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,text/plain;q=0.8,*/*;q=0.5",
        "Accept-Language": "en-US,en;q=0.9",
        "Cache-Control": "no-cache",
    }


def _wait_host(host):
    if not host:
        return
    lock = _HOST_LOCKS.setdefault(host, threading.Lock())
    with lock:
        last = _LAST_HIT.get(host, 0.0)
        delay = PER_HOST_DELAY - (time.time() - last)
        if delay > 0:
            time.sleep(delay)
        _LAST_HIT[host] = time.time()


def _robots_allowed(url, timeout=4):
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower()
    now = time.time()
    cached = _ROBOTS.get(host)
    if cached and now < cached[0]:
        rules = cached[1]
    else:
        rules = []
        try:
            req = urllib.request.Request(
                f"{parsed.scheme}://{parsed.netloc}/robots.txt",
                headers={"User-Agent": UA},
            )
            with urllib.request.urlopen(req, timeout=timeout) as res:
                body = res.read(160_000).decode("utf-8", "replace")
            active = False
            for line in body.splitlines():
                line = line.split("#", 1)[0].strip()
                if not line or ":" not in line:
                    continue
                key, value = line.split(":", 1)
                key, value = key.strip().lower(), value.strip()
                if key == "user-agent":
                    active = value in ("*", "verity")
                elif active and key in ("disallow", "allow"):
                    rules.append((key == "allow", value))
        except Exception:
            rules = []
        _ROBOTS[host] = (now + ROBOTS_TTL, rules)
    if not rules:
        return True
    path = parsed.path or "/"
    best_len, allowed = -1, True
    for is_allow, pattern in rules:
        if not pattern:
            continue
        pattern = re.escape(pattern).replace(r"\*", ".*")
        if re.match("^" + pattern, path):
            if len(pattern) >= best_len:
                best_len, allowed = len(pattern), is_allow
    return allowed


def _read_response(res, limit=MAX_BYTES):
    chunks, total = [], 0
    while True:
        chunk = res.read(65536)
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
        if total >= limit:
            break
    raw = b"".join(chunks)
    ctype = (res.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
    charset = "utf-8"
    match = re.search(r"charset=([\w-]+)", res.headers.get("Content-Type") or "", re.I)
    if match:
        charset = match.group(1)
    return raw, ctype, charset


def _http_get(url, timeout=10):
    _wait_host(_host(url))
    req = urllib.request.Request(url, headers=_headers())
    with urllib.request.urlopen(req, timeout=timeout) as res:
        raw, ctype, charset = _read_response(res)
        status = getattr(res, "status", 200)
    return raw, ctype, charset, status


def _curl_get(url, timeout=10):
    _wait_host(_host(url))
    command = [
        "curl", "-sS", "-L", "--compressed", "--max-time", str(timeout),
        "-A", UA, "-H", "Accept-Language: en-US,en;q=0.9", "-w", "\n__STATUS__%{http_code}",
        url,
    ]
    result = subprocess.run(command, capture_output=True, timeout=timeout + 4)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "replace")[:160] or "curl failed")
    body = result.stdout
    status = 200
    marker = body.rfind(b"\n__STATUS__")
    if marker != -1:
        try:
            status = int(body[marker + 11:].strip() or 200)
        except ValueError:
            status = 200
        body = body[:marker]
    return body, status


def _jina_get(url, timeout=15):
    target = "https://r.jina.ai/http://" + re.sub(r"^https?://", "", url)
    _wait_host("r.jina.ai")
    req = urllib.request.Request(target, headers={"User-Agent": UA, "Accept": "text/plain"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        raw, _ctype, charset = _read_response(res, 2_500_000)
    page = raw.decode(charset or "utf-8", "replace")
    title = ""
    title_match = re.search(r"^Title:\s*(.+)$", page, re.M)
    if title_match:
        title = _clean(title_match.group(1))
    if "Markdown Content:" in page:
        page = page.split("Markdown Content:", 1)[1]
    page = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", page)
    page = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", page)
    page = re.sub(r"^[#>*`_-]{1,3}\s*", "", page, flags=re.M)
    page = re.sub(r"\*\*|__", "", page)
    return title, _clean(page)[:MAX_STORED_CHARS]


def _json_ld(soup):
    """Return article metadata and recipe text from schema.org blocks."""
    meta, recipe = {}, ""
    for node in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.I)}):
        try:
            data = json.loads(node.string or node.get_text() or "")
        except Exception:
            continue
        found = []

        def walk(value):
            if isinstance(value, dict):
                types = value.get("@type", "")
                types = types if isinstance(types, list) else [types]
                if any(str(t).lower() in ("article", "newsarticle", "blogposting", "recipe") for t in types):
                    found.append(value)
                for child in value.values():
                    walk(child)
            elif isinstance(value, list):
                for child in value:
                    walk(child)

        walk(data)
        for item in found:
            kind = str(item.get("@type", "")).lower()
            if kind == "recipe" and not recipe:
                parts = [item.get("name", "")]
                ingredients = item.get("recipeIngredient") or []
                if ingredients:
                    parts.append("Ingredients: " + "; ".join(str(i) for i in ingredients[:18]))
                steps = []
                for step in (item.get("recipeInstructions") or [])[:10]:
                    steps.append(step.get("text", "") if isinstance(step, dict) else str(step))
                if steps:
                    parts.append("Method: " + " | ".join(str(s) for s in steps if s))
                times = [f"{k}: {item[k]}" for k in ("prepTime", "cookTime", "totalTime") if item.get(k)]
                if times:
                    parts.append("Times: " + ", ".join(times))
                recipe = _clean(" ".join(str(p) for p in parts if p))
            meta.setdefault("title", str(item.get("headline") or item.get("name") or ""))
            meta.setdefault("published", str(item.get("datePublished") or ""))
            author = item.get("author")
            if isinstance(author, dict):
                author = author.get("name")
            if isinstance(author, list):
                author = ", ".join(str(a.get("name", a)) if isinstance(a, dict) else str(a) for a in author[:3])
            if author:
                meta.setdefault("author", str(author))
    return meta, recipe


def _pick_root(soup):
    candidates = []
    for selector in ("article", "main", "[role=main]", ".post-content", ".entry-content",
                     ".article-body", ".article__body", "#content", ".content"):
        for node in soup.select(selector)[:4]:
            text_len = sum(len(p.get_text(" ", strip=True)) for p in node.find_all("p"))
            candidates.append((text_len, node))
    if candidates:
        best_len, best = max(candidates, key=lambda pair: pair[0])
        if best_len > 400:
            return best
    return soup.body or soup


class _Readable(HTMLParser):
    """Dependency-free fallback extractor (used when BeautifulSoup is absent)."""

    SKIP = {"script", "style", "noscript", "svg", "canvas", "nav", "footer", "header", "aside", "form"}
    BLOCK = {"p", "h1", "h2", "h3", "h4", "li", "blockquote", "pre", "td", "th"}
    VOID = {"br", "img", "hr", "meta", "link", "input"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.stack = []
        self.parts = []
        self.buffer = []
        self.title = ""
        self.in_title = False
        self.h1 = ""
        self.anchor_href = ""
        self.anchor_text = ""
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
        if tag in self.SKIP:
            self.skip += 1
            return
        if tag == "a" and not self.skip:
            self.anchor_href = dict(attrs).get("href", "") or ""
            self.anchor_text = ""
        if tag in self.VOID:
            return
        if tag in self.BLOCK and not self.skip:
            self.stack.append(tag)
            if not self.buffer:
                self.buffer = []

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if tag == "a":
            if self.anchor_href:
                self.links.append((self.anchor_href, _clean(self.anchor_text)[:120]))
            self.anchor_href = ""
            self.anchor_text = ""
        if tag in self.BLOCK and self.stack and tag == self.stack[-1]:
            self.stack.pop()
            if not self.stack:
                text = _clean(" ".join(self.buffer))
                if len(text) >= 20 or tag in ("h1", "h2", "h3"):
                    prefix = "## " if tag in ("h2", "h3") else "- " if tag == "li" else ""
                    self.parts.append(prefix + text)
                    if tag == "h1" and not self.h1:
                        self.h1 = text
                self.buffer = []

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        if self.anchor_href:
            self.anchor_text += data
        if not self.skip and self.stack:
            self.buffer.append(data)

    def text(self):
        return "\n\n".join(self.parts)[:MAX_STORED_CHARS]


def _fallback_extract(markup, base_url):
    parser = _Readable()
    try:
        parser.feed(markup)
    except Exception:
        pass
    return {
        "url": base_url,
        "title": _clean(parser.h1 or parser.title) or base_url,
        "text": parser.text(),
        "published": "",
        "kind": "article",
        "author": "",
        "links": parser.links[:80],
    }


def _extract_html(raw, base_url):
    """Readable markdown-ish text from an HTML document."""
    markup = raw.decode("utf-8", "replace")
    try:
        from bs4 import BeautifulSoup  # local import keeps module import cheap
    except ImportError:
        return _fallback_extract(markup, base_url)
    # html.parser is slower than lxml but survives malformed pages that nest the
    # whole article inside an unclosed <button> (common on recipe/news sites).
    soup = BeautifulSoup(markup, "html.parser")
    meta, recipe = _json_ld(soup)

    def meta_content(*names):
        for name in names:
            node = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name})
            if node and node.get("content"):
                return _clean(node["content"])
        return ""

    title = meta.get("title") or meta_content("og:title", "twitter:title") or ""
    if not title:
        h1 = soup.find("h1")
        title = _clean(h1.get_text(" ", strip=True)) if h1 else ""
    if not title and soup.title:
        title = _clean(soup.title.get_text(" ", strip=True))
    published = meta.get("published") or meta_content(
        "article:published_time", "datePublished", "og:published_time", "pubdate"
    )
    if not published:
        time_node = soup.find("time", attrs={"datetime": True})
        if time_node:
            published = _clean(time_node.get("datetime", ""))[:40]

    for tag in soup.find_all(HARD_SKIP):
        tag.decompose()
    for tag in soup.find_all(SKIP_TAGS):
        # Never delete an element that wraps most of the readable content.
        if len(tag.find_all("p")) > 4:
            continue
        tag.decompose()
    for tag in soup.find_all(True):
        if tag.attrs is None:
            continue
        marker = " ".join([
            " ".join(tag.get("class") or []),
            str(tag.get("id") or ""),
            str(tag.get("role") or ""),
        ])
        if marker and SKIP_HINTS.search(marker) and tag.name not in ("body", "html", "main", "article"):
            if len(tag.find_all("p")) <= 3:
                tag.decompose()
    for tag in soup.find_all(["div", "span"], style=re.compile(r"display\s*:\s*none", re.I)):
        tag.decompose()

    root = _pick_root(soup)
    parts, seen = [], set()

    def add(text, suffix=""):
        text = _clean(text)
        if not text:
            return
        key = hashlib.sha1(text[:200].encode("utf-8", "replace")).hexdigest()
        if key in seen:
            return
        seen.add(key)
        parts.append(text + suffix)

    if recipe:
        add(recipe)
    for tag in root.find_all(KEEP_TAGS):
        if tag.name == "li":
            if tag.find_parent("li"):
                continue
            if len(tag.get_text(" ", strip=True)) < 18:
                continue
            add("- " + tag.get_text(" ", strip=True))
        elif tag.name == "table":
            rows = []
            for row in tag.find_all("tr")[:12]:
                cells = [_clean(c.get_text(" ", strip=True)) for c in row.find_all(["td", "th"])[:8]]
                cells = [c for c in cells if c]
                if cells:
                    rows.append(" | ".join(cells))
            if rows:
                add("\n".join(rows))
        elif tag.name == "pre":
            code = tag.get_text("\n", strip=False).strip()
            if 20 <= len(code) <= 5000:
                add("```\n" + code + "\n```")
        elif tag.name in ("h1", "h2", "h3", "h4"):
            text = tag.get_text(" ", strip=True)
            if 2 <= len(text) <= 180:
                add(("## " if tag.name in ("h2", "h3") else "### ") + text)
        elif tag.name == "blockquote":
            text = tag.get_text(" ", strip=True)
            if len(text) > 20:
                add("> " + text)
        else:
            text = tag.get_text(" ", strip=True)
            if len(text) >= 25:
                add(text)

    text = "\n\n".join(parts)
    if len(text) < 250:
        # JS-heavy pages, docs without <p>, or unusual markup: keep body text.
        text = _clean(root.get_text("\n", strip=True))

    # Links are the frontier for one-hop crawling. Keep only real destinations.
    links = []
    for anchor in root.find_all("a", href=True)[:120]:
        href = urllib.parse.urljoin(base_url, anchor.get("href", ""))
        if not href.startswith(("http://", "https://")):
            continue
        label = _clean(anchor.get_text(" ", strip=True))
        if len(label) < 4 or len(label) > 140:
            continue
        target = _safe_target(href)
        if not target or any(target == existing[0] for existing in links):
            continue
        links.append((target, label))
        if len(links) >= 80:
            break

    return {
        "url": base_url,
        "title": title or base_url,
        "text": text[:MAX_STORED_CHARS],
        "published": published[:40],
        "kind": "recipe" if recipe else "article",
        "author": meta.get("author", ""),
        "links": links,
    }


def _extract_pdf(raw, base_url):
    handle, path = tempfile.mkstemp(suffix=".pdf", dir=str(HERE))
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(raw)
        result = subprocess.run(
            ["pdftotext", "-layout", path, "-"], capture_output=True, timeout=25
        )
        if result.returncode != 0:
            return None
        text = _clean(result.stdout.decode("utf-8", "replace"))
        if not text:
            return None
        return {
            "url": base_url,
            "title": Path(urllib.parse.urlparse(base_url).path).name or base_url,
            "text": text[:MAX_STORED_CHARS],
            "published": "",
            "kind": "pdf",
            "author": "",
        }
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def extract(html_text, base_url="", title=""):
    """Public helper for already-downloaded HTML (used by tests)."""
    doc = _extract_html(html_text.encode("utf-8") if isinstance(html_text, str) else html_text, base_url)
    if title:
        doc["title"] = title
    return doc


def fetch(url, timeout=10):
    """Fetch a URL and return an extracted document, or raise."""
    url = _safe_target(url)
    if not url:
        raise ValueError("Only public http(s) URLs are allowed")
    if not _robots_allowed(url):
        raise PermissionError("robots.txt disallows this page")
    try:
        raw, ctype, charset, status = _http_get(url, timeout=timeout)
    except urllib.error.HTTPError as exc:
        # Many publishers block plain HTTP clients but allow Reader extraction.
        if exc.code not in (401, 403, 429, 451, 500, 502, 503, 504):
            raise
        title, page = _jina_get(url, timeout=min(18, timeout + 8))
        if len(page) < 200:
            raise
        return {
            "url": url, "title": title or url, "text": page,
            "published": "", "kind": "article", "author": "", "links": [],
        }
    if status >= 400:
        raise RuntimeError(f"HTTP {status}")
    if ctype == "application/pdf" or url.lower().endswith(".pdf"):
        doc = _extract_pdf(raw, url)
        if doc:
            return doc
        raise ValueError("PDF text could not be extracted")
    if ctype and not any(k in ctype for k in ("text/", "html", "xml", "json")):
        raise ValueError(f"Unsupported content type: {ctype}")
    doc = _extract_html(raw, url)
    if len(doc["text"]) < 350:
        # Many modern sites render client-side or serve a bot challenge with 200.
        try:
            title, page = _jina_get(url, timeout=min(18, timeout + 8))
            if len(page) > len(doc["text"]):
                if title:
                    doc["title"] = title
                doc["text"] = page
        except Exception:
            pass
    if len(doc["text"]) < 120:
        raise ValueError("No readable content found")
    return doc


def _store(doc):
    if not doc.get("text"):
        return
    digest = hashlib.sha1(doc["text"].encode("utf-8", "replace")).hexdigest()
    now = time.time()
    with _DB_LOCK:
        con = _db()
        try:
            con.execute(
                """INSERT INTO pages (url,title,domain,text,published,kind,fetched_at,bytes,status,digest)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(url) DO UPDATE SET
                     title=excluded.title, domain=excluded.domain, text=excluded.text,
                     published=excluded.published, kind=excluded.kind,
                     fetched_at=excluded.fetched_at, bytes=excluded.bytes,
                     status=excluded.status, digest=excluded.digest""",
                (
                    doc["url"], doc.get("title", ""), _host(doc["url"]), doc["text"],
                    doc.get("published", ""), doc.get("kind", "article"), now,
                    len(doc["text"].encode("utf-8", "replace")), 200, digest,
                ),
            )
            con.execute("DELETE FROM pages_fts WHERE url=?", (doc["url"],))
            con.execute(
                "INSERT INTO pages_fts (url,title,text) VALUES (?,?,?)",
                (doc["url"], doc.get("title", ""), doc["text"]),
            )
            for target, anchor in (doc.get("links") or [])[:80]:
                safe = _safe_target(target)
                if safe:
                    con.execute(
                        "INSERT OR IGNORE INTO links (source,target,anchor) VALUES (?,?,?)",
                        (doc["url"], safe, anchor[:140]),
                    )
            con.commit()
        except sqlite3.OperationalError:
            con.rollback()
        finally:
            con.close()


def cached(url, max_age=CACHE_TTL):
    try:
        con = _db()
        row = con.execute(
            "SELECT * FROM pages WHERE url=? AND fetched_at>?", (url, time.time() - max_age)
        ).fetchone()
        con.close()
        if not row:
            return None
        return {
            "url": row["url"], "title": row["title"], "text": row["text"],
            "published": row["published"], "kind": row["kind"],
            "fetched_at": row["fetched_at"], "cached": True,
        }
    except Exception:
        return None


def crawl(url, query="", force=False, timeout=10):
    """Fetch, extract, store, and return one page. Cached for a day."""
    url = _safe_target(url)
    if not url:
        raise ValueError("Only public http(s) URLs are allowed")
    if not force:
        hit = cached(url)
        if hit:
            hit["excerpt"] = relevant_passages(hit["text"], query)
            return hit
    doc = fetch(url, timeout=timeout)
    _store(doc)
    doc["excerpt"] = relevant_passages(doc["text"], query)
    doc["cached"] = False
    doc["fetched_at"] = time.time()
    return doc


def _chunks(text, size=650):
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text or "") if p.strip()]
    chunks, current = [], ""
    for paragraph in paragraphs:
        if len(paragraph) > size * 2:
            sentences = re.split(r"(?<=[.!?])\s+", paragraph)
            for sentence in sentences:
                if len(current) + len(sentence) + 1 > size and current:
                    chunks.append(current)
                    current = sentence
                else:
                    current = (current + " " + sentence).strip()
        elif len(current) + len(paragraph) + 2 > size and current:
            chunks.append(current)
            current = paragraph
        else:
            current = (current + "\n\n" + paragraph).strip()
    if current:
        chunks.append(current)
    return chunks


def relevant_passages(text, query="", max_chars=1900):
    """Pick the passages that actually answer the question, not the page intro."""
    text = text or ""
    if len(text) <= max_chars:
        return text
    tokens = _tokens(query)
    chunks = _chunks(text)
    if not chunks:
        return text[:max_chars]
    scored = []
    for index, chunk in enumerate(chunks):
        low = chunk.lower()
        hits = sum(1 for token in tokens if token in low)
        bonus = 0.4 if index == 0 else 0
        scored.append((hits + bonus, index, chunk))
    chosen = sorted(scored, key=lambda item: -item[0])[:3]
    chosen.sort(key=lambda item: item[1])
    output = "\n\n".join(chunk for _score, _index, chunk in chosen)
    return output[:max_chars]


def search_knowledge(query, limit=5):
    """Full-text search over pages Verity has actually read.

    FTS OR matching alone is too loose: one common word like 'world' or 'free'
    can pull in completely unrelated saved pages. Every hit must also cover a
    meaningful share of the query terms, with at least one in the title.
    """
    terms = _tokens(query)
    if not terms:
        return []
    match = " OR ".join('"' + term.replace('"', "") + '"' for term in terms)
    rows = []
    try:
        con = _db()
        rows = con.execute(
            """SELECT p.url, p.title, p.text, p.published, p.fetched_at, bm25(pages_fts) AS rank
               FROM pages_fts JOIN pages p ON p.url = pages_fts.url
               WHERE pages_fts MATCH ? ORDER BY rank LIMIT ?""",
            (match, max(12, limit * 4)),
        ).fetchall()
        con.close()
    except Exception:
        try:
            con = _db()
            like = "%" + terms[0] + "%"
            rows = con.execute(
                """SELECT url,title,text,published,fetched_at,0 AS rank FROM pages
                   WHERE lower(title) LIKE ? OR lower(text) LIKE ? LIMIT ?""",
                (like, like, max(12, limit * 4)),
            ).fetchall()
            con.close()
        except Exception:
            rows = []
    results = []
    needed = 2 if len(terms) >= 3 else 1
    fresh_cutoff = time.time() - 30 * 86400
    for row in rows:
        if (row["fetched_at"] or 0) < fresh_cutoff:
            continue
        title = row["title"] or ""
        blob = (title + " " + (row["text"] or "")[:4000]).lower()
        hits = sum(1 for term in terms if term in blob)
        title_hits = sum(1 for term in terms if term in title.lower())
        if hits < needed:
            continue
        if len(terms) >= 3 and title_hits == 0:
            continue
        results.append({
            "url": row["url"],
            "title": row["title"],
            "snippet": relevant_passages(row["text"], query, 300),
            "excerpt": relevant_passages(row["text"], query),
            "published": row["published"],
            "fetched_at": row["fetched_at"],
            "kind": row["kind"] if "kind" in row.keys() else "article",
            "cached": True,
            "read": True,
            "chars": len(row["text"] or ""),
            "source": "knowledge",
        })
    return results[:limit]


def enrich(results, query="", max_pages=4, budget=12.0):
    """Read top results in parallel and attach focused excerpts."""
    targets = [item for item in results[:max_pages] if item.get("url")]
    if not targets:
        return results

    def work(item):
        try:
            doc = crawl(item["url"], query=query, timeout=8)
            item["excerpt"] = doc.get("excerpt", "")
            item["read"] = bool(doc.get("excerpt"))
            item["chars"] = len(doc.get("text", ""))
            if doc.get("title") and (not item.get("title") or len(item["title"]) < 12):
                item["title"] = doc["title"]
            if doc.get("published"):
                item["published"] = doc["published"]
            if doc.get("kind"):
                item["kind"] = doc["kind"]
        except Exception:
            item.setdefault("excerpt", "")
            item["read"] = False
        return item

    pool = ThreadPoolExecutor(max_workers=len(targets))
    futures = [pool.submit(work, item) for item in targets]
    deadline = time.time() + budget
    for future in futures:
        try:
            future.result(timeout=max(0.1, deadline - time.time()))
        except Exception:
            pass
    pool.shutdown(wait=False, cancel_futures=True)
    return results


def links_for(urls, limit=400):
    """Read the discovered link frontier for a set of pages."""
    urls = [url for url in (urls or []) if url][:20]
    if not urls:
        return []
    marks = ",".join("?" for _ in urls)
    try:
        con = _db()
        rows = con.execute(
            f"SELECT target, anchor FROM links WHERE source IN ({marks}) LIMIT ?",
            (*urls, limit),
        ).fetchall()
        con.close()
        return [(row["target"], row["anchor"]) for row in rows]
    except Exception:
        return []


def follow_links(source_urls, query="", limit=2, budget=6.0):
    """One hop deeper: crawl related pages found inside the pages already read."""
    tokens = _tokens(query)
    if not tokens:
        return []
    seen = {url.split("#", 1)[0] for url in (source_urls or [])}
    scored = []
    for target, anchor in links_for(source_urls):
        key = target.split("#", 1)[0]
        if key in seen:
            continue
        seen.add(key)
        hay = (anchor + " " + target).lower()
        score = sum(1 for token in tokens if token in hay)
        if score:
            scored.append((score, target))
    scored.sort(key=lambda pair: -pair[0])
    picks = [target for _score, target in scored[: max(1, limit * 3)]]
    docs = crawl_urls(picks, query=query, budget=budget)
    for doc in docs:
        doc["followed"] = True
    return docs[:limit]


def sitemap_urls(seed, limit=200):
    """Discover URLs from a site's sitemap, including one level of sitemap index."""
    parsed = urllib.parse.urlparse(seed)
    if not parsed.netloc:
        return []
    base = f"{parsed.scheme}://{parsed.netloc}"
    queue = [base + "/sitemap.xml"]
    seen_sitemaps = set()
    urls = []
    while queue and len(urls) < limit and len(seen_sitemaps) < 4:
        sitemap = queue.pop(0)
        if sitemap in seen_sitemaps:
            continue
        seen_sitemaps.add(sitemap)
        try:
            raw, ctype, _charset, status = _http_get(sitemap, timeout=8)
            if status >= 400:
                continue
            text = raw.decode("utf-8", "replace")
        except Exception:
            continue
        locs = [_clean(value) for value in re.findall(r"<loc>\s*(.*?)\s*</loc>", text, re.S | re.I)]
        for loc in locs:
            if loc.endswith(".xml") and len(seen_sitemaps) < 4:
                queue.append(loc)
            elif loc.startswith("http") and loc not in urls:
                urls.append(loc)
                if len(urls) >= limit:
                    break
    return urls


def feed_urls(seed, limit=60):
    """Discover recent URLs from RSS/Atom feeds advertised by a site."""
    parsed = urllib.parse.urlparse(seed)
    if not parsed.netloc:
        return []
    base = f"{parsed.scheme}://{parsed.netloc}"
    feeds = {base + path for path in ("/feed", "/rss", "/atom.xml", "/feed.xml")}
    try:
        raw, _ctype, _charset, status = _http_get(seed, timeout=8)
        if status < 400:
            page = raw.decode("utf-8", "replace")
            for href in re.findall(
                r'<link[^>]+(?:rss|atom)[^>]*href=["\']([^"\']+)', page, re.I
            ):
                feeds.add(urllib.parse.urljoin(base, href))
    except Exception:
        pass
    urls = []
    for feed in list(feeds)[:6]:
        try:
            raw, _ctype, _charset, status = _http_get(feed, timeout=8)
            if status >= 400:
                continue
            page = raw.decode("utf-8", "replace")
            found = re.findall(r"<link[^>]*>(https?://[^<]+)</link>", page, re.I)
            found += re.findall(r'<link[^>]+href=["\'](https?://[^"\']+)', page, re.I)
            for url in found:
                if url not in urls:
                    urls.append(_clean(url))
                    if len(urls) >= limit:
                        return urls
        except Exception:
            continue
    return urls


def discover(seed, query="", limit=5, budget=20.0):
    """One-hop crawl: read a seed, then follow its sitemap and feeds."""
    docs = []
    try:
        seed_doc = crawl(seed, query=query, timeout=8)
        docs.append(seed_doc)
    except Exception:
        pass
    candidates = sitemap_urls(seed, limit=300)
    candidates.extend(feed_urls(seed, limit=60))
    candidates.extend(url for url, _anchor in links_for([seed], limit=200))
    host = _host(seed)
    tokens = _tokens(query)
    scored = []
    for url in candidates:
        if _host(url) != host:
            continue
        low = url.lower()
        if any(low.endswith(ext) for ext in (".jpg", ".png", ".gif", ".css", ".js", ".zip", ".xml")):
            continue
        scored.append((sum(1 for token in tokens if token in low), url))
    scored.sort(key=lambda pair: -pair[0])
    picks = [url for score, url in scored if score > 0][:limit] or [url for _score, url in scored[:limit]]
    picks = [url for url in picks if url not in {doc["url"] for doc in docs}]
    docs.extend(crawl_urls(picks, query=query, budget=budget))
    return docs


def extract_urls(text):
    """Pull explicit URLs out of a user message."""
    urls = []
    for match in re.findall(r"https?://[^\s<>\"')\]]+", text or ""):
        url = match.rstrip(".,;:!?")
        if url and url not in urls:
            urls.append(url)
    return urls[:3]


def crawl_urls(urls, query="", budget=12.0):
    """Fetch several explicit URLs for an on-demand 'read this' request."""
    docs = []
    if not urls:
        return docs

    def work(url):
        try:
            return crawl(url, query=query, timeout=8)
        except Exception:
            return None

    pool = ThreadPoolExecutor(max_workers=min(3, len(urls)))
    futures = [pool.submit(work, url) for url in urls]
    deadline = time.time() + budget
    for future in futures:
        try:
            doc = future.result(timeout=max(0.1, deadline - time.time()))
        except Exception:
            doc = None
        if doc:
            docs.append(doc)
    pool.shutdown(wait=False, cancel_futures=True)
    return docs


def stats():
    try:
        con = _db()
        row = con.execute("SELECT COUNT(*) AS n, COALESCE(SUM(bytes),0) AS b FROM pages").fetchone()
        con.close()
        return {"pages": row["n"], "bytes": row["b"]}
    except Exception:
        return {"pages": 0, "bytes": 0}


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "--search":
        query = " ".join(sys.argv[2:])
        for item in search_knowledge(query):
            print(item["title"][:90])
            print(item["url"])
            print(item["excerpt"][:400].replace("\n", " "))
            print()
    elif len(sys.argv) > 1 and sys.argv[1] == "--discover":
        seed = sys.argv[2]
        query = " ".join(sys.argv[3:])
        docs = discover(seed, query, limit=5)
        print(f"{len(docs)} pages stored")
        for doc in docs:
            print(" ", doc["title"][:80], "|", doc["url"])
    elif len(sys.argv) > 1 and sys.argv[1] == "--stats":
        print(stats())
    elif len(sys.argv) > 1:
        doc = crawl(sys.argv[1], query=" ".join(sys.argv[2:]), force=True)
        print(f"{doc['title']}\n{doc['url']}\n{doc['chars'] if 'chars' in doc else len(doc['text'])} chars")
        print(doc["excerpt"][:1200])
    else:
        print("usage: python3 scraper.py <url> [query] | --search <query> | --stats")
