"""Keyless web search for Protocol Chat: DuckDuckGo HTML, or SearXNG if configured.

Results are untrusted data. They are handed to the model as evidence with URLs
so it can cite and triangulate them under the active protocol.
"""

import base64
import html
import json
import os
import queue
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser

import scraper

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/123.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/122.0 Safari/537.36",
]
USER_AGENT = USER_AGENTS[0]
SEARXNG_URL = os.environ.get("SEARXNG_URL", "").strip().rstrip("/")
CACHE = {}
CACHE_TTL = 600

# Where to look first, by question domain. Routing beats generic results.
DOMAIN_RULES = [
    ("dsa", r"leetcode|neetcode|\bdsa\b|data structures?|algorithms?|complexity|big[- ]?o|dynamic programming|\bdp\b|binary tree|linked list|sliding window|two pointers|hash ?map|\btrie\b|\bheap\b|backtracking|subarray|substring|prefix sum|topological|graph traversal|shortest path|coding problem|interview question",
     ["leetcode.com", "neetcode.io", "cp-algorithms.com", "geeksforgeeks.org"]),
    ("recipe", r"recipe|cook(ing|book)?|bake|baking|ingredients?|how (to|do i) make|food|dish|cake|bread|pasta|curry|soup|roast|sauce|cookie|marinade|grill|oven|kitchen|dinner|breakfast|dessert",
     ["seriouseats.com", "americastestkitchen.com", "nytimes.com", "kingarthurbaking.com", "bbcgoodfood.com", "epicurious.com"]),
    ("ai_api", r"api credits?|free tier|no credit card|free api|rate limits?|pricing|tokens? per|llm api|inference api|generous.*(api|credits)|groq|together ai|fireworks ai|deepseek|openrouter|gemini api|claude api|openai api",
     ["openai.com", "anthropic.com", "ai.google.dev", "groq.com", "together.ai", "fireworks.ai", "deepseek.com", "openrouter.ai", "huggingface.co", "cohere.com", "mistral.ai"]),
    ("programming", r"python|javascript|typescript|react|node\.?js|\bjava\b|c\+\+|\brust\b|golang|\bsql\b|\bbug\b|\bdebug|stack overflow|\bapi\b|\bgit\b|\bdocker\b|\bcss\b|\bhtml\b|regex|compile|library|framework",
     ["developer.mozilla.org", "stackoverflow.com", "docs.python.org", "react.dev", "github.com"]),
    ("academic", r"\bpaper\b|research|arxiv|journal|proof|theorem|meta-analysis|systematic review|peer-reviewed|dataset|study findings",
     ["arxiv.org", "nature.com", "sciencedirect.com", "ieee.org"]),
    ("news", r"\bnews\b|latest|election|president|parliament|ceasefire|war|official statement|breaking|headline",
     ["reuters.com", "apnews.com", "bbc.com"]),
    ("high-stakes", r"medical|doctor|symptom|medicine|dosage|legal|lawyer|court|tax|investment|insurance|contract|financial advice|knee pain|headache|fever|rash|prescription|my knee|stomach pain|chest pain",
     ["who.int", "nih.gov", "fda.gov", "irs.gov", "gov.uk"]),
]


# Source quality tiers. Used to score and filter results, not just label them.
QUALITY = {
    "dsa": {
        "top": ["leetcode.com", "neetcode.io", "cp-algorithms.com", "topcoder.com", "codeforces.com", "mit.edu", "stanford.edu"],
        "good": ["geeksforgeeks.org", "stackoverflow.com", "github.com", "educative.io", "medium.com", "substack.com"],
        "bad": ["solvecalc.net", "mathway.com", "symbolab.com", "coursehero.com", "chegg.com", "studocu.com", "brainly.com", "quizlet.com", "bartleby.com"],
    },
    "recipe": {
        "top": ["seriouseats.com", "americastestkitchen.com", "nytimes.com", "kingarthurbaking.com", "bbcgoodfood.com", "epicurious.com", "foodnetwork.com", "bonappetit.com", "saveur.com"],
        "good": ["allrecipes.com", "foodandwine.com", "thekitchn.com", "tasteofhome.com", "delish.com", "seriouseats.com"],
        "bad": ["pinterest.com", "facebook.com", "instagram.com", "tiktok.com", "quora.com", "reddit.com", "bestundertaking.net", "bestundertaking.com"],
    },
    "ai_api": {
        "top": ["openai.com", "anthropic.com", "ai.google.dev", "aistudio.google.com", "cloud.google.com", "aws.amazon.com", "azure.microsoft.com", "groq.com", "together.ai", "fireworks.ai", "deepseek.com", "openrouter.ai", "huggingface.co", "cohere.com", "mistral.ai"],
        "good": ["vercel.com", "developer.mozilla.org", "github.com", "docs.python.org"],
        "bad": ["pinterest.com", "quora.com", "coursehero.com", "chegg.com"],
    },
    "programming": {
        "top": ["developer.mozilla.org", "docs.python.org", "react.dev", "nodejs.org", "go.dev", "rust-lang.org", "stackoverflow.com", "github.com", "learn.microsoft.com", "oracle.com"],
        "good": ["geeksforgeeks.org", "w3schools.com", "dev.to", "medium.com", "tutorialspoint.com"],
        "bad": ["coursehero.com", "chegg.com", "studocu.com", "brainly.com", "quizlet.com"],
    },
    "academic": {
        "top": ["arxiv.org", "nature.com", "sciencedirect.com", "ieee.org", "springer.com", "nih.gov", "who.int"],
        "good": ["jstor.org", "wiley.com", "researchgate.net", "cambridge.org"],
        "bad": ["sci-hub.se", "coursehero.com", "chegg.com", "studocu.com"],
    },
    "news": {
        "top": ["reuters.com", "apnews.com", "bbc.com", "npr.org", "aljazeera.com"],
        "good": ["theguardian.com", "nytimes.com", "washingtonpost.com", "cnn.com"],
        "bad": ["dailymail.co.uk", "thesun.co.uk", "dailymirror.com"],
    },
    "high-stakes": {
        "top": ["who.int", "nih.gov", "fda.gov", "irs.gov", "gov.uk", "cdc.gov", "nhs.uk", "europa.eu"],
        "good": ["mayoclinic.org", "clevelandclinic.org", "healthline.com"],
        "bad": ["quora.com", "reddit.com", "webmd.com"],
    },
}

GENERIC_TOP = ["wikipedia.org", "britannica.com", "gov.uk", "gov.in", "nasa.gov", "noaa.gov", "edu"]
GENERIC_BAD = [
    "pinterest.com", "quora.com", "reddit.com", "facebook.com", "instagram.com", "tiktok.com",
    "coursehero.com", "chegg.com", "studocu.com", "brainly.com", "quizlet.com", "bartleby.com",
    "solvecalc.net", "mathway.com", "symbolab.com", "bestundertaking.net", "bestundertaking.com",
    "dictionary.com", "thefreedictionary.com", "merriam-webster.com", "bestbuy.com",
]
FILLER_TITLE = ["top 10", "top 20", "best 10", "listicle", "ranked", "ultimate list", "cheat sheet"]
SIGNAL_TITLE = ["editorial", "solution", "official", "documentation", "accepted", "guide", "recipe", "how to", "method", "reference", "pricing", "limits", "rate limits", "changelog"]

STOPWORDS = {
    "the", "and", "for", "with", "how", "what", "why", "best", "solve", "solving",
    "give", "tell", "explain", "from", "that", "this", "please", "into", "your",
    "about", "some", "using", "does", "have", "line", "one", "way", "both",
    "http", "https", "www", "com", "org", "net", "html", "php", "url", "link",
    "page", "read", "summarize", "summary", "article", "website", "site",
}


def _tokens(query):
    words = re.findall(r"[a-z0-9]{3,}", (query or "").lower())
    return [w for w in words if w not in STOPWORDS][:8]


def _relevant(item, tokens):
    if not tokens:
        return True
    title_snip = (item.get("title", "") + " " + item.get("snippet", "")).lower()
    blob = title_snip + " " + item.get("url", "").lower()
    matched = sum(1 for token in tokens if token in blob)
    if matched >= 2:
        return True
    if matched == 1 and len(tokens) >= 4:
        return any(token in title_snip for token in tokens)
    return matched >= 1


SMALLTALK = re.compile(
    r"^(?:hi|hey|hello|yo|sup|thanks|thank you|ok|okay|cool|nice|lol|"
    r"good (?:morning|night|evening)|how are you|how'?s it going|what'?s up|"
    r"who are you|what can you do|say (?:hi|hello|hey)(?: in \w+ words)?)"
    r"[\s!?.]*$",
    re.I,
)


def needs_web(query):
    """Small talk does not need a search-and-crawl pass."""
    clean = (query or "").strip()
    return bool(clean) and not SMALLTALK.match(clean)


def detect_domains(query):
    q = (query or "").lower()
    return [rule for rule in DOMAIN_RULES if re.search(rule[1], q)]


def discovery_query(query, domain_names):
    """Rewrite fuzzy user wording into a search engine query that actually works."""
    text = (query or "").strip()
    if "ai_api" in domain_names and re.search(r"free|credit|tier|no card", text, re.I):
        low = text.lower()
        vendors = [
            name for name in (
                "groq", "together", "fireworks", "deepseek", "openrouter",
                "gemini", "claude", "openai", "anthropic", "hugging face",
                "cohere", "mistral",
            ) if name in low
        ]
        if vendors:
            return " ".join(vendors[:2]) + " free API no credit card"
        return "best free LLM API no credit card"
    return text


def _host_of(url):
    try:
        host = urllib.parse.urlparse(url).netloc.lower()
    except Exception:
        return ""
    return host[4:] if host.startswith("www.") else host


def _matches(host, domains):
    return any(host == d or host.endswith("." + d) for d in domains)


def score_source(item, domains):
    """Score a result on source quality. Returns (score, tier, reason)."""
    host = _host_of(item.get("url", ""))
    tiers = {"top": set(GENERIC_TOP), "good": set(), "bad": set(GENERIC_BAD)}
    for name in domains:
        rule = QUALITY.get(name, {})
        for key in tiers:
            tiers[key].update(rule.get(key, []))

    score, reason = 0, ""
    if _matches(host, tiers["top"]):
        score += 55
        reason = "reference page"
    elif _matches(host, tiers["good"]):
        score += 25
        reason = "relevant page"
    elif _matches(host, tiers["bad"]):
        score -= 70
        reason = ""
    else:
        score += 5

    title = (item.get("title") or "").lower()
    if item.get("routed"):
        score += 15
        reason = "domain match" if not reason else reason + ", domain match"
    if any(word in title for word in SIGNAL_TITLE):
        score += 8
    if any(word in title for word in FILLER_TITLE):
        score -= 25
        reason = ""
    if "wikipedia.org" in host:
        score = min(score, 25)
        reason = "general reference"

    tier = "TOP" if score >= 50 else "OK" if score >= 20 else "WEAK"
    return score, tier, reason


def authority_of(item, domains):
    """How first-hand/official this source is. Internal only, never shown."""
    host = _host_of(item.get("url", ""))
    tiers = {"top": set(GENERIC_TOP), "good": set(), "bad": set(GENERIC_BAD)}
    for name in domains:
        rule = QUALITY.get(name, {})
        for key in tiers:
            tiers[key].update(rule.get(key, []))
    if item.get("priority_source"):
        return 3
    if _matches(host, tiers["top"]):
        return 2
    if _matches(host, tiers["good"]):
        return 1
    return 0


def _fetch(url, data=None, headers=None, timeout=8):
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "User-Agent": USER_AGENTS[int(time.time()) % len(USER_AGENTS)],
            "Accept-Language": "en-US,en;q=0.9",
            **(headers or {}),
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


def _curl_fetch(url, data=None, timeout=8):
    """Scrape HTML with curl and a rotating desktop UA."""
    agent = USER_AGENTS[int(time.time() * 3) % len(USER_AGENTS)]
    command = ["curl", "-sS", "-L", "--compressed", "--max-time", str(timeout), "-A", agent]
    if data:
        command += ["-X", "POST", "--data", data.decode("utf-8")]
    command.append(url)
    result = subprocess.run(command, capture_output=True, timeout=timeout + 5)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "replace")[:200] or "curl failed")
    return result.stdout.decode("utf-8", "replace")


def _clean_url(href):
    if href.startswith("//"):
        href = "https:" + href
    parsed = urllib.parse.urlparse(href)
    if "duckduckgo.com" in parsed.netloc:
        target = urllib.parse.parse_qs(parsed.query).get("uddg", [None])[0]
        if target:
            return urllib.parse.unquote(target)
    return href


def _tidy(text):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", text or ""))).strip()


class _DDGParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.results = []
        self.current = None
        self.last = None
        self.field = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if tag == "a" and "result__a" in classes:
            self.current = {"title": "", "url": _clean_url(attrs.get("href", "")), "snippet": ""}
            self.field = "title"
        elif tag == "a" and "result__snippet" in classes:
            self.current = self.last
            self.field = "snippet"

    def handle_data(self, data):
        if self.current is not None and self.field:
            self.current[self.field] += data

    def handle_endtag(self, tag):
        if tag != "a":
            return
        if self.field == "title" and self.current is not None:
            item = self.current
            if item["title"].strip() and item["url"].startswith("http"):
                item["title"] = _tidy(item["title"])
                if not any(r["url"] == item["url"] for r in self.results):
                    self.results.append(item)
                    self.last = item
        elif self.field == "snippet" and self.last is not None:
            self.last["snippet"] = _tidy(self.current["snippet"] if self.current else "")
        self.current = None
        self.field = None


def _duckduckgo(query, limit):
    body = urllib.parse.urlencode({"q": query, "kl": "us-en"}).encode()
    try:
        page = _curl_fetch("https://html.duckduckgo.com/html/", data=body)
        if "result__a" not in page and "result-link" not in page:
            raise RuntimeError("DDG returned a challenge page")
    except Exception:
        page = _curl_fetch("https://lite.duckduckgo.com/lite/", data=body)

    parser = _DDGParser()
    parser.feed(page)
    results = parser.results

    if not results:  # lite endpoint uses a different markup
        pattern = re.compile(r'<a[^>]+class="[^"]*result-link[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S | re.I)
        for href, title in pattern.findall(page):
            url = _clean_url(html.unescape(href))
            if url.startswith("http"):
                results.append({"title": _tidy(title), "url": url, "snippet": ""})

    return results[:limit]


def _bing_url(href):
    href = html.unescape(href)
    parsed = urllib.parse.urlparse(href)
    token = urllib.parse.parse_qs(parsed.query).get("u", [""])[0]
    if token.startswith("a1"):
        try:
            return base64.urlsafe_b64decode(token[2:] + "===").decode("utf-8", "replace")
        except Exception:
            return href
    return href


def _bing(query, limit):
    """Bing HTML fallback when DuckDuckGo rate-limits us."""
    url = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": query, "count": 10})
    page = _curl_fetch(url)
    results = []
    for block in re.findall(r'<li class="b_algo".*?(?=<li class="b_algo"|</ol>)', page, re.S):
        match = re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not match:
            continue
        link = _bing_url(match.group(1))
        if not link.startswith("http"):
            continue
        snippet = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        results.append({
            "title": _tidy(match.group(2)),
            "url": link,
            "snippet": _tidy(snippet.group(1)) if snippet else "",
        })
    return results[:limit]


def _jina_doc(url, timeout=10):
    """Fetch a document through Jina Reader and return the markdown body."""
    target = "https://r.jina.ai/http://" + url.replace("https://", "").replace("http://", "")
    page = _fetch(target, timeout=timeout)
    return page.split("Markdown Content:", 1)[1] if "Markdown Content:" in page else page


LEETCODE_CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".leetcode-cache.json")


def _refresh_leetcode_cache():
    try:
        _leetcode_payload()
    except Exception:
        pass


def _leetcode_payload():
    """LeetCode's public problem list, cached on disk because Cloudflare blocks direct calls."""
    try:
        if os.path.exists(LEETCODE_CACHE) and time.time() - os.path.getmtime(LEETCODE_CACHE) < 7 * 86400:
            with open(LEETCODE_CACHE, encoding="utf-8") as file:
                return json.load(file)
    except Exception:
        pass
    payload = json.loads(_jina_doc("https://leetcode.com/api/problems/all/", timeout=10).strip())
    try:
        with open(LEETCODE_CACHE, "w", encoding="utf-8") as file:
            json.dump(payload, file)
    except Exception:
        pass
    return payload


def _problem_slug(query):
    text = (query or "").lower()
    text = re.sub(r"\b(leetcode|neetcode|solution|solutions|solve|solving|problem|explain|explained|using|with|in|python|java|javascript|c\+\+|cpp|go|rust)\b", " ", text)
    text = re.sub(r"\bhow (do|to|can) (i|you)\b", " ", text)
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def _dsa_guess(query, limit=2):
    """A direct problem link is still useful when the LeetCode API is Cloudflare-blocked."""
    slug = _problem_slug(query)
    if not slug or len(slug) < 4 or slug.count("-") > 7:
        return []
    words = [w for w in slug.split("-") if w not in ("the", "a", "an", "of", "to", "and")]
    if len(words) < 2:
        return []
    title = " ".join(word.capitalize() for word in words)
    return [{
        "title": f"{title} — LeetCode",
        "url": f"https://leetcode.com/problems/{slug}/",
        "snippet": "LeetCode problem page.",
        "routed": True,
        "read": False,
        "score": 80,
    }][:limit]


def _leetcode_results(query, limit):
    """Use a cached LeetCode problem list; fall back to a direct slug guess."""
    payload = None
    try:
        if os.path.exists(LEETCODE_CACHE) and time.time() - os.path.getmtime(LEETCODE_CACHE) < 7 * 86400:
            with open(LEETCODE_CACHE, encoding="utf-8") as file:
                payload = json.load(file)
    except Exception:
        payload = None
    if payload is None:
        # Get the list for next time without making this answer wait on Cloudflare.
        threading.Thread(target=_refresh_leetcode_cache, daemon=True).start()
        return _dsa_guess(query, limit)
    tokens = _tokens(query)
    qlower = (query or "").lower()
    phrase = " ".join(tokens[:2]) if len(tokens) >= 2 else ""
    results = []
    for pair in payload.get("stat_status_pairs", []):
        stat = pair.get("stat") or {}
        title = stat.get("question__title", "")
        slug = stat.get("question__title_slug", "")
        if not title or not slug:
            continue
        hay = title.lower()
        matched = sum(1 for token in tokens if token in hay)
        if phrase and phrase in qlower and phrase not in hay:
            continue
        if matched < 2:
            continue
        exact_bonus = 100 if hay == phrase else 55 if phrase and hay.startswith(phrase) else 0
        level = (pair.get("difficulty") or {}).get("level", 0)
        label = {1: "Easy", 2: "Medium", 3: "Hard"}.get(level, "Problem")
        results.append({
            "title": f"{title} — LeetCode {label}",
            "url": "https://leetcode.com/problems/" + slug + "/",
            "snippet": f"LeetCode problem {stat.get('question_id', '')}. {label} difficulty.",
            "routed": True,
            "matches": matched,
            "score": exact_bonus + matched,
        })
    results.sort(key=lambda item: (-item["score"], -item["matches"]))
    return results[:limit] or _dsa_guess(query, limit)


PYTHON_DOC_PAGES = {
    "list comprehension": ("Python list comprehensions", "https://docs.python.org/3/tutorial/datastructures.html#list-comprehensions"),
    "decorator": ("Python decorators", "https://docs.python.org/3/glossary.html#term-decorator"),
    "generator": ("Python generators", "https://docs.python.org/3/glossary.html#term-generator"),
    "dictionary": ("Python dictionaries", "https://docs.python.org/3/tutorial/datastructures.html#dictionaries"),
}


def _python_docs_results(query, limit):
    q = (query or "").lower()
    results = []
    for key, (title, url) in PYTHON_DOC_PAGES.items():
        if all(part in q for part in key.split()):
            results.append({"title": title, "url": url, "snippet": "Official Python documentation.", "routed": True})
    return results[:limit]


API_OFFICIAL_PAGES = {
    "gemini": [("Gemini API rate limits", "https://ai.google.dev/gemini-api/docs/rate-limits")],
    "google ai studio": [("Google AI Studio", "https://aistudio.google.com/")],
    "groq": [("Groq API rate limits", "https://console.groq.com/docs/rate-limits")],
    "together": [("Together AI rate limits", "https://docs.together.ai/docs/rate-limits")],
    "fireworks": [("Fireworks AI pricing", "https://fireworks.ai/pricing")],
    "deepseek": [("DeepSeek API docs", "https://platform.deepseek.com/api-docs/")],
    "openrouter": [("OpenRouter limits", "https://openrouter.ai/docs/limits")],
    "hugging face": [("Hugging Face inference providers", "https://huggingface.co/docs/inference-providers/index")],
    "openai": [("OpenAI API pricing", "https://openai.com/api/pricing/")],
    "anthropic": [("Anthropic API pricing", "https://www.anthropic.com/pricing#api")],
    "cohere": [("Cohere pricing", "https://cohere.com/pricing")],
    "mistral": [("Mistral AI pricing", "https://mistral.ai/pricing")],
}


def _api_official_results(query, limit=6):
    """Known first-party pricing/docs pages for AI API questions."""
    q = (query or "").lower()
    results = []
    for key, pages in API_OFFICIAL_PAGES.items():
        if key not in q:
            continue
        for title, url in pages:
            results.append({
                "title": title,
                "url": url,
                "snippet": "First-party pricing or documentation page.",
                "routed": True,
                "priority_source": True,
            })
    if not results and re.search(r"free|credit|tier|no card", q):
        for title, url in [
            ("OpenAI API pricing", "https://openai.com/api/pricing/"),
            ("Gemini API rate limits", "https://ai.google.dev/gemini-api/docs/rate-limits"),
            ("Groq API rate limits", "https://console.groq.com/docs/rate-limits"),
        ]:
            results.append({
                "title": title,
                "url": url,
                "snippet": "First-party pricing or documentation page.",
                "routed": True,
                "priority_source": True,
            })
    return results[:limit]


def _jina_bing(query, limit):
    """Fetch Bing through Jina Reader: clean markdown, fewer IP blocks."""
    url = "https://r.jina.ai/http://www.bing.com/search?" + urllib.parse.urlencode({"q": query, "count": 12})
    page = _fetch(url, timeout=9)
    results = []
    pattern = re.compile(
        r"## \[([^\]]+)\]\((https?://[^\)]+)\)\s*\n(.*?)(?=\n\d+\.\s|\n## \[|\Z)",
        re.S,
    )
    for match in pattern.finditer(page):
        title = _tidy(re.sub(r"\*\*", "", match.group(1)))
        link = _bing_url(html.unescape(match.group(2)))
        if not link.startswith("http") or "bing.com" in _host_of(link):
            continue
        snippet = re.sub(r"\[[^\]]*\]\([^\)]*\)", "", match.group(3))
        results.append({"title": title, "url": link, "snippet": _tidy(snippet)})
        if len(results) >= limit:
            break
    return results


def _ddg_api(query, limit):
    """DuckDuckGo instant answers. Reliable for factual questions, not full web search."""
    url = "https://api.duckduckgo.com/?" + urllib.parse.urlencode({
        "q": query, "format": "json", "no_html": 1, "skip_disambig": 1,
    })
    payload = json.loads(_fetch(url, headers={"Accept": "application/json"}, timeout=6))
    results = []
    abstract_url = payload.get("AbstractURL", "")
    if payload.get("AbstractText") and abstract_url.startswith("http"):
        results.append({"title": _tidy(payload.get("Heading") or query), "url": abstract_url, "snippet": _tidy(payload["AbstractText"])})
    for topic in payload.get("RelatedTopics", []):
        if not isinstance(topic, dict):
            continue
        link = topic.get("FirstURL", "")
        if link.startswith("http"):
            results.append({"title": _tidy(topic.get("Text") or link), "url": link, "snippet": _tidy(topic.get("Text") or "")})
        if len(results) >= limit:
            break
    return results[:limit]


def _wikipedia(query, limit):
    """Last-resort real source when the web engines are blocking us."""
    url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "generator": "search", "gsrsearch": query,
        "gsrlimit": limit, "prop": "extracts", "exintro": 1,
        "explaintext": 1, "format": "json",
    })
    payload = json.loads(_fetch(url, headers={"Accept": "application/json"}, timeout=6))
    results = []
    for page in payload.get("query", {}).get("pages", {}).values():
        title = page.get("title", "")
        if not title:
            continue
        results.append({
            "title": title,
            "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")),
            "snippet": _tidy(page.get("extract", ""))[:300],
        })
    return results[:limit]


def _searxng(query, limit):
    url = SEARXNG_URL + "/search?" + urllib.parse.urlencode({"q": query, "format": "json", "language": "en"})
    payload = json.loads(_fetch(url, headers={"Accept": "application/json"}))
    results = []
    for item in payload.get("results", [])[:limit]:
        link = item.get("url", "")
        if link.startswith("http"):
            results.append({
                "title": _tidy(item.get("title")),
                "url": link,
                "snippet": _tidy(item.get("content")),
            })
    return results


def _parallel(tasks, budget, enough=6):
    """Run search backends concurrently. Slow backends never block the answer.

    Once enough usable results are in hand, give stragglers only a short grace
    period instead of waiting for the full budget.
    """
    output = {}
    signals = queue.Queue()

    def run(name, function):
        try:
            signals.put((name, function(), None))
        except Exception as exc:
            signals.put((name, [], exc))

    for name, function in tasks:
        threading.Thread(target=run, args=(name, function), daemon=True).start()

    def drain():
        nonlocal count
        while True:
            try:
                name, results, _error = signals.get_nowait()
            except queue.Empty:
                return
            if results:
                output[name] = results
                count += len(results)

    start = time.time()
    deadline = start + budget
    soft_deadline = start + min(4.5, budget)
    count = 0
    for _ in range(len(tasks)):
        now = time.time()
        if now >= deadline:
            break
        if now >= soft_deadline and count >= enough:
            drain()
            break
        wait = min(deadline, soft_deadline) - now
        if wait <= 0:
            wait = deadline - now
        try:
            name, results, _error = signals.get(timeout=max(0.05, wait))
        except queue.Empty:
            if count >= enough:
                drain()
                break
            continue
        if results:
            output[name] = results
            count += len(results)
    drain()
    return output


def enrich_sources(results, query="", max_pages=4):
    """Read the best pages so the model sees the actual content, not just snippets."""
    return scraper.enrich(results, query=query, max_pages=max_pages, budget=10.0)


TRACKING_PARAMS = {
    "msockid", "gclid", "fbclid", "igshid", "mc_cid", "mc_eid", "ref", "ref_src",
    "source", "campaign", "s_cid", "spm",
}


def _canonical(url):
    try:
        parsed = urllib.parse.urlsplit(url)
        params = [
            (key, value) for key, value in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
            if not key.lower().startswith("utm_") and key.lower() not in TRACKING_PARAMS
        ]
        return urllib.parse.urlunsplit(
            (parsed.scheme, parsed.netloc, parsed.path, urllib.parse.urlencode(params), "")
        )
    except Exception:
        return url


def _merge(items, routed_urls, domains, tokens):
    merged, seen = [], set()
    for item in items:
        url = _canonical((item.get("url") or "").strip())
        if not url.startswith("http") or url in seen:
            continue
        seen.add(url)
        score, tier, reason = score_source(item, domains)
        if score < -10:
            continue
        # Search snippets often echo the whole query. Judge relevance from the
        # title and URL only, otherwise dictionary pages can look relevant.
        hay = (item.get("title", "") + " " + url).lower()
        matches = sum(1 for token in tokens if token in hay)
        is_routed = bool(item.get("routed") or item.get("direct") or url in routed_urls)
        # Relevance gate: generic search engines love to return unrelated pages.
        if not is_routed:
            if matches == 0:
                continue
            if len(tokens) >= 4 and matches < 2 and score < 50:
                continue
        authority = authority_of(item, domains)
        fresh = 1 if re.search(r"20(2[4-9]|3\d)", (item.get("title", "") + " " + url).lower()) else 0
        item["url"] = url
        item.update({
            "score": score + (matches * 4) + (30 if item.get("direct") else 0)
                     + (14 * authority) + (3 * fresh),
            "tier": tier,
            "reason": reason,
            "matches": matches,
            "routed": is_routed,
            "authority": authority,
            "priority_source": bool(item.get("priority_source")),
            "fresh": bool(fresh),
        })
        merged.append(item)
    merged.sort(key=lambda x: (-x["score"], -x.get("matches", 0)))
    return merged


def web_search(query, limit=6, with_quality=False, progress=None, deep=False):
    """Return a small list of {title, url, snippet, excerpt}. Never raises."""
    query = (query or "").strip()[:400]
    if not query:
        return ([], None) if with_quality else []
    if not needs_web(query):
        return ([], None) if with_quality else []

    key = query.lower()
    cached = CACHE.get(key)
    if cached and time.time() - cached[0] < cached[3]:
        return (cached[1], cached[2]) if with_quality else cached[1]

    if progress:
        progress("Scanning the web")

    tokens = _tokens(query)
    domains = detect_domains(query)[:2]
    domain_names = [rule[0] for rule in domains]
    discovery = discovery_query(query, domain_names)
    urls = scraper.extract_urls(query)

    # Everything runs at once. One flaky backend no longer holds up the answer.
    # A pasted URL goes straight to the crawler; no search engine needed.
    tasks = []
    if not urls:
        if SEARXNG_URL:
            tasks.append(("searxng", lambda: _searxng(discovery, limit)))
        tasks.extend([
            ("duckduckgo", lambda: _duckduckgo(discovery, limit)),
            ("jina_bing", lambda: _jina_bing(discovery, limit)),
            ("bing", lambda: _bing(discovery, limit)),
            ("ddg_api", lambda: _ddg_api(discovery, limit)),
            ("wikipedia", lambda: _wikipedia(discovery, limit)),
        ])

    routed_urls = set()
    if domains and not urls:
        for rule in domains[:2]:
            name = rule[0]
            if name == "dsa":
                tasks.append(("leetcode", lambda: _leetcode_results(query, 5)))
            if name == "programming":
                tasks.append(("python_docs", lambda: _python_docs_results(query, 3)))
            if name == "ai_api":
                tasks.append(("api_official", lambda: _api_official_results(query, 6)))
            for site in rule[2][:3]:
                host = site.replace("www.", "")

                def site_search(site=site, host=host):
                    extra = _jina_bing(f"site:{site} {discovery[:160]}", 4)
                    for item in extra:
                        if host in item.get("url", ""):
                            item["routed"] = True
                            routed_urls.add(item["url"])
                    return extra

                tasks.append((f"site:{site}", site_search))

    found = _parallel(tasks, budget=7.0)

    # Read any URL the user pasted directly. That is the strongest evidence.
    direct = []
    if urls:
        if progress:
            progress("Reading the link you dropped")
        direct = scraper.crawl_urls(urls, query=query, budget=8.0)
        for doc in direct:
            doc["direct"] = True
            doc["routed"] = True
            doc["read"] = True
            doc["snippet"] = doc.get("excerpt", "")[:320]
            routed_urls.add(doc["url"])

    # A pasted URL is the evidence the user asked about. Do not dilute it with
    # generic "how to summarize" pages from search engines.
    ordered = list(direct)
    if not direct:
        for name, _function in tasks:
            ordered.extend(found.get(name, []))
    merged = _merge(ordered, routed_urls, domain_names, tokens)
    merged = merged[:max(limit, 6)]

    if merged:
        if progress:
            reading = min(len(merged), 4)
            progress(f"Reading {reading} page{'s' if reading != 1 else ''}")
        merged = enrich_sources(merged, query=query, max_pages=4)

    # Deep research follows the link graph for one more hop. This stays bounded
    # and only runs for the thorough modes.
    if deep and merged:
        read_urls = [item["url"] for item in merged if item.get("read")][:4]
        need_more = len(read_urls) < 3 or any(name in ("academic", "high-stakes") for name in domain_names)
        if read_urls and need_more:
            followed = scraper.follow_links(read_urls, query, limit=2, budget=6.0)
            if followed:
                if progress:
                    progress(f"Following {len(followed)} related link{'s' if len(followed) != 1 else ''}")
                for doc in followed:
                    doc.update({
                        "read": True,
                        "routed": True,
                        "snippet": doc.get("excerpt", "")[:320],
                        "score": 40,
                        "tier": "OK",
                        "reason": "",
                        "matches": 1,
                    })
                merged.extend(followed)
                merged.sort(key=lambda item: -item.get("score", 0))
                merged = merged[:max(limit, 6)]

    # Last resort: pages Verity has already read and stored locally.
    # Strict gate here too: never poison an answer with loosely matched pages.
    used_knowledge = False
    if not merged:
        saved = scraper.search_knowledge(query, limit=8)
        merged = [
            item for item in saved
            if any(token in (item.get("title", "") or "").lower() for token in tokens)
            and _relevant(item, tokens)
        ][:5]
        used_knowledge = bool(merged)

    warning = None
    read_count = sum(1 for item in merged if item.get("read") or item.get("direct"))
    if not merged:
        warning = "No live pages could be read for this question; check the key claims before relying on the answer."
    elif not read_count:
        warning = "Live search returned snippets only for this question; cross-check the key claims."
    elif used_knowledge:
        warning = "Live search was unavailable; this answer uses pages Verity read earlier. Check anything time-sensitive."

    if len(CACHE) > 60:
        CACHE.clear()
    # Empty/broken results expire fast so one bad query does not poison the next.
    CACHE[key] = (time.time(), merged, warning, CACHE_TTL if merged else 45)
    return (merged, warning) if with_quality else merged
