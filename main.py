#!/usr/bin/env python3
"""
WLG Scout v2.1
- Hunts interesting gaming / streamer stories from RSS sources.
- Scores them and bins boring stuff.
- Sends Discord story cards with caption + Gemini prompt + Ideogram prompt.
- Does NOT make posters. The human makes the poster.
- Rotates poster designs, always stating the design, logo zone and colours.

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
USER_AGENT = "WLG-Scout/2.1 (+https://github.com/ombunadenzil-gif/wlg-bot)"
MAX_PER_RUN = int(os.getenv("WLG_MAX_PER_RUN", "3"))
MIN_SCORE = int(os.getenv("WLG_MIN_SCORE", "70"))
LOOKBACK_HOURS = float(os.getenv("WLG_LOOKBACK_HOURS", "18"))

# name, feed url, source weight, bias category
SOURCES = [
    ("Insider Gaming", "https://insider-gaming.com/feed/", 12, "big_news"),
    ("Dexerto", "https://www.dexerto.com/feed/", 11, "streamer_drama"),
    ("Dot Esports", "https://dotesports.com/feed/", 10, "esports"),
    ("VGC", "https://www.videogameschronicle.com/feed/", 11, "big_news"),
    ("Eurogamer", "https://www.eurogamer.net/feed", 9, "big_news"),
    ("Polygon", "https://www.polygon.com/rss/index.xml", 8, "big_news"),
    ("Kotaku", "https://kotaku.com/rss", 8, "big_news"),
    ("PC Gamer", "https://www.pcgamer.com/feeds.xml", 9, "big_news"),
    ("GameSpot", "https://www.gamespot.com/feeds/mashup/", 8, "big_news"),
    ("IGN", "https://feeds.ign.com/ign/all", 8, "big_news"),
    ("Gematsu", "https://www.gematsu.com/feed", 10, "launch"),
    ("Push Square", "https://www.pushsquare.com/feeds/latest", 8, "launch"),
    ("Nintendo Life", "https://www.nintendolife.com/feeds/latest", 8, "launch"),
    ("Pure Xbox", "https://www.purexbox.com/feeds/latest", 8, "launch"),
    ("Charlie INTEL", "https://www.charlieintel.com/feed/", 10, "big_news"),
    ("Esports Insider", "https://esportsinsider.com/feed", 8, "esports"),
    ("Xbox Wire", "https://news.xbox.com/en-us/feed/", 9, "launch"),
    ("PlayStation Blog", "https://blog.playstation.com/feed/", 9, "launch"),
]

KNOWN_SUBJECTS = [
    "GTA 6", "GTA VI", "Grand Theft Auto", "Fortnite", "Call of Duty", "Warzone",
    "Black Ops", "Minecraft", "Roblox", "Valorant", "Apex Legends", "EA FC",
    "FIFA", "PlayStation", "PS5", "Xbox", "Nintendo Switch 2", "Switch 2",
    "Pokemon", "Pokémon", "Mario", "Zelda", "Elden Ring", "Marvel Rivals",
    "Counter-Strike", "CS2", "League of Legends", "Rocket League", "Overwatch",
    "Destiny", "Halo", "God of War", "Spider-Man", "The Witcher", "Cyberpunk",
    "Red Dead", "Assassin's Creed", "Resident Evil", "Final Fantasy",
    "Kai Cenat", "IShowSpeed", "Speed", "xQc", "Adin Ross", "CaseOh", "Jynxzi",
    "Ninja", "Pokimane", "Valkyrae", "MrBeast", "Dr Disrespect", "Asmongold",
    "Shroud", "Tfue", "FaZe", "Twitch", "Kick", "Steam", "Epic Games",
]

BORING_PATTERNS = [
    r"\bhow to\b", r"\bguide\b", r"\bwalkthrough\b", r"\bbest settings\b",
    r"\btier list\b", r"\breview\b", r"\bwordle\b", r"\bconnections\b",
    r"\bcrossword\b", r"\bquiz\b", r"\brecipe\b", r"\bhoroscope\b",
    r"\bdeals?\b.*\b\d+%\s*off\b", r"\bsale\b.*\b\d+%\s*off\b",
    r"\bwhere to (find|buy)\b", r"\ball locations\b", r"\bexplained\b$",
]

TRIGGERS = [
    (r"\bbanned\b|\bban\b", 20, "ban drama"),
    (r"\bcheat(?:ing|er|ers|s|ed)?\b|\bhack(?:ing|er|ers|s|ed)?\b|\baimbot\b|\bwallhack", 20, "cheating angle"),
    (r"\bcaught\b", 14, "caught angle"),
    (r"\bcalls? out\b|\bcalled out\b|\bfires? back\b|\bresponds?\b|\bclaps? back\b", 18, "people will pick sides"),
    (r"\bdrama\b|\bbeef\b|\b feud\b|\baccused\b|\balleg", 18, "drama"),
    (r"\bleak", 19, "leak"),
    (r"\bdelay", 18, "delay anger"),
    (r"\bcancel", 18, "cancellation shock"),
    (r"\bshut(s|ting)? down\b|\bclosing\b|\bclosed\b", 18, "shutdown shock"),
    (r"\bfree\b", 19, "free game saves and shares"),
    (r"\bout now\b|\blaunch(es|ed)?\b|\brelease date\b|\bcoming (to|on)\b", 17, "launch date"),
    (r"\bbreaks? record\b|\brecord\b.*\b(million|players|viewers)\b|\bmillion (copies|players|viewers)\b", 18, "big number"),
    (r"\blawsuit\b|\bsues?\b|\bcourt\b", 17, "legal drama"),
    (r"\bquit\b|\bleaves?\b|\bfired\b|\bresign", 15, "shock exit"),
    (r"\bannounc", 12, "announcement"),
    (r"\bupdate\b|\bseason\b|\bpatch\b", 8, "update"),
    (r"\bwins?\b|\bchampion\b|\btrophy\b|\bprize\b", 12, "winner story"),
    (r"\brumou?r\b|\breportedly\b|\breport claims\b", 13, "rumour debate"),
]

DESIGNS = {
    "D01": ("BREAKING SPLIT", "subject large on the {side}, huge headline across the bottom third, dark fade behind the text"),
    "D02": ("REAL PHOTO", "candid real photo filling the frame, minimal text, small headline bottom {side}, lots of natural negative space"),
    "D03": ("VERSUS FACE-OFF", "two people split diagonally facing each other, bold VS in the centre, headline across the bottom"),
    "D04": ("QUOTE CARD", "close-up face on the {side}, big quote style headline in the centre, blurred dark background"),
    "D05": ("MAGAZINE COVER", "hero subject in the centre, headline at the top like a magazine cover, small fact lines down one side"),
    "D06": ("LAUNCH COUNTDOWN", "game world scene wide shot, big glowing date circle on the {side}, headline across the bottom"),
    "D07": ("RANKING LIST", "podium and trophy scene, numbered list panel on the {side}, headline at the top"),
    "D08": ("BANNED STAMP", "mugshot style portrait against a dark wall, huge diagonal stamp across the middle, headline at the bottom"),
    "D09": ("COLLAGE CHAOS", "three stacked moment panels, headline on a bold banner across the centre"),
    "D10": ("RUMOUR MAP", "dark mystery board and map background with pinned clues and string, subject on the {side}, headline at the bottom"),
}

DESIGN_POOLS = {
    "streamer_drama": ["D03", "D04", "D08", "D09", "D02", "D01"],
    "launch": ["D06", "D05", "D02", "D01", "D09"],
    "delay": ["D01", "D10", "D02", "D05"],
    "leak_rumour": ["D10", "D01", "D09", "D02"],
    "free_game": ["D01", "D05", "D09", "D02"],
    "esports": ["D07", "D03", "D01", "D05"],
    "ranking": ["D07", "D09", "D05"],
    "update": ["D01", "D09", "D02", "D05"],
    "big_news": ["D01", "D02", "D05", "D09", "D04"],
}

ACTION_PHRASES = [
    "STILL AT LARGE", "NOBODY CAN CATCH HIM", "AT LARGE", "STILL ANONYMOUS",
    "CALLS OUT", "CALLED OUT", "FIRES BACK", "BANNED", "CAUGHT", "DELAYED",
    "CANCELLED", "CANCELED", "OUT NOW", "FOR FREE", "FREE", "LEAKED", "LEAK",
    "RESPONDS", "BREAKS RECORD", "SHUT DOWN", "RELEASE DATE", "ANNOUNCED",
    "WINS", "QUIT", "FIRED", "LAUNCHES", "COMING BACK", "ANONYMOUS",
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
    risk: str = "CHECK SOURCE"

    @property
    def sid(self):
        raw = (self.url or self.title).strip().lower()
        return hashlib.sha1(raw.encode("utf-8", "ignore")).hexdigest()[:20]

    @property
    def title_key(self):
        words = re.findall(r"[a-z0-9]+", self.title.lower())
        stop = {"the", "a", "an", "to", "of", "for", "in", "on", "and", "is", "are", "with", "after", "new"}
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
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/xml, text/xml, application/json, */*"})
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
            stories.append(Story(title=title, url=url, summary=summary[:900], source=source_name, published=parse_date(date_raw)))
    return stories


def fetch_sources():
    all_stories = []
    for name, url, _weight, _bias in SOURCES:
        try:
            data = http_get(url)
            found = parse_feed(data, name)
            print(f"[source] {name}: {len(found)} stories")
            all_stories.extend(found[:40])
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
                    end_raw = offer.get("endDate", "")
                    end = parse_date(end_raw)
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
                        source="Epic Games",
                        published=now,
                    ))
    except Exception as exc:
        print(f"[source] Epic free games: skipped ({exc})")
    return stories


def find_subject(text):
    lower = text.lower()
    for subject in KNOWN_SUBJECTS:
        if subject.lower() in lower:
            return subject
    return ""


def categorise(story, bias):
    text = f"{story.title} {story.summary}".lower()
    title = story.title.lower()
    streamer_words = ["streamer", "twitch", "kick streamer", "youtuber", "content creator"]
    drama_words = ["drama", "beef", "calls out", "called out", "banned", "accused", "responds", "fires back", "claps back", "feud"]
    if (any(w in text for w in streamer_words) or story.subject in KNOWN_SUBJECTS[38:]) and any(w in text for w in drama_words):
        return "streamer_drama"
    if "free" in title and any(w in text for w in ["epic", "steam", "gog", "prime gaming", "claim"]):
        return "free_game"
    if re.search(r"\bdelay", title):
        return "delay"
    if re.search(r"\bleak|rumou?r|reportedly\b", title):
        return "leak_rumour"
    if re.search(r"\bout now\b|\blaunch|\brelease date\b|\bcoming (to|on)\b|\bavailable now\b", title):
        return "launch"
    if re.search(r"\btop \d+\b|\branked\b|\bnominees\b|\bleaderboard\b", title):
        return "ranking"
    if bias == "esports" or re.search(r"\bchampion\b|\btournament\b|\bgrand final\b|\bprize pool\b", text):
        return "esports"
    if re.search(r"\bupdate\b|\bseason \d+\b|\bpatch\b", title):
        return "update"
    if bias == "streamer_drama" and any(w in text for w in streamer_words):
        return "streamer_drama"
    return "big_news"


def score_story(story, source_weight, bias, now):
    title_lower = story.title.lower()
    text = f"{story.title} {story.summary}"
    text_lower = text.lower()

    for pattern in BORING_PATTERNS:
        if re.search(pattern, title_lower):
            # A free game deal is not boring. Everything else in the bin stays binned.
            if not ("free" in title_lower and "deal" in pattern):
                story.score = 0
                story.reasons = ["boring filter"]
                return story

    # Entertainment filter for broad feeds: movies/TV only pass with a big game subject.
    story.subject = find_subject(text)
    if re.search(r"\b(movie|film|tv show|series|episode|trailer for the film)\b", title_lower) and not story.subject:
        story.score = 0
        story.reasons = ["not gaming enough"]
        return story

    age_hours = max(0.0, (now - story.published).total_seconds() / 3600)
    if age_hours > LOOKBACK_HOURS:
        story.score = 0
        story.reasons = ["too old"]
        return story

    score = 28 + source_weight
    reasons = []
    if age_hours < 1:
        score += 18; reasons.append("fresh")
    elif age_hours < 3:
        score += 14; reasons.append("fresh")
    elif age_hours < 6:
        score += 10
    elif age_hours < 12:
        score += 6
    else:
        score += 2

    if story.subject:
        score += 15
        reasons.append(f"{story.subject} pulls comments")

    trigger_points = 0
    for pattern, points, reason in TRIGGERS:
        if re.search(pattern, text_lower):
            trigger_points += points
            # Only explain the score with angles visible in the headline itself.
            # Summary-only matches caused nonsense like "cheating angle" on a leak story.
            if re.search(pattern, title_lower) and reason not in reasons:
                reasons.append(reason)
    score += min(trigger_points, 34)

    story.category = categorise(story, bias)
    if story.category in {"streamer_drama", "free_game", "launch", "delay", "leak_rumour"}:
        score += 8
    if bias == story.category:
        score += 4

    if re.search(r"\brumou?r|reportedly|alleg|accused|claims?\b", text_lower):
        story.risk = "RUMOUR / ALLEGED - word it carefully"
    elif story.source in {"Xbox Wire", "PlayStation Blog", "Epic Games"} or re.search(r"\bout now\b|\bofficially\b|\bconfirmed\b", text_lower):
        story.risk = "CONFIRMED"
    else:
        story.risk = "REPORTED - check source link"

    story.score = min(score, 100)
    story.reasons = reasons[:4]
    return story


def similar_title(a, b):
    aw = set(a.split()); bw = set(b.split())
    if not aw or not bw:
        return False
    return len(aw & bw) / max(1, min(len(aw), len(bw))) >= 0.78


def load_state():
    if STATE_PATH.exists():
        try:
            data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return {"seen": data, "seen_titles": [], "last_design": "", "last_digest": "", "launches": []}
            data.setdefault("seen", [])
            data.setdefault("seen_titles", [])
            data.setdefault("last_design", "")
            data.setdefault("last_digest", "")
            data.setdefault("launches", [])
            return data
        except Exception:
            pass
    return {"seen": [], "seen_titles": [], "last_design": "", "last_digest": "", "launches": []}


def save_state(state):
    state["seen"] = state.get("seen", [])[-900:]
    state["seen_titles"] = state.get("seen_titles", [])[-500:]
    cutoff = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
    state["launches"] = [x for x in state.get("launches", []) if x.get("found_at", "") >= cutoff][-80:]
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
    return "date in source"


def _is_initials(word):
    return bool(re.fullmatch(r"(?:[A-Za-z]\.){1,4}", word.strip(",;:!?\"'()[]")))


def _looks_like_name_word(word):
    clean = word.strip(",;:!?\"'()[]")
    return bool(clean) and (clean[0].isupper() or _is_initials(clean))


def _extend_for_full_name(words, cut):
    """Never end a headline halfway through a person's name.

    This is the D.B. Cooper fix: if the cut lands after initials or after the
    first part of a capitalised name, keep going until the name is complete.
    """
    while 0 < cut < len(words):
        previous = words[cut - 1]
        following = words[cut]
        if _is_initials(previous) and _looks_like_name_word(following):
            cut += 1
            continue
        if (
            _looks_like_name_word(previous)
            and _looks_like_name_word(following)
            and following.lower().strip(".,:;!?") not in {"after", "before", "with", "and", "the", "a", "an"}
            and previous.lower().strip(".,:;!?") not in {"the", "a", "an", "does", "is", "are"}
        ):
            cut += 1
            continue
        break
    return cut


def make_headline(story):
    title = re.sub(r"\s*[-|]\s*(IGN|Eurogamer|Polygon|Kotaku|GameSpot|PC Gamer|Dexerto|VGC).*$", "", story.title, flags=re.I)
    title = re.sub(r"\breportedly\b", "", title, flags=re.I)
    title = re.sub(r"\s+", " ", title).strip(" .:-")
    text_lower = f"{story.title} {story.summary}".lower()

    # Trending-page rewrite for the exact pattern we just tested. The article
    # title is clever, but GTA 6 + LEAKER + AT LARGE is what stops the scroll.
    if story.subject and "leak" in text_lower and "at large" in text_lower:
        return f"{story.subject.upper()} LEAKER STILL AT LARGE"
    if story.subject and "leak" in text_lower and "anonymous" in text_lower:
        return f"{story.subject.upper()} LEAKER STILL ANONYMOUS"

    # Keep a complete opening question or exclamation. Never slice it by word count.
    clause = re.match(r"^(.{12,110}?[?!])(?:\s+|$)", title)
    if clause and 4 <= len(clause.group(1).split()) <= 11:
        return clause.group(1).upper()

    # Prefer a complete first clause over an arbitrary word-count chop.
    clause_parts = re.split(r"\s+(?:[-–—]|;)\s+|,\s+(?=(?:after|before|with|as|while|but)\b)", title, flags=re.I)
    if len(clause_parts) > 1 and 5 <= len(clause_parts[0].split()) <= 10:
        title = clause_parts[0].strip(" .:-")

    words = title.split()
    if len(words) > 8:
        upper_words = [w.upper().strip(".,:;!?") for w in words]
        cut = 8
        for phrase in ACTION_PHRASES:
            phrase_words = phrase.split()
            found = None
            for i in range(len(upper_words) - len(phrase_words) + 1):
                if upper_words[i:i + len(phrase_words)] == phrase_words:
                    found = i + len(phrase_words) + 2
                    break
            if found is not None:
                cut = found
                break
        cut = max(4, min(cut, 8))
        cut = _extend_for_full_name(words, cut)
        words = words[:cut]
        while words and words[-1].lower().strip(".,:;!?") in {"after", "before", "with", "and", "to", "the", "a", "an", "of", "for", "in", "on", "as", "while"}:
            words.pop()
        title = " ".join(words)
    return title.upper()


def headline_lines(headline):
    words = headline.split()
    if len(words) <= 4:
        return [headline]
    # Keep known action phrases together on the second line where possible.
    for phrase in ACTION_PHRASES:
        if headline.endswith(phrase) and len(headline) > len(phrase) + 3:
            return [headline[:-(len(phrase))].strip(), phrase]
    split_at = (len(words) + 1) // 2
    return [" ".join(words[:split_at]), " ".join(words[split_at:])]


def colour_instruction(headline, subject):
    """Always return one purple phrase and one neon-green phrase.

    The old version could return only "all other headline words in white",
    which is why the tested poster came out all white.
    """
    clean_headline = headline.strip()
    words = [w.strip(",;:!?\"'()[]") for w in clean_headline.split()]
    stop_words = {"THE", "A", "AN", "IS", "ARE", "DOES", "DID", "WILL", "HAS", "HAVE", "ITS", "IT", "TO", "OF", "FOR", "IN", "ON", "AND", "OR", "WITH", "AFTER", "BEFORE"}
    meaningful = [w for w in words if w and w not in stop_words]

    purple = ""
    if subject and subject.upper() in clean_headline:
        purple = subject.upper()
    elif meaningful:
        purple = meaningful[0]
        # Colour a full initials-plus-surname name together, e.g. D.B. COOPER.
        start = words.index(purple) if purple in words else -1
        if start >= 0 and _is_initials(purple) and start + 1 < len(words):
            purple = f"{purple} {words[start + 1]}"

    green = ""
    for phrase in ACTION_PHRASES:
        if phrase in clean_headline and phrase != purple and phrase not in purple:
            green = phrase
            break
    if not green and meaningful:
        candidates = [w for w in meaningful if w not in purple.split()]
        if candidates:
            if len(words) >= 7 and len(candidates) >= 2:
                green = " ".join(candidates[-2:])
            else:
                green = candidates[-1]

    parts = []
    if purple:
        parts.append(f'"{purple}" in purple')
    if green and green != purple:
        parts.append(f'"{green}" in neon green')
    parts.append("all other headline words in white")
    return ", ".join(parts)


def pick_design(story, state):
    pool = list(DESIGN_POOLS.get(story.category, DESIGN_POOLS["big_news"]))
    title_lower = story.title.lower()
    if "ban" not in title_lower and "D08" in pool:
        pool.remove("D08")  # Banned Stamp only for actual bans
    if story.category not in {"leak_rumour", "delay"} and "D10" in pool:
        pool.remove("D10")  # Rumour Map only for rumours, leaks and delays
    seed = int(hashlib.sha1(story.sid.encode()).hexdigest()[:6], 16)
    ordered = pool[seed % len(pool):] + pool[:seed % len(pool)]
    for code in ordered:
        if code != state.get("last_design"):
            return code
    return ordered[0]


def scene_prompt(story, design_code=""):
    subject = story.subject or "the main game or streamer from the story"
    if story.category == "leak_rumour":
        leak_scenes = {
            "D01": f"hooded anonymous leaker silhouette beside a glowing phone showing a blurred {subject} map, face hidden in shadow",
            "D02": f"candid photo of a young gamer staring at a phone with blurred {subject} leak screenshots, shocked expression, real room light",
            "D09": f"three stacked moments: a blurred {subject} map, an anonymous hooded figure, and phone notifications exploding with leak alerts",
            "D10": f"mystery clues about {subject} pinned on a dark board, blurred documents, question mark glow, nothing readable",
        }
        return leak_scenes.get(design_code, leak_scenes["D10"])
    scenes = {
        "streamer_drama": f"{subject} at a streaming setup reacting live, headset on, chat energy in the room, use an uploaded reference photo of the real person if available and do not invent a fake face",
        "launch": f"the world of {subject} on launch day, hero character or key scene, dramatic light, players rushing in",
        "delay": f"{subject} game world under dark clouds, a big calendar page tearing away, disappointed mood",
        "free_game": f"the world of {subject} bursting out of a glowing game case, coins and light flying, celebration mood",
        "esports": f"esports arena moment for {subject}, trophy light, crowd blurred behind, confetti in purple and green",
        "ranking": f"trophy podium for {subject}, gold light in the centre, purple and green spotlights",
        "update": f"{subject} gameplay world changing, new map energy, characters looking shocked at the change",
        "big_news": f"the key scene from the {subject} story, dramatic gaming news moment, real photo energy",
    }
    return scenes.get(story.category, scenes["big_news"])


def build_prompts(story, design_code, headline):
    design_name, layout_template = DESIGNS[design_code]
    seed = int(hashlib.sha1((story.sid + design_code).encode()).hexdigest()[:6], 16)
    side = "left" if seed % 2 == 0 else "right"
    glow = "purple glow on the left, green glow on the right" if seed % 3 else "green glow on the left, purple glow on the right"
    camera = ["close-up camera", "wide cinematic camera", "low angle camera", "over-the-shoulder camera"][seed % 4]
    layout = layout_template.format(side=side)
    badge = {
        "streamer_drama": "DRAMA", "launch": "OUT NOW", "delay": "DELAYED",
        "leak_rumour": "RUMOUR", "free_game": "FREE", "esports": "ESPORTS",
        "ranking": "TOP LIST", "update": "UPDATE", "big_news": "BREAKING",
    }.get(story.category, "BREAKING")
    if story.category == "leak_rumour" and "leak" in story.title.lower():
        badge = "LEAK"
    colours = colour_instruction(headline, story.subject)
    scene = scene_prompt(story, design_code)
    lines = headline_lines(headline)
    line_instruction = (
        f"arranged as line 1 \"{lines[0]}\" and line 2 \"{lines[1]}\""
        if len(lines) == 2 else "on one line"
    )

    gemini = (
        f"Create a 4:5 vertical image. Design {design_code} {design_name}: {layout}. "
        f"Scene: {scene}. {camera}, candid real photo style, natural skin, slight grain, "
        f"no beauty filter, no cartoon look. Dark background, {glow}. "
        f"Leave clean empty space in the top left corner for a circular logo, do not draw any logo. "
        f"Leave the bottom third darker and emptier for headline text. No text, no words, no watermark."
    )
    ideogram = (
        f"Create a 4:5 vertical gaming news poster. Design {design_code} {design_name}: {layout}. "
        f"Scene: {scene}. {camera}, realistic photo style, natural skin, slight grain. "
        f"Dark background, {glow}. Leave clean empty space in the top left corner for a circular logo, "
        f"do not draw any logo. Small badge top right with exact text \"{badge}\". "
        f"Headline at the bottom, huge bold italic uppercase, exact text \"{headline}\", {line_instruction}, with {colours}. "
        f"Colour only those exact headline words, do not colour any other headline words. "
        f"Small footer bottom left exact text \"@wholelottagaminghq\", bottom right exact text \"Source: {story.source}\". "
        f"No extra words, no watermark, no fake logo."
    )
    return design_name, gemini, ideogram


def build_caption(story, headline):
    seed = int(hashlib.sha1(story.sid.encode()).hexdigest()[:4], 16)
    hooks = {
        "streamer_drama": ["👀 CHAT, WHAT IS GOING ON HERE??", "😭 HE REALLY SAID THAT LIVE??", "👀 DRAMA JUST DROPPED"],
        "launch": ["🔥 IT IS FINALLY HERE", "🚨 LAUNCH DAY IS HERE", "🔥 DAY ONE GANG, WHERE YOU AT?"],
        "delay": ["😔 BAD NEWS CHAT", "🚨 DELAYED AGAIN??", "😭 WE WAITED FOR THIS?"],
        "leak_rumour": ["🚨 LEAK JUST DROPPED", "👀 IF THIS IS REAL...", "😭 CHAT, LOOK AT THIS LEAK"],
        "free_game": ["🚨 FREE GAME ALERT", "🔥 FREE IS FREE CHAT", "😭 TAG YOUR BROKE FRIEND"],
        "esports": ["🏆 HISTORY JUST HAPPENED", "🔥 WHAT A FINAL", "🏆 CHAMPIONS ENERGY"],
        "ranking": ["🏆 SETTLE THIS CHAT", "👀 WHO GOT ROBBED FROM THIS LIST?", "🔥 TOP LIST JUST DROPPED"],
        "update": ["🚨 THE GAME JUST CHANGED", "👀 UPDATE JUST DROPPED", "🔥 DID THEY COOK OR RUIN IT?"],
        "big_news": ["🚨 BREAKING", "👀 CHAT, LOOK AT THIS", "🔥 BIG NEWS JUST DROPPED"],
    }
    questions = {
        "streamer_drama": "Who is in the right here? Pick a side, no fence sitting 👇",
        "launch": "Day one or you waiting for reviews? 👀",
        "delay": "Rather wait for a good game or you are tired of delays?",
        "leak_rumour": "W leak or this just ruined the surprise?",
        "free_game": "Tag that one friend who needs this 😭",
        "esports": "Best team right now or just a lucky run?",
        "ranking": "Who is taking it home, and who got robbed?",
        "update": "Did they cook or ruin it?",
        "big_news": "W or L chat? Defend your answer 👇",
    }
    hook = hooks.get(story.category, hooks["big_news"])[seed % 3]
    text_lower = f"{story.title} {story.summary}".lower()
    if story.category == "leak_rumour" and "at large" in text_lower:
        name_match = re.search(r"\b([A-Z][A-Za-z0-9_]{2,})\s+remains anonymous", story.title)
        months_match = re.search(r"\bafter\s+(\d+)\s+months?\b", story.title, re.I)
        subject = story.subject or "Gaming"
        leaker = name_match.group(1) if name_match else "the leaker"
        duration = f" for {months_match.group(1)} months" if months_match else ""
        fact = f"{subject} leaker {leaker} has been dropping brazen leaks{duration} and is STILL anonymous and at large."
        tags = ["#WLG", "#WholeLottaGaming", "#GamingNews"]
        if story.subject:
            tags.append("#" + re.sub(r"[^A-Za-z0-9]", "", story.subject))
        tags.append("#GamingLeaks")
        return (
            f"👀 NOBODY CAN CATCH HIM\n{fact}\n"
            f"Legend for feeding us, or is he ruining {subject} for everyone?\n"
            f"Source: {story.source}\n{' '.join(tags)}"
        )
    fact = story.title.strip()
    if len(fact) > 150:
        first_clause = re.split(r"(?<=[?!])\s+|\s+[-–—]\s+", fact)[0].strip()
        if len(first_clause) >= 35:
            fact = first_clause
    if not fact.endswith((".", "!", "?")):
        fact += "."
    if story.category == "leak_rumour":
        fact = f"Reports say: {fact} Nothing official yet."
    if story.category == "streamer_drama" and story.risk.startswith("RUMOUR"):
        fact = f"According to reports: {fact}"
    tags = ["#WLG", "#WholeLottaGaming", "#GamingNews"]
    if story.subject:
        tags.append("#" + re.sub(r"[^A-Za-z0-9]", "", story.subject))
    if story.category == "streamer_drama":
        tags.append("#StreamerDrama")
    elif story.category == "free_game":
        tags.append("#FreeGame")
    elif story.category == "launch":
        tags.append("#NewGame")
    return f"{hook}\n{fact}\n{questions.get(story.category, questions['big_news'])}\nSource: {story.source}\n{' '.join(tags)}"


def story_messages(story, state):
    headline = make_headline(story)
    design_code = pick_design(story, state)
    design_name, gemini, ideogram = build_prompts(story, design_code, headline)
    caption = build_caption(story, headline)
    why = ", ".join(story.reasons) if story.reasons else "strong story"
    date_line = ""
    if story.category in {"launch", "delay", "free_game"}:
        date_line = f"\n**Date:** {extract_date_text(story)}"
    card = (
        f"🔥 **SCORE {story.score}/100 | {story.category.replace('_', ' ').upper()}**\n"
        f"**Story:** {story.title}\n"
        f"**Why it will pop:** {why}\n"
        f"**Risk:** {story.risk}{date_line}\n"
        f"**Design:** {design_code} {design_name} (stated, rotates every post)\n"
        f"**Headline:** {headline}\n"
        f"**Poster lines:** {' / '.join(headline_lines(headline))}\n"
        f"**Colours:** {colour_instruction(headline, story.subject)}\n"
        f"**Logo:** paste exact WLG logo top left, AI must not draw it\n\n"
        f"**COPY THIS CAPTION:**\n```text\n{caption}\n```\n"
        f"Verify first: <{story.url}>"
    )
    prompts = (
        f"🎨 **{design_code} {design_name} PROMPTS**\n"
        f"**Gemini picture prompt (real photo, no text):**\n```text\n{gemini}\n```\n"
        f"**Ideogram full poster prompt:**\n```text\n{ideogram}\n```"
    )
    return [card[:1950], prompts[:1950]], design_code


def send_discord(messages, webhook, dry_run):
    for message in messages:
        if dry_run:
            print("\n--- DISCORD MESSAGE (dry run) ---\n" + message)
            continue
        payload = json.dumps({"content": message, "flags": 4, "allowed_mentions": {"parse": []}}).encode("utf-8")
        for attempt in range(3):
            req = urllib.request.Request(webhook, data=payload, headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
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
    # 05:07 UTC = 08:07 Nairobi. First run after that sends the daily launch watch.
    if force_test or state.get("last_digest") == today or now.hour < 5:
        return
    launches = state.get("launches", [])[-10:]
    igdb_lines = igdb_upcoming()
    if not launches and not igdb_lines:
        state["last_digest"] = today
        return
    lines = ["📅 **WLG LAUNCH WATCH**"]
    if igdb_lines:
        lines.append("**Launching in the next 7 days:**")
        lines.extend(igdb_lines)
    if launches:
        lines.append("**Launch and date stories the scout found:**")
        for item in launches:
            lines.append(f"• **{item.get('date_text', 'date in source')}** {item.get('title', '')} ({item.get('source', '')})")
    lines.append("Pick the big one, forward it to me and we cook the poster properly.")
    send_discord(["\n".join(lines)[:1950]], webhook, dry_run)
    if not dry_run:
        state["last_digest"] = today


def sample_story():
    return Story(
        title="Kai Cenat calls out xQc live after stream drama explodes",
        url="https://www.dexerto.com/",
        summary="Kai Cenat called out xQc during a livestream and chat picked sides immediately.",
        source="Dexerto",
        published=datetime.now(timezone.utc),
        score=92,
        category="streamer_drama",
        subject="Kai Cenat",
        reasons=["drama", "people will pick sides", "fresh"],
        risk="REPORTED - check source link",
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force-test", action="store_true")
    args = parser.parse_args()

    dry_run = args.dry_run or env_bool("DRY_RUN", "INPUT_DRY_RUN", "TEST_MODE")
    force_test = args.force_test or env_bool("FORCE_TEST", "INPUT_FORCE_TEST", "SEND_TEST")
    webhook = (os.getenv("DISCORD_WEBHOOK_POSTERS") or os.getenv("DISCORD_WEBHOOK_URL")
               or os.getenv("DISCORD_WEBHOOK") or "").strip()

    print(f"WLG Scout v2.1 | dry_run={dry_run} force_test={force_test} min_score={MIN_SCORE}")
    if not webhook and not dry_run:
        print("ERROR: DISCORD_WEBHOOK_POSTERS secret is missing.")
        return 2

    state = load_state()
    seen_ids = set(state.get("seen", []))
    seen_titles = list(state.get("seen_titles", []))
    now = datetime.now(timezone.utc)
    source_meta = {name: (weight, bias) for name, _url, weight, bias in SOURCES}

    raw = fetch_sources() + fetch_epic_free_games()
    candidates = []
    for story in raw:
        weight, bias = source_meta.get(story.source, (10, "big_news"))
        score_story(story, weight, bias, now)
        if story.category in {"launch", "delay"} and story.score >= 55:
            entry = {"title": story.title, "url": story.url, "source": story.source,
                     "date_text": extract_date_text(story), "found_at": now.isoformat()}
            if entry["title"] not in [x.get("title") for x in state.get("launches", [])]:
                state.setdefault("launches", []).append(entry)
        if story.score <= 0:
            continue
        if not force_test and story.sid in seen_ids:
            continue
        if not force_test and any(similar_title(story.title_key, old) for old in seen_titles):
            continue
        if any(similar_title(story.title_key, c.title_key) for c in candidates):
            continue
        candidates.append(story)

    candidates.sort(key=lambda s: (s.score, s.published), reverse=True)
    print(f"[scout] {len(raw)} raw, {len(candidates)} interesting candidates")
    for story in candidates[:10]:
        print(f"  {story.score:3d} [{story.source}] {story.title}")

    if force_test:
        chosen = [candidates[0]] if candidates else [sample_story()]
        print("[scout] force test: sending best current story card")
    else:
        chosen = [s for s in candidates if s.score >= MIN_SCORE][:MAX_PER_RUN]

    if not chosen:
        print("[scout] nothing interesting enough this run. Boring bin wins today.")
    for story in chosen:
        messages, design_code = story_messages(story, state)
        send_discord(messages, webhook, dry_run)
        if not dry_run and not force_test:
            state.setdefault("seen", []).append(story.sid)
            state.setdefault("seen_titles", []).append(story.title_key)
        state["last_design"] = design_code
        print(f"[scout] sent card: {story.title} | design {design_code}")

    maybe_send_digest(state, webhook, dry_run, force_test)
    if not dry_run:
        save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
