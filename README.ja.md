# Live Video Downloader

[English](README.md) | **日本語** | [中文](README.zh-CN.md)

設定したライブ配信・動画の URL を自動で確認し、次の場所にダウンロードします。

```text
/media/masteren/Elements SE/直播下载
```

## セットアップ

```bash
cd /home/masteren/projects/live-video-downloader
bash ./install.sh
```

## 配信の追加

`streams.txt` に 1 行 1 URL で書きます。`#` で始まる行はコメントとして無視されます。

対応する URL は `yt-dlp` に準じ、YouTube・Twitch など多くのライブ・動画ページを扱えます。
Bilibili のライブルームは軽量な独自経路で処理します。Bilibili のライブ API で配信状態を確認し、
使えるストリームを選んで、`ffmpeg` が分割済みの MP4 ファイルを直接書き出します。

## 手動で実行

```bash
bash /home/masteren/projects/live-video-downloader/run_once.sh
```

## 自動実行タイマーの確認

```bash
systemctl --user status live-video-downloader.timer
journalctl --user -u live-video-downloader.service -n 100
```

## ダッシュボード

ローカルのダッシュボードはポート 8080 で動きます。

```text
http://RASPBERRY_PI_IP:8080
```

録画の状態、ネットワーク速度、システム負荷、配信の設定、フォルダごとのファイル一覧、最近のシステムログを表示します。
配信 URL の追加・編集・削除・確認もこの画面からできます。

ダウンロードしたファイルは `直播下载` の下に、投稿者・チャンネル名のフォルダごとに保存されます。
ダウンロード済みの動画は `downloaded.txt` で管理します。
ライブ録画は 30 分ごとに自動で分割されます。
配信者ごとのきれいな `.mp4` は `直播下载/视频` に書き出されます。
Bilibili のライブは MP4 をそこに直接書き出します。一般的な `yt-dlp` のダウンロードでは、コピーを作ったあとも元の `.part` ファイルを残します。

## ライセンス

GNU GPLv3 です。`LICENSE` を参照してください。

Bilibili 向けの録画の方針は、`renmu123/biliLive-tools` の公開されている設計（特に Bilibili ライブ API を使ったストリーム選択）を参考にしています。このプロジェクトは Raspberry Pi 向けに絞った小さな実装です。
