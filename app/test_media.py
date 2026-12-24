import io
import unittest
from unittest.mock import patch

from media import Media, parse_media, lookup


class ParsingTests(unittest.TestCase):
    def test_movies(self):
        cases = {
            "Zootopia.2.2025.1080p.WEB-DL.x264.AAC.mkv": ("Zootopia 2", 2025),
            "Zootopia 2 (2025) [1080p] [YTS.MX].mp4": ("Zootopia 2", 2025),
            "Zootopia.2.2025.[Hindi-English].1080p.mkv": ("Zootopia 2", 2025),
            "The Thing [1982] [1080p].mkv": ("The Thing", 1982),
            "1917.2019.720p.BluRay.mkv": ("1917", 2019),
            "Blade.Runner.2049.2017.1080p.mkv": ("Blade Runner 2049", 2017),
            "Blade.Runner.2049.mkv": ("Blade Runner 2049", None),
            "[4/9] Dune.Part.Two.2024.mkv - PotPlayer": ("Dune Part Two", 2024),
            r"\\server\private share\Se7en (1995).avi": ("Se7en", 1995),
            "千と千尋の神隠し (2001).mkv": ("千と千尋の神隠し", 2001),
            "Spider-Man.No.Way.Home.2021.2160p.mkv": ("Spider-Man No Way Home", 2021),
            "2001.A.Space.Odyssey.1968.2160p.HDR.mkv": ("2001 A Space Odyssey", 1968),
            "1920x1080.mkv": ("1920x1080", None),
        }
        for name, args in cases.items():
            with self.subTest(name=name):
                self.assertEqual(parse_media(name), Media(*args))

    def test_series(self):
        cases = {
            "Breaking.Bad.S05E14.Ozymandias.1080p.BluRay.mkv": ("Breaking Bad", None, 5, 14, "Ozymandias"),
            "The.Office.2005.S02E03": ("The Office", 2005, 2, 3),
            "WandaVision 1x03 - Now In Color.mp4": ("WandaVision", None, 1, 3, "Now In Color"),
            r"D:\Series\Dark\Season 02\03 - Ghosts.mkv": ("Dark", None, 2, 3, "Ghosts"),
            r"D:\Secret\Dark Season 02\EP03.mkv": ("Dark", None, 2, 3),
            r"D:\Secret\Dark Season 02\S02E03.mkv": ("Dark", None, 2, 3),
            "[Group] Spy x Family - 04 [1080p].mkv": ("Spy x Family", None, 1, 4),
            "Dark.S01E01.WEB-DL.mkv": ("Dark", None, 1, 1),
            "Show.S03E03 - Part (1).mkv": ("Show", None, 3, 3, "Part (1)"),
            "Lost.S01E01E02.720p.mkv": ("Lost", None, 1, 1),
            "Lost.S01E01-02.720p.mkv": ("Lost", None, 1, 1),
            "The.Last.of.Us.S02.E04.2025.2160p.mkv": ("The Last of Us", None, 2, 4),
            "Doctor_Who_Season_00_Episode_2": ("Doctor Who", None, 0, 2),
            "The.Witcher.S02.1080p.mkv": ("The Witcher", None, 2),
            "One.Piece.EP1102.mkv": ("One Piece", None, 1, 1102),
        }
        for name, args in cases.items():
            with self.subTest(name=name):
                self.assertEqual(parse_media(name), Media(*args))

    @patch("media.urlopen")
    def test_private(self, open_url):
        for text in ("", "https://user:token@service.example/path/file.mkv?q=test", "magnet:xt",
                     "IMG_4738.mov", "VID-20271031.mp4", "2023-03-31 12-23-45.mkv",
                     "S01E01.mkv", r"C:\Secret\S05E02.mkv", r"C:\Users\Name\Season 1\01.mkv"):
            with self.subTest(text=text):
                self.assertEqual(lookup(parse_media(text)), Media("Private video"))
        for title in ("C:\\Secret\\Zootopia.mkv", "https://movies.example", "secret.mkv"):
            self.assertEqual(lookup(Media(title)), Media(title))
        open_url.assert_not_called()


class SearchTests(unittest.TestCase):
    @patch("media._fetch")
    def test_movie(self, fetch):
        fetch.return_value = {"metas": [
            {"name": "Dune", "year": "1984", "id": "tt0087182"},
            {"name": "Dune Part Two", "year": 2024},
            {"name": "Dune", "releaseInfo": "2021", "id": "tt1160419"}]}
        result = lookup(parse_media(r"C:\My name\Movies\Dune.2021.1080p.mkv"))
        self.assertEqual(result, Media("Dune", 2021, source="Cinemeta",
                                        artwork="https://images.metahub.space/poster/medium/tt1160419/img"))
        fetch.assert_called_once_with("https://v3-cinemeta.strem.io/catalog/movie/top/search=Dune.json")

    @patch("media._fetch")
    def test_escaped_movie(self, fetch):
        art = "https://images.metahub.space/poster/small/tt26443597/img"
        fetch.return_value = {"metas": [{"name": "Zootopia 2", "year": "2025", "poster": art}]}
        self.assertEqual(lookup(Media("zootopia 2")), Media("Zootopia 2", 2025, artwork=art, source="Cinemeta"))
        fetch.assert_called_once_with("https://v3-cinemeta.strem.io/catalog/movie/top/search=zootopia%202.json")

    @patch("media._fetch")
    def test_tv(self, fetch):
        artwork = "https://static.tvmaze.com/uploads/images/medium_portrait/0/2400.jpg"
        fetch.side_effect = [
            [{"show": {"id": 1, "name": "The Office", "premiered": "2001-01-01"}},
             {"show": {"id": 2, "name": "The Office", "premiered": "2005-01-01",
                       "image": {"medium": artwork}}}],
            {"name": "Diversity Day"}]
        result = lookup(Media("the office", 2005, 1, 2))
        self.assertEqual(result, Media("The Office", 2005, 1, 2, "Diversity Day", artwork, "TVmaze"))
        self.assertEqual(fetch.call_args_list[0].args[0], "https://api.tvmaze.com/search/shows?q=the+office")
        self.assertEqual(fetch.call_args_list[1].args[0],
                         "https://api.tvmaze.com/shows/2/episodebynumber?season=1&number=2")

    @patch("media._fetch")
    def test_missing_episode(self, fetch):
        fetch.side_effect = [[{"show": {"id": 20, "name": "Dark", "image": None}}], None]
        result = lookup(Media("Dark", None, 2, 3, "Ghosts"))
        self.assertEqual(result, Media("Dark", None, 2, 3, "Ghosts", source="TVmaze"))

    @patch("media._fetch")
    def test_reject_bad_matches(self, fetch):
        for result in (None, [], {"metas": None}, {"metas": [None, {"name": 3}]},
                       {"metas": [{"name": "Dune", "year": 1984}, {"name": "Dune 2", "year": 2021}]}):
            fetch.return_value = result
            self.assertEqual(lookup(Media("Dune", 2021)), Media("Dune", 2021))

    @patch("media._fetch")
    def test_reject_untrusted_cover(self, fetch):
        for url in ("file://x", "https://127.0.0.1/cover", "https://images.metahub.space@host/cover",
                    "http://static.tvmaze.com/link", None):
            fetch.return_value = {"metas": [{"name": "Dune", "year": 2021, "poster": url}]}
            self.assertFalse(lookup(Media("Dune", 2021)).artwork)

    @patch("media.urlopen")
    def test_network_failure(self, open_url):
        open_url.side_effect = [TimeoutError(), io.BytesIO(b"<html>error</html>")]
        self.assertEqual(lookup(Media("Dune")), Media("Dune"))
        self.assertEqual(lookup(Media("Dark", None, 1, 1)), Media("Dark", None, 1, 1))


if __name__ == "__main__":
    unittest.main()
