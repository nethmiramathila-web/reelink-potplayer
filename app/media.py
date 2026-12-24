"""Offline title detection and opt-in online poster/episode matching."""
from __future__ import annotations

from dataclasses import dataclass, replace
from http.client import HTTPException
import json
from pathlib import PureWindowsPath
import re
import unicodedata
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class Media:
    title: str
    year: int | None = None
    season: int | None = None
    episode: int | None = None
    episode_title: str = ""
    artwork: str = ""
    source: str = ""


_PRIVATE = Media("Private video")
_EXT = re.compile(
    r"\.(?:mkv|mp4|m4v|mov|avi|asf|wmv|webm|mpg|mpe?g|m2v|m2?ts|flv|3gp|"
    r"ogm|ogv|rmvb|vob|iso|divx|f4v|mka|mxf|m3u8?|ts|mts|rm|h26[45]|hevc)$", re.I)
_TECH = re.compile(r"""
    (?<!\w)(?:
        (?:240|360|480|540|576|720|900|1080|1440|2160|4320)[pi] |
        \d{3,4}x\d{3,4}|[48]K|UHD|FHD|BD(?:25|50|66|100)|BRRip|BDRip|
        Blu[\s-]?Ray|Web[\s-]?(?:DL|Rip|HD)|HD(?:TV|CAM|Rip)?|DVD(?:Rip|Scr)?|
        REMUX|CAMRip|HDTS|x26[45]|h\s?26[45]|HEVC|AVC|AV1|VP9|XviD|
        (?:8|10|12)[ -]?bit|AAC(?:\d)?|DDP?\d|EAC3|AC3|DTS|FLAC|TrueHD|
        HDR(?:10)?|Dolby[\s-]?Vision|ATMOS|IMAX|REPACK|PROPER|MULTi|Dual[ -]?Audio|
        YIFY|YTS|RARBG|EZTV|PSA|AMZN|NF|DSNP|HMAX|HULU|
        Director'?s\sCut|Extended(?:\s(?:Cut|Edition))?|Final\sCut|Unrated|Remastered
    )(?!\w)
    """, re.X | re.I)
_YEAR = re.compile(r"(?<!\w)(?:18[89]\d|19\d{2}|20\d{2})(?!\w)")
_SEASON = r"s(?:eason)?[ -]*(\d{1,2})"
_EP = r"e(?:p(?:isode)?)?[ -]*(\d{1,4})"
_BOTH = re.compile(
    rf"(?<!\w)(?:{_SEASON}[ ,:\-]*{_EP}|(\d{{1,2}})[ ]*[x×][ ]*(\d{{1,3}}))"
    r"(?:[ -]*(?:e|x|-[ ]*e?)\d{1,4})*(?!\w)", re.I)
_SEASON_ONLY = re.compile(rf"(?<!\w){_SEASON}(?!\w)", re.I)
_EP_ONLY = re.compile(rf"(?<!\w){_EP}(?!\w)", re.I)
_SEPS = " -–—.,:()[]{}"
# Avoid turning typical home video and screen recording labels into catalog queries.
_RECORDING = re.compile(
    r"^(?:img|vid|dsc|pxl|mov|mvi|gopr|vlc record|recording|screen ?(?:capture|recording)|"
    r"whatsapp video|capture|win)[ -]*\d|^(?:19|20)\d\d[ -]?(?:0[1-9]|1[0-2])"
    r"[ -]?(?:0[1-9]|[12]\d|3[01])(?:\s|$)", re.I)
_UNSAFE = re.compile(r"[/\\@?#=]|://|[\x00-\x1f]|(?:^|\s)[a-z]:\s*$", re.I)


def _clean(text: str) -> str:
    text = text.strip(" -–—.,:")
    match = _TECH.search(text)
    if match and match.start():
        text = text[:match.start()]
    text = text.strip(" -–—.,:[]{}")
    if text.endswith("(") or text.startswith(")"):
        text = text.lstrip(")").rstrip("(")
    return " ".join(text.split())


def _title_year(text: str) -> tuple[str, int | None]:
    text = re.sub(r"\[(?!\d{4}\])[^\]]*\]", " ", text)
    text = _clean(text)
    # Use the last year so "1917 (2019)" and "Blade Runner 2049 (2017)" survive.
    years = list(_YEAR.finditer(text))
    if years:
        match = years[-1]
        title = _clean(text[:match.start()])
        if title and not text[match.end():].strip(_SEPS):
            if text.casefold() not in {"blade runner 2049", "wonder woman 1984", "class of 1984"}:
                return title, int(match.group())
    return text, None


def _normal(text: str) -> str:
    return " ".join(text.replace(".", " ").replace("_", " ").split())


def parse_media(filename: str) -> Media:
    """Only use a parent as a show title under an explicit Season N convention."""
    raw = (filename or "").strip().strip('"')
    raw = re.sub(r"\s+[-–—]\s+PotPlayer(?:\s*(?:x64|64 bit|\(64-bit\)))?$", "", raw, flags=re.I)
    raw = re.sub(r"^\s*\[\d+\s*/\s*\d+\]\s*", "", raw)
    if not raw or re.search(r"\w+://|[?#=]|^(?:magnet|data):", raw, re.I):
        return _PRIVATE
    path = PureWindowsPath(raw)
    name = _EXT.sub("", path.name)
    name = re.sub(r"^www\.[\w.-]+\s*[-–—]\s*", "", name, flags=re.I)
    # Release group prefixes are common on anime. Keep bracketed episode codes.
    group = re.match(r"^(?:\[[^\]]+\]\s*)+", name)
    if group and not _BOTH.search(_normal(group.group())) and name[group.end():].strip():
        name = name[group.end():]
    name = _normal(name)
    if not name or _UNSAFE.search(name) or _RECORDING.search(name):
        return _PRIVATE

    parent = _normal(path.parent.name)
    folder = _SEASON_ONLY.search(parent)
    show = ""
    if folder:
        show = _clean(parent[:folder.start()])
        if (not show and len(path.parts) >= 3
                and path.parent.parent.parent.name.casefold() not in {"users", "home"}):
            show = _normal(path.parent.parent.name)
        if show.lower() in {"users", "desktop", "downloads", "videos", "documents", "movies",
                             "shows", "tv shows", "tv", "series", "media", "tv series"}:
            show = ""

    season = episode = None
    episode_title = ""
    match = _BOTH.search(name)
    if match:
        s1, e1, s2, e2 = match.groups()
        season, episode = int(s1 or s2), int(e1 or e2)
    else:
        match = _EP_ONLY.search(name)
        if match:
            season, episode = int(folder[1]) if folder else 1, int(match[1])
        elif folder:
            match = re.match(r"^(\d{1,3})(?!\w)", name)
            if match:
                season, episode = int(folder[1]), int(match[1])
        if not match and (group or folder):
            match = re.search(r"\s[-–—]\s*(\d{1,3})(?!\w)", name)
            if match:
                season, episode = int(folder[1]) if folder else 1, int(match[1])
        if not match:
            match = _SEASON_ONLY.search(name)
            if match:
                season = int(match[1])

    if match:
        tail = name[match.end():].lstrip(_SEPS)
        if episode is not None and not _TECH.match(tail):
            candidate = _clean(tail)
            if not _YEAR.fullmatch(candidate):
                episode_title = candidate
        name = _clean(name[:match.start()]) or show
    title, year = _title_year(name)
    if not title or len(title) > 160 or _UNSAFE.search(title) or not any(c.isalnum() for c in title):
        return _PRIVATE
    return Media(title, year, season, episode, episode_title)


def _fetch(url: str):
    request = Request(url, headers={"User-Agent": "PotPlayerDiscordPresence/1.0",
                                    "Accept": "application/json"})
    try:
        with urlopen(request, timeout=3.5) as response:
            return json.loads(response.read(2_000_000))
    except (OSError, HTTPException, ValueError, RecursionError):
        return None


def _key(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text.casefold().replace("&", "and"))
    return "".join(c for c in normalized if c.isalnum())


def _image(value) -> str:
    if not isinstance(value, str) or len(value) > 256:
        return ""
    try:
        parts = urlsplit(value)
    except ValueError:
        return ""
    if parts.scheme == "https" and parts.netloc in {
        "images.metahub.space", "image.tmdb.org", "static.tvmaze.com", "m.media-amazon.com",
    }:
        return value
    return ""


def _pick(media: Media, entries: list, tv: bool) -> Media:
    for row in entries:
        if not isinstance(row, dict):
            continue
        item = row.get("show") if tv else row
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not isinstance(name, str) or _key(name) != _key(media.title):
            continue
        release = item.get("premiered") if tv else (
            item.get("year") or item.get("releaseInfo") or item.get("released"))
        stamp = _YEAR.match(str(release))
        year = int(stamp.group()) if stamp else None
        if media.year and year != media.year:
            continue
        if not tv:
            if item.get("type", "movie") != "movie":
                continue
            artwork = _image(item.get("poster"))
            imdb_id = item.get("imdb_id") or item.get("id")
            if not artwork and isinstance(imdb_id, str) and re.fullmatch(r"tt\d{7,10}", imdb_id):
                artwork = f"https://images.metahub.space/poster/medium/{imdb_id}/img"
            return replace(media, title=name, year=year, artwork=artwork, source="Cinemeta")

        image = item.get("image")
        artwork = ""
        if isinstance(image, dict):
            artwork = _image(image.get("medium")) or _image(image.get("original"))
        title = media.episode_title
        show_id = item.get("id")
        if isinstance(show_id, int) and media.episode is not None:
            params = urlencode({"season": media.season, "number": media.episode})
            episode = _fetch(f"https://api.tvmaze.com/shows/{show_id}/episodebynumber?{params}")
            if isinstance(episode, dict):
                if isinstance(episode.get("name"), str) and episode["name"].strip():
                    title = episode["name"].strip()
                if not artwork and isinstance(episode.get("image"), dict):
                    artwork = _image(episode["image"].get("medium"))
        return replace(media, title=name, year=year, artwork=artwork, source="TVmaze",
                       episode_title=title)
    return media


def lookup(media: Media) -> Media:
    """Call once per new title from a worker. Keep local data on network or matching failure."""
    if (not _key(media.title) or media.title == _PRIVATE.title or len(media.title) > 160
            or _UNSAFE.search(media.title) or _EXT.search(media.title)):
        return media
    tv = media.season is not None
    if tv:
        entries = _fetch("https://api.tvmaze.com/search/shows?" + urlencode({"q": media.title}))
    else:
        query = quote(media.title, safe="")
        result = _fetch(f"https://v3-cinemeta.strem.io/catalog/movie/top/search={query}.json")
        entries = result.get("metas") if isinstance(result, dict) else None
    return _pick(media, entries, tv) if isinstance(entries, list) else media
