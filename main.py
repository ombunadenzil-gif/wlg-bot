#!/usr/bin/env python3
"""
WLG Scout v4 NEWS ONLY, SERIOUS MODE
- Hunts legit recent gaming news everywhere: awards, competitions, rankings
  and charts, new games, launch dates, free games, industry moves, records,
  streamer drama and what streamers did, plus half-real rumours.
- Rumours only pass with evidence, a reputable source, or backup from
  another source. Every card is labelled CONFIRMED, REPORTED, ALLEGED or
  HALF-REAL RUMOUR so nothing fake gets posted as fact.
- Sends ONE Discord news card per story. No headlines, captions, designs
  or image prompts. The human forwards the card to Meta AI and says
  "cook this" for the poster set, Gemini prompt, Ideogram prompt, caption.

Stdlib only. No pip installs needed on GitHub Actions.
"""

import argparse
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

STATE_PATH = Path(os.getenv("WLG_STATE_PATH", "seen.json"))
USER_AGENT = "WLG-Scout/4.0 (+https://github.com/ombunadenzil-gif/wlg-bot)"
MAX_PER_RUN = int(os.getenv("WLG_MAX_PER_RUN", "3"))
MIN_SCORE = int(os.getenv("WLG_MIN_SCORE", "70"))
LOOKBACK_HOURS = float(os.getenv("WLG_LOOKBACK_HOURS", "24"))

# name, feed url, source weight, bias category, trust tier
# OFFICIAL = the company itself. TIER 1 = strong reporting.
# TIER 2 = solid but check. RUMOUR WATCH = leaks and claims, needs backup.
SOURCES = [
    # Official voices
    ("Xbox Wire", "https://news.xbox.com/en-us/feed/", 13, "launch", "OFFICIAL"),
    ("PlayStation Blog", "https://blog.playstation.com/feed/", 13, "launch", "OFFICIAL"),
    # Tier 1 reporting
    ("Insider Gaming", "https://insider-gaming.com/feed/", 12, "big_news", "TIER 1"),
    ("VGC", "https://www.videogameschronicle.com/feed/", 11, "big_news", "TIER 1"),
    ("Dexerto", "https://www.dexerto.com/feed/", 11, "streamer_drama", "TIER 1"),
    ("GamesIndustry.biz", "https://www.gamesindustry.biz/feed/news", 11, "industry", "TIER 1"),
    ("Dot Esports", "https://dotesports.com/feed/", 10, "competition", "TIER 1"),
    ("Gematsu", "https://www.gematsu.com/feed", 10, "new_game", "TIER 1"),
    ("Charlie INTEL", "https://www.charlieintel.com/feed/", 10, "big_news", "TIER 1"),
    ("HLTV", "https://www.hltv.org/rss/news", 10, "competition", "TIER 1"),
    ("IGN", "https://feeds.ign.com/ign/all", 9, "big_news", "TIER 1"),
    ("Eurogamer", "https://www.eurogamer.net/feed", 9, "big_news", "TIER 1"),
    ("PC Gamer", "https://www.pcgamer.com/feeds.xml", 9, "big_news", "TIER 1"),
    ("Esports Insider", "https://esportsinsider.com/feed", 9, "competition", "TIER 1"),
    ("Ars Technica Gaming", "https://arstechnica.com/gaming/feed/", 9, "industry", "TIER 1"),
    ("The Verge Gaming", "https://www.theverge.com/rss/games/index.xml", 9, "big_news", "TIER 1"),
    # Tier 2, solid coverage, specific beats
    ("Polygon", "https://www.polygon.com/rss/index.xml", 8, "big_news", "TIER 2"),
    ("Kotaku", "https://kotaku.com/rss", 8, "big_news", "TIER 2"),
    ("GameSpot", "https://www.gamespot.com/feeds/mashup/", 8, "big_news", "TIER 2"),
    ("GamesRadar", "https://www.gamesradar.com/rss/", 8, "awards", "TIER 2"),
    ("VG247", "https://www.vg247.com/feed", 8, "big_news", "TIER 2"),
    ("Rock Paper Shotgun", "https://www.rockpapershotgun.com/feed", 8, "new_game", "TIER 2"),
    ("Push Square", "https://www.pushsquare.com/feeds/latest", 8, "launch", "TIER 2"),
    ("Nintendo Life", "https://www.nintendolife.com/feeds/latest", 8, "launch", "TIER 2"),
    ("Pure Xbox", "https://www.purexbox.com/feeds/latest", 8, "launch", "TIER 2"),
    ("Nintendo Everything", "https://nintendoeverything.com/feed/", 8, "launch", "TIER 2"),
    ("MP1st", "https://mp1st.com/feed", 8, "big_news", "TIER 2"),
    ("GamingonPhone", "https://gamingonphone.com/feed/", 8, "mobile", "TIER 2"),
    ("TouchArcade", "https://toucharcade.com/feed/", 7, "mobile", "TIER 2"),
    ("GamingBolt", "https://gamingbolt.com/feed", 7, "launch", "TIER 2"),
    ("PCGamesN", "https://www.pcgamesn.com/mainrss.xml", 7, "big_news", "TIER 2"),
    ("The Loadout", "https://www.theloadout.com/feed", 7, "competition", "TIER 2"),
    ("Esports.net", "https://www.esports.net/feed/", 7, "competition", "TIER 2"),
    ("AFK Gaming", "https://afkgaming.com/feed", 7, "competition", "TIER 2"),
    ("TheGamer", "https://www.thegamer.com/feed/", 7, "streamer_drama", "TIER 2"),
    # Rumour watch, useful but never trusted alone
    ("Wccftech", "https://wccftech.com/feed/", 7, "leak_rumour", "RUMOUR WATCH"),
    ("GameRant", "https://gamerant.com/feed/", 6, "streamer_drama", "RUMOUR WATCH"),
]

GAME_SUBJECTS = [
    "GTA 6", "GTA VI", "Grand Theft Auto", "Fortnite", "Call of Duty Mobile",
    "Call of Duty", "Warzone", "Black Ops", "Minecraft", "Roblox", "Valorant",
    "Apex Legends", "EA FC", "FIFA", "eFootball", "Pokemon", "Pokémon",
    "Mario", "Zelda", "Elden Ring", "Marvel Rivals", "Counter-Strike", "CS2",
    "League of Legends", "Rocket League", "Overwatch", "Destiny", "Halo",
    "God of War", "Spider-Man", "The Witcher", "Cyberpunk", "Red Dead",
    "Assassin's Creed", "Resident Evil Requiem", "Resident Evil",
    "Final Fantasy", "Free Fire", "PUBG Mobile", "Mobile Legends",
    "Brawl Stars", "Genshin Impact", "Honkai Star Rail", "Zenless Zone Zero",
    "Wuthering Waves", "Clash of Clans", "Clash Royale", "Metro 2039",
    "Metro", "Witchbrook", "Massive Frontier", "The Game Awards",
    "Golden Joystick", "BAFTA", "Streamer Awards", "Esports Awards",
]

STREAMERS = [
    "Kai Cenat", "IShowSpeed", "xQc", "Adin Ross", "CaseOh", "Jynxzi",
    "Ninja", "Pokimane", "Valkyrae", "MrBeast", "Dr Disrespect", "Asmongold",
    "Shroud", "Tfue", "FaZe", "HasanAbi", "Mizkif", "Emiru", "Ironmouse",
    "CDawgVA", "Ludwig", "MoistCr1TiKaL", "penguinz0", "Dream", "Quackity",
    "TommyInnit", "Sykkuno", "Disguised Toast", "LilyPichu", "OfflineTV",
    "100 Thieves", "Nadeshot", "SypherPK", "Nick Eh 30", "LazarBeam",
    "Muselk", "Lachlan", "Preston", "Markiplier", "jacksepticeye",
    "PewDiePie", "CoryxKenshin", "Berleezy", "RDCWorld", "Duke Dennis",
    "Fanum", "Agent 00", "YourRAGE", "PlaqueBoyMax", "Stable Ronaldo",
    "JasonTheWeen", "Sketch", "N3on", "DDG", "AMP", "Speed",
]

PLATFORM_SUBJECTS = [
    "PlayStation", "PS5", "PS6", "Xbox", "Nintendo Switch 2", "Switch 2",
    "Nintendo", "Steam", "Epic Games", "Twitch", "Kick", "YouTube",
]

KNOWN_SUBJECTS = GAME_SUBJECTS + STREAMERS + PLATFORM_SUBJECTS

BORING_PATTERNS = [
    r"\bhow to\b", r"\bwalkthrough\b", r"\bbest settings\b", r"\bloadout\b",
    r"\btier list\b", r"\bwordle\b", r"\bconnections\b", r"\bcrossword\b",
    r"\bquiz\b", r"\brecipe\b", r"\bhoroscope\b", r"\bwhere to (find|buy)\b",
    r"\ball locations\b", r"\bexplained\b$", r"\bopinion\b",
    r"\bdeals?\b.*\b\d+%\s*off\b", r"\bsale\b.*\b\d+%\s*off\b",
]

TRIGGERS = [
    # Awards and rankings
    (r"\b(game of the year|goty)\b", 22, "GOTY race"),
    (r"\b(nominees?|nominated|shortlist)\b", 20, "nominees list people will argue about"),
    (r"\b(awards?|bafta|golden joystick|hall of fame)\b", 18, "award story"),
    (r"\b(top \d+|ranked|ranking|best-selling|sales chart|most played|highest rated|number one|no\.?\s?1)\b", 20, "ranking people will fight over"),
    (r"\b(metacritic|concurrent players|player count)\b", 16, "numbers ranking"),
    # Competitions
    (r"\b(grand final|championship|world cup|tournament|playoffs?)\b", 20, "competition moment"),
    (r"\b(champions?|trophy|mvp|prize pool)\b", 18, "winner story"),
    (r"\b(qualif\w+|bracket|roster|transfer|signs with|joins|benched|bench)\b", 14, "competition move"),
    (r"\b(beats?|defeats?|eliminates?|knocks out)\b", 12, "match result"),
    # New games and launches
    (r"\b(announced|announces|revealed|reveals|unveiled)\b", 17, "new game reveal"),
    (r"\b(gameplay trailer|first trailer|reveal trailer|gameplay reveal)\b", 17, "trailer drop"),
    (r"\b(out now|available now|launch(es|ed)?|release date|coming (to|on)|release window)\b", 18, "launch or date"),
    (r"\b(beta|demo|early access|pre-?order|wishlist)\b", 12, "playable soon"),
    (r"\bdelay", 19, "delay anger"),
    (r"\b(cancelled|canceled|cancel)\b", 19, "cancellation shock"),
    # Rumours and leaks
    (r"\bleak", 19, "leak"),
    (r"\b(rumou?r|reportedly|insider|datamine|datamined)\b", 15, "rumour debate"),
    (r"\b(rating board|esrb|pegi|trademark|patent)\b", 15, "paper trail evidence"),
    # Streamer drama and actions
    (r"\b(banned|ban|unbanned|suspended)\b", 21, "ban drama"),
    (r"\b(cheat\w*|hack\w*|aimbot|wallhack|caught)\b", 20, "cheating angle"),
    (r"\b(calls? out|called out|fires? back|responds?|claps? back|beef|feud|drama)\b", 18, "people will pick sides"),
    (r"\b(accused|alleg\w+|apolog\w+|deletes?|deleted)\b", 16, "drama fallout"),
    (r"\b(million (subscribers|followers|viewers)|subathon|marathon stream|charity|raised \$|breaks? .*record)\b", 19, "streamer milestone"),
    (r"\b(quit|quits|leaves|returns|comeback|signs|joins|retires)\b", 15, "streamer move"),
    (r"\b(reacts?|reaction|went viral|viral|clipped)\b", 11, "viral moment"),
    # Free, records, industry
    (r"\bfree\b", 18, "free game saves and shares"),
    (r"\b(redeem codes?|free codes?)\b", 16, "codes people save"),
    (r"\b(breaks? record|record-breaking|million (copies|players|sales)|sold \d|revenue)\b", 18, "big number"),
    (r"\b(acquir\w+|acquisition|buyout|merger|layoffs?|studio (closed|closure)|shut(s|ting)? down)\b", 19, "industry shock"),
    (r"\b(lawsuit|sues?|court|settlement)\b", 17, "legal drama"),
    (r"\b(price (increase|hike|rise)|subscription|game pass|playstation plus)\b", 14, "wallet story"),
    (r"\b(fired|resign\w*|steps down|new ceo)\b", 15, "shock exit"),
    (r"\b(expansion|dlc|new map|new mode|crossover|collaboration|season \d+)\b", 12, "major update"),
    (r"\bupdate\b", 6, "update"),
]

STRONG_EVIDENCE = [
    ("datamine", "datamined files"), ("leaked footage", "leaked footage"),
    ("leaked images", "leaked images"), ("leaked screenshots", "leaked screenshots"),
    ("documents", "documents"), ("rating board", "rating board listing"),
    ("esrb", "ESRB listing"), ("pegi", "PEGI listing"),
    ("trademark", "trademark filing"), ("patent", "patent filing"),
    ("insider", "named insider report"), ("court", "court filing"),
    ("officially", "official word"), ("confirmed", "confirmed"),
    ("announced", "announced"), ("trailer", "trailer shown"),
]


@dataclass
class Story:
    title: str
    url: str
    summary: str
    source: str
    published: datetime
    score: int = 0
    category: str = "big_news"
    subject: str = ""
    reasons: list = field(default_factory=list)
    risk: str = "REPORTED"
    tier: str = "TIER 2"
    evidence: str = ""
    corroboration: list = field(default_factory=list)

    @property
    def sid(self):
        raw = (self.url or self.title).strip().lower()
        return hashlib.sha1(raw.encode("utf-8", "ignore")).hexdigest()[:20]

    @property
    def title_key(self):
        words = re.findall(r"[a-z0-9]+", self.title.lower())
        stop = {"the", "a", "an", "to", "of", "for", "in", "on", "and", "is",
                "are", "with", "after", "new", "as", "at", "by", "it", "its"}
        return " ".join(w for w in words if w not in stop)


def env_bool(*names):
    for name in names:
        value = os.getenv(name)
        if value is not None and str(value).strip() != "":
            return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}
    return False


def clean_text(value):
    if not value:
        return ""
    value = html.unescape(str(value))
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value


def parse_date(value):
    if not value:
        return datetime.now(timezone.utc)
    value = value.strip()
    try:
        dt = parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return datetime.now(timezone.utc)


def http_get(url, timeout=20):
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/rss+xml, application/xml, text/xml, application/json, */*",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def local_name(tag):
    return tag.rsplit("}", 1)[-1].lower()


def child_text(elem, names):
    for child in list(elem):
        if local_name(child.tag) in names:
            if local_name(child.tag) == "link" and child.attrib.get("href"):
                return child.attrib["href"].strip()
            if child.text and child.text.strip():
                return child.text.strip()
    return ""


def parse_feed(data, source_name):
    stories = []
    root = ET.fromstring(data)
    for elem in root.iter():
        if local_name(elem.tag) not in {"item", "entry"}:
            continue
        title = clean_text(child_text(elem, {"title"}))
        url = clean_text(child_text(elem, {"link", "guid", "id"}))
        summary = clean_text(child_text(elem, {"description", "summary", "content", "encoded"}))
        date_raw = child_text(elem, {"pubdate", "published", "updated", "date"})
        if title and url.startswith("http"):
            stories.append(Story(title=title, url=url, summary=summary[:900],
                                 source=source_name, published=parse_date(date_raw)))
    return stories


def fetch_sources():
    all_stories = []
    for name, url, _weight, _bias, _tier in SOURCES:
        try:
            data = http_get(url)
            found = parse_feed(data, name)
            print(f"[source] {name}: {len(found)} stories")
            all_stories.extend(found[:50])
        except Exception as exc:
            print(f"[source] {name}: skipped ({exc})")
    return all_stories


def fetch_epic_free_games():
    """Current free Epic games as story cards. Fails silently if API changes."""
    stories = []
    url = ("https://store-site-backend-static-ipv4.ak.epicgames.com/freeGamesPromotions"
           "?locale=en-US&country=US&allowCountries=US")
    try:
        payload = json.loads(http_get(url).decode("utf-8", "ignore"))
        elements = payload["data"]["Catalog"]["searchStore"]["elements"]
        now = datetime.now(timezone.utc)
        for game in elements:
            promos = (game.get("promotions") or {}).get("promotionalOffers") or []
            for group in promos:
                for offer in group.get("promotionalOffers", []):
                    if offer.get("discountSetting", {}).get("discountPercentage") != 0:
                        continue
                    end = parse_date(offer.get("endDate", ""))
                    if end < now:
                        continue
                    title = clean_text(game.get("title", ""))
                    if not title:
                        continue
                    slug = game.get("productSlug") or game.get("urlSlug") or ""
                    link = f"https://store.epicgames.com/en-US/p/{slug}" if slug else "https://store.epicgames.com/en-US/free-games"
                    stories.append(Story(
                        title=f"{title} is free on Epic Games until {end.strftime('%d %B')}",
                        url=link,
                        summary=f"{title} is free to claim on Epic Games until {end.strftime('%d %B %Y')}. Claim it and keep it.",
                        source="Epic Games", published=now, tier="OFFICIAL",
                    ))
    except Exception as exc:
        print(f"[source] Epic free games: skipped ({exc})")
    return stories


def find_subject(text):
    lower = text.lower()
    matches = [s for s in KNOWN_SUBJECTS if s.lower() in lower]
    if not matches:
        return ""
    # A real game or streamer beats a platform. Steam must never steal
    # a cozy games story again. Among real subjects, the first one
    # mentioned wins, so an xQc ban story is about xQc, not Kai.
    non_platform = [s for s in matches if s not in PLATFORM_SUBJECTS]
    pool = non_platform or matches
    return sorted(pool, key=lambda s: (lower.index(s.lower()), -len(s)))[0]


def find_streamer(text):
    lower = text.lower()
    matches = [s for s in STREAMERS if s.lower() in lower]
    return sorted(matches, key=len, reverse=True)[0] if matches else ""


def categorise(story, bias):
    text = f"{story.title} {story.summary}".lower()
    title = story.title.lower()
    streamer = find_streamer(text)
    streamer_words = ["streamer", "twitch", "kick streamer", "youtuber",
                      "content creator", "vtuber", "stream"]
    drama_words = ["drama", "beef", "calls out", "called out", "banned",
                   "accused", "responds", "fires back", "claps back", "feud",
                   "apolog", "cheat", "caught", "leaked dm", "exposed"]
    action_words = ["million subscribers", "million followers", "million viewers",
                    "subathon", "charity", "raised", "breaks", "record",
                    "quit", "returns", "comeback", "signs", "joins", "retires",
                    "reacts", "viral", "did", "does", "hits", "reaches"]

    if re.search(r"\b(awards?|nominees?|nominated|goty|game of the year|bafta|golden joystick|hall of fame|streamer awards|esports awards)\b", title):
        return "awards"
    if re.search(r"\b(top \d+|ranked|ranking|best-selling|sales chart|most played|highest rated|metacritic|number one|no\.?\s?1 on|chart)\b", title):
        return "ranking"
    if re.search(r"\b(tournament|championship|grand final|world cup|playoffs?|prize pool|mvp|qualif\w+|bracket)\b", text) or bias == "competition":
        if re.search(r"\b(tournament|championship|grand final|world cup|playoffs?|prize pool|mvp|qualif\w+|bracket|champions?|beats?|defeats?|eliminates?|roster|transfer|benched)\b", text):
            return "competition"
    if (streamer or any(w in text for w in streamer_words)) and any(w in text for w in drama_words):
        return "streamer_drama"
    if re.search(r"\bdelay", title):
        return "delay"
    if re.search(r"\b(cancelled|canceled|shut(s|ting)? down|studio closed|closure)\b", title):
        return "industry"
    if re.search(r"\bleak|rumou?r|reportedly|insider claims|datamine", title):
        return "leak_rumour"
    if "free" in title and any(w in text for w in ["epic", "steam", "gog", "prime gaming", "claim", "redeem", "codes"]):
        return "free_game"
    if re.search(r"\b(redeem codes?|free codes?)\b", title):
        return "free_game"
    if (streamer or any(w in text for w in streamer_words)) and any(w in text for w in action_words):
        return "streamer_action"
    if re.search(r"\b(announced|announces|revealed|reveals|unveiled|new game|sequel announced)\b", title):
        return "new_game"
    if re.search(r"\b(out now|available now|launch(es|ed)?|release date|coming (to|on)|release window|beta|demo|early access)\b", title):
        return "launch"
    if re.search(r"\b(acquir\w+|acquisition|layoffs?|lawsuit|sues?|price (increase|hike)|revenue|sales milestone|million copies)\b", text):
        return "industry"
    if re.search(r"\b(breaks? record|record-breaking|concurrent players|player count|million players)\b", text):
        return "record"
    if re.search(r"\b(expansion|dlc|new map|new mode|crossover|collaboration|season \d+|major update)\b", title):
        return "major_update"
    if bias in {"mobile", "competition", "awards", "industry", "new_game"}:
        return bias if bias != "mobile" else "launch"
    return "big_news"


def detect_evidence(text_lower):
    found = [label for needle, label in STRONG_EVIDENCE if needle in text_lower]
    return ", ".join(found[:3])


def score_story(story, source_weight, bias, tier, now):
    title_lower = story.title.lower()
    text = f"{story.title} {story.summary}"
    text_lower = text.lower()
    story.tier = tier
    story.subject = find_subject(text)
    story.evidence = detect_evidence(text_lower)

    # Boring bin, with exemptions for stories chat actually saves.
    exempt = bool(re.search(
        r"\b(redeem codes?|free codes?|nominees?|awards?|ranked|ranking|top \d+|highest rated|best-selling)\b",
        title_lower))
    for pattern in BORING_PATTERNS:
        if re.search(pattern, title_lower) and not exempt:
            story.score = 0
            story.reasons = ["boring filter"]
            return story
    if re.search(r"\bguide\b", title_lower) and not exempt:
        story.score = 0
        story.reasons = ["boring filter"]
        return story
    if re.search(r"\breview\b", title_lower) and not exempt:
        story.score = 0
        story.reasons = ["boring filter"]
        return story
    # Small patches are not news unless a giant game changes in a big way.
    if re.search(r"\b(patch notes|hotfix|bug fixes)\b", title_lower) and not re.search(
            r"\b(new map|new mode|season|expansion|ranked reset|ban wave)\b", title_lower):
        story.score = 0
        story.reasons = ["small patch"]
        return story
    # PC hardware noise from broad feeds, console hardware still counts.
    if re.search(r"\b(gpu|cpu|graphics card|driver|benchmark|motherboard|ssd)\b", title_lower) and not re.search(
            r"\b(ps5|ps6|playstation|xbox|switch|handheld|console)\b", title_lower):
        story.score = 0
        story.reasons = ["hardware noise"]
        return story
    # Movies and TV only pass tied to a real game subject.
    if re.search(r"\b(movie|film|tv show|series|episode)\b", title_lower) and not story.subject:
        story.score = 0
        story.reasons = ["not gaming enough"]
        return story

    age_hours = max(0.0, (now - story.published).total_seconds() / 3600)
    if age_hours > LOOKBACK_HOURS:
        story.score = 0
        story.reasons = ["too old"]
        return story

    score = 18 + source_weight
    reasons = []
    if age_hours < 1:
        score += 12; reasons.append("fresh")
    elif age_hours < 3:
        score += 10; reasons.append("fresh")
    elif age_hours < 6:
        score += 8
    elif age_hours < 12:
        score += 5
    else:
        score += 3

    if story.subject:
        score += 10
        reasons.append(f"{story.subject} pulls comments")

    trigger_points = 0
    for pattern, points, reason in TRIGGERS:
        if re.search(pattern, text_lower):
            trigger_points += points
            if re.search(pattern, title_lower) and reason not in reasons:
                reasons.append(reason)
    score += min(trigger_points, 30)

    story.category = categorise(story, bias)
    if story.category in {"awards", "ranking", "competition", "new_game",
                          "launch", "streamer_drama", "streamer_action",
                          "leak_rumour", "free_game", "delay", "industry"}:
        score += 6
    if bias == story.category:
        score += 4
    if tier == "OFFICIAL":
        score += 4
        reasons.append("official source")

    # Trust label. This is the serious part.
    if tier == "OFFICIAL" or re.search(r"\b(officially|confirmed|announced by)\b", text_lower):
        story.risk = "CONFIRMED"
    elif re.search(r"\b(accused|alleg\w+|claims? in (a )?lawsuit)\b", text_lower):
        story.risk = "ALLEGED, word it carefully"
    elif story.category == "leak_rumour" or re.search(
            r"\b(rumou?r|reportedly|insider|leak|datamine|sources say)\b", text_lower):
        story.risk = "HALF-REAL RUMOUR, not confirmed"
    else:
        story.risk = "REPORTED"

    story.score = min(score, 100)
    story.reasons = reasons[:5]
    return story


def title_tokens(story):
    synonyms = {"reportedly": "report", "reports": "report",
                "rumours": "rumour", "rumors": "rumour", "rumor": "rumour",
                "claims": "claim", "claimed": "claim", "delayed": "delay",
                "delays": "delay", "leaked": "leak", "leaks": "leak",
                "announced": "announce", "announces": "announce",
                "revealed": "reveal", "reveals": "reveal",
                "banned": "ban", "wins": "win", "won": "win"}
    tokens = set()
    for word in story.title_key.split():
        word = synonyms.get(word, word)
        if len(word) > 4 and word.endswith("ed"):
            word = word[:-2]
        elif len(word) > 3 and word.endswith("s"):
            word = word[:-1]
        tokens.add(word)
    return tokens


def same_story(a, b):
    aw, bw = title_tokens(a), title_tokens(b)
    if not aw or not bw:
        return False
    shared = aw & bw
    overlap = len(shared) / max(1, min(len(aw), len(bw)))
    if overlap >= 0.62 and len(shared) >= 3:
        return True
    # Same subject plus shared action words counts as the same story
    # even when headlines are worded differently.
    if a.subject and a.subject == b.subject:
        subject_words = set(re.findall(r"[a-z0-9]+", a.subject.lower()))
        if len(shared - subject_words) >= 2 and overlap >= 0.4:
            return True
    return False


def cluster_and_verify(candidates):
    """Merge duplicates, boost backed stories, hold back weak rumours."""
    ordered = sorted(candidates, key=lambda s: (s.score, s.published), reverse=True)
    kept = []
    for story in ordered:
        match = None
        for other in kept:
            if same_story(story, other):
                match = other
                break
        if match is None:
            kept.append(story)
        elif story.source != match.source and story.source not in match.corroboration:
            match.corroboration.append(story.source)
    for story in kept:
        if story.corroboration:
            boost = min(6 * len(story.corroboration), 18)
            story.score = min(100, story.score + boost)
            note = f"backed by {len(story.corroboration) + 1} sources"
            if note not in story.reasons:
                story.reasons.append(note)
        # Half-real gate: a lone weak rumour does not get sent.
        if story.risk.startswith("HALF-REAL"):
            strong = bool(story.evidence) and not story.evidence.startswith("confirmed")
            reputable = story.tier in {"OFFICIAL", "TIER 1"}
            if not story.corroboration and not strong and not reputable:
                story.score = min(story.score, MIN_SCORE - 1)
                story.reasons.append("single weak rumour, held back")
    return kept


def load_state():
    if STATE_PATH.exists():
        try:
            data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return {"seen": data, "seen_titles": [], "last_digest": "", "watchlist": []}
            data.setdefault("seen", [])
            data.setdefault("seen_titles", [])
            data.setdefault("last_digest", "")
            # Old v2 state used "launches", keep reading it.
            data.setdefault("watchlist", data.get("launches", []))
            return data
        except Exception:
            pass
    return {"seen": [], "seen_titles": [], "last_digest": "", "watchlist": []}


def save_state(state):
    state["seen"] = state.get("seen", [])[-1200:]
    state["seen_titles"] = state.get("seen_titles", [])[-700:]
    cutoff = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
    state["watchlist"] = [x for x in state.get("watchlist", [])
                          if x.get("found_at", "") >= cutoff][-100:]
    state.pop("last_design", None)
    state.pop("launches", None)
    STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


def extract_date_text(story):
    text = f"{story.title}. {story.summary}"
    match = re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2}(?:,?\s+\d{4})?\b", text, re.I)
    if match:
        return match.group(0)
    match = re.search(r"\b\d{1,2}\s+(January|February|March|April|May|June|July|August|September|October|November|December)(?:\s+\d{4})?\b", text, re.I)
    if match:
        return match.group(0)
    for word in ["today", "tomorrow", "this week", "next week"]:
        if re.search(rf"\b{word}\b", text, re.I):
            return word
    return ""


CATEGORY_LABELS = {
    "awards": "AWARDS", "ranking": "RANKING", "competition": "COMPETITION",
    "new_game": "NEW GAME", "launch": "LAUNCH / DATE",
    "streamer_drama": "STREAMER DRAMA", "streamer_action": "STREAMER ACTION",
    "leak_rumour": "LEAK / RUMOUR", "free_game": "FREE / CODES",
    "delay": "DELAY", "industry": "INDUSTRY", "record": "RECORD NUMBERS",
    "major_update": "MAJOR UPDATE", "big_news": "BIG NEWS",
}


def story_messages(story):
    """News only. No headline, caption, design or image prompt from the bot."""
    why = ", ".join(story.reasons) if story.reasons else "strong story"
    summary = clean_text(story.summary)
    if len(summary) > 520:
        summary = summary[:517].rsplit(" ", 1)[0] + "..."
    label = CATEGORY_LABELS.get(story.category, story.category.replace("_", " ").upper())
    date_text = extract_date_text(story)
    lines = [
        f"📰 **WLG NEWS | SCORE {story.score}/100 | {label}**",
        f"**Story:** {story.title}",
        f"**What happened:** {summary or 'Open the source link for the details.'}",
        f"**Why it will pop:** {why}",
        f"**Trust:** {story.risk}",
    ]
    if story.evidence:
        lines.append(f"**Evidence:** {story.evidence}")
    if story.corroboration:
        lines.append(f"**Backed by:** {story.source} + {', '.join(story.corroboration[:4])}")
    else:
        lines.append("**Backed by:** single source so far")
    if story.subject:
        lines.append(f"**Subject:** {story.subject}")
    if date_text:
        lines.append(f"**Date mentioned:** {date_text}")
    lines.append(f"**Source:** {story.source} ({story.tier})")
    lines.append(f"**Link:** <{story.url}>")
    lines.append("")
    lines.append("👉 **Next step:** forward this card to Meta AI and say **cook this**. "
                 "It will verify the story, then make the headline, caption, poster set, "
                 "Gemini prompt and Ideogram prompt.")
    return ["\n".join(lines)[:1950]]


def send_discord(messages, webhook, dry_run):
    for message in messages:
        if dry_run:
            print("\n--- DISCORD MESSAGE (dry run) ---\n" + message)
            continue
        payload = json.dumps({"content": message, "flags": 4,
                              "allowed_mentions": {"parse": []}}).encode("utf-8")
        for attempt in range(3):
            req = urllib.request.Request(webhook, data=payload, headers={
                "Content-Type": "application/json", "User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    print(f"[discord] sent, status {resp.status}")
                break
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "ignore")[:300]
                print(f"[discord] HTTP {exc.code}: {body}")
                if exc.code == 429 and attempt < 2:
                    time.sleep(5)
                    continue
                raise
            except Exception as exc:
                print(f"[discord] error: {exc}")
                if attempt == 2:
                    raise
                time.sleep(3)


def igdb_upcoming():
    """Optional launch calendar. Needs TWITCH_CLIENT_ID + TWITCH_CLIENT_SECRET secrets."""
    client_id = os.getenv("TWITCH_CLIENT_ID") or os.getenv("IGDB_CLIENT_ID")
    client_secret = os.getenv("TWITCH_CLIENT_SECRET") or os.getenv("IGDB_CLIENT_SECRET")
    if not client_id or not client_secret:
        return []
    try:
        token_data = urllib.parse.urlencode({
            "client_id": client_id, "client_secret": client_secret,
            "grant_type": "client_credentials",
        }).encode()
        req = urllib.request.Request("https://id.twitch.tv/oauth2/token", data=token_data)
        with urllib.request.urlopen(req, timeout=20) as resp:
            token = json.loads(resp.read().decode())["access_token"]
        now = int(datetime.now(timezone.utc).timestamp())
        week = now + 7 * 24 * 3600
        query = (f"fields date,game.name,game.hypes,platform.name; "
                 f"where date >= {now} & date < {week} & game.hypes > 3; sort date asc; limit 50;")
        req = urllib.request.Request(
            "https://api.igdb.com/v4/release_dates", data=query.encode(),
            headers={"Client-ID": client_id, "Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            rows = json.loads(resp.read().decode())
        lines = []
        seen = set()
        for row in rows:
            game = (row.get("game") or {}).get("name", "")
            if not game or game in seen:
                continue
            seen.add(game)
            when = datetime.fromtimestamp(row["date"], tz=timezone.utc).strftime("%a %d %b")
            platform = (row.get("platform") or {}).get("name", "")
            lines.append(f"• **{when}** {game}" + (f" ({platform})" if platform else ""))
        return lines[:15]
    except Exception as exc:
        print(f"[igdb] skipped ({exc})")
        return []


def maybe_send_digest(state, webhook, dry_run, force_test):
    now = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    # 05:07 UTC = 08:07 Nairobi. First run after that sends the daily watchlist.
    if force_test or state.get("last_digest") == today or now.hour < 5:
        return
    watch = state.get("watchlist", [])[-12:]
    igdb_lines = igdb_upcoming()
    if not watch and not igdb_lines:
        state["last_digest"] = today
        return
    lines = ["📅 **WLG WATCHLIST**"]
    if igdb_lines:
        lines.append("**Launching in the next 7 days:**")
        lines.extend(igdb_lines)
    if watch:
        lines.append("**Dates, awards and competitions the scout found:**")
        for item in watch:
            label = CATEGORY_LABELS.get(item.get("category", ""), "NEWS")
            date_text = item.get("date_text") or "date in source"
            lines.append(f"• **{label} | {date_text}** {item.get('title', '')} ({item.get('source', '')})")
    lines.append("Pick the big one, forward it to Meta AI and say cook this.")
    send_discord(["\n".join(lines)[:1950]], webhook, dry_run)
    if not dry_run:
        state["last_digest"] = today


def sample_story():
    return Story(
        title="Kai Cenat calls out xQc live after stream drama explodes",
        url="https://www.dexerto.com/",
        summary="Kai Cenat called out xQc during a livestream and chat picked sides immediately.",
        source="Dexerto", published=datetime.now(timezone.utc),
        score=92, category="streamer_drama", subject="Kai Cenat",
        reasons=["drama", "people will pick sides", "fresh"],
        risk="REPORTED", tier="TIER 1",
    )


def pick_diverse(candidates, limit):
    """Top stories, but not three copies of the same category and subject."""
    chosen = []
    for story in candidates:
        if len(chosen) >= limit:
            break
        clash = any(c.category == story.category and c.subject == story.subject
                    and story.subject for c in chosen)
        if clash and story.score < 92:
            continue
        chosen.append(story)
    if len(chosen) < limit:
        for story in candidates:
            if story not in chosen:
                chosen.append(story)
            if len(chosen) >= limit:
                break
    return chosen[:limit]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force-test", action="store_true")
    args = parser.parse_args()

    dry_run = args.dry_run or env_bool("DRY_RUN", "INPUT_DRY_RUN", "TEST_MODE")
    force_test = args.force_test or env_bool("FORCE_TEST", "INPUT_FORCE_TEST", "SEND_TEST")
    webhook = (os.getenv("DISCORD_WEBHOOK_POSTERS") or os.getenv("DISCORD_WEBHOOK_URL")
               or os.getenv("DISCORD_WEBHOOK") or "").strip()

    print(f"WLG Scout v4 NEWS ONLY | dry_run={dry_run} force_test={force_test} "
          f"min_score={MIN_SCORE} sources={len(SOURCES)}")
    if not webhook and not dry_run:
        print("ERROR: DISCORD_WEBHOOK_POSTERS secret is missing.")
        return 2

    state = load_state()
    seen_ids = set(state.get("seen", []))
    seen_titles = list(state.get("seen_titles", []))
    now = datetime.now(timezone.utc)
    source_meta = {name: (weight, bias, tier) for name, _url, weight, bias, tier in SOURCES}
    source_meta["Epic Games"] = (13, "free_game", "OFFICIAL")

    raw = fetch_sources() + fetch_epic_free_games()
    scored = []
    for story in raw:
        weight, bias, tier = source_meta.get(story.source, (8, "big_news", "TIER 2"))
        score_story(story, weight, bias, tier, now)
        if story.category in {"launch", "delay", "new_game", "awards",
                              "competition", "ranking"} and story.score >= 58:
            entry = {"title": story.title, "url": story.url, "source": story.source,
                     "category": story.category,
                     "date_text": extract_date_text(story),
                     "found_at": now.isoformat()}
            if entry["title"] not in [x.get("title") for x in state.get("watchlist", [])]:
                state.setdefault("watchlist", []).append(entry)
        if story.score <= 0:
            continue
        if not force_test and story.sid in seen_ids:
            continue
        scored.append(story)

    candidates = cluster_and_verify(scored)
    if not force_test:
        candidates = [s for s in candidates
                      if not any(same_story(s, Story(title=t, url="", summary="",
                                                     source="", published=now,
                                                     subject=s.subject))
                                 for t in seen_titles[-200:])]
    candidates.sort(key=lambda s: (s.score, s.published), reverse=True)
    print(f"[scout] {len(raw)} raw, {len(candidates)} stories after dedupe and rumour gate")
    for story in candidates[:12]:
        print(f"  {story.score:3d} [{story.category}] [{story.source}] {story.title}")

    if force_test:
        chosen = [candidates[0]] if candidates else [sample_story()]
        print("[scout] force test: sending best current news card")
    else:
        eligible = [s for s in candidates if s.score >= MIN_SCORE]
        chosen = pick_diverse(eligible, MAX_PER_RUN)

    if not chosen:
        print("[scout] nothing legit and interesting enough this run.")
    for story in chosen:
        send_discord(story_messages(story), webhook, dry_run)
        if not dry_run and not force_test:
            state.setdefault("seen", []).append(story.sid)
            state.setdefault("seen_titles", []).append(story.title)
        print(f"[scout] sent news card: {story.title}")

    maybe_send_digest(state, webhook, dry_run, force_test)
    if not dry_run:
        save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
