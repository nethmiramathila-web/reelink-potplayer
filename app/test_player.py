"""Mock Win32 tests for player.py. No PotPlayer or visible desktop needed."""

import ctypes as ct
import unittest
from unittest.mock import patch

import player


class FakeWindows:
    def __init__(self, rows):
        self.rows = dict(enumerate(rows, 1))
        self.calls = []
        self.captions_read = []
        self.windows = []
        self.classes = []

    def RegisterClassW(self, wc):
        desc = ct.cast(wc, ct.POINTER(player._WindowClass)).contents
        self.proc = desc.proc
        self.classes.append(desc.name)
        return 1

    def UnregisterClassW(self, name, instance):
        self.classes.remove(name)
        return True

    def CreateWindowExW(self, _, name, title, style, x, y, w, h, parent, *rest):
        if parent != -3 or name not in self.classes:
            return 0
        self.windows.append(765)
        return 765

    def DestroyWindow(self, hwnd):
        self.windows.remove(hwnd)
        return True

    def InSendMessageEx(self, _):
        return 1

    def EnumWindows(self, callback, userdata):
        for hwnd in self.rows:
            if not callback(hwnd, userdata):
                return 0
        return 1

    def GetClassNameW(self, hwnd, buf, size):
        buf.value = self.rows[hwnd][0]
        return len(buf.value)

    def GetWindowTextW(self, hwnd, buf, size):
        self.captions_read.append(hwnd)
        title = self.rows[hwnd][1]
        if isinstance(title, list):
            title = title.pop(0)
        buf.value = title[:size - 1]
        return len(buf.value)

    def SendMessageTimeoutW(self, hwnd, msg, code, arg, flags, delay, pointer):
        self.calls.append((hwnd, msg, code, arg, flags, delay))
        if code == 0x6020:
            extras = self.rows[hwnd][5:]
            if not extras:
                return 0
            data, tag, sender, size = extras
            buf = ct.create_string_buffer(data)
            packet = player._CopyData(tag, size or len(data), ct.addressof(buf))
            return self.proc(arg, 0x4A, sender, ct.addressof(packet))
        result = self.rows[hwnd][{0x5006: 2, 0x5002: 3, 0x5004: 4}[code]]
        if result is None:
            return 0
        ct.cast(pointer, ct.POINTER(ct.c_size_t))[0] = result
        return 1


class PlayerTest(unittest.TestCase):
    def sample(self, *rows):
        self.win = FakeWindows(rows)
        with patch.object(player, "_user32", self.win):
            result = player.read_player()
        self.assertFalse(player._pending)
        self.assertFalse(self.win.classes)
        self.assertFalse(self.win.windows)
        return result

    def test_window_filter_and_position(self):
        sample = self.sample(
            ("Chrome_WidgetWin_1", "Private - PotPlayer", 2, 500, 200),
            ("PotPlayer64", "[2/9] Zootopia 2 (2025).mkv - PotPlayer", 2, 6473000, 53200),
        )
        self.assertEqual(sample, player.Playback("Zootopia 2 (2025).mkv", 53.2, 6473, False))
        self.assertEqual(self.win.captions_read, [2, 2])
        self.assertEqual([c[2] for c in self.win.calls], [0x5006, 0x6020, 0x5002, 0x5004])
        for hwnd, msg, code, arg, flags, delay in self.win.calls:
            self.assertEqual((hwnd, msg, arg), (2, 0x400, 765 if code == 0x6020 else 0))
            self.assertFalse(flags & 1)
            self.assertTrue(flags & 2)
            self.assertTrue(0 < delay < 500)

    def test_full_path_over_caption(self):
        path = r"D:\先生\Season 2\S02E03.mp4"
        for title in ("PotPlayer", "Generic title - PotPlayer", ""):
            for suffix in (b"", b"\0"):
                self.assertEqual(self.sample((
                    "PotPlayer64", title, 1, 20000, 45, path.encode() + suffix, 0x6020, 1, 0
                )), player.Playback(path, 0.045, 20, True))

    def test_malformed_copydata_falls_back(self):
        for extras in ((b"Stray", 0x6020, 234, 0), (b"Stray", 0x6002, 1, 0),
                       (b"\xff", 0x6020, 1, 0), (b"x\0x", 0x6020, 0, 0),
                       (b"x", 0x6020, 0, 131073)):
            self.assertEqual(self.sample((
                "PotPlayer64", "Actual.mkv - PotPlayer", 2, 10000, 234, *extras
            )).filename, "Actual.mkv")

    def test_stream_path_blocks_caption(self):
        self.assertIsNone(self.sample(("PotPlayer64", "Generic title", 2, 10000, 450,
                                       b"https://stream/private", 0x6020, 1, 0)))

    def test_cleanup_on_creation_failure(self):
        with patch.object(FakeWindows, "CreateWindowExW", return_value=0):
            self.assertEqual(self.sample(("PotPlayer", "Up", 2, 3000, 0)).filename, "Up")

    def test_paused_path_and_unicode(self):
        path = r"D:\先生\Season 2\S02E03.mp4"
        self.assertEqual(
            self.sample(("PotPlayer", f"[Paused] {path} - PotPlayer (32-bit)", 1, 300000, 0)),
            player.Playback(path, 0, 300, True),
        )

    def test_prefer_active(self):
        self.assertEqual(self.sample(
            ("PotPlayer", "Old.mkv", 1, 60000, 0),
            ("PotPlayer64", "PotPlayer - New.mkv", 2, 60000, 5000),
        ).filename, "New.mkv")

    def test_title_variants(self):
        for title in ("[1/2] Show.mkv - PotPlayer [Paused]", "Show.mkv (Paused) - PotPlayer",
                      "PotPlayer 64-bit - Show.mkv", "Show.mkv - 팟플레이어"):
            self.assertEqual(player._filename(title), "Show.mkv")
        self.assertEqual(player._filename("It (2017) - PotPlayer"), "It (2017)")

    def test_stopped_or_hung(self):
        for status in (None, 0, -1, 0xFFFFFFFF):
            self.assertIsNone(self.sample(("PotPlayer", "Old.mkv", status, 5000, 3000)))
            self.assertFalse(self.win.captions_read)
        self.assertIsNone(self.sample())

    def test_no_unusable_titles(self):
        for title in ("", "PotPlayer", "PotPlayer 64 bit", "https://host/private?t=key",
                      "Now.mp3 - PotPlayer", "a" * 4100):
            self.assertIsNone(self.sample(("PotPlayer64", title, 2, 90000, 0)))
        self.assertIsNone(self.sample(("PotPlayer", ["One.mkv", "Two.mkv"], 2, 90000, 0)))

    def test_unknown_times(self):
        for ms in (None, -1, 0xFFFFFFFF):
            self.assertEqual(self.sample(("PotPlayer", "Up", 2, ms, ms)),
                             player.Playback("Up", None, None, False))
        self.assertEqual(self.sample(("PotPlayer", "It", 2, 0, 0)),
                         player.Playback("It", 0, None, False))
        self.assertEqual(self.sample(("PotPlayer", "It", 2, 1234, 1255)).position, 1.234)


if __name__ == "__main__":
    unittest.main()
