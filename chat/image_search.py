"""Keyless educational image search with attribution metadata."""

import json
import re
import urllib.parse
import urllib.request

UA = "VerityLearn/1.0 (local educational app)"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
OPENVERSE_API = "https://api.openverse.org/v1/images/"


def _get_json(url, timeout=12):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read().decode("utf-8", "replace"))


def _clean(text, limit=160):
    text = re.sub(r"<[^>]+>", "", str(text or ""))
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _commons(query, limit):
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": f"filetype:bitmap {query[:120]}", "gsrnamespace": "6",
        "gsrlimit": str(max(limit * 2, 6)), "prop": "imageinfo",
        "iiprop": "url|extmetadata", "iiurlwidth": "720",
    }
    data = _get_json(COMMONS_API + "?" + urllib.parse.urlencode(params))
    out = []
    for page in (data.get("query", {}).get("pages", {}) or {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        url = info.get("thumburl") or info.get("url") or ""
        if not url.startswith("https://"):
            continue
        meta = info.get("extmetadata") or {}
        out.append({
            "title": _clean(page.get("title", "").replace("File:", "")),
            "url": _clean(info.get("descriptionurl") or url, 600),
            "image": url,
            "source": "Wikimedia Commons",
            "license": _clean((meta.get("LicenseShortName") or {}).get("value", ""), 60),
        })
        if len(out) >= limit:
            break
    return out


def _openverse(query, limit):
    params = {"q": query[:120], "page_size": str(max(limit, 4)), "license_type": "commercial,modification"}
    data = _get_json(OPENVERSE_API + "?" + urllib.parse.urlencode(params))
    out = []
    for item in (data.get("results") or [])[:limit]:
        image = item.get("thumbnail") or item.get("url") or ""
        if not image.startswith("https://"):
            continue
        out.append({
            "title": _clean(item.get("title") or "Image"),
            "url": _clean(item.get("foreign_landing_url") or item.get("source") or image, 600),
            "image": image,
            "source": _clean(item.get("source") or "Openverse", 60),
            "license": _clean(item.get("license") or "", 60),
        })
    return out


def search_images(query, limit=3):
    query = re.sub(r"\s+", " ", str(query or "").strip())[:160]
    if not query:
        return []
    tokens = [t.lower() for t in re.findall(r"[a-z0-9]{4,}", query) if t.lower() not in {"from", "with", "that", "this", "your", "about"}]
    for finder in (_commons, _openverse):
        try:
            results = finder(query, limit * 3)
            if tokens:
                results = [r for r in results if any(t in (r.get("title", "").lower() + " " + r.get("url", "").lower()) for t in tokens)]
            if results:
                return results[:limit]
        except Exception:
            continue
    return []
