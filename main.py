#!/usr/bin/env python3
"""
Whole Lotta Gaming HQ bot v2.1.

What it does:
- Checks gaming news RSS feeds on a schedule (GitHub Actions).
- Scores stories and picks only the strongest ones.
- Uses the exact owner-supplied WLG logo from assets/logo.png.
- Finds a legit picture: Pixabay first, then Wikimedia, then Openverse.
- Makes a WLG poster around that picture, or a typography-hero poster.
- FORCE_TEST=1 (or --force-test) sends ONE top story to Discord now,
  ignoring seen/score, without touching seen.json. For testing only.
- Writes a caption in the WLG style for that category.
- Sends poster + caption to a private Discord channel via webhook.
- Sends one original meme per day and occasional clip alerts to review.

Secrets are read from environment variables. Never paste a Discord
webhook URL into this file.
"""

import argparse
import calendar
import hashlib
import html
import io
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    import feedparser
except ImportError:  # Sample mode still works without it.
    feedparser = None
import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

BASE_DIR = Path(__file__).resolve().parent
OUT_DIR = BASE_DIR / "out"
FONT_DIR = BASE_DIR / "fonts"
STATE_FILE = BASE_DIR / "seen.json"
HANDLE = "@wholelottagaminghq"
NO_FONT_DOWNLOAD = False
IMAGE_CACHE_DIR = OUT_DIR / "source-images"
LOGO_PATH = BASE_DIR / "assets" / "logo.png"

# ---------------------------------------------------------------------------
# EDIT ME: news sources (RSS). Add or remove feeds here.
# ---------------------------------------------------------------------------
FEEDS = [
    {"name": "IGN", "url": "https://feeds.feedburner.com/ign/all"},
    {"name": "GameSpot", "url": "https://www.gamespot.com/feeds/news/"},
    {"name": "Eurogamer", "url": "https://www.eurogamer.net/feed"},
    {"name": "Polygon", "url": "https://www.polygon.com/rss/index.xml"},
    {"name": "PC Gamer", "url": "https://www.pcgamer.com/rss/"},
    {"name": "Kotaku", "url": "https://kotaku.com/rss"},
]

# EDIT ME: franchises/topics that boost a story score, with hashtags.
BIG_TOPICS = {
    "gta": (30, "#GTA"),
    "grand theft auto": (30, "#GTA"),
    "fortnite": (24, "#Fortnite"),
    "minecraft": (24, "#Minecraft"),
    "roblox": (22, "#Roblox"),
    "call of duty": (22, "#CallOfDuty"),
    "warzone": (20, "#Warzone"),
    "playstation": (18, "#PlayStation"),
    "ps5": (18, "#PS5"),
    "xbox": (18, "#Xbox"),
    "nintendo": (20, "#Nintendo"),
    "switch 2": (24, "#NintendoSwitch2"),
    "steam": (14, "#Steam"),
    "ea fc": (18, "#EAFC"),
    "fifa": (16, "#EAFC"),
    "valorant": (16, "#Valorant"),
    "apex legends": (14, "#ApexLegends"),
    "rocket league": (12, "#RocketLeague"),
    "streamer": (14, "#Streamer"),
    "twitch": (14, "#Twitch"),
}

CATEGORY_LABEL = {
    "breaking": "CONFIRMED",
    "rumour": "RUMOUR",
    "leak": "LEAK",
    "launch": "OUT NOW",
    "update": "UPDATE",
    "delay": "DELAYED",
    "drama": "DRAMA",
    "esports": "ESPORTS",
    "competition": "COMPETITION",
    "free_game": "FREE GAME",
    "meme": "MEME",
}

CATEGORY_SYMBOL = {
    "breaking": "!",
    "rumour": "?",
    "leak": "///",
    "launch": "GO",
    "update": "UP",
    "delay": "...",
    "drama": "VS",
    "esports": "WIN",
    "competition": "TOP 5",
    "free_game": "$0",
    "meme": "LOL",
}

CATEGORY_TAG = {
    "breaking": "#GamingNews",
    "rumour": "#GamingRumours",
    "leak": "#GamingLeaks",
    "launch": "#NewGame",
    "update": "#GamingNews",
    "delay": "#GamingNews",
    "drama": "#StreamerDrama",
    "esports": "#Esports",
    "competition": "#GamingAwards",
    "free_game": "#FreeGame",
    "meme": "#GamingMemes",
}


QUESTIONS = {
    "breaking": [
        "Day one or you waiting for reviews?",
        "W or L, be honest in the comments.",
        "Who saw this coming?",
    ],
    "rumour": [
        "If this is real, are you buying it day one?",
        "You believing this one or it is cap?",
        "W rumour or do not get your hopes up?",
    ],
    "leak": [
        "W leak or this just ruined the surprise?",
        "You wanted to know this early or nah?",
        "Real leak or fake hype?",
    ],
    "launch": [
        "Who is downloading it tonight?",
        "Day one squad, where are you?",
        "Buying now or waiting for a sale?",
    ],
    "update": [
        "Did they cook or ruin it?",
        "Buff or nerf, what are we saying?",
        "Best update in a while or mid?",
    ],
    "delay": [
        "Rather wait for a good game or you are tired of delays?",
        "Patience or this is getting ridiculous?",
        "Still hyped or hype is dead?",
    ],
    "drama": [
        "Who is in the right here?",
        "Chat, whose side are you on?",
        "Drama or people are overreacting?",
    ],
    "esports": [
        "Best team right now or just a lucky run?",
        "Deserved win or robbed?",
        "Who is stopping them next?",
    ],
    "competition": [
        "Who is taking it home, and who got robbed from this list?",
        "Your winner, drop the name.",
        "Fair list or somebody is missing?",
    ],
    "free_game": [
        "Tag that one broke friend who needs this.",
        "Claiming it or your library is already full?",
        "Free is free, who is grabbing it?",
    ],
    "meme": [
        "Tag someone who does this every single game.",
        "Be honest, this is you innit?",
        "Who is guilty of this?",
    ],
}

# EDIT ME: original meme lines. Keep them relatable and clean.
MEME_TEXTS = [
    "POV: YOU SAID ONE MORE GAME 3 HOURS AGO",
    "MY AIM WHEN NOBODY IS WATCHING VS WHEN CHAT IS WATCHING",
    "POV: THE UPDATE IS 90GB AND YOUR WI-FI IS CRYING",
    "ME PRETENDING I READ THE PATCH NOTES",
    "POV: YOUR TEAMMATE LOOTS EVERYTHING AND DIES FIRST",
    "WHEN THE BOSS HAS 1HP AND YOU GET GREEDY",
    "POV: MOM SAYS PAUSE THE ONLINE GAME",
    "MY WALLET DURING A STEAM SALE",
    "POV: YOU FINALLY WIN AND THE GAME CRASHES",
    "WHEN RANDOMS ACTUALLY USE THEIR MIC",
    "POV: SKILL ISSUE WAS PERSONAL",
    "ME BLAMING LAG WITH PERFECT PING",
]

GREEN_WORDS = {
    "FREE", "$0", "OUT", "NOW", "OFFICIAL", "CONFIRMED", "DROPS", "WIN",
    "WINS", "WON", "UPDATE", "LIVE", "LAUNCH", "RELEASE", "NEW",
}
PURPLE_WORDS = {"LEAK", "RUMOUR", "RUMOR", "DELAYED", "DRAMA", "VS"}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def clean_text(text):
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def story_id(link, title):
    raw = (link or title or "").strip().lower()
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def load_state():
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            data.setdefault("seen", [])
            data.setdefault("last_meme_date", "")
            data.setdefault("last_clip_sent", "")
            return data
        except Exception:
            pass
    return {"seen": [], "last_meme_date": "", "last_clip_sent": ""}


def save_state(state):
    state["seen"] = state.get("seen", [])[-800:]
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def pick(options, seed_text):
    digest = hashlib.sha256(seed_text.encode("utf-8")).hexdigest()
    return options[int(digest[:8], 16) % len(options)]


def truncate(text, limit):
    text = clean_text(text)
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0] + "…"


# ---------------------------------------------------------------------------
# Categorising and scoring
# ---------------------------------------------------------------------------

def categorise(text):
    t = text.lower()
    if "free" in t and any(w in t for w in ["claim", "epic", "steam", "gog", "giveaway", "free game", "free on", "free to"]):
        return "free_game"
    if any(w in t for w in ["delayed", "delay", "pushed back", "postponed"]):
        return "delay"
    if any(w in t for w in ["leak", "leaked", "datamine", "datamined"]):
        return "leak"
    if any(w in t for w in ["rumour", "rumor", "reportedly", "report claims", "could be getting", "might be"]):
        return "rumour"
    if any(w in t for w in ["calls out", "called out", "streamer drama", "banned from twitch", "twitch ban"]):
        return "drama"
    if any(w in t for w in ["grand final", "championship", "wins the tournament", "won the tournament", "world champion"]):
        return "esports"
    if any(w in t for w in ["nominees", "nominated", "game awards", "leaderboard", "top 5", "top five"]):
        return "competition"
    if any(w in t for w in ["update", "patch", "season ", "nerf", "buff", "hotfix"]):
        return "update"
    if any(w in t for w in ["out now", "available now", "launches", "launch date", "release date", "releases"]):
        return "launch"
    return "breaking"


def score_story(title, summary, published):
    text = f"{title} {summary}".lower()
    category = categorise(text)
    score = {
        "free_game": 42, "leak": 38, "delay": 36, "rumour": 34,
        "drama": 36, "launch": 34, "breaking": 30, "update": 28,
        "esports": 30, "competition": 30,
    }[category]

    for keyword, (weight, _tag) in BIG_TOPICS.items():
        if keyword in text:
            score += weight

    for word in ["official", "confirmed", "announced", "revealed", "finally"]:
        if word in text:
            score += 6

    age_hours = max(0.0, (datetime.now(timezone.utc) - published).total_seconds() / 3600)
    if age_hours <= 2:
        score += 20
    elif age_hours <= 6:
        score += 12
    elif age_hours <= 12:
        score += 6

    # Posters are for news, not reviews and guides.
    if any(w in text for w in ["review", "how to", "guide", "explained", "best deals", "walkthrough"]):
        score -= 28
    if len(title) > 115:
        score -= 8
    return score, category


def fetch_stories():
    if feedparser is None:
        print("ERROR: feedparser is not installed. Run: pip install -r requirements.txt")
        return []
    stories = []
    now = datetime.now(timezone.utc)
    for feed in FEEDS:
        try:
            parsed = feedparser.parse(feed["url"], agent="WholeLottaGamingHQ-Bot/1.0")
        except Exception as exc:
            print(f"Feed failed: {feed['name']}: {exc}")
            continue
        for entry in parsed.entries[:30]:
            title = clean_text(getattr(entry, "title", ""))
            if not title:
                continue
            link = getattr(entry, "link", "") or ""
            summary = clean_text(getattr(entry, "summary", "") or getattr(entry, "description", ""))
            published = now - timedelta(hours=1)
            parsed_time = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
            if parsed_time:
                published = datetime.fromtimestamp(calendar.timegm(parsed_time), tz=timezone.utc)
            if now - published > timedelta(hours=30):
                continue
            score, category = score_story(title, summary, published)
            stories.append({
                "id": story_id(link, title),
                "title": title,
                "summary": summary,
                "link": link,
                "source": feed["name"],
                "published": published,
                "score": score,
                "category": category,
            })
    return stories


# ---------------------------------------------------------------------------
# Headlines and captions
# ---------------------------------------------------------------------------

def make_headline(title, limit=92):
    """Clean headline: cut at a clause, never chop mid-thought at word 11."""
    text = re.sub(r"\[[^\]]+\]", "", clean_text(title))
    text = text.split(" | ")[0].strip(" -–—")
    if len(text) <= limit:
        return text.upper().strip(" .")
    for sep in [", but ", " but ", ", and ", ": ", " - ", " – ", ", "]:
        if sep in text[:limit]:
            text = text[:text.rindex(sep, 0, limit)]
            break
    else:
        text = text[:limit].rsplit(" ", 1)[0]
    text = re.sub(r"\b(a|an|the|but|and|to|of|in|on|for)$", "", text.strip(), flags=re.I)
    return text.strip(" ,").upper()


def make_subheadline(story):
    """First COMPLETE sentence only. No sentence = short category line.
    A chopped summary looks broken, so we never print one."""
    if story.get("subheadline"):
        return story["subheadline"]
    summary = clean_text(story.get("summary", ""))
    match = re.match(r"^([^.!?]{30,}?[.!?])(\s|$)", summary)
    if match and len(match.group(1)) <= 125:
        return match.group(1)
    defaults = {
        "rumour": "Not confirmed yet",
        "leak": "The developer has not confirmed it",
        "free_game": "Claim it before it expires",
        "delay": "Fans have to wait even longer",
        "drama": "Chat is completely divided",
        "meme": "Tag someone who does this every game",
    }
    return defaults.get(story.get("category"), "Full story in the caption")



def hashtags_for(story):
    text = f"{story['title']} {story.get('summary', '')}".lower()
    tags = ["#WLG", "#WholeLottaGaming"]
    for keyword, (_weight, tag) in BIG_TOPICS.items():
        if keyword in text and tag not in tags:
            tags.append(tag)
            break
    category_tag = CATEGORY_TAG.get(story["category"], "#Gaming")
    if category_tag not in tags:
        tags.append(category_tag)
    tags.append("#Gaming")
    return " ".join(tags[:6])


def make_caption(story):
    category = story["category"]
    title = truncate(story["title"], 175)
    source = story["source"]
    question = pick(QUESTIONS[category], story["id"])
    tags = hashtags_for(story)

    if category == "rumour":
        lines = [
            "👀 RUMOUR, NOT CONFIRMED",
            f"Reports claim: {title}",
            "Nothing official yet, so do not get your hopes up too high.",
            question,
            f"Source: {source}, unconfirmed",
        ]
    elif category == "leak":
        lines = [
            "🚨 LEAK JUST SURFACED",
            title,
            "The developer has not confirmed these details yet.",
            question,
            f"Source: {source}",
        ]
    elif category == "free_game":
        lines = [
            "🚨 FREE GAME ALERT",
            title,
            "Check the platform and end date in the source before it expires.",
            question,
            f"Source: {source}",
        ]
    elif category == "delay":
        lines = [
            "Bad news for fans 😔",
            title,
            question,
            f"Source: {source}",
        ]
    elif category == "drama":
        lines = [
            "👀 DRAMA IN THE STREAMING WORLD",
            f"According to reports: {title}",
            question,
            f"Source: {source}",
        ]
    elif category == "launch":
        lines = ["🔥 IT IS HERE", title, question, f"Source: {source}"]
    elif category == "update":
        lines = ["New update just dropped 👇", title, question, f"Source: {source}"]
    elif category == "esports":
        lines = ["🏆 ESPORTS RESULT", title, question, f"Source: {source}"]
    elif category == "competition":
        lines = ["🏆 COMPETITION WATCH", title, question, f"Source: {source}"]
    elif category == "meme":
        lines = [title.title(), question]
    else:
        lines = ["🚨 GAMING NEWS", title, question, f"Source: {source}"]

    # Follow call-to-action on roughly 1 in 3 posts, not every post.
    cta_roll = int(hashlib.sha256(story["id"].encode("utf-8")).hexdigest()[:8], 16)
    if cta_roll % 3 == 0 and category != "meme":
        lines.append(f"Follow {HANDLE} for daily gaming news")
    lines.append(tags)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Legit picture finder + poster engine (built in, no extra file needed)
# Chain: 1 Pixabay (PIXABAY_API_KEY)  2 Wikimedia CC  3 Openverse CC0
#        4 Typography hero. Never scrapes news article photos.
# Pixabay/Wikimedia have no GTA/Fortnite screenshots, so search the VIBE.
# ---------------------------------------------------------------------------

UA = {"User-Agent": "WLGBot/2.0 (wholelottagaminghq; contact via GitHub)"}
PURPLE, GREEN, WHITE = (168, 85, 247), (57, 255, 20), (255, 255, 255)
BG = (10, 6, 24)

VIBE_QUERIES = [
    (r"gta|grand theft|rockstar|leonida|vice city", "miami night neon street palm trees"),
    (r"fortnite|battle royale|apex|valorant", "gaming neon esports arena"),
    (r"playstation|ps5|ps6|dualsense", "game controller dark neon"),
    (r"xbox", "game controller green neon dark"),
    (r"nintendo|switch|mario|zelda|pokemon|pokémon", "retro gaming colorful console"),
    (r"minecraft|roblox", "blocky voxel landscape sunset"),
    (r"call of duty|\bcod\b|warzone|battlefield", "soldier silhouette sunset"),
    (r"steam|pc gaming|gpu|graphics card", "gaming pc setup rgb lights"),
    (r"esports|tournament|championship|grand final", "esports arena crowd lights"),
    (r"horror|resident evil|silent hill", "dark foggy street night"),
    (r"racing|forza|gran turismo|\bf1\b", "sports car night city neon"),
    (r"ea fc|fifa|football|soccer", "football stadium night lights"),
    (r"streamer|twitch|youtube", "streamer gaming setup microphone neon"),
    (r"free game|free to claim|epic games", "gaming setup neon controller"),
]
GENERIC_QUERY = "gaming controller neon dark"


def vibe_query(story):
    text = f"{story.get('title','')} {story.get('summary','')}".lower()
    for pattern, query in VIBE_QUERIES:
        if re.search(pattern, text):
            return query
    return GENERIC_QUERY


def _rotate(items, seed):
    """Start at a story-dependent offset so every poster is not photo #1."""
    if not items:
        return items
    start = int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16) % len(items)
    return items[start:] + items[:start]


def search_pixabay(query, story):
    key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not key:
        print("PIXABAY: no PIXABAY_API_KEY in environment, skipping. "
              "Check the secret AND the workflow env line.")
        return []
    try:
        r = requests.get("https://pixabay.com/api/", timeout=20, headers=UA, params={
            "key": key, "q": query[:100], "image_type": "photo",
            "orientation": "horizontal", "per_page": 20,
            "min_width": 1280, "safesearch": "true"})
        print(f"PIXABAY query={query!r} status={r.status_code}")
        if r.status_code != 200:
            print("PIXABAY error body:", r.text[:200])
            return []
        hits = [h for h in r.json().get("hits", [])
                if h.get("imageWidth", 0) >= 1280 and h.get("largeImageURL")]
        print(f"PIXABAY hits usable: {len(hits)}")
    except Exception as error:
        print(f"PIXABAY error: {error}")
        return []
    candidates = [{
        "url": h["largeImageURL"], "page_url": h.get("pageURL", ""),
        "title": h.get("tags", "Pixabay photo"), "creator": h.get("user", "Pixabay"),
        "license": "Pixabay Content License",
        "license_url": "https://pixabay.com/service/license-summary/",
        "provider": "Pixabay", "query": query,
        "width": h.get("imageWidth"), "height": h.get("imageHeight"),
    } for h in hits]
    return _rotate(candidates, story.get("id", query))[:6]


def search_wikimedia(query, story):
    try:
        r = requests.get("https://commons.wikimedia.org/w/api.php", timeout=20,
                         headers=UA, params={
            "action": "query", "format": "json", "formatversion": 2,
            "generator": "search", "gsrnamespace": 6, "gsrlimit": 15,
            "gsrsearch": f"{query} filetype:bitmap",
            "prop": "imageinfo", "iiprop": "url|extmetadata|size",
            "iiurlwidth": 1600})
        print(f"WIKIMEDIA query={query!r} status={r.status_code}")
        if r.status_code != 200:
            return []
        pages = r.json().get("query", {}).get("pages", [])
    except Exception as error:
        print(f"WIKIMEDIA error: {error}")
        return []
    ok = ("cc0", "public domain", "cc by", "cc-by")
    out = []
    for page in pages:
        if re.search(r"logo|icon|map|diagram|svg|poster|cover", page.get("title", ""), re.I):
            continue
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        lic = meta.get("LicenseShortName", {}).get("value", "")
        if info.get("width", 0) < 1200 or not any(x in lic.lower() for x in ok):
            continue
        artist = clean_text(meta.get("Artist", {}).get("value", "Wikimedia Commons"))[:40]
        out.append({
            "url": info.get("thumburl") or info.get("url", ""),
            "page_url": info.get("descriptionurl", ""),
            "title": page.get("title", "Wikimedia image"), "creator": artist,
            "license": lic, "license_url": meta.get("LicenseUrl", {}).get("value", ""),
            "provider": "Wikimedia Commons", "query": query,
            "width": info.get("width"), "height": info.get("height"),
        })
    print(f"WIKIMEDIA hits usable: {len(out)}")
    return _rotate(out, story.get("id", query))[:4]


def search_openverse(query, story):
    try:
        r = requests.get("https://api.openverse.org/v1/images/", timeout=15,
                         headers=UA, params={
            "q": query, "license": "cc0,pdm", "page_size": 20,
            "mature": "false", "filter_dead": "true"})
        print(f"OPENVERSE query={query!r} status={r.status_code}")
        if r.status_code != 200:
            return []
        results = r.json().get("results", [])
    except Exception as error:
        print(f"OPENVERSE error: {error}")
        return []
    out = []
    for result in results:
        lic = str(result.get("license") or "").lower()
        url = result.get("url") or ""
        if lic not in {"cc0", "pdm"} or not url.startswith("http"):
            continue
        if (result.get("width") or 0) < 1000:
            continue
        out.append({
            "url": url, "page_url": result.get("foreign_landing_url") or "",
            "title": result.get("title") or "Untitled image",
            "creator": result.get("creator") or "Unknown creator",
            "license": "CC0" if lic == "cc0" else "Public Domain Mark",
            "license_url": result.get("license_url") or "",
            "provider": f"Openverse/{result.get('provider') or 'source'}",
            "query": query, "width": result.get("width"),
            "height": result.get("height"),
        })
    print(f"OPENVERSE hits usable: {len(out)}")
    return _rotate(out, story.get("id", query))[:4]


def download_candidate_image(candidate, story):
    try:
        r = requests.get(candidate["url"], headers=UA, timeout=25)
        if r.status_code != 200 or len(r.content) > 12_000_000:
            print(f"IMAGE download failed status={r.status_code}")
            return None
        image = Image.open(io.BytesIO(r.content))
        image.verify()
        image = Image.open(io.BytesIO(r.content)).convert("RGB")
        if image.width < 900 or image.height < 550:
            print(f"IMAGE too small {image.width}x{image.height}")
            return None
        IMAGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path = IMAGE_CACHE_DIR / f"{story['id']}.jpg"
        image.save(path, "JPEG", quality=90)
        return path
    except Exception as error:
        print(f"IMAGE download error: {error}")
        return None


def find_legit_image(story):
    """Pixabay -> Wikimedia -> Openverse, vibe query then generic query."""
    if os.getenv("IMAGE_MODE", "auto").lower() in {"off", "no", "false", "0"}:
        print("IMAGE_MODE=off, typography poster.")
        return None
    if story.get("category") == "meme":
        return None
    queries = list(dict.fromkeys([vibe_query(story), GENERIC_QUERY]))
    for query in queries:
        for search in (search_pixabay, search_wikimedia, search_openverse):
            for candidate in search(query, story):
                path = download_candidate_image(candidate, story)
                if path:
                    candidate["path"] = str(path)
                    story["image"] = candidate
                    story["image_path"] = str(path)
                    print(f"IMAGE OK {candidate['provider']} | {candidate['license']} "
                          f"| {candidate['creator']} | query={query!r}")
                    return candidate
    print("IMAGE: none found anywhere, using typography hero (no empty ring).")
    return None


# --- fonts -----------------------------------------------------------------

def ensure_anton():
    path = FONT_DIR / "Anton-Regular.ttf"
    if path.exists() or NO_FONT_DOWNLOAD or os.getenv("WLG_NO_FONT_DOWNLOAD") == "1":
        return path if path.exists() else None
    try:
        FONT_DIR.mkdir(exist_ok=True)
        r = requests.get(
            "https://github.com/google/fonts/raw/main/ofl/anton/Anton-Regular.ttf",
            timeout=10)
        if r.ok and len(r.content) > 10000:
            path.write_bytes(r.content)
            return path
    except Exception:
        pass
    return None


_FONT_CACHE = {}

def get_font(size, bold=True, italic=False):
    key = (size, bold, italic)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    anton = ensure_anton()
    if bold and not italic and anton:
        font = ImageFont.truetype(str(anton), size)
        _FONT_CACHE[key] = font
        return font
    if bold and italic:
        names = ["LiberationSans-BoldItalic.ttf", "DejaVuSansCondensed-BoldOblique.ttf",
                 "DejaVuSans-BoldOblique.ttf"]
    elif italic:
        names = ["LiberationSans-Italic.ttf", "DejaVuSans-Oblique.ttf"]
    elif bold:
        names = ["LiberationSans-Bold.ttf", "DejaVuSansCondensed-Bold.ttf",
                 "DejaVuSans-Bold.ttf"]
    else:
        names = ["LiberationSans-Regular.ttf", "DejaVuSans.ttf"]
    font = None
    for root in (Path("/usr/share/fonts"), Path("/usr/local/share/fonts")):
        if font or not root.exists():
            continue
        for name in names:
            found = list(root.rglob(name))
            if found:
                font = ImageFont.truetype(str(found[0]), size)
                break
    if font is None:
        font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def wrap_words(draw, text, font, max_width):
    lines, current = [], []
    for word in text.split():
        trial = " ".join(current + [word])
        if draw.textlength(trial, font=font) <= max_width or not current:
            current.append(word)
        else:
            lines.append(current)
            current = [word]
    if current:
        lines.append(current)
    return lines


def fit_text(draw, text, max_width, max_lines, start, floor, italic=True):
    size = start
    while size > floor:
        font = get_font(size, bold=True, italic=italic)
        lines = wrap_words(draw, text, font, max_width)
        if len(lines) <= max_lines:
            return font, lines, size
        size -= 4
    font = get_font(floor, bold=True, italic=italic)
    return font, wrap_words(draw, text, font, max_width)[:max_lines], floor


def word_colour(word, index):
    clean = re.sub(r"[^A-Z0-9$]", "", word.upper())
    if clean in GREEN_WORDS or clean.isdigit():
        return GREEN
    if clean in PURPLE_WORDS:
        return (190, 82, 255)
    return WHITE


def paste_logo(image, x, y, max_size, opacity=255):
    """Exact owner logo, aspect preserved, never redrawn, never stretched."""
    if not LOGO_PATH.exists():
        print(f"LOGO missing at {LOGO_PATH}")
        return False
    try:
        logo = Image.open(LOGO_PATH).convert("RGBA")
        logo.thumbnail((max_size, max_size), Image.LANCZOS)
        if opacity < 255:
            alpha = logo.getchannel("A").point(lambda v: int(v * opacity / 255))
            logo.putalpha(alpha)
        image.alpha_composite(logo, (x, y))
        return True
    except Exception as error:
        print(f"LOGO could not load: {error}")
        return False


def hero_word(story):
    text = story.get("title", "")
    match = re.search(
        r"gta\s*6|grand theft auto|fortnite|minecraft|roblox|playstation|ps5|"
        r"xbox|nintendo|switch\s*2|steam|warzone|call of duty|pokemon|zelda|"
        r"valorant|apex legends|rocket league|ea fc", text, re.I)
    if match:
        return match.group(0).upper()
    words = [w for w in re.findall(r"[A-Za-z0-9]+", make_headline(text)) if len(w) > 2]
    if not words:
        return "WLG"
    return words[0].upper() if len(words[0]) >= 5 else " ".join(words[:2]).upper()


def render_poster(story, output_path, image_path=None):
    width, height = 1080, 1350
    image_info = story.get("image") or {}
    image_path = image_path or story.get("image_path") or image_info.get("path")
    photo = None
    if image_path and Path(image_path).exists():
        try:
            photo = Image.open(image_path).convert("RGB")
            photo = ImageEnhance.Color(photo).enhance(1.08)
            photo = ImageEnhance.Contrast(photo).enhance(1.05)
        except Exception as error:
            print(f"POSTER photo unreadable, typography instead: {error}")
            photo = None

    canvas = Image.new("RGBA", (width, height), BG + (255,))
    # soft purple/green glow, both layouts
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((-360, 780, 420, 1440), fill=(145, 35, 255, 70))
    gd.ellipse((700, 820, 1440, 1460), fill=(35, 255, 70, 48))
    if photo is None:
        gd.ellipse((-330, -180, 430, 620), fill=(145, 35, 255, 100))
        gd.ellipse((650, 60, 1390, 800), fill=(35, 255, 70, 65))

    if photo is not None:
        photo_h = 740
        fitted = ImageOps.fit(photo, (width, photo_h), method=Image.LANCZOS,
                              centering=(0.5, 0.42))
        canvas.paste(fitted, (0, 0))
        fade = Image.new("L", (1, 300))
        for i in range(300):
            fade.putpixel((0, i), int(255 * i / 300))
        canvas.paste(Image.new("RGB", (width, 300), BG),
                     (0, photo_h - 300), fade.resize((width, 300)))
        # light top shade so logo/pill stay readable on bright photos
        shade = Image.new("L", (1, 240))
        for i in range(240):
            shade.putpixel((0, i), int(150 * (1 - i / 240)))
        canvas.paste(Image.new("RGB", (width, 240), (0, 0, 0)),
                     (0, 0), shade.resize((width, 240)))
        text_y = photo_h - 64
    else:
        text_y = 742

    canvas.alpha_composite(glow.filter(ImageFilter.GaussianBlur(110)))
    draw = ImageDraw.Draw(canvas, "RGBA")

    if photo is None:
        for x in range(48, width, 72):
            for y in range(42, height, 72):
                draw.ellipse((x, y, x + 3, y + 3), fill=(255, 255, 255, 13))
        paste_logo(canvas, 290, 190, 500, opacity=30)
        draw = ImageDraw.Draw(canvas, "RGBA")
        # Typography hero: the game itself is the art. No ring, no symbol.
        # Memes skip the hero so the joke is not printed twice.
        hero = "" if story.get("category") == "meme" else hero_word(story)
        if hero:
            font, lines, size = fit_text(draw, hero, width - 130, 2, 185, 88)
            y = 300 if len(lines) == 1 else 250
            for line in lines:
                line_text = " ".join(line)
                x = (width - draw.textlength(line_text, font=font)) / 2
                draw.text((x + 5, y + 5), line_text, font=font, fill=(0, 0, 0, 200))
                draw.text((x, y), line_text, font=font, fill=GREEN)
                y += int(size * 1.04)
            draw.line((width // 2 - 130, y + 26, width // 2 + 130, y + 26),
                      fill=PURPLE, width=6)
        else:
            text_y = 380

    # exact logo top-left, category pill top-right (once)
    paste_logo(canvas, 34, 26, 168)
    draw = ImageDraw.Draw(canvas, "RGBA")
    badge = CATEGORY_LABEL.get(story.get("category"), "NEWS")
    badge_font = get_font(36, bold=True, italic=True)
    badge_w = int(draw.textlength(badge, font=badge_font)) + 56
    badge_box = (width - 44 - badge_w, 48, width - 44, 118)
    badge_colour = GREEN if story.get("category") in {
        "breaking", "launch", "free_game", "esports"} else PURPLE
    draw.rounded_rectangle(badge_box, radius=35, fill=(0, 0, 0, 175),
                           outline=badge_colour, width=4)
    draw.text(((badge_box[0] + badge_box[2]) / 2, 83), badge,
              font=badge_font, anchor="mm", fill=WHITE)

    # headline
    headline = story.get("headline") or make_headline(story["title"])
    if story.get("category") == "meme":
        headline = make_headline(story["title"], limit=110)
    font, lines, size = fit_text(draw, headline, 950, 5 if story.get("category") == "meme" else 4,
                                 96 if story.get("category") == "meme" else 84, 46)
    y, index = text_y, 0
    for line in lines:
        line_w = sum(draw.textlength(w, font=font) for w in line)
        line_w += draw.textlength(" ", font=font) * (len(line) - 1)
        x = (width - line_w) / 2
        for word in line:
            draw.text((x + 4, y + 4), word, font=font, fill=(0, 0, 0, 190))
            draw.text((x, y), word, font=font, fill=word_colour(word, index))
            x += draw.textlength(word + " ", font=font)
            index += 1
        y += int(size * 1.07)

    # subheadline, only if it fits above the footer
    sub = make_subheadline(story)
    if sub and y < 1120:
        sub_font = get_font(36, bold=False, italic=True)
        sub_lines = wrap_words(draw, sub, sub_font, 900)[:2]
        y += 16
        for line in sub_lines:
            draw.text((width / 2, y), " ".join(line), font=sub_font,
                      anchor="ma", fill=(228, 228, 240))
            y += 46

    # footer: handle left, photo credit right (no repeated badge)
    draw.line((55, height - 92, width - 55, height - 92), fill=PURPLE, width=3)
    draw.text((55, height - 72), HANDLE, font=get_font(30, bold=True, italic=True),
              fill=WHITE)
    if photo is not None and image_info:
        credit = truncate(
            f"Photo: {image_info.get('creator','')} / {image_info.get('provider','')}",
            44)
        credit_font = get_font(21, bold=False)
        draw.text((width - 55 - draw.textlength(credit, font=credit_font),
                   height - 64), credit, font=credit_font, fill=(170, 170, 185))

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(output_path, "PNG")
    print(f"POSTER SAVED {output_path} | photo={'yes' if photo else 'typography'} "
          f"| headline={headline!r}")
    return output_path





# ---------------------------------------------------------------------------
# Discord
# ---------------------------------------------------------------------------

def send_discord_text(webhook, content):
    response = requests.post(
        webhook,
        json={"username": "WLG Bot", "content": content[:1950]},
        timeout=30,
    )
    if response.status_code >= 400:
        raise RuntimeError(f"Discord error {response.status_code}: {response.text[:300]}")


def no_embed_url(url):
    """Wrap a URL in <> so Discord keeps it clickable but shows no preview."""
    url = (url or "").strip()
    if url.startswith(("http://", "https://")):
        return f"<{url}>"
    return url or "not provided"


def send_discord_poster(webhook, story, caption, poster_path):
    image_info = story.get("image") or {}
    if image_info:
        image_line = (
            f"Image: {image_info.get('provider', 'source')} | "
            f"Licence: {image_info.get('license', 'check')} | "
            f"Credit: {image_info.get('creator', 'unknown')}\n"
            f"Image page: {no_embed_url(image_info.get('page_url'))}\n"
            "Risk: YELLOW, check the picture matches the story before posting"
        )
    else:
        image_line = "Image: original WLG typography poster, no copied photo | Risk: GREEN"
    verify = no_embed_url(story.get("link"))
    if verify == "not provided":
        verify = "sample story"
    header = (
        f"**{CATEGORY_LABEL.get(story['category'], 'NEWS')}** | "
        f"Score: {story.get('score', '-')} | Source: {story['source']}\n"
        f"Verify here: {verify}\n"
        f"{image_line}\n\n"
        "COPY THIS CAPTION:\n"
        f"```\n{caption}\n```"
    )
    with open(poster_path, "rb") as file_handle:
        response = requests.post(
            webhook,
            data={"payload_json": json.dumps({
                "username": "WLG Bot",
                "content": header[:1950],
                # 4 = SUPPRESS_EMBEDS: no link preview cards under the poster.
                "flags": 4,
            })},
            files={"file": (poster_path.name, file_handle, "image/png")},
            timeout=60,
        )
    if response.status_code >= 400:
        raise RuntimeError(f"Discord error {response.status_code}: {response.text[:300]}")


# ---------------------------------------------------------------------------
# Memes and clip alerts
# ---------------------------------------------------------------------------

def meme_story():
    today = datetime.now(timezone.utc)
    text = MEME_TEXTS[today.timetuple().tm_yday % len(MEME_TEXTS)]
    return {
        "id": story_id("", f"meme-{today.date()}-{text}"),
        "title": text,
        "headline": text,
        "subheadline": "Tag someone who does this every game",
        "summary": "",
        "link": "",
        "source": "WLG original",
        "score": "-",
        "category": "meme",
    }


def maybe_send_clip(state, webhook, dry_run):
    last = state.get("last_clip_sent", "")
    if last:
        try:
            last_time = datetime.fromisoformat(last)
            if datetime.now(timezone.utc) - last_time < timedelta(hours=6):
                return False
        except Exception:
            pass

    candidates = []
    for subreddit in ["LivestreamFail", "gaming"]:
        try:
            parsed = feedparser.parse(
                f"https://www.reddit.com/r/{subreddit}/.rss",
                agent="WholeLottaGamingHQ-Bot/1.0",
            )
            for entry in parsed.entries[:20]:
                title = clean_text(getattr(entry, "title", ""))
                link = getattr(entry, "link", "")
                if title and link:
                    candidates.append((title, link, subreddit))
        except Exception as exc:
            print(f"Clip feed failed ({subreddit}): {exc}")

    if not candidates:
        print("No clip candidates found this run.")
        return False

    title, link, subreddit = candidates[0]
    message = (
        "**CLIP TO REVIEW**\n"
        f"{title}\n{link}\n"
        f"Found via r/{subreddit}. Do not repost raw. "
        "Add your commentary, credit the streamer, and check campaign rules before posting."
    )
    if dry_run:
        print("\n--- CLIP ALERT (dry run) ---\n" + message)
    else:
        send_discord_text(webhook, message)
    state["last_clip_sent"] = datetime.now(timezone.utc).isoformat()
    return True

# ---------------------------------------------------------------------------
# Sample background + main
# ---------------------------------------------------------------------------


def make_sample_background(path):
    """Offline test picture so sample mode can show picture layout."""
    width, height = 1200, 1400
    image = Image.new("RGB", (width, height), (18, 8, 48))
    draw = ImageDraw.Draw(image, "RGBA")
    for y in range(height):
        ratio = y / height
        draw.line((0, y, width, y), fill=(
            int(24 + 30 * (1 - ratio)), int(8 + 70 * ratio), int(70 + 60 * (1 - ratio))))
    draw.ellipse((820, 110, 1080, 370), fill=(74, 255, 42, 85))
    draw.ellipse((120, 150, 400, 430), fill=(190, 82, 255, 80))
    # City skyline.
    buildings = [(0, 620, 150), (130, 520, 120), (240, 680, 170), (400, 470, 140),
                 (530, 610, 180), (700, 500, 130), (820, 660, 170), (980, 540, 220)]
    for x, top, building_width in buildings:
        draw.rectangle((x, top, x + building_width, 1050), fill=(5, 5, 18, 235))
        for wx in range(x + 18, x + building_width - 18, 34):
            for wy in range(top + 28, 1010, 46):
                if (wx + wy) % 3:
                    draw.rectangle((wx, wy, wx + 12, wy + 18), fill=(255, 230, 120, 210))
    draw.rectangle((0, 1050, width, height), fill=(4, 4, 12))
    # Controller silhouette.
    draw.rounded_rectangle((285, 790, 915, 1060), radius=130, fill=(8, 8, 18, 245),
                           outline=(190, 82, 255), width=8)
    draw.rectangle((405, 875, 455, 985), fill=(255, 255, 255))
    draw.rectangle((355, 925, 505, 975), fill=(255, 255, 255))
    for cx, cy, colour in [(735, 865, (74, 255, 42)), (800, 925, (255, 80, 80)),
                           (735, 985, (80, 170, 255)), (670, 925, (255, 220, 80))]:
        draw.ellipse((cx - 28, cy - 28, cx + 28, cy + 28), fill=colour)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, "JPEG", quality=92)
    return path


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def sample_mode():
    samples = [
        {"id": "sample-gta", "category": "leak", "score": 96,
         "title": "GTA 6 map leak shows a much bigger Leonida, but there is a catch",
         "summary": "Fans are pausing every second looking for hidden details.",
         "source": "Sample", "link": ""},
        {"id": "sample-fortnite", "category": "update", "score": 88,
         "title": "Fortnite chapter update brings back a fan favourite mode",
         "summary": "The mode returns this week with a few big changes.",
         "source": "Sample", "link": ""},
        {"id": "sample-free", "category": "free_game", "score": 95,
         "title": "Starfall is free to claim on PC this week",
         "summary": "Claim it before the offer expires and keep it forever.",
         "source": "Sample", "link": ""},
    ]
    sample_bg = make_sample_background(OUT_DIR / "sample-background.jpg")
    samples.append({
        "id": "sample-picture", "category": "breaking", "score": 96,
        "title": "GTA 6 trailer breaks the internet again",
        "summary": "Fans are pausing every second looking for hidden details.",
        "source": "Sample", "link": "", "image_path": str(sample_bg),
        "image": {"provider": "Sample", "license": "WLG test",
                  "creator": "WLG Bot", "path": str(sample_bg)},
    })
    samples.append(meme_story())
    for story in samples:
        path = render_poster(story, OUT_DIR / f"{story['id']}.png")
        print(f"\nSaved {path}\n{make_caption(story)}")
    return 0


def env_flag(name):
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def force_test(webhook, dry_run):
    """Send ONE poster now: top story, seen/score ignored, state untouched."""
    print("FORCE TEST: ignoring seen.json and score threshold.")
    print("PIXABAY_API_KEY present:", bool(os.getenv("PIXABAY_API_KEY", "").strip()))
    stories = fetch_stories()
    stories.sort(key=lambda s: (s["score"], s["published"]), reverse=True)
    if stories:
        story = stories[0]
    else:
        print("FORCE TEST: no feed stories, using built-in GTA test story.")
        story = {"id": "force-test-gta", "category": "leak", "score": 99,
                 "title": "GTA 6 map leak shows a much bigger Leonida, but there is a catch",
                 "summary": "Fans are pausing every second looking for hidden details.",
                 "source": "WLG force test", "link": ""}
    print(f"FORCE TEST story: [{story['score']}] {story['title']}")
    find_legit_image(story)
    poster_path = render_poster(story, OUT_DIR / f"force-test-{story['id']}.png")
    caption = make_caption(story)
    if dry_run:
        print(f"\n--- FORCE TEST dry run | {poster_path} ---\n{caption}")
    else:
        send_discord_poster(webhook, story, caption, poster_path)
        print("FORCE TEST sent to Discord. seen.json was NOT changed.")
    return 0


def main():
    global NO_FONT_DOWNLOAD
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", action="store_true", help="Make sample posters only")
    parser.add_argument("--dry-run", action="store_true", help="Do not send to Discord")
    parser.add_argument("--force-test", action="store_true",
                        help="Send one top-story poster now, ignore seen/score")
    parser.add_argument("--force-meme", action="store_true", help="Send today's meme now")
    parser.add_argument("--no-font-download", action="store_true")
    args = parser.parse_args()
    NO_FONT_DOWNLOAD = args.no_font_download

    if args.sample:
        return sample_mode()

    dry_run = args.dry_run or env_flag("DRY_RUN")
    webhook_posters = os.getenv("DISCORD_WEBHOOK_POSTERS", "").strip()
    webhook_memes = os.getenv("DISCORD_WEBHOOK_MEMES", "").strip() or webhook_posters
    webhook_clips = os.getenv("DISCORD_WEBHOOK_CLIPS", "").strip() or webhook_posters
    print("PIXABAY_API_KEY present:", bool(os.getenv("PIXABAY_API_KEY", "").strip()))

    if not dry_run and not webhook_posters:
        print("ERROR: DISCORD_WEBHOOK_POSTERS secret is missing.")
        return 2

    if args.force_test or env_flag("FORCE_TEST"):
        return force_test(webhook_posters, dry_run)

    try:
        max_posts = max(1, min(5, int(os.getenv("MAX_POSTS_PER_RUN", "2"))))
    except ValueError:
        max_posts = 2

    state = load_state()
    seen = set(state.get("seen", []))
    stories = fetch_stories()
    fresh = [s for s in stories if s["id"] not in seen]
    fresh.sort(key=lambda s: (s["score"], s["published"]), reverse=True)
    chosen = [s for s in fresh if s["score"] >= 35][:max_posts]
    print(f"Fetched {len(stories)} stories, {len(fresh)} fresh, posting {len(chosen)}.")
    if not chosen:
        print("Nothing passed. Use FORCE_TEST=1 for a one-off test poster.")

    for story in chosen:
        find_legit_image(story)
        poster_path = render_poster(story, OUT_DIR / f"{story['id']}.png")
        caption = make_caption(story)
        if dry_run:
            print(f"\n--- {story['category']} | score {story['score']} | {poster_path} ---")
            print(caption)
        else:
            send_discord_poster(webhook_posters, story, caption, poster_path)
            print(f"Sent to Discord: {story['title']}")

    for story in fresh:
        if story["id"] not in seen:
            state["seen"].append(story["id"])
            seen.add(story["id"])

    now = datetime.now(timezone.utc)
    meme_due = args.force_meme or env_flag("FORCE_MEME") or (
        now.hour == 16 and state.get("last_meme_date") != str(now.date()))
    if meme_due:
        story = meme_story()
        poster_path = render_poster(story, OUT_DIR / f"{story['id']}.png")
        caption = make_caption(story)
        if dry_run:
            print(f"\n--- meme | {poster_path} ---\n{caption}")
        else:
            send_discord_poster(webhook_memes, story, caption, poster_path)
            print("Sent meme to Discord.")
        state["last_meme_date"] = str(now.date())

    maybe_send_clip(state, webhook_clips, dry_run)

    if not dry_run:
        save_state(state)
    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

