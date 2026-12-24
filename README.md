![Reelink, PotPlayer for Discord. A movie card with poster, runtime and progress.](docs/images/reelink.jpg)

# Reelink

**Discord Rich Presence for PotPlayer on Windows 10 and 11 (x64).** [Download the Windows ZIP](https://github.com/nethmiramathila-web/reelink-potplayer/archive/refs/heads/main.zip)

Reelink reads the video title and playback position from PotPlayer, finds optional cover art and episode names, and updates your Discord desktop activity. It runs in the notification area. Use the local dashboard to preview a card, correct a title or stop sharing.

## Playing and paused

| Playing | Paused |
| --- | --- |
| ![Tides, season 2 episode 4, with playback progress](docs/images/playing.jpg) | ![Tides paused at 18 minutes and 24 seconds, 32 percent complete](docs/images/paused.jpg) |

*Illustrated previews use fictional titles, original poster art and the optional blue badges. Discord controls the final layout.*

## Get started

1. Download the repository with **Code → Download ZIP** and extract it to a writable folder.
2. Open **Start.cmd**. The launcher checks for Python 3.10 or newer. If needed, it downloads a portable CPython package from python.org and checks its SHA-256 checksum before extraction.
3. Open Discord desktop. Create an application in the [Discord Developer Portal](https://discord.com/developers/applications) and name it **Pot Player**. Optionally upload [avatar.png](avatar.png) as its icon.
4. Copy the public Application ID into the dashboard, review your sharing settings, and select **Save & start sharing**. You never need to enter a bot token or a password into Reelink.
5. Play a video in PotPlayer. If activity is missing, check Discord’s Activity Privacy settings.

Close the dashboard tab to leave Reelink running. Right-click the yellow tray icon to stop sharing or quit. Use **Windows startup.cmd** to enable or remove startup at sign-in.

## Customize the card

Cinema style uses compact season and episode numbers, a playback badge on the poster, and a paused position when progress sharing is on. For the custom blue badges, upload both [badge images](app/badges) to your application's Rich Presence assets using the keys `reelink_play` and `reelink_pause`, then turn on **Use uploaded blue badges**. Discord controls the final appearance.

For best results, use filenames like `Dark.S02E04.mkv` or `Dune.2021.1080p.mkv`. The dashboard's **Edit title** button lets you correct the current video without renaming it.

## Privacy

With online lookup enabled, Reelink sends parsed titles and episode queries to Cinemeta or TVmaze. Artwork and automatic badges load remotely. Discord receives the displayed activity, optional image URLs and playback timestamps. Reelink keeps video files and full paths local. Settings are stored under `%LOCALAPPDATA%\Reelink`.

A personal file can resemble a movie. Enable **Only share matched titles** for stricter filtering or turn sharing off before opening private files.

## Run the offline tests

From the project directory, with Python 3.10+ and Node.js installed, run the following.

```sh
cd app
python -m unittest discover -v
node checkpanel.cjs
```

These tests simulate PotPlayer, the Discord pipe, catalog responses and dashboard controls. Live playback requires Windows, PotPlayer and Discord desktop.

## Credits

TV data comes from [TVmaze](https://www.tvmaze.com/) under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Movie data comes from Cinemeta via [Stremio](https://www.stremio.com/). Automatic status icons use [Twemoji](https://github.com/twitter/twemoji) by Twitter and contributors under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The project is independent of these services, Discord and PotPlayer.
