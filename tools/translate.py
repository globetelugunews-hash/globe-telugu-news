"""Globe Telugu News translator.

The site is written in Telugu. This script translates it into the other
languages in i18n/languages.json with Gemini:

  news   news.json (title + summary of each story) -> i18n/news-<code>.json
         Only stories not translated yet are sent; translations of stories
         that left news.json are dropped. Run by .github/workflows/translate.yml
         every time news.json changes.
  ui     i18n/ui-te.json (home page text) -> i18n/ui.json (all languages).
         Run by hand when home page text changes.

Run:  GEMINI_API_KEY=... python3 tools/translate.py news|ui [--only hi,ta]
"""
import argparse, json, os, re, sys, time, urllib.error
from concurrent.futures import ThreadPoolExecutor

from collect import SITE, get

I18N = os.path.join(SITE, "i18n")
MODEL = os.environ.get("GEMINI_TRANSLATE_MODEL", "gemini-flash-lite-latest")
BATCH = 10

def gemini(prompt, key):
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2}}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    for attempt in range(4):
        try:
            r = json.loads(get(url, json.dumps(body).encode(), {"Content-Type": "application/json", "x-goog-api-key": key}))
            return json.loads(r["candidates"][0]["content"]["parts"][0]["text"], strict=False)
        except (urllib.error.HTTPError, TimeoutError, KeyError, json.JSONDecodeError) as e:
            if attempt == 3 or (isinstance(e, urllib.error.HTTPError) and e.code not in (429, 500, 503)):
                raise
            time.sleep(20 * (attempt + 1))

RULES = """Translate from Telugu into each of these languages: {langs}. Write each the way a news site in that language would:
natural, clear, neutral. Keep every fact, number, date and name exactly; do not add or drop information. Write names of
people and places in each language's own script, except brand names such as YouTube, WhatsApp, Instagram, Facebook,
Android, Shorts, which stay in English. "Globe Telugu News" (గ్లోబ్ తెలుగు న్యూస్) is our brand: write it as
Globe Telugu News in each language's script."""

def script_ok(lang, text):
    """True if most letters of text are in the language's own script (Gemini sometimes answers in a neighbouring script)."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return True
    own = sum(1 for c in letters if re.match(f"[{lang['script']}]", c))
    latin = sum(1 for c in letters if c.isascii())
    return own >= 0.6 * (len(letters) - latin) and (lang["code"] == "en" or own > latin)

def names(group):
    return "; ".join(f'{l["code"]} = {l["en"]}' for l in group)

def groups(langs, n):
    langs = [l for l in langs if l["code"] != "te"]
    return [langs[i:i + n] for i in range(0, len(langs), n)]

def news_path(code):
    return os.path.join(I18N, f"news-{code}.json")

def load_news(code):
    try:
        return {x["id"]: x for x in json.load(open(news_path(code), encoding="utf-8"))["items"]}
    except Exception:
        return {}

def news_group(group, items, key):
    """One Gemini call per batch of stories, covering every language in the group (saves free-tier requests)."""
    old = {l["code"]: load_news(l["code"]) for l in group}
    todo = [x for x in items if any(x["id"] not in old[c] for c in old)]
    for i in range(0, len(todo), BATCH):
        part = todo[i:i + BATCH]
        ids = {x["id"] for x in part}
        src = [{"id": x["id"], "title": x["title"], "summary": x["summary"]} for x in part]
        prompt = (RULES.format(langs=names(group)) + "\nReturn JSON only: an object whose keys are the language codes ("
                  + ", ".join(old) + "), each a list of {\"id\", \"title\", \"summary\"} with the same ids as the input.\n"
                  + json.dumps(src, ensure_ascii=False))
        try:
            out = gemini(prompt, key)
        except Exception as e:
            print(f"! {names(group)}: {e}", file=sys.stderr)
            break
        for l in group:
            code = l["code"]
            for y in out.get(code, []) if isinstance(out, dict) else []:
                if (isinstance(y, dict) and y.get("id") in ids and y.get("title") and y.get("summary")
                        and script_ok(l, y["title"] + y["summary"])):
                    old[code][y["id"]] = {"id": y["id"], "title": y["title"].strip(), "summary": y["summary"].strip()}
    res = []
    for code, d in old.items():
        keep = [d[x["id"]] for x in items if x["id"] in d]
        json.dump({"lang": code, "items": keep}, open(news_path(code), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        res.append(f"{code}: {len(keep)}/{len(items)}")
    return ", ".join(res)

def ui_group(group, src, key):
    prompt = (RULES.format(langs=names(group)) + "\nThese are the text strings of our news website (keys s0..s7 are"
              " times of day, c_* are news categories; in the news reader strings the key is the Telugu text itself and"
              " {t}, {n}, {h}, {m}, {d} are placeholders that must stay unchanged; {t} is a clock time like 10 PM). Return JSON only: an object whose keys are the language codes ("
              + ", ".join(l["code"] for l in group) + "), each an object with exactly the same keys as the input.\n"
              + json.dumps(src, ensure_ascii=False))
    try:
        out = gemini(prompt, key)
    except Exception as e:
        print(f"! {names(group)}: {e}", file=sys.stderr)
        return {}
    return {l["code"]: {k: (out[l["code"]].get(k) or v) for k, v in src.items()}
            for l in group if isinstance(out, dict) and isinstance(out.get(l["code"]), dict)
            and script_ok(l, " ".join(str(v) for v in out[l["code"]].values()))}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["news", "ui", "app"])
    ap.add_argument("--only", default="")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--force", action="store_true", help="ui: redo languages already translated")
    ap.add_argument("--passes", type=int, default=4, help="news: rounds to retry missing translations")
    ap.add_argument("--group", type=int, default=4, help="languages per Gemini call")
    a = ap.parse_args()
    key = os.environ.get("GEMINI_API_KEY") or sys.exit("Set GEMINI_API_KEY first")
    langs = json.load(open(os.path.join(I18N, "languages.json"), encoding="utf-8"))
    if a.only:
        langs = [l for l in langs if l["code"] in a.only.split(",")]
    if a.what == "news":
        items = json.load(open(os.path.join(SITE, "news.json"), encoding="utf-8"))["items"]
        for attempt in range(a.passes):  # Gemini free tier is often busy: go round again for what is missing
            todo = [g for g in groups(langs, a.group) if any(x["id"] not in load_news(l["code"]) for l in g for x in items)]
            if not todo:
                break
            if attempt:
                time.sleep(60)
            with ThreadPoolExecutor(a.workers) as ex:
                for r in ex.map(lambda g: news_group(g, items, key), todo):
                    print(r)
    else:
        name = "ui" if a.what == "ui" else "app"
        src = json.load(open(os.path.join(I18N, f"{name}-te.json"), encoding="utf-8"))
        path = os.path.join(I18N, f"{name}.json")
        try:
            ui = json.load(open(path, encoding="utf-8"))
        except Exception:
            ui = {}
        if name == "app":  # keys are the Telugu text itself; Telugu needs no table
            ui.pop("te", None)
        else:
            ui["te"] = src
        with ThreadPoolExecutor(a.workers) as ex:
            todo = [l for l in langs if l["code"] != "te" and (a.force or l["code"] not in ui)]
            for d in ex.map(lambda g: ui_group(g, src, key), groups(todo, a.group)):
                for code, v in d.items():
                    ui[code] = v
                    print(code, v.get("hero_1"), v.get("hero_2"))
        json.dump(ui, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

if __name__ == "__main__":
    main()
