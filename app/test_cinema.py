import json
import tempfile
import unittest
from pathlib import Path

from bridge import DEFAULTS, Bridge, activity, changed
from media import Media
from player import Playback

EP = Media("FROM", 2022, 2, 10, "Once Upon a Time...", "https://example.org/from.jpg")
MOVIE = Media("Zootopia 2", 2025)


def card(paused=False, media=EP, pos=1104, duration=3480, **settings):
    p = Playback("local.mkv", pos, duration, paused)
    return activity(media, p, dict(DEFAULTS, **settings), 2000000000)


class CinemaTest(unittest.TestCase):
    def test_play(self):
        a = card()
        self.assertEqual(a["details"], "FROM")
        self.assertEqual(a["state"], "S02E10 ✦ Once Upon a Time...")
        self.assertEqual(a["type"], 3)
        self.assertNotIn("name", a)
        self.assertEqual(a["timestamps"], {"start":1999998896,"end":2000002376})
        self.assertEqual(a["assets"]["large_image"], EP.artwork)
        self.assertTrue(a["assets"]["small_image"].endswith("/25b6.png"))

    def test_pause(self):
        a = card(True)
        self.assertEqual(a["details"],"FROM · S02E10")
        self.assertEqual(a["state"], "Paused at 18:24 ✦ 32%")
        self.assertNotIn("timestamps",a)
        self.assertTrue(a["assets"]["small_image"].endswith("/23f8.png"))
        self.assertTrue(changed(a,card()))

    def test_movie(self):
        a=card(media=MOVIE,duration=6473)
        self.assertEqual(a["details"], "Zootopia 2 (2025)")
        self.assertEqual(a["state"], "Movie ✦ 1h 47m")
        self.assertNotIn("assets",a)
        self.assertEqual(card(True,MOVIE,3753,6473)["state"],"Paused at 1:02:33 ✦ 58%")

    def test_unknown_times(self):
        self.assertEqual(card(True,pos=None)["state"],"Paused")
        self.assertEqual(card(True,duration=None)["state"],"Paused at 18:24")
        self.assertNotIn("timestamps",card(duration=0))

    def test_privacy(self):
        for paused in [True,False]:
            a = card(paused,progress=False,episode_names=False)
            self.assertNotIn("timestamps",a)
            self.assertNotIn("Once Upon",str(a))
            self.assertNotIn("18:24",str(a))
            self.assertNotIn("32%",str(a))
        self.assertEqual(card(media=MOVIE,progress=False)["state"],"Movie")

    def test_custom_badge_keys(self):
        self.assertEqual(card(blue_badges=True)["assets"]["small_image"],"reelink_play")
        self.assertEqual(card(True,blue_badges=True)["assets"]["small_image"],"reelink_pause")

    def test_original_style(self):
        a = card(cinema=False)
        self.assertEqual(a["state"],"S02 E10 · Once Upon a Time...")
        self.assertNotIn("small_image",a["assets"])

    def test_migration_from_v11(self):
        old = dict(DEFAULTS,client_id="123456789012345678",enabled=True,hide_paused=True,progress=False)
        del old["cinema"],old["blue_badges"]
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"settings.json"
            path.write_text(json.dumps(old),encoding="utf-8")
            b=Bridge(path)
            self.assertEqual(b.config, dict(old,cinema=True,blue_badges=False))
            b.configure(dict(b.config,cinema=False))
            self.assertFalse(Bridge(path).config["cinema"])
