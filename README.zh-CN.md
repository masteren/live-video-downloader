# Live Video Downloader

[English](README.md) | [日本語](README.ja.md) | **中文**

自动检查配置好的直播和视频 URL，并下载到：

```text
/media/masteren/Elements SE/直播下载
```

## 安装

```bash
cd /home/masteren/projects/live-video-downloader
bash ./install.sh
```

## 添加直播

编辑 `streams.txt`，每行一个 URL。以 `#` 开头的行是注释，会被忽略。

支持的 URL 取决于 `yt-dlp`，包括 YouTube、Twitch 等大量直播和视频页面。
B 站直播间走一条轻量的专用流程：通过 B 站直播 API 检查房间状态，选出可用的直播流，再由 `ffmpeg` 直接写出分段的 MP4 文件。

## 手动运行

```bash
bash /home/masteren/projects/live-video-downloader/run_once.sh
```

## 查看自动运行的定时器

```bash
systemctl --user status live-video-downloader.timer
journalctl --user -u live-video-downloader.service -n 100
```

## 仪表盘

本地仪表盘运行在 8080 端口：

```text
http://RASPBERRY_PI_IP:8080
```

仪表盘显示录制状态、网速、系统负载、直播设置、按文件夹浏览的文件和最近的系统日志。也可以在页面上添加、编辑、删除和检查直播 URL。

下载的文件按上传者 / 频道名分文件夹，保存在 `直播下载` 下。
已下载的视频记录在 `downloaded.txt` 中。
直播录像每 30 分钟自动分段。
按主播整理的干净 `.mp4` 文件写在 `直播下载/视频` 下。
B 站直播会直接在那里写出 MP4；普通 `yt-dlp` 下载在生成干净副本后，仍会保留原来的 `.part` 文件。

## 许可证

本项目采用 GNU GPLv3，详见 `LICENSE`。

B 站录制的思路参考了 `renmu123/biliLive-tools` 公开的设计，特别是用 B 站直播 API 选择直播流的方式。本项目是专为 Raspberry Pi 精简的小型实现。
