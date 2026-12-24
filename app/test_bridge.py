"""End-to-end simulations across real monitor, parser, protocol and HTTP server."""
import json
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

import app
from bridge import Bridge, DEFAULTS, activity, changed, validate
from media import Media
from player import Playback
from test_player import FakeWindows as Pot
from test_discord_ipc import FakeWindows as Discord

ID = "123456789012345678"
CONFIG = dict(DEFAULTS, client_id=ID, enabled=True, online=False, cinema=False)


class IntegrationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.b = Bridge(Path(temp.name)/"config.json")
        self.b.configure(CONFIG)
        self.window = Pot([("PotPlayer64", "Zootopia.2.2025.1080p.mp4 - PotPlayer",
                            2,6473000,53000)])
        self.pipe = Discord()
        for attr, fake in [("player._user32",self.window), ("discord_ipc.win",self.pipe)]:
            mock = patch(attr, fake)
            mock.start()
            self.addCleanup(mock.stop)
        self.addCleanup(self.b.disconnect)

    def last(self):
        return self.pipe.sent[-1][1]["args"]["activity"]

    def test_full_movie_play_pause_stop(self):
        with patch("bridge.time.time", return_value=2000000000):
            self.b.tick()
            self.assertEqual(self.last(),dict(type=3,details="Zootopia 2 (2025)",state="Movie",
                timestamps=dict(start=1999999947,end=2000006420)))
            n = len(self.pipe.sent)
            self.b.tick()
            self.assertEqual(len(self.pipe.sent), n)
            self.window.rows[1] = ("PotPlayer64","Zootopia.2.2025.1080p.mp4",1,6473000,53000)
            self.b.next_send=0
            self.b.tick()
            self.assertNotIn("timestamps", self.last())
            self.assertEqual(self.last()["state"], "Paused · Movie")
            self.window.rows.clear()
            self.b.tick()
            self.assertIsNone(self.last())
            self.assertFalse(self.b.snapshot()["live"])

    def test_tv_and_edit(self):
        self.window.rows[1] = ("PotPlayer64", "PotPlayer",2,1200000,12000,
            rb"D:\Private\Dark\Season 2\04 - The Travelers.mkv",0x6020,1,None)
        self.b.tick()
        self.assertEqual(self.last()["state"],"S02 E04 · The Travelers")
        self.assertNotIn("Private",json.dumps(self.b.snapshot()))
        v = self.b.snapshot()["version"]
        self.b.correct(dict(title="Dark",version=v,season=2,episode=4,
                            artwork="https://test.example/img.jpg"))
        self.b.next_send=0
        self.b.tick()
        self.assertTrue(self.last()["assets"]["large_image"].endswith("img.jpg"))
        self.window.rows.clear()
        self.b.tick()
        with self.assertRaises(ValueError):
            self.b.correct(dict(title="Wrong show",version=v))
        self.assertFalse(self.b.snapshot()["manual"])

    def test_matched_only_and_async_art(self):
        self.b.configure(dict(CONFIG,online=True,matched_only=True))
        self.window.rows[1] = ("PotPlayer64","Dark.S02E04.mp4",2,5000000,12345)
        item = Media("Dark",2017,2,4,"The Travelers","https://static.tvmaze.com/my.jpg","TVmaze")
        with patch("bridge.lookup",return_value=item):
            self.b.tick()
            self.assertFalse(self.pipe.sent)
            for _ in range(100):
                time.sleep(.01)
                self.b.tick()
                if self.pipe.sent:
                    break
            self.assertEqual(self.last()["assets"]["large_image"],item.artwork)
            self.assertEqual(self.last()["state"],"S02 E04 · The Travelers")
            self.b.configure(dict(CONFIG,matched_only=True))
            self.b.tick()
            self.assertIsNone(self.last())

    def test_hide_and_reconnect(self):
        self.pipe.mode="offline"
        self.b.tick()
        self.assertFalse(self.b.snapshot()["live"])
        self.pipe.mode="ok"
        self.b.attempt=0
        self.b.tick()
        self.assertTrue(self.b.snapshot()["live"])
        self.b.configure(dict(CONFIG,hide_paused=True))
        self.window.rows[1]=("PotPlayer64","Movie.mkv",1,140000,300)
        self.b.tick()
        self.assertIsNone(self.last())
        self.b.configure(dict(CONFIG,enabled=False))
        self.b.tick()
        self.assertFalse(self.b.snapshot()["live"])
        self.assertFalse(Bridge(self.b.path).config["enabled"])

    def test_seeking_and_season_only(self):
        def at(pos, now):
            return activity(Media("Dark",season=2),Playback("Dark",pos,100,False),CONFIG,now)
        self.assertEqual(at(10,30)["state"],"TV Series · Season 2")
        self.assertFalse(changed(at(10,30),at(11,31)))
        self.assertTrue(changed(at(10,30),at(80,31)))

    def test_no_credentials_or_invalid_id(self):
        for appid in ["", "abc", "00012345678912345678", "9"*20, "42"]:
            with self.assertRaises(ValueError):
                validate(dict(CONFIG,client_id=appid))

    def test_local_panel(self):
        self.b.tick()
        with app.server_for(self.b) as http:
            threading.Thread(target=http.serve_forever,args=(.02,),daemon=True).start()
            try:
                def request(path,data=None,key=http.token,origin=http.origin):
                    con = HTTPConnection("127.0.0.1",http.server_port,timeout=2)
                    con.request("GET" if data is None else "POST",path,
                        None if data is None else json.dumps(data),
                        headers={"X-Reelink":key,"Origin":origin,"Content-Type":"application/json"})
                    res = con.getresponse()
                    content=res.read()
                    con.close()
                    return res.status,content
                for path in ["/","/panel.css","/panel.js","/reel.svg"]:
                    code, payload=request(path)
                    self.assertEqual(code,200)
                    self.assertGreater(len(payload),100)
                self.assertEqual(request("/state",key="bad")[0],403)
                self.assertEqual(request("/state",origin="https://other.example")[0],403)
                self.assertEqual(request("/settings",dict(CONFIG,client_id="oops"))[0],400)
                self.assertEqual(request("/settings",dict(CONFIG,enabled=False))[0],200)
                self.assertFalse(json.loads(request("/state")[1])["config"]["enabled"])
                self.assertEqual(request("/quit",{})[0],200)
                self.assertTrue(self.b.shutdown.is_set())
            finally:
                http.shutdown()


if __name__=="__main__":
    unittest.main()
