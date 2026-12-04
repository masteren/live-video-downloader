# Live Video Downloader

[English](README.md) | [日本語](README.ja.md) | **中文**

运行在 Raspberry Pi 上，检查 `streams.txt` 里的直播和视频 URL 并自动录制的工具（yt-dlp；B 站直播用 API + ffmpeg）。8080 端口的网页仪表盘可以查看状态、编辑直播列表。

## 安装

```bash
git clone https://github.com/masteren/live-video-downloader.git /home/masteren/projects/live-video-downloader
cd /home/masteren/projects/live-video-downloader
bash ./install.sh
bash ./run_once.sh                                   # 手动运行一次
systemctl --user status live-video-downloader.timer  # 自动运行
```

- systemd 单元以这个路径为前提，放到别处时要修改单元文件
- `streams.txt` 每行一个 URL（`#` 开头为注释）
- 保存到 `直播下载/<频道名>/`，直播录像每 30 分钟分段
- 已下载的视频记录在 `downloaded.txt`

## 许可证

GPLv3。B 站录制方式参考了 [renmu123/biliLive-tools](https://github.com/renmu123/biliLive-tools)。
