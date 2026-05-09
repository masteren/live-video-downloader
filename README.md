# Live Video Downloader

Automatically checks configured live/video URLs and downloads them to:

```text
/media/masteren/Elements SE/直播下载
```

## Setup

```bash
cd /home/masteren/projects/live-video-downloader
bash ./install.sh
```

## Add streams

Edit `streams.txt` and put one URL per line. Comments beginning with `#` are ignored.

Supported URLs depend on `yt-dlp`, including many YouTube, Twitch, and other live/video pages.

## Run manually

```bash
bash /home/masteren/projects/live-video-downloader/run_once.sh
```

## Check automatic timer

```bash
systemctl --user status live-video-downloader.timer
journalctl --user -u live-video-downloader.service -n 100
```

## Dashboard

The local dashboard runs on port 8080:

```text
http://RASPBERRY_PI_IP:8080
```

The dashboard shows recorder status, network speed, system load, stream settings,
folder-based file browsing, and recent system logs. Stream URLs can be added,
edited, removed, and checked from the page.

Downloaded files go into a folder named by uploader/channel under `直播下载`.
Already downloaded videos are tracked in `downloaded.txt`.
Live recordings are split into 30-minute parts automatically.
Clean `.mp4` copies are written by streamer under `直播下载/视频`; original `.part` files are kept.
