"""Finds a freely licensed photo on Wikimedia Commons for each story that has none.

Used by collect.py and cricket.py. Only public domain, CC0, CC BY and CC BY-SA photos are taken, and the
photographer and licence go into "credit". Photos are file photos of the subject, not of the event, so
an editor checks each one before publishing.

Run:  python3 tools/images.py drafts.json     (stories need "img_q": ["search phrase", ...])
"""
import json, re, sys, time, urllib.error, urllib.parse
from collect import get, strip

API = "https://commons.wikimedia.org/w/api.php?"
FREE = re.compile(r"^(cc0|public domain|pd\b|cc by(-sa)? \d)", re.I)
SKIP = re.compile(r"\b(logo|map|diagram|chart|poster|stamp|cover|screenshot|seal|emblem|flag|icon|scan|banner)\b", re.I)
FALLBACK = {
    "ap": ["Vijayawada city", "Visakhapatnam city", "Andhra Pradesh village", "Amaravati Andhra Pradesh"],
    "ts": ["Hyderabad skyline", "Telangana Secretariat", "Charminar", "Telangana village"],
    "national": ["Parliament of India building", "India Gate", "Rashtrapati Bhavan"],
    "world": ["United Nations headquarters", "world leaders summit"],
    "sports": ["stadium India", "cricket stadium India"],
    "cricket": ["cricket stadium", "cricket ground match", "cricket bat ball", "cricket pitch", "cricket stadium India"],
    "cinema": ["cinema hall India", "film camera"],
    "business": ["Bombay Stock Exchange building", "Reserve Bank of India building", "Indian rupee notes"],
    "tech": ["HITEC City", "data center servers", "laptop computer"],
}

def search(q):
    """Usable photos for one search phrase, best match first."""
    url = API + urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 15,
        "gsrsearch": q + " filetype:bitmap filemime:image/jpeg", "prop": "imageinfo",
        "iiprop": "url|size|extmetadata", "iiurlwidth": 960,
        "iiextmetadatafilter": "LicenseShortName|Artist|DateTimeOriginal"})
    for attempt in range(4):  # shared servers are often told to slow down
        wait = 5 * (attempt + 1)
        try:
            r = json.loads(get(url))
            if "error" not in r:
                break
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 503):
                raise
            wait = min(60, int(e.headers.get("Retry-After") or wait))
        if attempt == 3:
            raise RuntimeError("Wikimedia Commons is busy")
        time.sleep(wait)
    out = []
    for p in sorted(r.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99)):
        i = (p.get("imageinfo") or [{}])[0]
        m = {k: strip(str(v.get("value", ""))) for k, v in (i.get("extmetadata") or {}).items()}
        lic, w, h = m.get("LicenseShortName", ""), i.get("width", 0), i.get("height", 1)
        year = re.search(r"\b(1[89]|20)\d\d\b", m.get("DateTimeOriginal", ""))
        if (w < 800 or not 1.15 <= w / h <= 2.4 or not FREE.match(lic) or SKIP.search(p["title"])
                or (year and int(year.group()) < 2005) or not i.get("thumburl", "").startswith("https://")):
            continue
        artist = m.get("Artist", "")[:50] or "Wikimedia Commons"
        out.append({"img": i["thumburl"], "img_link": i.get("descriptionurl", ""), "credit": f"{artist} / {lic}, Wikimedia Commons"})
    return out

def queries(x):
    q = x.get("img_q") or []
    return [str(s).strip() for s in (q if isinstance(q, list) else [q]) if str(s).strip()][:3]

def add_images(items, used=(), gap=1.5):
    """Give every story without a photo the best unused match; category photos are the last resort.
    Up to 4 other matches go into "img_options", for the editor to swap in when the first one does not fit."""
    used = set(used) | {x.get("img") for x in items if x.get("img")}
    cache, n, busy = {}, 0, 0
    for x in items:
        if x.get("img"):
            continue
        for q in queries(x) + FALLBACK.get("cricket" if "fmt" in x else x.get("cat"), []):
            if q not in cache:
                if busy >= 3:  # Commons keeps refusing: leave the rest to the next run
                    return n
                try:
                    cache[q] = search(q)
                    busy = 0
                except Exception as e:
                    print(f"! photo search failed for {q}: {e}", file=sys.stderr)
                    cache[q] = []
                    busy += 1
                time.sleep(gap)
            hits = [h for h in cache[q] if h["img"] not in used]
            if hits:
                x.update(hits[0])
                if "fmt" not in x:
                    x["img_options"] = hits[1:5]
                used.add(hits[0]["img"])
                n += 1
                break
    return n

if __name__ == "__main__":
    for path in sys.argv[1:]:
        d = json.load(open(path, encoding="utf-8"))
        items = d["items"] if isinstance(d, dict) else d
        print(f"{add_images(items)} photos added -> {path}")
        json.dump(d, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
