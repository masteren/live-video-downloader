#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$PROJECT_DIR/.venv"
SYSTEMD_USER_DIR="$HOME/.config/systemd/user"

python3 -m venv "$VENV_DIR"
"$VENV_DIR/bin/python" -m pip install --upgrade pip yt-dlp

mkdir -p "$SYSTEMD_USER_DIR"
cp "$PROJECT_DIR/systemd/live-video-downloader.service" "$SYSTEMD_USER_DIR/"
cp "$PROJECT_DIR/systemd/live-video-downloader.timer" "$SYSTEMD_USER_DIR/"
cp "$PROJECT_DIR/systemd/live-video-dashboard.service" "$SYSTEMD_USER_DIR/"

systemctl --user daemon-reload
systemctl --user enable --now live-video-downloader.timer
systemctl --user enable --now live-video-dashboard.service

mkdir -p "/media/masteren/Elements SE/直播下载/视频"

echo "Installed. Edit $PROJECT_DIR/streams.txt, then the timer will check it automatically."
echo "Run manually with: $PROJECT_DIR/run_once.sh"
echo "Dashboard: http://$(hostname -I | awk '{print $1}'):8080"
