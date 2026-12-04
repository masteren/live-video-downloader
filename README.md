# Live Video Downloader

**English** | [日本語](README.ja.md) | [中文](README.zh-CN.md)

Runs on a Raspberry Pi, checks live/video URLs in `streams.txt` and records them automatically (yt-dlp; Bilibili live via its API + ffmpeg). A web dashboard on port 8080 shows status and lets you edit the stream list.

## Setup

```bash
git clone https://github.com/masteren/live-video-downloader.git /home/masteren/projects/live-video-downloader
cd /home/masteren/projects/live-video-downloader
bash ./install.sh
bash ./run_once.sh                                   # run once manually
systemctl --user status live-video-downloader.timer  # automatic runs
```

- The systemd units expect this path; edit them if you clone elsewhere
- One URL per line in `streams.txt` (`#` for comments)
- Files go into `直播下载/<channel>/`; live recordings are split every 30 minutes
- Downloaded videos are tracked in `downloaded.txt`

## License

GPLv3. The Bilibili recording approach is informed by [renmu123/biliLive-tools](https://github.com/renmu123/biliLive-tools).
