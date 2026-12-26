"""Globe Telugu News collector.

Every 6 hours: read the RSS feeds in sources.json, take stories from the last
14 hours (some feeds run hours late), have Gemini pick the top news and write a fresh Telugu headline and a summary of at most 60
words in our own words, and save them to drafts.json for an editor to review
in admin.html. Nothing is published without an editor.

Run:  GEMINI_API_KEY=... python3 collect.py  [--hours 14] [--max 24]
"""
import argparse, email.utils, html, json, os, re, sys, time, urllib.error, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
CATS = ["ap", "ts", "national", "world", "sports", "cinema", "business", "tech"]
DISTS = ["hyd", "wgl", "krn", "kmm", "nzb", "adb", "nlg", "mbnr", "mdk", "vsp", "sklm", "vzm", "rjy", "kkd", "elr", "vja", "gnt", "ong", "nlr", "tpt", "kdp", "atp", "knl"]
MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")
UA = "Mozilla/5.0 (compatible; GlobeTeluguNewsCollector/1.0)"

def get(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=90) as r:
        return r.read()

def text(el, tag):
    x = el.find(tag)
    return (x.text or "").strip() if x is not None else ""

def strip(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()

def parse_date(s):
    try:
        return email.utils.parsedate_to_datetime(s).astimezone(timezone.utc)
    except Exception:
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)
        except Exception:
            return None

def lenient_parse(raw):
    """Fallback for feeds with broken XML: pull items out with regexes."""
    t = raw.decode("utf-8", "replace")
    t = re.sub(r"&(?!#?\w+;)", "&amp;", t)
    t = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", t)
    try:
        return ET.fromstring(t.encode("utf-8"))
    except ET.ParseError:
        root = ET.Element("rss")
        for blk in re.findall(r"<item\b.*?</item>", t, re.S):
            it = ET.SubElement(root, "item")
            for tag in ("title", "link", "description", "pubDate"):
                m = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", blk, re.S)
                v = m.group(1) if m else ""
                v = re.sub(r"^<!\[CDATA\[|\]\]>$", "", v.strip())
                ET.SubElement(it, tag).text = v
        return root

def read_feed(src):
    raw = get(src["url"])
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        root = lenient_parse(raw)
    out = []
    for it in root.iter("item"):  # RSS 2.0
        img = ""
        for m in it:
            if m.tag.endswith("content") or m.tag.endswith("thumbnail") or m.tag == "enclosure":
                u = m.get("url", "")
                if u.startswith("https://") and (m.get("type", "image").startswith("image") or m.tag.endswith("thumbnail")):
                    img = img or u
        out.append({"title": strip(text(it, "title")), "link": text(it, "link"),
                    "desc": strip(text(it, "description"))[:1500], "date": parse_date(text(it, "pubDate")), "img": img})
    ns = "{http://www.w3.org/2005/Atom}"
    for it in root.iter(ns + "entry"):  # Atom
        link = it.find(ns + "link")
        out.append({"title": strip(text(it, ns + "title")), "link": link.get("href", "") if link is not None else "",
                    "desc": strip(text(it, ns + "summary"))[:1500], "date": parse_date(text(it, ns + "updated")), "img": ""})
    return out

PROMPT = """You are a sub-editor at Globe Telugu News, a Telugu short-news outlet.
From the source item below, write ORIGINAL Telugu copy in your own words. Do not copy sentences from the source.
Return JSON only: {"title": "...", "summary": "...", "cat": "...", "dist": "...", "img_q": ["...", "..."]}
- title: a Telugu headline, at most 12 words.
- summary: Telugu, 40 to 60 words, only facts stated in the source; no opinions, no invented details.
- cat: one of %s (best fit).
- dist: one of %s if the story is clearly about that district/city or a town/mandal in it (e.g. Kothagudem -> kmm, Sangareddy -> mdk, Ongole -> ong), else "".
- img_q: two English search phrases (1 to 4 words each) for a file photo of the story's main subject: first the main public figure, place, building or organisation named, then the general subject (e.g. ["Revanth Reddy", "Hyderabad Metro"]). Never name a crime victim, accused person, child or private person.
Source name: %s
Headline: %s
Text: %s"""

def rewrite(item, src, key):
    body = {"contents": [{"parts": [{"text": PROMPT % (CATS, DISTS, src["name"], item["title"], item["desc"] or "(none)")}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4}}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    for attempt in range(4):  # free tier: back off on rate limits and overload
        try:
            r = json.loads(get(url, json.dumps(body).encode(), {"Content-Type": "application/json", "x-goog-api-key": key}))
            break
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 503) or attempt == 3:
                raise
            time.sleep(15 * (attempt + 1))
        except TimeoutError:
            if attempt == 3:
                raise
    out = json.loads(r["candidates"][0]["content"]["parts"][0]["text"])
    words = out.get("summary", "").split()
    if len(words) > 60:
        out["summary"] = " ".join(words[:60])
    if out.get("cat") not in CATS:
        out["cat"] = src.get("cat", "national")
    if out.get("dist") not in DISTS:
        out["dist"] = ""
    return out

RANK = """You are the news editor of Globe Telugu News, read by Telugu people in Andhra Pradesh, Telangana and abroad.
From the numbered headlines below choose ALL the top news: every major story a reader would expect to see today.
Major local news from Andhra Pradesh and Telangana comes first, then US visa/NRI/Gulf news, then national, money, sports, cinema, world.
List each event once, even if several sources carry it. Leave out opinion pieces, photo galleries, routine notices and minor items.
Return JSON only: a list of at most %d numbers, most important first.
%s"""

def rank(pool, n, key):
    """One Gemini call that puts the major stories first. If it fails, keep the order given."""
    lines = "\n".join(f"{i}. [{src['name']}] {it['title'][:160]}" for i, (src, it) in enumerate(pool))
    body = {"contents": [{"parts": [{"text": RANK % (n, lines)}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1}}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    for attempt in range(3):
        try:
            r = json.loads(get(url, json.dumps(body).encode(), {"Content-Type": "application/json", "x-goog-api-key": key}))
            ids = json.loads(r["candidates"][0]["content"]["parts"][0]["text"])
            ids = list(dict.fromkeys(i for i in ids if type(i) is int and 0 <= i < len(pool)))
            if ids:
                return [pool[i] for i in ids]
        except Exception as e:
            print(f"! ranking failed: {e}", file=sys.stderr)
        time.sleep(15 * (attempt + 1))
    return pool

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=6)
    ap.add_argument("--max", type=int, default=24)
    ap.add_argument("--per-source", type=int, default=30, help="newest headlines per source to choose from")
    ap.add_argument("--gap", type=float, default=6, help="seconds between Gemini calls (free tier is ~10 a minute)")
    ap.add_argument("--sources", default=os.path.join(HERE, "sources.json"))
    ap.add_argument("--out", default=os.path.join(SITE, "drafts.json"))
    a = ap.parse_args()
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        sys.exit("Set GEMINI_API_KEY first (free key: https://aistudio.google.com/apikey)")
    sources = json.load(open(a.sources, encoding="utf-8"))["sources"]
    since = datetime.now(timezone.utc) - timedelta(hours=a.hours)
    old = []
    if os.path.exists(a.out):
        try:
            old = json.load(open(a.out, encoding="utf-8"))
        except Exception:
            old = []
    seen_path = os.path.join(SITE, "seen.json")  # {link: when drafted}: stories the editor rejected do not come back
    now = datetime.now(timezone.utc)
    try:
        log = {k: v for k, v in json.load(open(seen_path, encoding="utf-8")).items()
               if datetime.fromisoformat(v) > now - timedelta(days=4)}
    except Exception:
        log = {}
    seen = {d.get("link") for d in old} | set(log)
    try:
        seen |= {d.get("link") for d in json.load(open(os.path.join(SITE, "news.json"), encoding="utf-8"))["items"]}
    except Exception:
        pass
    queues = []
    for src in sources:
        try:
            items = read_feed(src)
        except Exception as e:
            print(f"! {src['name']}: {e}", file=sys.stderr)
            continue
        fresh = [it for it in items if it["title"] and it["link"].startswith("https://") and it["link"] not in seen
                 and not (it["date"] and it["date"] < since)]
        queues.append((src, fresh[:a.per_source]))
    # take one story from each source in turn, so every source gets a share
    order = [(src, q[i]) for i in range(a.per_source) for src, q in queues if i < len(q)]
    print(f"{len(order)} fresh headlines")
    if order:
        order = rank(order, a.max, key)
    new, fails = [], 0
    for src, it in order:
        if len(new) >= a.max or fails >= 5:
            break
        if it["link"] in seen:
            continue
        try:
            w = rewrite(it, src, key)
            fails = 0
        except Exception as e:
            fails += 1
            print(f"! rewrite failed for {it['link']}: {e}", file=sys.stderr)
            time.sleep(a.gap)
            continue
        seen.add(it["link"])
        log[it["link"]] = now.isoformat(timespec="seconds")
        new.append({"id": "d" + str(int(time.time() * 1000)) + str(len(new)), "title": w["title"], "summary": w["summary"],
                    "cat": w["cat"], "dist": w["dist"], "src": src["name"], "link": it["link"],
                    "img": it["img"] if src.get("images_allowed") else "", "credit": src["name"] if src.get("images_allowed") and it["img"] else "",
                    "img_q": w.get("img_q") or [], "top": False, "time": (it["date"] or datetime.now(timezone.utc)).isoformat(),
                    "orig_title": it["title"]})
        print(f"+ {src['name']}: {w['title']}")
        time.sleep(a.gap)
    from images import add_images
    try:
        live = json.load(open(os.path.join(SITE, "news.json"), encoding="utf-8"))["items"]
    except Exception:
        live = []
    print(f"{add_images(old + new, {x.get('img') for x in live})} photos added")
    json.dump(old + new, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(log, open(seen_path, "w", encoding="utf-8"), indent=0)
    print(f"{len(new)} new drafts -> {a.out}")

if __name__ == "__main__":
    main()
