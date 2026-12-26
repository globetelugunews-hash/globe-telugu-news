# Globe Telugu News

Telugu short-news website: every story in 60 words, a new edition every 12 hours (6 AM and 6 PM IST).

| File | What it is |
|---|---|
| `index.html` | Landing page |
| `app.html` | News reader (swipe cards, districts, save, share) |
| `admin.html` | Editor: write stories, review collected drafts, export `news.json` |
| `cricket.html` | Cricket dashboard: live scores (SportScore widgets, keep the "Powered by SportScore" link), Telugu cricket news with tabs (international, IPL, Test, T20, ODI, women) |
| `cricket.json` | Cricket news shown on cricket.html, written every 6 hours by `tools/cricket.py` from `tools/cricket_sources.json` |
| `i18n/` | Languages: `languages.json` (menu order: Telugu, English, then 21 Indian languages), `ui-te.json` (home page text, Telugu original), `ui.json` (all languages, made by `tools/translate.py ui`), `news-<code>.json` (translated stories) |
| `tools/translate.py` | Gemini translation of news (`news`, run by `.github/workflows/translate.yml` twice after each edition) and of home page text (`ui`, run by hand) |
| `news.json` | The live edition the site shows |
| `seen.json` | Links already drafted in the last 4 days, so rejected stories do not come back |
| `drafts.json` | Stories collected automatically, waiting for an editor |
| `tools/collect.py` | Reads RSS feeds in `tools/sources.json`, writes Telugu drafts with Gemini |
| `.github/workflows/collect.yml` | Runs the collector every 6 hours; the drafts of two runs make one edition |
| `tools/images.py` | Adds a freely licensed Wikimedia Commons photo, with credit, to each collected story |

## Posting an edition
1. Open `admin.html`, go to the drafts tab, check each draft, add a photo you own or have a licence for, and press ✓.
2. Press **కొత్త ఎడిషన్ ప్రారంభించు**, then **పబ్లిష్ ఫైల్ (news.json)**.
3. Replace `news.json` in this repo with the exported file (GitHub: open news.json → edit → paste → Commit). The site updates in about a minute.

## Setup
- Add a repository secret `GEMINI_API_KEY` (free key from https://aistudio.google.com/apikey).
- Host with Cloudflare Pages: connect this repo, build command empty, output directory `/`.
- Use only feeds and photos you are allowed to republish. Set `images_allowed: true` in `sources.json` only for licensed sources.
