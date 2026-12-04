# Live Video Downloader

[English](README.md) | **日本語** | [中文](README.zh-CN.md)

Raspberry Pi 上で動き、`streams.txt` のライブ配信・動画 URL を確認して自動で録画するツール（yt-dlp、Bilibili ライブは API + ffmpeg）。ポート 8080 の Web ダッシュボードで状態の確認と配信リストの編集ができる。

## セットアップ

```bash
bash ./install.sh
bash ./run_once.sh                                   # 手動で 1 回実行
systemctl --user status live-video-downloader.timer  # 自動実行
```

- `streams.txt` に 1 行 1 URL（`#` でコメント）
- 保存先は `直播下载/<チャンネル名>/`。ライブ録画は 30 分ごとに分割
- ダウンロード済みの動画は `downloaded.txt` で管理

## ライセンス

GPLv3。Bilibili の録画方法は [renmu123/biliLive-tools](https://github.com/renmu123/biliLive-tools) を参考にしている。
