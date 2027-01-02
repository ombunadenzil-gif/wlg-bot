#!/usr/bin/env python3
"""
WLG Scout v5 NEWS ONLY
- Finds legit recent gaming news: awards, competitions, rankings, new games,
  launch dates, free games and codes, industry moves, records, streamer
  drama and streamer actions, plus evidence-backed half-real rumours.
- 90+ sends immediately. 82-89 sends as a strong card. 70-81 goes to a
  twice-daily digest, top 5 only. Below 70 is watchlist or bin.
- Topic cooldowns stop GOTY clusters, repeated subjects and small-launch
  floods. Nairobi quiet hours hold non-breaking cards overnight.
- Sends news only. No poster text or image prompts. Forward a card to
  Meta AI and say "cook this".

Stdlib only. No pip installs needed on GitHub Actions.
Optional posted.txt: one posted story title or keyword per line. Matching
stories are never sent again.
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
POSTED_PATH = Path(os.getenv("WLG_POSTED_PATH", "posted.txt"))
USER_AGENT = "WLG-Scout/5.0 (+https://github.com/ombunadenzil-gif/wlg-bot)"
MAX_PER_RUN = int(os.getenv("WLG_MAX_PER_RUN", "3"))
INSTANT_SCORE = int(os.getenv("WLG_INSTANT_SCORE", "82"))
DIGEST_MIN_SCORE = int(os.getenv("WLG_MIN_SCORE", "70"))
LOOKBACK_HOURS = float(os.getenv("WLG_LOOKBACK_HOURS", "24"))
NAIROBI = timezone(timedelta(hours=3))


def google_news_site(query):
    return ("https://news.google.com/rss/search?q=" +
            urllib.parse.quote_plus(query + " when:2d") +
            "&hl=en-US&gl=US&ceid=US:en")


# name, feed url, source weight, bias category, trust tier
SOURCES = [
    # Official voices
    ("Xbox Wire", "https://news.xbox.com/en-us/feed/", 13, "launch", "OFFICIAL"),
    ("PlayStation Blog", "https://blog.playstation.com/feed/", 13, "launch", "OFFICIAL"),
    ("Rockstar Official", "https://www.youtube.com/feeds/videos.xml?channel_id=UC6VcWc1rAoWdBCM0JxrRQ3A", 13, "big_news", "OFFICIAL"),
    ("Nintendo Official", "https://www.youtube.com/feeds/videos.xml?channel_id=UCGIY_O-8vW4rfX98KlMkvRg", 13, "launch", "OFFICIAL"),
    ("Steam Official", "https://store.steampowered.com/feeds/news.xml", 12, "big_news", "OFFICIAL"),
    # These companies do not publish a usable public RSS feed, so watch
    # only their official domains through Google News.
    ("Garena Official", google_news_site("site:ff.garena.com"), 12, "mobile", "OFFICIAL"),
    ("HoYoverse Official", google_news_site("site:hoyoverse.com OR site:genshin.hoyoverse.com OR site:hsr.hoyoverse.com"), 12, "mobile", "OFFICIAL"),
    ("Supercell Official", google_news_site("site:supercell.com"), 12, "mobile", "OFFICIAL"),
    ("Riot Official", google_news_site("site:riotgames.com OR site:playvalorant.com OR site:leagueoflegends.com"), 12, "competition", "OFFICIAL"),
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
    # Tier 2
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
    ("GamingBolt", "https://gamingbolt.com/feed/", 7, "launch", "TIER 2"),
    ("PCGamesN", "https://www.pcgamesn.com/mainrss.xml", 7, "big_news", "TIER 2"),
    ("The Loadout", "https://www.theloadout.com/feed/", 7, "competition", "TIER 2"),
    ("Esports.net", "https://www.esports.net/feed/", 7, "competition", "TIER 2"),
    ("AFK Gaming", "https://afkgaming.com/feed/", 7, "competition", "TIER 2"),
    ("TheGamer", "https://www.thegamer.com/feed/", 7, "streamer_drama", "TIER 2"),
    # Rumour watch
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
    "Witchbrook", "Massive Frontier", "The Game Awards", "Golden Joystick",
    "BAFTA", "Streamer Awards", "Esports Awards", "Digimon", "Skyblivion",
    "Elder Scrolls", "Like a Dragon", "Melty Blood",
]

COMPANY_SUBJECTS = [
    "Sony", "Microsoft", "Rockstar", "Valve", "Garena", "Capcom",
    "Square Enix", "Riot Games", "Riot", "Ubisoft", "EA", "Bandai Namco",
    "Sega", "Konami", "Activision", "Blizzard", "Bungie", "CD Projekt",
    "HoYoverse", "Supercell", "Battlestate Games", "Epic Games",
]

STREAMERS = [
    "Kai Cenat", "IShowSpeed", "xQc", "Adin Ross", "CaseOh", "Jynxzi",
    "Ninja", "Pokimane", "Valkyrae", "MrBeast", "Dr Disrespect", "Asmongold",
    "Shroud", "Tfue", "FaZe", "HasanAbi", "Mizkif", "Emiru", "Ironmouse",
    "bbno$", "CDawgVA", "Ludwig", "MoistCr1TiKaL", "penguinz0", "Dream",
    "Quackity", "TommyInnit", "Sykkuno", "Disguised Toast", "LilyPichu",
    "OfflineTV", "100 Thieves", "Nadeshot", "SypherPK", "Nick Eh 30",
    "LazarBeam", "Muselk", "Lachlan", "Preston", "Markiplier",
    "jacksepticeye", "PewDiePie", "CoryxKenshin", "Berleezy", "RDCWorld",
    "Duke Dennis", "Fanum", "Agent 00", "YourRAGE", "PlaqueBoyMax",
    "Stable Ronaldo", "JasonTheWeen", "Sketch", "N3on", "DDG", "AMP",
    "Speed",
]

PLATFORM_SUBJECTS = [
    "PlayStation Plus", "PlayStation", "PS5", "PS6", "Xbox",
    "Nintendo Switch 2", "Switch 2", "Nintendo Switch", "Nintendo",
    "Steam", "Twitch", "Kick", "YouTube",
]

PRIORITY_SUBJECTS = {
    "GTA 6", "GTA VI", "Free Fire", "Fortnite", "Call of Duty",
    "Call of Duty Mobile", "Minecraft", "Roblox", "Pokemon", "Pokémon",
    "Valorant", "EA FC", "eFootball", "Kai Cenat", "IShowSpeed", "xQc",
    "Ironmouse", "FaZe", "Rockstar", "Sony", "PlayStation", "Xbox",
}

# These words are only subjects with the right context. This stops
# "speed up the process" becoming IShowSpeed and "kick off" becoming Kick.
AMBIGUOUS_CONTEXT = {
    "Speed": r"\b(streamer|twitch|youtube|subscribers?|followers?|live ?stream|chat|banned|reacts?|viral)\b",
    "Kick": r"\b(streamer|streaming|platform|banned|deal|signs?|joins?|viewers?)\b",
    "Dream": r"\b(streamer|minecraft|youtube|twitch|subscribers?|face reveal)\b",
    "Sketch": r"\b(streamer|twitch|youtube|subscribers?|live ?stream)\b",
    "AMP": r"\b(streamer|group|kai cenat|fanum|duke dennis|agent 00)\b",
    "Destiny": r"\b(bungie|destiny 2|guardian|raid|expansion)\b",
    "Halo": r"\b(xbox|master chief|343|halo infinite|halo studios)\b",
    "EA": r"\b(ea fc|electronic arts|ea sports|battlefield|apex legends)\b",
    "Riot": r"\b(valorant|league of legends|riot games|wild rift)\b",
}

BORING_PATTERNS = [
    r"\bhow to\b", r"\bwalkthrough\b", r"\bbest settings\b", r"\bloadout\b",
    r"\btier list\b", r"\bwordle\b", r"\bconnections\b", r"\bcrossword\b",
    r"\bquiz\b", r"\brecipe\b", r"\bhoroscope\b", r"\bwhere to (find|buy)\b",
    r"\ball locations\b", r"\bexplained\b$", r"\bopinion\b",
    r"\bdeals?\b.*\b\d+%\s*off\b", r"\bsale\b.*\b\d+%\s*off\b",
]

OPINION_PATTERNS = [
    r"\bin my eyes\b", r"\bi made my peace\b", r"\bpersonal picks?\b",
    r"^feature\s*:", r"\bwhy .{0,60} matters\b", r"\bopinion\s*:",
    r"\beditorial\b", r"\bwe think\b", r"\bi think\b", r"\bhot take\b",
    r"\bmost anticipated\b", r"\bgames to look forward to\b",
    r"\blook forward to in \d{4}\b",
]

TRIGGERS = [
    (r"\b(game of the year|goty)\b", 22, "GOTY race"),
    (r"\b(nominees?|nominated|shortlist)\b", 20, "nominees people will argue about"),
    (r"\b(awards?|bafta|golden joystick|hall of fame)\b", 18, "award story"),
    (r"\b(top \d+|ranked|ranking|best-selling|most profitable|sales chart|most played|highest rated|number one|no\.?\s?1)\b", 20, "ranking people will fight over"),
    (r"\b(metacritic|concurrent players|player count)\b", 16, "numbers ranking"),
    (r"\b(grand final|championship|world cup|tournament|playoffs?)\b", 20, "competition moment"),
    (r"\b(champions?|trophy|mvp|prize pool)\b", 18, "winner story"),
    (r"\b(roster|transfer|signs with|joins|departs|leaves|replace[sd]?|benched|bench)\b", 16, "competition move"),
    (r"\b(qualif\w+|bracket)\b", 14, "competition move"),
    (r"\b(beats?|defeats?|eliminates?|knocks out)\b", 12, "match result"),
    (r"\b(announced|announces|revealed|reveals|unveiled)\b", 17, "new game reveal"),
    (r"\b(gameplay trailer|first trailer|reveal trailer|gameplay reveal|official trailer)\b", 17, "trailer drop"),
    (r"\b(out now|available now|launch(es|ed)?|release date|coming (to|on)|release window)\b", 18, "launch or date"),
    (r"\b(beta|demo|early access|pre-?order|wishlist)\b", 12, "playable soon"),
    (r"\bdelay", 19, "delay anger"),
    (r"\b(cancelled|canceled|cancel)\b", 19, "cancellation shock"),
    (r"\bleak", 19, "leak"),
    (r"\b(rumou?r|reportedly|datamine|datamined)\b", 15, "rumour debate"),
    (r"\b(rating board|esrb|pegi|trademark|patent)\b", 15, "paper trail evidence"),
    (r"\b(banned|ban|unbanned|suspended)\b", 21, "ban drama"),
    (r"\b(cheat\w*|hack\w*|aimbot|wallhack|caught)\b", 20, "cheating angle"),
    (r"\b(calls? out|called out|fires? back|responds?|claps? back|beef|feud|drama)\b", 18, "people will pick sides"),
    (r"\b(accused|alleg\w+|apolog\w+|deletes?|deleted)\b", 16, "drama fallout"),
    (r"\b(million (subscribers|followers|viewers)|subathon|marathon stream|charity|raised \$|breaks? .*record)\b", 24, "streamer milestone"),
    (r"\b(crashes|crashing|servers? (down|crash)|outage)\b", 12, "servers could not handle it"),
    (r"\b(quit|quits|returns|comeback|retires)\b", 15, "streamer move"),
    (r"\b(reacts?|reaction|went viral|viral|clipped)\b", 11, "viral moment"),
    (r"\bfree\b", 18, "free game saves and shares"),
    (r"\b(redeem codes?|free codes?|codes?)\b", 16, "codes people save"),
    (r"\b(breaks? record|record-breaking|million (copies|players|sales|users)|sold \d|revenue)\b", 18, "big number"),
    (r"\b(acquir\w+|acquisition|buyout|merger|layoffs?|studio (closed|closure)|shut(s|ting)? down|cease-and-desist)\b", 19, "industry shock"),
    (r"\b(lawsuit|sues?|court|settlement)\b", 17, "legal drama"),
    (r"\b(price (increase|hike|rise)|subscription|game pass|playstation plus)\b", 14, "wallet story"),
    (r"\b(fired|resign\w*|steps down|new ceo)\b", 15, "shock exit"),
    (r"\b(expansion|dlc|new map|new mode|crossover|collaboration|season \d+)\b", 12, "major update"),
    (r"\bupdate\b", 6, "update"),
]

STRONG_EVIDENCE = [
    ("datamine", "datamined files"), ("leaked footage", "leaked footage"),
    ("leaked images", "leaked images"), ("leaked screenshots", "leaked screenshots"),
    ("rating board", "rating board listing"), ("esrb", "ESRB listing"),
    ("pegi", "PEGI listing"), ("trademark", "trademark filing"),
    ("patent", "patent filing"), ("court", "court filing"),
    ("documents", "documents"),
]

CATEGORY_LABELS = {
    "awards": "AWARDS", "ranking": "RANKING", "competition": "COMPETITION",
    "new_game": "NEW GAME", "launch": "LAUNCH / DATE",
    "streamer_drama": "STREAMER DRAMA", "streamer_action": "STREAMER ACTION",
    "leak_rumour": "LEAK / RUMOUR", "free_game": "FREE / CODES",
    "delay": "DELAY", "industry": "INDUSTRY", "record": "RECORD NUMBERS",
    "major_update": "MAJOR UPDATE", "big_news": "BIG NEWS",
}


@dataclass
class Story:
    title: str
    url: str
    summary: str
    source: str
    published: object = None
    score: int = 0
    category: str = "big_news"
    subject: str = ""
    subject_from_title: bool = False
    small_launch: bool = False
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

    def to_dict(self):
        return {
            "title": self.title, "url": self.url, "summary": self.summary,
            "source": self.source,
            "published": self.published.isoformat() if self.published else "",
            "score": self.score, "category": self.category,
            "subject": self.subject, "subject_from_title": self.subject_from_title,
            "small_launch": self.small_launch, "reasons": self.reasons,
            "risk": self.risk, "tier": self.tier, "evidence": self.evidence,
            "corroboration": self.corroboration,
        }

    @classmethod
    def from_dict(cls, data):
        published = parse_date(data.get("published", ""))
        return cls(
            title=data.get("title", ""), url=data.get("url", ""),
            summary=data.get("summary", ""), source=data.get("source", ""),
            published=published, score=int(data.get("score", 0)),
            category=data.get("category", "big_news"),
            subject=data.get("subject", ""),
            subject_from_title=bool(data.get("subject_from_title")),
            small_launch=bool(data.get("small_launch")),
            reasons=list(data.get("reasons", [])),
            risk=data.get("risk", "REPORTED"), tier=data.get("tier", "TIER 2"),
            evidence=data.get("evidence", ""),
            corroboration=list(data.get("corroboration", [])),
        )


def env_bool(*names):
    for name in names:
        value = os.getenv(name)
        if value is not None and str(value).strip() != "":
            return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}
    return False


def clean_text(value):
    value = html.unescape(str(value or ""))
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def clean_summary(summary, title="", source=""):
    text = clean_text(summary)
    if title and text.lower().startswith(title.lower()):
        text = text[len(title):].lstrip(" .:-")
    boilerplate = [
        r"having trouble viewing the text\??[^.]*\.",
        r"you can always read the original article here\.?",
        r"read the full article (on|at)[^.]*\.",
        r"the post .{0,160} appeared first on [^.]+\.",
        r"image credit:[^.]*\.",
        r"\(image:[^)]*\)",
        r"click here[^.]*\.",
        r"subscribe[^.]*\.",
    ]
    for pattern in boilerplate:
        text = re.sub(pattern, " ", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > 430:
        text = text[:427].rsplit(" ", 1)[0] + "..."
    return text


def parse_date(value):
    """Return None when the feed gives no usable date. No fake freshness."""
    if not value:
        return None
    value = str(value).strip()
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
        return None


def http_get(url, timeout=20):
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/rss+xml, application/xml, text/xml, application/json, */*",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def local_name(tag):
    return str(tag).rsplit("}", 1)[-1].lower()


def child_text(elem, names):
    for child in list(elem):
        if local_name(child.tag) in names:
            text = clean_text("".join(child.itertext()))
            if text:
                return text
    return ""


def descendant_text(elem, names):
    best = ""
    for child in elem.iter():
        if local_name(child.tag) in names:
            text = clean_text("".join(child.itertext()))
            if len(text) > len(best):
                best = text
    return best


def parse_feed(data, source_name):
    root = ET.fromstring(data)
    items = [e for e in root.iter() if local_name(e.tag) in {"item", "entry"}]
    stories = []
    for item in items:
        title = child_text(item, {"title"})
        if not title:
            continue
        if "Official" in source_name and " - " in title:
            title = title.rsplit(" - ", 1)[0].strip()
        link = ""
        for child in list(item):
            if local_name(child.tag) == "link":
                link = child.attrib.get("href", "") or clean_text(child.text)
                if link:
                    break
        if not link:
            guid = child_text(item, {"guid", "id"})
            if guid.startswith("http"):
                link = guid
        summary = (child_text(item, {"description", "summary", "content", "encoded"})
                   or descendant_text(item, {"description"}))
        published = parse_date(child_text(
            item, {"pubdate", "published", "updated", "date"}))
        stories.append(Story(
            title=title, url=link, source=source_name, published=published,
            summary=clean_summary(summary, title, source_name),
        ))
    return stories


def fetch_sources():
    all_stories = []
    for name, url, _weight, _bias, _tier in SOURCES:
        try:
            found = parse_feed(http_get(url), name)
            print(f"[source] {name}: {len(found)} stories")
            all_stories.extend(found[:40])
        except Exception as exc:
            print(f"[source] {name}: skipped ({exc})")
    return all_stories


def fetch_epic_free_games():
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
                    if not end or end < now:
                        continue
                    title = clean_text(game.get("title", ""))
                    if not title:
                        continue
                    slug = game.get("productSlug") or game.get("urlSlug") or ""
                    link = (f"https://store.epicgames.com/en-US/p/{slug}" if slug
                            else "https://store.epicgames.com/en-US/free-games")
                    stories.append(Story(
                        title=f"{title} is free on Epic Games until {end.strftime('%d %B')}",
                        url=link,
                        summary=(f"{title} is free to claim on Epic Games until "
                                 f"{end.strftime('%d %B %Y')}. Claim it and keep it."),
                        source="Epic Games", published=now, tier="OFFICIAL",
                    ))
    except Exception as exc:
        print(f"[source] Epic free games: skipped ({exc})")
    return stories


def subject_pattern(subject):
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(subject) +
                      r"(?![A-Za-z0-9])", re.I)


def subject_matches(text, context_text):
    groups = [
        (GAME_SUBJECTS, 0), (COMPANY_SUBJECTS, 0), (STREAMERS, 0),
        (PLATFORM_SUBJECTS, 2),
    ]
    matches = []
    for subjects, group_rank in groups:
        for subject in subjects:
            match = subject_pattern(subject).search(text)
            if not match:
                continue
            context = AMBIGUOUS_CONTEXT.get(subject)
            if context and not re.search(context, context_text, re.I):
                continue
            if subject == "Speed" and re.search(
                    r"\bspeed\s+(up|run|running)\b", context_text, re.I):
                continue
            if subject == "Kick" and re.search(
                    r"\bkick\s+(off|started)\b", context_text, re.I):
                continue
            matches.append((group_rank, match.start(), -len(subject), subject))
    return sorted(matches)


def find_subject(title, summary):
    """Title first. Summary only as a weaker fallback."""
    context = f"{title} {summary}"
    title_matches = subject_matches(title, context)
    if title_matches:
        return title_matches[0][3], True
    summary_matches = subject_matches(summary, context)
    if summary_matches:
        return summary_matches[0][3], False
    return "", False


def find_streamer(title, summary):
    context = f"{title} {summary}"
    for text in (title, summary):
        matches = []
        for streamer in STREAMERS:
            match = subject_pattern(streamer).search(text)
            if not match:
                continue
            required = AMBIGUOUS_CONTEXT.get(streamer)
            if required and not re.search(required, context, re.I):
                continue
            matches.append((match.start(), -len(streamer), streamer))
        if matches:
            return sorted(matches)[0][2]
    return ""


def categorise(story, bias):
    title = story.title.lower()
    text = f"{story.title} {story.summary}".lower()
    streamer = find_streamer(story.title, story.summary)
    streamer_in_title = bool(streamer and subject_pattern(streamer).search(story.title))
    streamer_words = ["streamer", "twitch", "kick streamer", "youtuber",
                      "content creator", "vtuber"]
    drama_words = ["drama", "beef", "calls out", "called out", "banned",
                   "accused", "responds", "fires back", "claps back", "feud",
                   "apolog", "cheat", "caught", "leaked dm", "exposed"]
    action_words = ["million subscribers", "million followers", "million viewers",
                    "subathon", "charity", "raised", "record", "quit",
                    "returns", "comeback", "signs", "joins", "retires",
                    "reacts", "viral", "hits", "reaches"]

    if re.search(r"\b(awards?|nominees?|nominated|goty|game of the year|bafta|golden joystick|hall of fame|streamer awards|esports awards)\b", title):
        return "awards"
    if re.search(r"\b(top \d+|ranked|ranking|best-selling|most profitable|sales chart|most played|highest rated|metacritic|number one|no\.?\s?1 on|chart)\b", title):
        return "ranking"
    competition_title = re.search(
        r"\b(tournament|championship|grand final|world cup|playoffs?|prize pool|mvp|qualif\w+|bracket|roster|transfer|departs|replace[sd]?|benched|champions?)\b",
        title)
    if competition_title or (bias == "competition" and re.search(
            r"\b(joins|leaves|returns|signs|beats?|defeats?|eliminates?)\b", title)):
        return "competition"
    if (streamer_in_title or any(w in text for w in streamer_words)) and any(
            w in text for w in drama_words):
        return "streamer_drama"
    if re.search(r"\b(redeem codes?|free codes?|all free .{0,30}codes?)\b", title):
        return "free_game"
    if "free" in title and any(w in text for w in [
            "epic", "steam", "gog", "prime gaming", "claim", "redeem", "codes",
            "playstation plus", "monthly games"]):
        return "free_game"
    if "playstation plus" in title and "monthly games" in title:
        return "free_game"
    if re.search(r"\bdelay", title):
        return "delay"
    if re.search(r"\b(cancelled|canceled|shut(s|ting)? down|studio closed|closure|cease-and-desist|lawsuit|sues?|layoffs?|acquir\w+|acquisition)\b", title):
        return "industry"
    if re.search(r"\bleak|rumou?r|reportedly|insider claims|datamine", title):
        return "leak_rumour"
    if re.search(r"\b(sold \d|million copies|million players|million users|record-breaking|breaks? .*record|concurrent players|player count)\b", title):
        return "record"
    if streamer_in_title and any(w in text for w in action_words):
        return "streamer_action"
    if re.search(r"\b(announced|announces|revealed|reveals|unveiled|new game|sequel announced)\b", title):
        return "new_game"
    if re.search(r"\b(out now|available now|launch(es|ed)?|release date|coming (to|on)|release window|beta|demo|early access)\b", title):
        return "launch"
    if re.search(r"\b(price (increase|hike|rise)|revenue|sales milestone|new ceo|steps down|resign\w*|fired)\b", text):
        return "industry"
    if re.search(r"\b(expansion|dlc|new map|new mode|crossover|collaboration|season \d+|major update)\b", title):
        return "major_update"
    if bias in {"competition", "awards", "industry", "new_game"}:
        return bias
    if bias == "mobile":
        return "launch"
    return "big_news"


def strip_source_name(text, source):
    cleaned = text
    for name in {source, source.replace(" Official", ""), "Insider Gaming"}:
        if name:
            cleaned = re.sub(re.escape(name), " ", cleaned, flags=re.I)
    return cleaned


def detect_evidence(story):
    text = strip_source_name(f"{story.title} {story.summary}", story.source).lower()
    found = [label for needle, label in STRONG_EVIDENCE if needle in text]
    if re.search(r"\binsider (claims|reports|says)\b", text):
        found.append("named insider report")
    if re.search(r"\bconfirmed\b", text):
        found.append("confirmed")
    elif re.search(r"\bannounced\b", story.title.lower()):
        found.append("announced")
    elif re.search(r"\btrailer\b", story.title.lower()):
        found.append("trailer shown")
    return ", ".join(found[:3])


def score_story(story, source_weight, bias, tier, now):
    story.summary = clean_summary(story.summary, story.title, story.source)
    title_lower = story.title.lower()
    text = f"{story.title} {story.summary}"
    text_lower = text.lower()
    story.tier = tier
    story.subject, story.subject_from_title = find_subject(story.title, story.summary)
    story.evidence = detect_evidence(story)

    exempt = bool(re.search(
        r"\b(redeem codes?|free codes?|nominees?|awards?|ranked|ranking|top \d+|highest rated|best-selling)\b",
        title_lower))
    for pattern in BORING_PATTERNS:
        if re.search(pattern, title_lower) and not exempt:
            story.score, story.reasons = 0, ["boring filter"]
            return story
    if re.search(r"\b(guide|review)\b", title_lower) and not exempt:
        story.score, story.reasons = 0, ["boring filter"]
        return story
    if re.search(r"\b(patch notes|hotfix|bug fixes)\b", title_lower) and not re.search(
            r"\b(new map|new mode|season|expansion|ranked reset|ban wave)\b", title_lower):
        story.score, story.reasons = 0, ["small patch"]
        return story
    if re.search(r"\b(gpu|cpu|graphics card|driver|benchmark|motherboard|ssd)\b", title_lower) and not re.search(
            r"\b(ps5|ps6|playstation|xbox|switch|handheld|console)\b", title_lower):
        story.score, story.reasons = 0, ["hardware noise"]
        return story
    if re.search(r"\b(movie|film|tv show|series|episode)\b", title_lower) and not story.subject:
        story.score, story.reasons = 0, ["not gaming enough"]
        return story

    age_hours = None
    if story.published:
        age_hours = max(0.0, (now - story.published).total_seconds() / 3600)
        if age_hours > LOOKBACK_HOURS:
            story.score, story.reasons = 0, ["too old"]
            return story

    score = 20 + source_weight
    reasons = []
    if age_hours is None:
        score -= 4
        reasons.append("date not in feed")
    elif age_hours < 1:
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
        score += 10 if story.subject_from_title else 4
        if story.subject in PRIORITY_SUBJECTS:
            score += 3
        reasons.append(f"{story.subject} pulls comments")

    # Headline triggers count full. Summary-only triggers count half.
    trigger_points = 0
    title_trigger = False
    for pattern, points, reason in TRIGGERS:
        if re.search(pattern, title_lower):
            trigger_points += points
            title_trigger = True
            if reason not in reasons:
                reasons.append(reason)
        elif re.search(pattern, story.summary.lower()):
            trigger_points += points // 2
    score += min(trigger_points, 30)
    if not title_trigger:
        score -= 6

    story.category = categorise(story, bias)
    if story.category in {"awards", "ranking", "competition", "new_game",
                          "launch", "streamer_drama", "streamer_action",
                          "leak_rumour", "free_game", "delay", "industry",
                          "record"}:
        score += 6
    if bias == story.category or (bias == "streamer_drama" and story.category in {
            "streamer_drama", "streamer_action"}):
        score += 3
    if tier == "OFFICIAL":
        score += 4
        reasons.append("official source")

    # Opinion and feature pieces are not news, even about big games.
    opinion_piece = any(re.search(p, title_lower) or re.search(p, story.summary.lower()) for p in OPINION_PATTERNS)
    if opinion_piece:
        score -= 14
        reasons.append("opinion or feature, marked down")

    future_date = extract_future_date(story, now)
    has_numbers = bool(extract_numbers(story))
    story.small_launch = (
        story.category in {"new_game", "launch"}
        and (not story.subject or story.subject in PLATFORM_SUBJECTS
             or not story.subject_from_title)
        and not future_date and not has_numbers
        and "trailer" not in title_lower and "out now" not in title_lower
        and "available now" not in title_lower
    )
    if story.small_launch:
        score -= 8
        reasons.append("small announcement")
    if story.category in {"new_game", "launch"} and not future_date and not re.search(
            r"\b(out now|available now|trailer|beta|demo|early access)\b", title_lower):
        score -= 5
        reasons.append("no date yet")

    # Trust label. The source name itself never triggers rumour wording.
    clean_title = strip_source_name(story.title, story.source).lower()
    clean_text_lower = strip_source_name(text, story.source).lower()
    if tier == "OFFICIAL" or re.search(r"\b(officially|confirmed|announced by)\b", clean_text_lower):
        story.risk = "CONFIRMED"
    elif re.search(r"\b(accused|alleg\w+|claims? in (a )?lawsuit)\b", clean_text_lower):
        story.risk = "ALLEGED, word it carefully"
    elif story.category == "leak_rumour" or re.search(
            r"\b(rumou?r|reportedly|leak|datamine|insider claims|sources say)\b",
            clean_title) or re.search(
            r"\b(reportedly|insider claims|sources say)\b", clean_text_lower):
        story.risk = "HALF-REAL RUMOUR, not confirmed"
    else:
        story.risk = "REPORTED"

    if story.small_launch:
        score = min(score, INSTANT_SCORE - 1)
    if opinion_piece and tier != "OFFICIAL":
        score = min(score, DIGEST_MIN_SCORE - 1)
    story.score = max(0, min(score, 100))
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
    if a.subject and a.subject == b.subject:
        subject_words = set(re.findall(r"[a-z0-9]+", a.subject.lower()))
        if len(shared - subject_words) >= 2 and overlap >= 0.4:
            return True
    return False


def cluster_and_verify(candidates):
    ordered = sorted(candidates, key=lambda s: (s.score, s.published or datetime.min.replace(tzinfo=timezone.utc)), reverse=True)
    kept = []
    for story in ordered:
        match = next((o for o in kept if same_story(story, o)), None)
        if match is None:
            kept.append(story)
        elif story.source != match.source and story.source not in match.corroboration:
            match.corroboration.append(story.source)
    for story in kept:
        if story.corroboration:
            story.score = min(100, story.score + min(6 * len(story.corroboration), 18))
            note = f"backed by {len(story.corroboration) + 1} sources"
            if note not in story.reasons:
                story.reasons.append(note)
        if story.risk.startswith("HALF-REAL"):
            strong = bool(story.evidence) and story.evidence not in {"confirmed", "announced"}
            reputable = story.tier in {"OFFICIAL", "TIER 1"}
            if not story.corroboration and not strong and not reputable:
                story.score = min(story.score, DIGEST_MIN_SCORE - 1)
                story.reasons.append("single weak rumour, held back")
    return kept


MONTHS = {name: i + 1 for i, name in enumerate([
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december"])}


def extract_future_date(story, now):
    """Earliest real future date mentioned, or None. Past dates do not count."""
    text = f"{story.title}. {story.summary}"
    found = []
    patterns = [
        r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?\b",
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(January|February|March|April|May|June|July|August|September|October|November|December)(?:\s+(\d{4}))?\b",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.I):
            groups = match.groups()
            if groups[0].lower() in MONTHS:
                month, day, year = MONTHS[groups[0].lower()], int(groups[1]), groups[2]
            else:
                day, month, year = int(groups[0]), MONTHS[groups[1].lower()], groups[2]
            try:
                if year:
                    candidate = datetime(int(year), month, day, tzinfo=timezone.utc)
                    if candidate > now:
                        found.append(candidate)
                else:
                    candidate = datetime(now.year, month, day, tzinfo=timezone.utc)
                    if candidate > now:
                        found.append(candidate)
                    elif candidate < now - timedelta(days=30):
                        found.append(datetime(now.year + 1, month, day, tzinfo=timezone.utc))
            except ValueError:
                continue
    lower = text.lower()
    if re.search(r"\btomorrow\b", lower):
        found.append(now + timedelta(days=1))
    if re.search(r"\bnext week\b", lower):
        found.append(now + timedelta(days=7))
    future = [d for d in found if now < d < now + timedelta(days=370)]
    return min(future) if future else None


def extract_numbers(story):
    text = f"{story.title}. {story.summary}"
    patterns = [
        r"\$\s?\d[\d,.]*\s?(?:million|billion|k)?",
        r"\b\d[\d,.]*\s?(?:million|billion)\s+(?:copies|players|users|sales|subscribers|followers|viewers|downloads)\b",
        r"\b\d[\d,.]*\s?(?:copies|players|users|subscribers|followers|viewers)\b",
        r"\b\d+(?:\.\d+)?%",
        r"\btop\s+\d+\b",
        r"\b\d+\s+(?:codes|games|nominees|teams)\b",
    ]
    numbers = []
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.I):
            value = re.sub(r"\s+", " ", match.group(0)).strip()
            if value.lower() not in [n.lower() for n in numbers]:
                numbers.append(value)
    return numbers[:4]


def age_text(story, now):
    if not story.published:
        return "date not in feed"
    minutes = max(0, int((now - story.published).total_seconds() // 60))
    if minutes < 60:
        return f"{minutes}m ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}h ago"
    return f"{hours // 24}d ago"


def suggested_format(story):
    if story.category == "free_game":
        return "save post, codes carousel"
    if story.category in {"awards", "ranking"}:
        return "ranking carousel"
    if story.score >= 90:
        return "full carousel"
    if story.score >= INSTANT_SCORE:
        return "carousel"
    if story.category in {"streamer_drama", "streamer_action"}:
        return "single poster or story"
    return "single poster"


def story_messages(story, now=None):
    now = now or datetime.now(timezone.utc)
    priority = "🔴" if story.score >= 90 else "🟠" if story.score >= INSTANT_SCORE else "🟡"
    label = CATEGORY_LABELS.get(story.category, story.category.replace("_", " ").upper())
    lines = [
        f"{priority} **WLG NEWS | SCORE {story.score}/100 | {label} | {age_text(story, now)}**",
        f"**Story:** {story.title}",
        f"**What happened:** {clean_summary(story.summary, story.title, story.source) or 'Open the source link for the details.'}",
        f"**Why it will pop:** {', '.join(story.reasons) if story.reasons else 'strong story'}",
    ]
    numbers = extract_numbers(story)
    if numbers:
        lines.append(f"**Numbers:** {', '.join(numbers)}")
    future = extract_future_date(story, now)
    if future:
        lines.append(f"**Date mentioned:** {future.strftime('%d %B %Y')}")
    lines.append(f"**Trust:** {story.risk}")
    if story.evidence:
        lines.append(f"**Evidence:** {story.evidence}")
    if story.corroboration:
        lines.append(f"**Backed by:** {story.source} + {', '.join(story.corroboration[:4])}")
    else:
        lines.append("**Backed by:** single source so far")
    if story.subject:
        lines.append(f"**Subject:** {story.subject}")
    lines.append(f"**Format:** {suggested_format(story)}")
    lines.append(f"**Source:** {story.source} ({story.tier})")
    lines.append(f"**Link:** <{story.url}>")
    lines.append("👉 **cook this**")
    return split_message("\n".join(lines))


def split_message(text, limit=1950):
    chunks = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < 500:
            cut = limit
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")
    if text:
        chunks.append(text)
    return chunks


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


def load_state():
    defaults = {"seen": [], "seen_titles": [], "last_digest": "",
                "watchlist": [], "sent_history": [], "digest_queue": [],
                "last_score_digest": "", "last_watchlist_digest": ""}
    if STATE_PATH.exists():
        try:
            data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                defaults["seen"] = data
                return defaults
            for key, value in defaults.items():
                data.setdefault(key, value)
            data.setdefault("watchlist", data.get("launches", []))
            return data
        except Exception:
            pass
    return defaults


def save_state(state, now):
    state["seen"] = state.get("seen", [])[-1200:]
    state["seen_titles"] = state.get("seen_titles", [])[-700:]
    history_cutoff = now - timedelta(days=14)
    state["sent_history"] = [
        x for x in state.get("sent_history", [])
        if (parse_date(x.get("sent_at", "")) or history_cutoff) >= history_cutoff
    ][-500:]
    queue_cutoff = now - timedelta(hours=36)
    state["digest_queue"] = [
        x for x in state.get("digest_queue", [])
        if (parse_date(x.get("queued_at", "")) or queue_cutoff) >= queue_cutoff
    ][-100:]
    state["watchlist"] = [
        x for x in state.get("watchlist", [])
        if (parse_date(x.get("date_iso", "")) or now) > now
    ][-100:]
    state.pop("last_design", None)
    state.pop("launches", None)
    STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


def load_posted():
    posted = []
    env_posted = os.getenv("WLG_POSTED_TITLES", "")
    posted.extend(x.strip() for x in env_posted.split("|") if x.strip())
    candidates = [POSTED_PATH, Path(__file__).with_name("posted.txt")]
    for path in candidates:
        try:
            if path.exists():
                for line in path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line and not line.startswith("#"):
                        posted.append(line)
                break
        except Exception:
            pass
    return posted


def is_posted(story, posted):
    title_norm = re.sub(r"[^a-z0-9]+", " ", story.title.lower()).strip()
    for entry in posted:
        entry_norm = re.sub(r"[^a-z0-9]+", " ", entry.lower()).strip()
        if not entry_norm:
            continue
        if entry_norm in title_norm:
            return True
        dummy = Story(title=entry, url="", summary="", source="",
                      subject=story.subject)
        if same_story(story, dummy):
            return True
    return False


def nairobi_day(dt):
    return dt.astimezone(NAIROBI).strftime("%Y-%m-%d")


def can_send(story, state, now, selected):
    """Topic cooldowns and daily variety caps. 90+ breaks cooldowns."""
    if story.score >= 90:
        return True
    history = list(state.get("sent_history", []))
    for other in selected:
        history.append({
            "title": other.title, "subject": other.subject,
            "category": other.category, "small_launch": other.small_launch,
            "sent_at": now.isoformat(),
        })
    today = nairobi_day(now)
    awards_today = 0
    small_today = 0
    for item in history:
        sent_at = parse_date(item.get("sent_at", ""))
        if not sent_at:
            continue
        if (story.subject and item.get("subject") == story.subject
                and now - sent_at < timedelta(hours=48)):
            return False
        if nairobi_day(sent_at) == today:
            if item.get("category") in {"awards", "ranking"}:
                awards_today += 1
            if item.get("small_launch"):
                small_today += 1
    if story.category in {"awards", "ranking"} and awards_today >= 1:
        return False
    if story.small_launch and small_today >= 2:
        return False
    return True


def record_sent(state, story, now):
    if story.sid not in state.setdefault("seen", []):
        state["seen"].append(story.sid)
    if story.title not in state.setdefault("seen_titles", []):
        state["seen_titles"].append(story.title)
    state.setdefault("sent_history", []).append({
        "title": story.title, "url": story.url, "subject": story.subject,
        "category": story.category, "score": story.score,
        "small_launch": story.small_launch, "sent_at": now.isoformat(),
    })
    state["digest_queue"] = [
        x for x in state.get("digest_queue", [])
        if x.get("title") != story.title and x.get("url") != story.url
    ]
    state["watchlist"] = [
        x for x in state.get("watchlist", [])
        if x.get("title") != story.title and x.get("url") != story.url
    ]


def queue_story(state, story, now, posted):
    if is_posted(story, posted):
        return
    for item in state.setdefault("digest_queue", []):
        if item.get("url") == story.url or item.get("title") == story.title:
            return
        dummy = Story(title=item.get("title", ""), url=item.get("url", ""),
                      summary="", source="", subject=story.subject)
        if same_story(story, dummy):
            return
    entry = story.to_dict()
    entry["queued_at"] = now.isoformat()
    state["digest_queue"].append(entry)


def quiet_hours(now):
    hour = now.astimezone(NAIROBI).hour
    return hour >= 23 or hour < 7


def due_digest_slot(now):
    """Digest at 08:07 and 19:07 Nairobi. A delayed run still counts for 2h."""
    local = now.astimezone(NAIROBI)
    slots = []
    for hour in (8, 19):
        slot = local.replace(hour=hour, minute=7, second=0, microsecond=0)
        if slot <= local:
            slots.append(slot)
    if not slots:
        return None
    slot = max(slots)
    if local - slot > timedelta(hours=2):
        return None
    return slot


def igdb_upcoming():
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
        now_ts = int(datetime.now(timezone.utc).timestamp())
        week = now_ts + 7 * 24 * 3600
        query = (f"fields date,game.name,game.hypes,platform.name; "
                 f"where date >= {now_ts} & date < {week} & game.hypes > 3; "
                 f"sort date asc; limit 50;")
        req = urllib.request.Request(
            "https://api.igdb.com/v4/release_dates", data=query.encode(),
            headers={"Client-ID": client_id, "Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            rows = json.loads(resp.read().decode())
        lines, seen = [], set()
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


def maybe_send_digests(state, webhook, dry_run, force_test, now, posted, selected_today):
    if force_test:
        return
    slot = due_digest_slot(now)
    if not slot:
        return
    slot_id = slot.strftime("%Y-%m-%d-%H")
    morning = slot.hour == 8
    score_due = state.get("last_score_digest") != slot_id
    watch_due = morning and state.get("last_watchlist_digest") != slot_id
    if not score_due and not watch_due:
        return

    digest_stories = []
    if score_due:
        queued = [Story.from_dict(x) for x in state.get("digest_queue", [])]
        queued = [s for s in queued if not is_posted(s, posted)
                  and s.sid not in set(state.get("seen", []))]
        queued.sort(key=lambda s: s.score, reverse=True)
        for story in queued:
            if len(digest_stories) >= 5:
                break
            if can_send(story, state, now, selected_today + digest_stories):
                digest_stories.append(story)

    watch_lines = []
    if watch_due:
        watch = [x for x in state.get("watchlist", [])
                 if (parse_date(x.get("date_iso", "")) or now) > now]
        watch.sort(key=lambda x: x.get("date_iso", ""))
        for item in watch[:8]:
            date = parse_date(item.get("date_iso", ""))
            date_text = date.strftime("%d %b %Y") if date else "date in source"
            label = CATEGORY_LABELS.get(item.get("category", ""), "NEWS")
            watch_lines.append(
                f"• **{date_text} | {label}** {item.get('title', '')} ({item.get('source', '')})")
        igdb_lines = igdb_upcoming()
        if igdb_lines:
            watch_lines = ["**Launching in the next 7 days:**"] + igdb_lines + watch_lines

    if digest_stories or watch_lines:
        title = "🟡 **WLG DIGEST | top stories since last digest**" if digest_stories else "📅 **WLG WATCHLIST**"
        messages = [title]
        for story in digest_stories:
            messages.extend(story_messages(story, now))
        if watch_lines:
            messages.extend(split_message(
                "📅 **WLG WATCHLIST | real future dates only**\n" + "\n".join(watch_lines)))
        send_discord(messages, webhook, dry_run)
        if not dry_run:
            for story in digest_stories:
                record_sent(state, story, now)
    if not dry_run:
        if score_due:
            state["last_score_digest"] = slot_id
        if watch_due:
            state["last_watchlist_digest"] = slot_id
            state["last_digest"] = slot.strftime("%Y-%m-%d")


def sample_story(now):
    return Story(
        title="Kai Cenat calls out xQc live after stream drama explodes",
        url="https://www.dexerto.com/",
        summary="Kai Cenat called out xQc during a livestream and chat picked sides immediately.",
        source="Dexerto", published=now, score=92,
        category="streamer_drama", subject="Kai Cenat",
        subject_from_title=True,
        reasons=["drama", "people will pick sides", "fresh"],
        risk="REPORTED", tier="TIER 1",
    )


def self_test():
    now = datetime(2027, 1, 2, 6, 0, tzinfo=timezone.utc)
    cases = [
        Story("Sony Sues US Government Over Tariff Refunds",
              "https://example.com/sony",
              "Sony wants its refund and sued the government in an attempt to speed up the process.",
              "Push Square", now - timedelta(hours=2)),
        Story("PlayStation Plus Monthly Games for January Include Standalone Ghost of Yotei Legends",
              "https://example.com/psplus",
              "Sony has revealed the free games. The post appeared first on Insider Gaming.",
              "Insider Gaming", now - timedelta(hours=2)),
        Story("Digimon World: Reloaded is Available Now",
              "https://example.com/digimon",
              "A full-blown HD remaster of the original PlayStation 1 game is available for fans to play right now.",
              "GameRant", now - timedelta(hours=2)),
        Story("Resident Evil Requiem is still a winner of 2026 in my eyes",
              "https://example.com/re",
              "I made my peace with the fact that Resident Evil Requiem went away with nothing at The Game Awards.",
              "GamesRadar", now - timedelta(hours=2)),
        Story("HellHeart Breaker coming to Nintendo Switch",
              "https://example.com/hellheart",
              "A dungeon-crawler roguelite announced for Nintendo Switch.",
              "Nintendo Everything", now - timedelta(hours=2)),
        Story("Skyblivion release date finally revealed",
              "https://example.com/skyblivion",
              "The team revealed a March 20, 2027 release date after years of development.",
              "Insider Gaming", now - timedelta(hours=2)),
    ]
    meta = {"Push Square": (8, "launch", "TIER 2"),
            "Insider Gaming": (12, "big_news", "TIER 1"),
            "GameRant": (6, "streamer_drama", "RUMOUR WATCH"),
            "GamesRadar": (8, "awards", "TIER 2"),
            "Nintendo Everything": (8, "launch", "TIER 2")}
    scored = []
    for story in cases:
        weight, bias, tier = meta[story.source]
        score_story(story, weight, bias, tier, now)
        scored.append(story)
        print(f"[self-test] {story.score:3d} {story.category:16s} "
              f"subject={story.subject or '-':18s} trust={story.risk} | {story.title}")
    assert scored[0].subject == "Sony" and scored[0].category == "industry"
    assert scored[1].risk == "REPORTED" and scored[1].category == "free_game"
    assert scored[2].subject != "Kick"
    assert scored[3].score < INSTANT_SCORE
    assert scored[4].small_launch and scored[4].score < INSTANT_SCORE
    assert extract_future_date(scored[5], now).strftime("%Y-%m-%d") == "2027-03-20"
    assert is_posted(scored[1], ["PlayStation Plus Monthly Games for January"])
    print("[self-test] all checks passed")
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force-test", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        return self_test()

    dry_run = args.dry_run or env_bool("DRY_RUN", "INPUT_DRY_RUN", "TEST_MODE")
    force_test = args.force_test or env_bool("FORCE_TEST", "INPUT_FORCE_TEST", "SEND_TEST")
    webhook = (os.getenv("DISCORD_WEBHOOK_POSTERS") or os.getenv("DISCORD_WEBHOOK_URL")
               or os.getenv("DISCORD_WEBHOOK") or "").strip()
    now = datetime.now(timezone.utc)
    print(f"WLG Scout v5 NEWS ONLY | dry_run={dry_run} force_test={force_test} "
          f"instant={INSTANT_SCORE} digest={DIGEST_MIN_SCORE} sources={len(SOURCES)} "
          f"nairobi={now.astimezone(NAIROBI).strftime('%H:%M')} quiet={quiet_hours(now)}")
    if not webhook and not dry_run:
        print("ERROR: DISCORD_WEBHOOK_POSTERS secret is missing.")
        return 2

    state = load_state()
    posted = load_posted()
    seen_ids = set(state.get("seen", []))
    seen_titles = list(state.get("seen_titles", []))
    source_meta = {name: (weight, bias, tier) for name, _url, weight, bias, tier in SOURCES}
    source_meta["Epic Games"] = (13, "free_game", "OFFICIAL")

    raw = fetch_sources() + fetch_epic_free_games()
    scored = []
    for story in raw:
        weight, bias, tier = source_meta.get(story.source, (8, "big_news", "TIER 2"))
        score_story(story, weight, bias, tier, now)
        if story.score <= 0:
            continue
        if not force_test and (story.sid in seen_ids or is_posted(story, posted)):
            continue
        scored.append(story)

    candidates = cluster_and_verify(scored)
    if not force_test:
        candidates = [
            s for s in candidates
            if not is_posted(s, posted) and not any(
                same_story(s, Story(title=t, url="", summary="", source="",
                                    subject=s.subject))
                for t in seen_titles[-200:])
        ]
    candidates.sort(key=lambda s: (s.score, s.published or datetime.min.replace(tzinfo=timezone.utc)), reverse=True)
    print(f"[scout] {len(raw)} raw, {len(candidates)} stories after dedupe and rumour gate")
    for story in candidates[:12]:
        print(f"  {story.score:3d} [{story.category}] [{story.source}] {story.title}")

    if force_test:
        chosen = [candidates[0]] if candidates else [sample_story(now)]
        print("[scout] force test: sending best current news card")
        for story in chosen:
            send_discord(story_messages(story, now), webhook, dry_run)
        return 0

    chosen = []
    queued_titles = set()
    for story in candidates:
        if story.score >= INSTANT_SCORE and len(chosen) < MAX_PER_RUN:
            if quiet_hours(now) and story.score < 90:
                queue_story(state, story, now, posted)
                queued_titles.add(story.title)
                print(f"[scout] quiet hours, queued: {story.title}")
            elif can_send(story, state, now, chosen):
                chosen.append(story)
            else:
                queue_story(state, story, now, posted)
                queued_titles.add(story.title)
                print(f"[scout] cooldown, queued: {story.title}")
        elif story.score >= DIGEST_MIN_SCORE:
            queue_story(state, story, now, posted)
            queued_titles.add(story.title)

    # Watchlist: real future dates only, never stories already sent or queued.
    chosen_titles = {s.title for s in chosen}
    for story in candidates:
        if story.category not in {"launch", "new_game", "awards", "competition",
                                  "ranking", "delay"}:
            continue
        if story.score < 58 or story.title in chosen_titles or story.title in queued_titles:
            continue
        future = extract_future_date(story, now)
        if not future:
            continue
        if any(x.get("title") == story.title or x.get("url") == story.url
               for x in state.get("watchlist", [])):
            continue
        state.setdefault("watchlist", []).append({
            "title": story.title, "url": story.url, "source": story.source,
            "category": story.category, "date_iso": future.isoformat(),
            "date_text": future.strftime("%d %B %Y"),
            "found_at": now.isoformat(),
        })

    if not chosen:
        print("[scout] no instant card this run. Digest queue holds the rest.")
    for story in chosen:
        send_discord(story_messages(story, now), webhook, dry_run)
        if not dry_run:
            record_sent(state, story, now)
        print(f"[scout] sent news card: {story.title}")

    maybe_send_digests(state, webhook, dry_run, force_test, now, posted, chosen)
    if not dry_run:
        save_state(state, now)
    return 0


if __name__ == "__main__":
    sys.exit(main())
