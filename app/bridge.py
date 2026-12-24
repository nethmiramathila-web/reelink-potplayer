"""PotPlayer monitor and Discord presence policy. No server or UI dependencies."""
from __future__ import annotations

import dataclasses
import json
import queue
import re
import threading
import time
from collections import OrderedDict
from contextlib import suppress
from urllib.parse import urlsplit

from discord_ipc import DiscordIPC
from media import Media, lookup, parse_media
from player import read_player

DEFAULTS = dict(client_id="", enabled=False, online=True, progress=True,
                hide_paused=False, episode_names=True, matched_only=False,
                cinema=True, blue_badges=False)


def validate(config):
    if set(config) != set(DEFAULTS) or any(type(config[k]) is not type(v)
                                          for k, v in DEFAULTS.items()):
        raise ValueError("Invalid settings.")
    app_id = config["client_id"].strip()
    if app_id or config["enabled"]:
        if not re.fullmatch(r"[1-9][0-9]{16,19}", app_id) or int(app_id) >= 2**64:
            raise ValueError("Paste the 17–20 digit Application ID from General Information.")
    return dict(config, client_id=app_id)


def clean(text, limit=128):
    return " ".join(str(text).split()).encode("utf-8", "replace")[:limit].decode("utf-8","ignore").strip()


def correction(values):
    title = clean(values.get("title",""), 100)
    if not title or any(x in title for x in ("/", "\\")):
        raise ValueError("Enter a title without a path or URL.")

    def number(name, low, high):
        value = str(values.get(name, "")).strip()
        if not value:
            return None
        if not re.fullmatch("[0-9]{1,4}", value) or not low <= int(value) <= high:
            raise ValueError("Check the " + name + ".")
        return int(value)

    season, episode = number("season", 0, 999), number("episode", 0, 9999)
    if season is None and episode is not None:
        raise ValueError("Enter both season and episode, or leave both empty for a movie.")
    art = str(values.get("artwork", "")).strip()
    if art:
        parts = urlsplit(art)
        if (parts.scheme != "https" or "." not in (parts.hostname or "") or parts.username
                or any(c.isspace() for c in art) or len(art.encode()) > 256):
            raise ValueError("Use a public HTTPS image link of up to 256 bytes.")
    return Media(title=title, year=number("year", 1800, 2199), season=season,
                 episode=episode, artwork=art)


def playback_clock(seconds):
    hours, rest = divmod(int(seconds), 3600)
    mins, secs = divmod(rest, 60)
    return (f"{hours}:" if hours else "") + f"{mins:02d}:{secs:02d}"


def cinema_lines(media, playback, opts, title):
    """Compact TV text, static paused progress, and a short movie runtime."""
    pos, dur = playback.position, playback.duration
    season, episode = media.season, media.episode
    code = ""
    if episode is not None:
        code = (f"S{season:02d}" if season is not None else "") + f"E{episode:02d}"
    elif season is not None:
        code = f"Season {season}"

    if playback.paused:
        if code:
            title += " · " + code
        state = "Paused"
        if opts["progress"] and pos is not None and pos >= 0:
            state += " at " + playback_clock(pos)
            if dur is not None and dur > 0 and pos <= dur:
                percent = min(100, int(100 * pos / dur + 0.5))
                state += f" ✦ {percent}%"
        return title, state
    if code:
        if episode is not None and opts["episode_names"] and media.episode_title:
            return title, code + " ✦ " + media.episode_title
        return title, "TV Series ✦ " + code
    state = "Movie"
    if opts["progress"] and dur is not None and dur >= 60:
        hours, mins = divmod(int(dur // 60), 60)
        state += " ✦ " + (f"{hours}h " if hours else "") + f"{mins:02d}m"
    return title, state


def activity(media, playback, opts, now):
    show = media.season is not None or media.episode is not None
    title = media.title
    if not show and media.year:
        title += f" ({media.year})"
    if len(title) < 2:
        title += " · TV" if show else " · Movie"
    if opts.get("cinema"):
        title, state = cinema_lines(media, playback, opts, title)
    else:
        state = "Movie"
        if show and media.episode is None:
            state = f"TV Series · Season {media.season}"
        elif show:
            state = (f"S{media.season:02d} " if media.season is not None else "") + f"E{media.episode:02d}"
            if opts["episode_names"] and media.episode_title:
                state += " · " + media.episode_title
            else:
                state = "TV Series · " + state
        if playback.paused:
            state = "Paused · " + state
    act = dict(type=3, details=clean(title), state=clean(state))
    image = media.artwork
    if image.startswith("https://") and len(image.encode()) <= 256:
        assets = act["assets"] = dict(large_image=image, large_text=act["details"])
        if opts.get("cinema"):
            if opts.get("blue_badges"):
                badge = "reelink_pause" if playback.paused else "reelink_play"
            else:
                icon = "23f8" if playback.paused else "25b6"
                badge = f"https://cdn.jsdelivr.net/gh/twitter/twemoji@14.0.2/assets/72x72/{icon}.png"
            assets["small_image"] = badge
            assets["small_text"] = "Paused" if playback.paused else "Now playing"
            if playback.paused and opts["episode_names"] and media.episode_title:
                assets["large_text"] = clean(title + " ✦ " + media.episode_title)
    pos, dur = playback.position, playback.duration
    if (opts["progress"] and not playback.paused and pos is not None
            and dur is not None and 0 <= pos < dur and dur >= 1):
        start = int(now - pos)
        act["timestamps"] = dict(start=start, end=start + round(dur))
    return act


def changed(prev, new):
    if prev is None:
        return True
    # A clock-based progress bar advances client-side between seeks.
    for key in (set(prev) | set(new)) - {"timestamps"}:
        if prev.get(key) != new.get(key):
            return True
    a, b = prev.get("timestamps", {}), new.get("timestamps", {})
    return set(a) != set(b) or any(abs(a[k]-b[k]) > 2 for k in a)


class Covers:
    """Only resolve the newest request. Never stall pause, stop or file change."""
    def __init__(self):
        self.jobs = queue.Queue(maxsize=1)
        self.cache = OrderedDict()
        self.busy = None
        self.lock = threading.Lock()
        threading.Thread(target=self.run, daemon=True).start()

    def cancel(self):
        with self.lock, suppress(queue.Empty):
            self.jobs.get_nowait()

    def request(self, media):
        key = (media.title, media.year, media.season, media.episode)
        with self.lock:
            if key in self.cache:
                result, expiry = self.cache[key]
                if expiry > time.monotonic():
                    return result
            with suppress(queue.Empty):
                self.jobs.get_nowait()
            if self.busy != key:
                self.jobs.put_nowait((key, media))
        return None

    def run(self):
        while True:
            key, media = self.jobs.get()
            with self.lock:
                self.busy = key
            try:
                result = lookup(media)
            except Exception:
                result = media
            with self.lock:
                self.cache[key] = (result, time.monotonic() + (3600 if result.source else 180))
                self.cache.move_to_end(key)
                if len(self.cache) > 50:
                    self.cache.popitem(last=False)
                self.busy = None


class Bridge:
    def __init__(self, settings):
        self.path = settings
        self.config = DEFAULTS.copy()
        try:
            self.config = validate({**DEFAULTS, **json.loads(settings.read_text(encoding="utf-8"))})
        except (ValueError, TypeError, OSError):
            pass
        self.lock = threading.Lock()
        self.shutdown = threading.Event()
        self.wake = threading.Event()
        self.covers = Covers()
        self.current = ""
        self.version = 0
        self.manual = None
        self.view = dict(status="Starting…", live=False)
        self.ipc = None
        self.sent = None
        self.next_send = 0
        self.error = ""
        self.attempt = 0

    def snapshot(self):
        with self.lock:
            return dict(config=self.config, **self.view)

    def configure(self, values):
        config = validate(values)
        with self.lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(config, indent=2), encoding="utf-8")
            tmp.replace(self.path)
            self.config = config
            self.wake.set()

    def correct(self, values):
        with self.lock:
            if not self.current or self.version != values.get("version"):
                raise ValueError("Playback changed. Reopen the title editor.")
            self.manual = None if values.get("reset") else correction(values)
            self.wake.set()

    def disconnect(self):
        if self.ipc:
            with suppress(Exception):
                self.ipc.clear()
            self.ipc.close()
        self.ipc = self.sent = None
        self.attempt = self.next_send = 0
        self.error = ""

    def send(self, app_id, act):
        now = time.monotonic()
        if self.ipc and self.ipc.client_id != app_id:
            self.disconnect()
        if now < self.attempt:
            return self.error, False
        try:
            if self.ipc is None:
                self.ipc = DiscordIPC(app_id)
            if not self.ipc.poll():
                self.sent = None
            if changed(self.sent, act):
                if self.sent and now < self.next_send:
                    return "Updating Discord…", False
                self.ipc.set_activity(act)
                self.sent = act
                self.next_send = now + 4
            return "Activity sent to Discord", True
        except Exception as exc:
            self.disconnect()
            self.error = (str(exc)[:190] or "Discord disconnected.") + " Retrying…"
            self.attempt = now + 6
            return self.error, False

    def tick(self):
        p = read_player()
        with self.lock:
            cfg = self.config
            filename = p.filename if p else ""
            if filename != self.current:
                self.current, self.manual = filename, None
                self.version += 1
            manual = self.manual
        view = dict(live=False, version=self.version, manual=bool(manual))
        enabled = cfg["enabled"] and cfg["client_id"]
        private_pause = p and p.paused and cfg["hide_paused"]
        online = enabled and p and cfg["online"] and not private_pause
        if not online:
            self.covers.cancel()
        if p:
            raw = manual or parse_media(filename)
            selected = raw
            pending = False
            if online and raw.title != "Private video" and not raw.artwork:
                found = self.covers.request(raw)
                pending = found is None
                if found:
                    selected = found
            act = activity(selected, p, cfg, time.time())
            view.update(media=dataclasses.asdict(selected), activity=act,
                        position=p.position, duration=p.duration, paused=p.paused,
                        pending=pending, custom_art=manual.artwork if manual else "")
        if not cfg["client_id"]:
            status = "Add your Application ID to start"
        elif not enabled:
            status = "Sharing is off"
        elif not p:
            status = "Waiting for a video in PotPlayer"
        elif private_pause:
            status = "Hidden while paused"
        elif selected.title == "Private video" and not manual:
            status = "Private or unknown file hidden"
        elif cfg["matched_only"] and not manual and not selected.source:
            status = "Looking up title…" if pending else "No match · hidden until corrected"
        else:
            with self.lock:
                if cfg != self.config or self.manual != manual:
                    return
            status, view["live"] = self.send(cfg["client_id"], act)
            view["status"] = status
            with self.lock:
                self.view = view
            return
        self.disconnect()
        with self.lock:
            self.view = dict(view, status=status)

    def run(self):
        try:
            while not self.shutdown.is_set():
                self.wake.clear()
                try:
                    self.tick()
                except Exception as exc:
                    self.disconnect()
                    with self.lock:
                        self.view = dict(status=f"Player read failed ({type(exc).__name__}). Retrying…", live=False)
                self.wake.wait(1)
        finally:
            self.disconnect()
