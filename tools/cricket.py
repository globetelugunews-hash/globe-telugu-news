"""Globe Telugu News cricket collector.

Reads the cricket RSS feeds in cricket_sources.json, writes a short Telugu
headline and summary (our own words, facts from the feed only), plus an
English version for the English site, for each new
story with Gemini, tags its format (international, IPL, Test, T20, ODI...),
and keeps the newest stories from the last 48 hours in cricket.json, which
cricket.html shows. Every item links back to its source.

Run:  GEMINI_API_KEY=... python3 tools/cricket.py [--max 8]
"""
import argparse, json, os, sys, time, urllib.error
from datetime import datetime, timedelta, timezone

from collect import HERE, SITE, MODEL, get, read_feed

FMTS = ["intl", "ipl", "test", "t20", "odi", "women", "domestic"]

PROMPT = """You are a sub-editor at Globe Telugu News, a Telugu cricket news page.
From the source item below, write ORIGINAL Telugu copy, and the same story in English, in your own words. Do not copy sentences from the source.
Return JSON only: {"title": "...", "summary": "...", "title_en": "...", "summary_en": "...", "fmt": [...]}
- title: a Telugu headline, at most 12 words. Write player and team names in Telugu script.
- summary: Telugu, 20 to 40 words, only facts stated in the headline and text below. No scores, numbers or names that are not in the source. No opinions. Do not guess who played whom, who won, or which team a player plays for unless the source says it.
- title_en, summary_en: the same headline and summary in plain English (same facts, same rules; do not copy the source headline word for word).
- fmt: list of tags from %s that clearly apply: "ipl" for the Indian Premier League, "test" for Test matches, "t20" for any T20 (T20I, IPL, BBL, PSL...), "odi" for one-day internationals, "intl" for any international (country vs country) cricket, "women" for women's cricket, "domestic" for national leagues and first-class cricket (Ranji, county, BBL, PSL...).
Source name: %s
Headline: %s
Text: %s"""

def rewrite(item, src, key):
    body = {"contents": [{"parts": [{"text": PROMPT % (FMTS, src["name"], item["title"], item["desc"] or "(none)")}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3}}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    for attempt in range(4):
        try:
            r = json.loads(get(url, json.dumps(body).encode(), {"Content-Type": "application/json", "x-goog-api-key": key}))
            break
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 503) or attempt == 3:
                raise
            time.sleep(15 * (attempt + 1))
    out = json.loads(r["candidates"][0]["content"]["parts"][0]["text"])
    words = out.get("summary", "").split()
    if len(words) > 45:
        out["summary"] = " ".join(words[:45])
    out["fmt"] = [f for f in out.get("fmt", []) if f in FMTS]
    en = {"title": str(out.get("title_en") or "").strip(), "summary": " ".join(str(out.get("summary_en") or "").split()[:45])}
    out["en"] = en if en["title"] and en["summary"] else None
    return out

EN_PROMPT = """Translate these Telugu cricket news items into plain, natural English for a news site.
Keep every fact, name and number exactly; add nothing. headline_source is the original English headline: use it
for the correct spelling of names, but do not copy it word for word. Summary at most 45 words.
Return JSON only: a list of {"id", "title", "summary"} with the same ids.
%s"""

def add_english(items, key, n=20):
    """One Gemini call that writes the English version of stories that have none yet (older stories, or ones
    whose rewrite came back without English). Failures are skipped: the next run tries again."""
    todo = [x for x in items if not x.get("en")][:n]
    if not todo:
        return 0
    src = [{"id": x["id"], "headline_source": x.get("orig_title", ""), "title": x["title"], "summary": x["summary"]} for x in todo]
    body = {"contents": [{"parts": [{"text": EN_PROMPT % json.dumps(src, ensure_ascii=False)}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2}}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    try:
        r = json.loads(get(url, json.dumps(body).encode(), {"Content-Type": "application/json", "x-goog-api-key": key}))
        out = json.loads(r["candidates"][0]["content"]["parts"][0]["text"])
    except Exception as e:
        print(f"! English backfill failed: {e}", file=sys.stderr)
        return 0
    by = {str(y.get("id")): y for y in out if isinstance(y, dict)} if isinstance(out, list) else {}
    done = 0
    for x in todo:
        y = by.get(x["id"])
        if y and str(y.get("title") or "").strip() and str(y.get("summary") or "").strip():
            x["en"] = {"title": y["title"].strip(), "summary": " ".join(y["summary"].split()[:45])}
            done += 1
    return done

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=8, help="new stories per run")
    ap.add_argument("--keep-hours", type=float, default=48)
    ap.add_argument("--keep", type=int, default=40)
    ap.add_argument("--gap", type=float, default=6)
    ap.add_argument("--out", default=os.path.join(SITE, "cricket.json"))
    a = ap.parse_args()
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        sys.exit("Set GEMINI_API_KEY first")
    sources = json.load(open(os.path.join(HERE, "cricket_sources.json"), encoding="utf-8"))["sources"]
    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=a.keep_hours)
    try:
        old = json.load(open(a.out, encoding="utf-8")).get("items", [])
    except Exception:
        old = []
    old = [x for x in old if datetime.fromisoformat(x["time"]) >= since]
    seen = {x["link"] for x in old}
    fresh = []
    for src in sources:
        try:
            items = read_feed(src)
        except Exception as e:
            print(f"! {src['name']}: {e}", file=sys.stderr)
            continue
        for it in items:
            if it["title"] and it["link"].startswith("http") and it["link"] not in seen and it["date"] and it["date"] >= since:
                seen.add(it["link"])
                fresh.append((src, it))
    fresh.sort(key=lambda p: p[1]["date"], reverse=True)
    new, fails = [], 0
    for src, it in fresh[:a.max]:
        if fails >= 4:
            break
        try:
            w = rewrite(it, src, key)
            fails = 0
        except Exception as e:
            fails += 1
            print(f"! rewrite failed for {it['link']}: {e}", file=sys.stderr)
            time.sleep(a.gap)
            continue
        new.append({"id": "c" + str(int(time.time() * 1000)) + str(len(new)), "title": w["title"], "summary": w["summary"],
                    "fmt": w["fmt"], **({"en": w["en"]} if w["en"] else {}), "src": src["name"], "link": it["link"].replace("http://", "https://", 1),
                    "time": it["date"].isoformat(), "orig_title": it["title"]})
        print(f"+ {src['name']}: {w['title']} {w['fmt']}")
        time.sleep(a.gap)
    items = sorted(new + old, key=lambda x: x["time"], reverse=True)[:a.keep]
    # these stories go live without an editor, so they only get general ground photos from a checked list
    photos = json.load(open(os.path.join(HERE, "cricket_photos.json"), encoding="utf-8"))
    used = [x.get("img") for x in items]
    for x in items:
        if not x.get("img"):
            x.update(min(photos, key=lambda p: used.count(p["img"])))
            used.append(x["img"])
    print(f"{add_english(items, key)} older stories given English")
    json.dump({"updated": now.replace(microsecond=0).isoformat(), "items": items},
              open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(new)} new cricket stories, {len(items)} kept -> {a.out}")

if __name__ == "__main__":
    main()
