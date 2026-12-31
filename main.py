#!/usr/bin/env python3
"""
Whole Lotta Gaming HQ bot v1.2.

What it does:
- Checks gaming news RSS feeds on a schedule (GitHub Actions).
- Scores stories and picks only the strongest ones.
- Uses the exact owner-supplied WLG logo from assets/logo.png.
- Finds a legit CC0/public-domain or stock picture when possible.
- Makes a WLG poster around that picture, or an original template fallback.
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


# Picture mode: search terms for legit images. The bot only auto-uses
# CC0/public-domain images from Openverse, plus Pexels stock if a free
# PEXELS_API_KEY secret is added. It never scrapes news article photos.
TOPIC_IMAGE_QUERIES = {
    "switch 2": ("Nintendo Switch console gaming", ("nintendo", "switch")),
    "grand theft auto": ("Grand Theft Auto game city", ("grand theft auto", "gta")),
    "gta": ("Grand Theft Auto game city", ("grand theft auto", "gta")),
    "fortnite": ("Fortnite game", ("fortnite",)),
    "minecraft": ("Minecraft game blocks", ("minecraft",)),
    "roblox": ("Roblox game", ("roblox",)),
    "call of duty": ("Call of Duty game", ("call of duty", "warzone")),
    "warzone": ("Call of Duty Warzone game", ("call of duty", "warzone")),
    "apex legends": ("Apex Legends game", ("apex legends",)),
    "rocket league": ("Rocket League game", ("rocket league",)),
    "playstation": ("PlayStation controller gaming", ("playstation", "ps5", "ps4")),
    "ps5": ("PlayStation 5 controller gaming", ("playstation", "ps5")),
    "xbox": ("Xbox controller gaming", ("xbox",)),
    "nintendo": ("Nintendo Switch console gaming", ("nintendo", "switch")),
    "steam": ("Steam Deck gaming", ("steam deck", "steam")),
    "ea fc": ("football video game controller", ("fifa", "football", "soccer")),
    "fifa": ("football video game controller", ("fifa", "football", "soccer")),
    "valorant": ("Valorant game esports", ("valorant",)),
    "streamer": ("streamer gaming setup microphone", ("streamer", "streaming", "twitch")),
    "twitch": ("streamer gaming setup microphone", ("streamer", "streaming", "twitch")),
}

CATEGORY_IMAGE_QUERIES = {
    "breaking": "video game controller neon",
    "rumour": "gaming controller dark neon",
    "leak": "gaming controller dark neon",
    "launch": "gaming setup neon controller",
    "update": "video game controller neon",
    "delay": "gaming controller dark",
    "drama": "streamer gaming setup microphone",
    "esports": "esports arena gaming",
    "competition": "esports trophy gaming arena",
    "free_game": "gaming setup neon controller",
}

GENERIC_IMAGE_TERMS = (
    "gaming", "game", "controller", "esports", "streamer", "streaming",
    "console", "playstation", "xbox", "nintendo", "pc", "setup", "arena",
    "trophy", "microphone", "football", "soccer",
)

BANNED_IMAGE_WORDS = {
    "logo", "icon", "avatar", "tattoo", "toy", "figurine", "merchandise",
    "t-shirt", "shirt", "poster", "wallpaper", "screenshot", "cover art",
    "box art", "key art", "cosplay", "selfie", "meme",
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

def make_headline(title):
    text = re.sub(r"\[[^\]]+\]", "", title)
    text = text.split(" | ")[0].strip(" -–—")
    words = text.split()
    if len(words) > 11 and ":" in text:
        parts = [p.strip() for p in text.split(":") if len(p.split()) >= 5]
        if parts:
            text = max(parts, key=lambda p: len(p.split()))
            words = text.split()
    if len(words) > 11:
        text = " ".join(words[:11])
    return text.upper().strip(" .")


def make_subheadline(story):
    summary = clean_text(story.get("summary", ""))
    if summary:
        first = re.split(r"(?<=[.!?])\s+", summary)[0]
        if 25 <= len(first) <= 110:
            return first
        return truncate(first, 95)
    defaults = {
        "rumour": "Not confirmed yet",
        "leak": "The developer has not confirmed it",
        "free_game": "Claim it before it expires",
        "delay": "Fans have to wait even longer",
        "drama": "Chat is completely divided",
    }
    return defaults.get(story["category"], "Full story in the caption")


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
# Legit picture finder
# ---------------------------------------------------------------------------

def image_queries_for(story):
    """Return search plans: specific topic first, generic gaming second."""
    text = f"{story.get('title', '')} {story.get('summary', '')}".lower()
    plans = []
    for keyword in sorted(TOPIC_IMAGE_QUERIES, key=len, reverse=True):
        if keyword in text:
            query, must_terms = TOPIC_IMAGE_QUERIES[keyword]
            plans.append({"query": query, "specific": True, "must_terms": must_terms})
            break
    generic = CATEGORY_IMAGE_QUERIES.get(story.get("category"), "video game controller neon")
    plans.append({"query": generic, "specific": False, "must_terms": GENERIC_IMAGE_TERMS})
    return plans


def _candidate_text(candidate):
    return " ".join(str(candidate.get(key, "")) for key in
                    ("title", "alt", "tags_text", "creator")).lower()


def _score_image_candidate(candidate, plan):
    text = _candidate_text(candidate)
    if any(word in text for word in BANNED_IMAGE_WORDS):
        return -999
    must_terms = plan.get("must_terms") or ()
    if must_terms and not any(term in text for term in must_terms):
        return -999
    width = int(candidate.get("width") or 0)
    height = int(candidate.get("height") or 0)
    if width and height:
        if width < 800 or height < 500:
            return -999
        ratio = width / height
        if ratio < 0.5 or ratio > 2.4:
            return -999
        score = min(width, 2400) / 100 + min(height, 1800) / 150
        score += 12 if 0.7 <= ratio <= 1.6 else 4
    else:
        score = 8
    for term in must_terms:
        if term in text:
            score += 18 if plan.get("specific") else 8
            break
    if candidate.get("provider") == "Pexels":
        score += 15
    return score


def search_openverse_images(plan):
    """CC0 and public-domain images only. No API key needed."""
    try:
        response = requests.get(
            "https://api.openverse.org/v1/images/",
            params={
                "q": plan["query"],
                "license": "cc0,pdm",
                "page_size": 20,
                "mature": "false",
                "filter_dead": "true",
            },
            headers={"User-Agent": "WLG-Bot/1.1 (Whole Lotta Gaming HQ)"},
            timeout=15,
        )
        if response.status_code != 200:
            print(f"Openverse search failed: {response.status_code}")
            return []
        results = response.json().get("results", [])
    except Exception as error:
        print(f"Openverse search error: {error}")
        return []

    candidates = []
    for result in results:
        licence = str(result.get("license") or "").lower()
        if licence not in {"cc0", "pdm"}:
            continue
        url = result.get("url") or ""
        if not url.startswith("http"):
            continue
        tags = result.get("tags") or []
        tag_names = []
        for tag in tags:
            tag_names.append(tag.get("name", "") if isinstance(tag, dict) else str(tag))
        candidate = {
            "url": url,
            "page_url": result.get("foreign_landing_url") or "",
            "title": result.get("title") or "Untitled image",
            "creator": result.get("creator") or "Unknown creator",
            "license": "CC0" if licence == "cc0" else "Public Domain Mark",
            "license_url": result.get("license_url") or "",
            "provider": f"Openverse/{result.get('provider') or result.get('source') or 'source'}",
            "query": plan["query"],
            "width": result.get("width"),
            "height": result.get("height"),
            "tags_text": " ".join(tag_names),
            "alt": "",
        }
        candidate["score"] = _score_image_candidate(candidate, plan)
        if candidate["score"] > 0:
            candidates.append(candidate)
    return sorted(candidates, key=lambda item: item["score"], reverse=True)[:5]


def search_pexels_images(plan):
    """Optional free stock photos. Needs PEXELS_API_KEY secret."""
    api_key = os.getenv("PEXELS_API_KEY", "").strip()
    if not api_key:
        return []
    try:
        response = requests.get(
            "https://api.pexels.com/v1/search",
            params={
                "query": plan["query"],
                "per_page": 15,
                "orientation": "portrait",
                "size": "large",
            },
            headers={"Authorization": api_key},
            timeout=15,
        )
        if response.status_code != 200:
            print(f"Pexels search failed: {response.status_code}")
            return []
        photos = response.json().get("photos", [])
    except Exception as error:
        print(f"Pexels search error: {error}")
        return []

    candidates = []
    for photo in photos:
        src = photo.get("src") or {}
        url = src.get("large2x") or src.get("portrait") or src.get("large") or ""
        if not url:
            continue
        candidate = {
            "url": url,
            "page_url": photo.get("url") or "",
            "title": photo.get("alt") or "Pexels gaming photo",
            "creator": photo.get("photographer") or "Pexels photographer",
            "license": "Pexels License",
            "license_url": "https://www.pexels.com/license/",
            "provider": "Pexels",
            "query": plan["query"],
            "width": photo.get("width"),
            "height": photo.get("height"),
            "tags_text": "",
            "alt": photo.get("alt") or "",
        }
        candidate["score"] = _score_image_candidate(candidate, plan)
        if candidate["score"] > 0:
            candidates.append(candidate)
    return sorted(candidates, key=lambda item: item["score"], reverse=True)[:5]


def download_candidate_image(candidate, story):
    try:
        response = requests.get(
            candidate["url"],
            headers={"User-Agent": "WLG-Bot/1.1 (Whole Lotta Gaming HQ)"},
            timeout=20,
        )
        if response.status_code != 200 or len(response.content) > 10_000_000:
            return None
        image = Image.open(io.BytesIO(response.content))
        image.verify()
        image = Image.open(io.BytesIO(response.content)).convert("RGB")
        if image.width < 700 or image.height < 500:
            return None
        IMAGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path = IMAGE_CACHE_DIR / f"{story['id']}.jpg"
        image.save(path, "JPEG", quality=90)
        return path
    except Exception as error:
        print(f"Image download failed: {error}")
        return None


def find_legit_image(story):
    """Attach a legit picture to the story, or leave template fallback."""
    if os.getenv("IMAGE_MODE", "auto").lower() in {"off", "no", "false", "0"}:
        return None
    if story.get("category") == "meme":
        return None
    plans = image_queries_for(story)
    attempts = 0
    for plan in plans:
        if plan["specific"]:
            candidate_groups = [search_openverse_images(plan)]
        else:
            # Generic stock usually looks cleaner than random CC0 results.
            candidate_groups = [search_pexels_images(plan), search_openverse_images(plan)]
        for candidates in candidate_groups:
            for candidate in candidates:
                attempts += 1
                if attempts > 8:
                    return None
                path = download_candidate_image(candidate, story)
                if path:
                    candidate["path"] = str(path)
                    story["image"] = candidate
                    story["image_path"] = str(path)
                    print(f"Picture found: {candidate['provider']} | "
                          f"{candidate['license']} | {candidate['title']}")
                    return candidate
    print("No legit picture found, using WLG template fallback.")
    return None


# ---------------------------------------------------------------------------
# Poster maker (legit picture if found, original template fallback)
# ---------------------------------------------------------------------------

def ensure_anton():
    path = FONT_DIR / "Anton-Regular.ttf"
    if path.exists() or NO_FONT_DOWNLOAD or os.getenv("WLG_NO_FONT_DOWNLOAD") == "1":
        return path if path.exists() else None
    try:
        FONT_DIR.mkdir(exist_ok=True)
        url = "https://github.com/google/fonts/raw/main/ofl/anton/Anton-Regular.ttf"
        response = requests.get(url, timeout=10)
        if response.ok and len(response.content) > 10000:
            path.write_bytes(response.content)
            return path
    except Exception:
        pass
    return None


def find_system_font(filenames):
    roots = [Path("/usr/share/fonts"), Path("/usr/local/share/fonts")]
    for filename in filenames:
        for root in roots:
            if not root.exists():
                continue
            direct = list(root.rglob(filename))
            if direct:
                return str(direct[0])
    return None


def get_font(size, bold=True, italic=False):
    anton = ensure_anton()
    if bold and not italic and anton:
        return ImageFont.truetype(str(anton), size)
    if bold and italic:
        filenames = ["DejaVuSansCondensed-BoldOblique.ttf", "DejaVuSans-BoldOblique.ttf",
                     "LiberationSans-BoldItalic.ttf"]
    elif italic:
        filenames = ["DejaVuSans-Oblique.ttf", "LiberationSans-Italic.ttf",
                     "DejaVuSansCondensed-Oblique.ttf"]
    elif bold:
        filenames = ["DejaVuSansCondensed-Bold.ttf", "DejaVuSans-Bold.ttf",
                     "LiberationSans-Bold.ttf"]
    else:
        filenames = ["DejaVuSans.ttf", "LiberationSans-Regular.ttf"]
    found = find_system_font(filenames)
    if found:
        return ImageFont.truetype(found, size)
    return ImageFont.load_default()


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


def word_colour(word, index):
    clean = re.sub(r"[^A-Z0-9$]", "", word.upper())
    if clean in GREEN_WORDS or clean.isdigit():
        return (74, 255, 42)
    if clean in PURPLE_WORDS or index < 2:
        return (190, 82, 255)
    return (255, 255, 255)



def paste_logo(image, box, opacity=255):
    """Paste the exact owner-supplied WLG logo. Never redraw it."""
    if not LOGO_PATH.exists():
        return False
    try:
        logo = Image.open(LOGO_PATH).convert("RGBA")
        size = (box[2] - box[0], box[3] - box[1])
        logo = logo.resize(size, Image.LANCZOS)
        if opacity < 255:
            alpha = logo.getchannel("A").point(lambda value: int(value * opacity / 255))
            logo.putalpha(alpha)
        image.alpha_composite(logo, (box[0], box[1]))
        return True
    except Exception as error:
        print(f"Exact logo could not be loaded: {error}")
        return False


def render_poster(story, output_path, image_path=None):
    width, height = 1080, 1350
    image_info = story.get("image") or {}
    image_path = image_path or story.get("image_path") or image_info.get("path")
    has_image = bool(image_path and Path(image_path).exists())
    image = None

    if has_image:
        try:
            photo = Image.open(image_path).convert("RGB")
            photo = ImageOps.fit(photo, (width, height), method=Image.LANCZOS,
                                 centering=(0.5, 0.42))
            photo = ImageEnhance.Color(photo).enhance(1.08)
            photo = ImageEnhance.Contrast(photo).enhance(1.05)
            photo = ImageEnhance.Brightness(photo).enhance(0.94)
            image = photo.convert("RGBA")
        except Exception:
            has_image = False
            image = None

    if image is None:
        has_image = False
        # Vertical dark gradient template.
        gradient = Image.new("RGB", (1, height))
        for y in range(height):
            ratio = y / height
            gradient.putpixel((0, y), (
                int(5 + 18 * ratio),
                int(3 + 5 * ratio),
                int(16 + 28 * (1 - ratio)),
            ))
        image = gradient.resize((width, height)).convert("RGBA")
        glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        glow_draw = ImageDraw.Draw(glow)
        glow_draw.ellipse((-330, -180, 430, 620), fill=(145, 35, 255, 105))
        glow_draw.ellipse((650, 80, 1390, 820), fill=(35, 255, 70, 72))
        glow_draw.ellipse((240, 980, 900, 1510), fill=(120, 30, 230, 58))
        image.alpha_composite(glow.filter(ImageFilter.GaussianBlur(110)))
    else:
        # Dark shade: light at the top for the picture, strong at the
        # bottom so the headline stays readable.
        shade = Image.new("RGBA", (1, height))
        for y in range(height):
            if y < 260:
                alpha = int(105 - (y / 260) * 60)
            elif y < 560:
                alpha = 45
            elif y < 900:
                alpha = int(45 + ((y - 560) / 340) * 185)
            else:
                alpha = int(230 + ((y - 900) / 450) * 25)
            shade.putpixel((0, y), (2, 2, 10, alpha))
        image.alpha_composite(shade.resize((width, height)))
        glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        glow_draw = ImageDraw.Draw(glow)
        glow_draw.ellipse((-360, 760, 420, 1420), fill=(145, 35, 255, 70))
        glow_draw.ellipse((700, 820, 1420, 1450), fill=(35, 255, 70, 48))
        image.alpha_composite(glow.filter(ImageFilter.GaussianBlur(110)))

    draw = ImageDraw.Draw(image, "RGBA")

    if not has_image:
        # Dot grid and watermark only on the template fallback.
        for x in range(48, width, 72):
            for y in range(42, height, 72):
                draw.ellipse((x, y, x + 3, y + 3), fill=(255, 255, 255, 13))
        paste_logo(image, (285, 205, 795, 715), opacity=34)
    for offset in range(0, 260, 34):
        draw.line((820 + offset, 0, 1080, 260 - offset), fill=(74, 255, 42, 52), width=3)

    # Exact WLG logo, top left, every poster. This is the supplied
    # purple W, green L, purple G circular logo, not redrawn text.
    if not paste_logo(image, (34, 26, 250, 242)):
        logo_box = (52, 44, 244, 236)
        draw.ellipse(logo_box, fill=(3, 3, 10, 235))
        draw.arc(logo_box, start=90, end=270, fill=(190, 82, 255), width=7)
        draw.arc(logo_box, start=270, end=90, fill=(74, 255, 42), width=7)
        draw.text((148, 140), "WLG", font=get_font(66, bold=True), anchor="mm", fill=(255, 255, 255))

    # Category badge, top right.
    badge = CATEGORY_LABEL.get(story["category"], "NEWS")
    badge_font = get_font(38, bold=True)
    badge_width = int(draw.textlength(badge, font=badge_font)) + 58
    badge_box = (width - 52 - badge_width, 62, width - 52, 132)
    badge_colour = (74, 255, 42) if story["category"] in {"breaking", "launch", "free_game", "esports"} else (190, 82, 255)
    draw.rounded_rectangle(badge_box, radius=24, fill=(0, 0, 0, 190), outline=badge_colour, width=4)
    draw.text(((badge_box[0] + badge_box[2]) / 2, 97), badge, font=badge_font,
              anchor="mm", fill=(255, 255, 255))

    if not has_image:
        # Centre symbol ring on the template fallback.
        centre = (width // 2, 468)
        ring_box = (centre[0] - 205, centre[1] - 205, centre[0] + 205, centre[1] + 205)
        draw.ellipse(ring_box, fill=(0, 0, 0, 118))
        draw.arc(ring_box, start=90, end=270, fill=(190, 82, 255), width=10)
        draw.arc(ring_box, start=270, end=90, fill=(74, 255, 42), width=10)
        for inset, colour in [(34, (88, 40, 140)), (68, (35, 110, 48))]:
            inner = (ring_box[0] + inset, ring_box[1] + inset,
                     ring_box[2] - inset, ring_box[3] - inset)
            draw.arc(inner, start=90, end=270, fill=colour, width=4)
            draw.arc(inner, start=270, end=90, fill=colour, width=4)
        symbol = CATEGORY_SYMBOL.get(story["category"], "!")
        symbol_size = 215 if len(symbol) <= 2 else 118
        draw.text(centre, symbol, font=get_font(symbol_size, bold=True), anchor="mm",
                  fill=(255, 255, 255))
    else:
        # Thin WLG accent lines over the picture, clear of the footer.
        draw.line((28, 28, width - 28, 28), fill=(190, 82, 255), width=5)
        draw.line((28, 28, 28, 700), fill=(190, 82, 255), width=5)
        draw.line((width - 28, 28, width - 28, 700), fill=(74, 255, 42), width=5)

    # Headline, auto-sized.
    headline = story.get("headline") or make_headline(story["title"])
    chosen_font, chosen_lines, chosen_size = None, None, 64
    for size in range(112, 56, -6):
        font = get_font(size, bold=True, italic=True)
        lines = wrap_words(draw, headline, font, 950)
        if len(lines) <= 4 and len(lines) * size * 1.04 <= 390:
            chosen_font, chosen_lines, chosen_size = font, lines, size
            break
    if chosen_font is None:
        chosen_size = 58
        chosen_font = get_font(chosen_size, bold=True, italic=True)
        chosen_lines = wrap_words(draw, headline, chosen_font, 950)[:4]

    y = 760 if has_image else 742
    word_index = 0
    line_height = int(chosen_size * 1.04)
    for line in chosen_lines:
        line_width = sum(draw.textlength(word, font=chosen_font) for word in line)
        line_width += draw.textlength(" ", font=chosen_font) * (len(line) - 1)
        x = (width - line_width) / 2
        for word in line:
            draw.text((x + 4, y + 4), word, font=chosen_font, fill=(0, 0, 0, 190))
            draw.text((x, y), word, font=chosen_font, fill=word_colour(word, word_index))
            x += draw.textlength(word + " ", font=chosen_font)
            word_index += 1
        y += line_height

    # Subheadline.
    subheadline = story.get("subheadline") or make_subheadline(story)
    sub_font = get_font(37, bold=False, italic=True)
    sub_lines = wrap_words(draw, subheadline, sub_font, 900)[:2]
    y += 18
    for line in sub_lines:
        draw.text((width / 2, y), " ".join(line), font=sub_font, anchor="ma",
                  fill=(235, 235, 245))
        y += 46

    if has_image and image_info:
        credit = truncate(
            f"Photo: {image_info.get('creator', 'Unknown')} via "
            f"{image_info.get('provider', 'source')} ({image_info.get('license', '')})",
            72,
        )
        draw.text((56, 1234), credit, font=get_font(18, bold=False),
                  fill=(210, 210, 225))

    # Footer.
    draw.line((56, 1268, width - 56, 1268), fill=(190, 82, 255, 150), width=3)
    draw.text((56, 1290), HANDLE, font=get_font(27, bold=True), fill=(255, 255, 255))
    draw.text((width - 56, 1290), badge, font=get_font(27, bold=True), anchor="ra",
              fill=(74, 255, 42))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.convert("RGB").save(output_path, "PNG")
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


def send_discord_poster(webhook, story, caption, poster_path):
    image_info = story.get("image") or {}
    if image_info:
        image_line = (
            f"Image: {image_info.get('provider', 'source')} | "
            f"Licence: {image_info.get('license', 'check')} | "
            f"Credit: {image_info.get('creator', 'unknown')}\n"
            f"Image page: {image_info.get('page_url') or 'not provided'}\n"
            "Risk: YELLOW, check the picture matches the story before posting"
        )
    else:
        image_line = "Image: original WLG template, no copied photo | Risk: GREEN"
    header = (
        f"**{CATEGORY_LABEL.get(story['category'], 'NEWS')}** | "
        f"Score: {story.get('score', '-')} | Source: {story['source']}\n"
        f"Verify here: {story.get('link') or 'sample story'}\n"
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
# Main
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


def sample_mode():
    samples = [
        {
            "id": "sample-breaking", "category": "breaking", "score": 92,
            "title": "Neon Strike 2 release date confirmed for Dec 12",
            "summary": "The wait is finally over for fans of the shooter.",
            "source": "Sample", "link": "",
        },
        {
            "id": "sample-rumour", "category": "rumour", "score": 84,
            "title": "Void Racer remake reportedly in development",
            "summary": "Reports claim the remake could be announced soon.",
            "source": "Sample", "link": "",
        },
        {
            "id": "sample-free", "category": "free_game", "score": 95,
            "title": "Starfall is free to claim on PC this week",
            "summary": "Claim it before the offer expires and keep it forever.",
            "source": "Sample", "link": "",
        },
    ]
    sample_bg = make_sample_background(OUT_DIR / "sample-background.jpg")
    samples.append({
        "id": "sample-picture", "category": "breaking", "score": 96,
        "title": "GTA 6 trailer breaks the internet again",
        "summary": "Fans are pausing every second looking for hidden details.",
        "source": "Sample", "link": "",
        "image_path": str(sample_bg),
        "image": {"provider": "Sample test image", "license": "WLG test",
                  "creator": "WLG Bot", "path": str(sample_bg)},
    })
    for story in samples:
        path = render_poster(story, OUT_DIR / f"{story['id']}.png")
        print(f"\nSaved {path}")
        print(make_caption(story))
    return 0


def main():
    global NO_FONT_DOWNLOAD
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", action="store_true", help="Make sample posters only")
    parser.add_argument("--dry-run", action="store_true", help="Do not send to Discord")
    parser.add_argument("--force-meme", action="store_true", help="Send today's meme now")
    parser.add_argument("--no-font-download", action="store_true")
    args = parser.parse_args()
    NO_FONT_DOWNLOAD = args.no_font_download

    if args.sample:
        return sample_mode()

    dry_run = args.dry_run or os.getenv("DRY_RUN", "").lower() in {"1", "true", "yes"}
    webhook_posters = os.getenv("DISCORD_WEBHOOK_POSTERS", "").strip()
    webhook_memes = os.getenv("DISCORD_WEBHOOK_MEMES", "").strip() or webhook_posters
    webhook_clips = os.getenv("DISCORD_WEBHOOK_CLIPS", "").strip() or webhook_posters

    if not dry_run and not webhook_posters:
        print("ERROR: DISCORD_WEBHOOK_POSTERS secret is missing.")
        return 2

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

    # Mark everything fresh as seen so old stories do not queue up later.
    for story in fresh:
        if story["id"] not in seen:
            state["seen"].append(story["id"])
            seen.add(story["id"])

    # One meme per day, around 19:00 Kenya time (16:00 UTC).
    now = datetime.now(timezone.utc)
    meme_due = args.force_meme or (
        now.hour == 16 and state.get("last_meme_date") != str(now.date())
    )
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
