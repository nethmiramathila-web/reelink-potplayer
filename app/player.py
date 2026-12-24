"""Read the playing filename, status and timing with PotPlayer WM_USER queries.

Message IDs: https://github.com/ld3l/PotPlayerControl/blob/main/InternalSimpleCmd.h
Older builds can fall back to the title bar. No registry, clipboard, file
history or direct process access is needed.
"""

import ctypes as ct
import os
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Playback:
    filename: str
    position: float | None
    duration: float | None
    paused: bool


_WM_USER = 0x0400
_WM_COPYDATA = 0x004A
_GET_FILE = 0x6020
_DURATION, _POSITION, _STATUS = 0x5002, 0x5004, 0x5006
_FLAGS = 0x0002 | 0x0020  # SMTO_ABORTIFHUNG | SMTO_ERRORONEXIT
_TIMEOUT_MS = 180
_CLASSES = {"potplayer", "potplayer64", "potplayer32",
            "potplayermini", "potplayermini64", "potplayermini32"}


class _CopyData(ct.Structure):
    _fields_ = [("tag", ct.c_size_t), ("size", ct.c_uint32), ("data", ct.c_void_p)]


_proc_type = getattr(ct, "WINFUNCTYPE", ct.CFUNCTYPE)(
    ct.c_ssize_t, ct.c_void_p, ct.c_uint, ct.c_size_t, ct.c_ssize_t
)


class _WindowClass(ct.Structure):
    _fields_ = [
        ("style", ct.c_uint), ("proc", _proc_type),
        ("class_extra", ct.c_int), ("window_extra", ct.c_int),
        ("instance", ct.c_void_p), ("icon", ct.c_void_p),
        ("cursor", ct.c_void_p), ("background", ct.c_void_p),
        ("menu", ct.c_wchar_p), ("name", ct.c_wchar_p),
    ]


# A separate WinDLL object avoids changing ctypes.windll global signatures.
_user32 = None
_instance = None
if os.name == "nt":
    from ctypes import wintypes as wt

    _user32 = ct.WinDLL("user32")
    _enum_proc = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    _user32.EnumWindows.argtypes = [_enum_proc, wt.LPARAM]
    _user32.EnumWindows.restype = wt.BOOL
    for _read_text in (_user32.GetClassNameW, _user32.GetWindowTextW):
        _read_text.argtypes = [wt.HWND, wt.LPWSTR, ct.c_int]
        _read_text.restype = ct.c_int
    _user32.SendMessageTimeoutW.argtypes = [
        wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT,
        ct.POINTER(ct.c_size_t),
    ]
    _user32.SendMessageTimeoutW.restype = ct.c_ssize_t
    _module = ct.WinDLL("kernel32").GetModuleHandleW
    _module.argtypes = [wt.LPCWSTR]
    _module.restype = wt.HINSTANCE
    _instance = _module(None)
    _user32.RegisterClassW.argtypes = [ct.POINTER(_WindowClass)]
    _user32.RegisterClassW.restype = wt.WORD
    _user32.UnregisterClassW.argtypes = [wt.LPCWSTR, wt.HINSTANCE]
    _user32.UnregisterClassW.restype = wt.BOOL
    _user32.CreateWindowExW.argtypes = [
        wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ct.c_int, ct.c_int,
        ct.c_int, ct.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
    ]
    _user32.CreateWindowExW.restype = wt.HWND
    _user32.DestroyWindow.argtypes = [wt.HWND]
    _user32.DestroyWindow.restype = wt.BOOL
    _user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    _user32.DefWindowProcW.restype = ct.c_ssize_t
    _user32.InSendMessageEx.argtypes = [wt.LPVOID]
    _user32.InSendMessageEx.restype = wt.DWORD
else:
    _enum_proc = lambda func: func  # Plain callable for tests on other platforms.


def _windows() -> list[int]:
    """Top-level player windows in Z order, including minimized/tray windows."""
    result = []
    name = ct.create_unicode_buffer(256)

    @_enum_proc
    def collect(hwnd, _):
        if (_user32.GetClassNameW(hwnd, name, len(name))
                and name.value.casefold() in _CLASSES):
            result.append(hwnd)
        return True

    _user32.EnumWindows(collect, 0)
    return result


def _query(hwnd: int, command: int, receiver: int = 0) -> int | None:
    reply = ct.c_size_t()
    if not _user32.SendMessageTimeoutW(
        hwnd, _WM_USER, command, receiver, _FLAGS, _TIMEOUT_MS, ct.byref(reply)
    ):
        return None
    # PotPlayer returns signed integer milliseconds. A 32-bit -1 may have
    # been zero-extended to a 64-bit DWORD_PTR.
    return ct.c_int32(reply.value).value


@dataclass
class _Request:
    player: int
    path: str | None = None


_pending: dict[int, _Request] = {}


@_proc_type
def _receive(hwnd, message, sender, address):
    if message != _WM_COPYDATA:
        return _user32.DefWindowProcW(hwnd, message, sender, address)
    req = _pending.get(hwnd)
    if (not req or req.path or sender not in (0, req.player) or not address
            or not (_user32.InSendMessageEx(None) & 1)):
        return 0
    # Win32 marshals this structure and its buffer into the receiving process
    # for a synchronous WM_COPYDATA. Neither pointer can outlive this callback.
    try:
        packet = _CopyData.from_address(address)
        if (packet.tag != _GET_FILE or not packet.data
                or not 0 < packet.size <= 131072):
            return 0
        name = ct.string_at(packet.data, packet.size).decode("utf-8-sig").rstrip("\0")
        if not name or "\0" in name:
            return 0
        req.path = name
        return 1
    except (ValueError, OSError):
        return 0


def _playing_file(hwnd: int) -> str | None:
    """Use a temporary message-only window owned by the calling poll thread."""
    req = _Request(hwnd)
    name = f"PotFile_{os.getpid()}_{id(req)}"
    wc = _WindowClass(proc=_receive, instance=_instance, name=name)
    if not _user32.RegisterClassW(ct.byref(wc)):
        return None
    try:
        receiver = _user32.CreateWindowExW(
            0, name, None, 0, 0, 0, 0, 0, -3, None, _instance, None  # HWND_MESSAGE
        )
        if not receiver:
            return None
        try:
            _pending[receiver] = req
            # SendMessageTimeout allows synchronous callbacks while waiting.
            # Do not add SMTO_BLOCK or wait for replies in a separate loop.
            _query(hwnd, _GET_FILE, receiver)
            return req.path
        finally:
            _pending.pop(receiver, None)
            _user32.DestroyWindow(receiver)
    finally:
        _user32.UnregisterClassW(name, _instance)


_PLAYER = (r"(?:(?:daum|kakao)\s*)?(?:pot\s*player|팟플레이어)"
           r"(?:\s*mini)?(?:\s*[\[(]?x?(?:32|64)(?:[\s-]*bit)?[\])]?)?")
_PREFIX = re.compile(rf"^{_PLAYER}\s*[-–—|:]\s*", re.I)
_SUFFIX = re.compile(rf"\s*[-–—|]\s*{_PLAYER}$", re.I)
_MARKER = (r"(?:[\[(]\s*(?:\d+\s*/\s*\d+|paused?|playing|일시\s*정지)\s*[\])]"
           r"|[▶⏸⏯])")
_DECORATION = re.compile(rf"^{_MARKER}\s*|{_MARKER}$", re.I)
_OTHER_MEDIA = re.compile(
    r"\.(?:mp3|flac|wav|ogg|opus|m4a|wma|aac|aiff?|ape|alac|mid|jpg|jpeg|gif|png|webp)$",
    re.I,
)


def _filename(caption: str) -> str | None:
    """Keep actual path hints when available. Never share raw stream URLs."""
    title = caption.strip()
    for _ in range(3):
        cleaned = _DECORATION.sub("", _SUFFIX.sub("", _PREFIX.sub("", title))).strip()
        if title == cleaned:
            break
        title = cleaned
    title = title.strip('"').strip()
    if (not title or re.fullmatch(_PLAYER, title, re.I)
            or "://" in title or title.casefold().startswith(("magnet:", "data:"))
            or _OTHER_MEDIA.search(title)):
        return None
    return title


def _caption(hwnd: int) -> str | None:
    buf = ct.create_unicode_buffer(4096)
    length = _user32.GetWindowTextW(hwnd, buf, len(buf))
    if not length or length == len(buf) - 1:
        return None
    return _filename(buf.value)


def read_player() -> Playback | None:
    """Prefer active playback, otherwise the foremost paused video. Times in seconds."""
    if _user32 is None:
        return None
    paused = None
    for hwnd in _windows():
        status = _query(hwnd, _STATUS)
        if status not in (1, 2) or (status == 1 and paused):
            continue
        caption = _caption(hwnd)
        raw = _playing_file(hwnd)
        name = _filename(raw) if raw else caption
        if not name:
            continue
        total = _query(hwnd, _DURATION)
        current = _query(hwnd, _POSITION)
        if _caption(hwnd) != caption:
            continue  # The window closed or the next item started during polling.
        duration = total / 1000 if total is not None and total > 0 else None
        position = current / 1000 if current is not None and current >= 0 else None
        if position is not None and duration is not None:
            position = min(position, duration)
        sample = Playback(name, position, duration, status == 1)
        if not sample.paused:
            return sample
        paused = sample
    return paused
