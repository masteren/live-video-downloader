#!/usr/bin/env python3
"""Download configured live streams to the Elements SE drive."""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlparse


PROJECT_DIR = Path(__file__).resolve().parent
STREAMS_FILE = PROJECT_DIR / "streams.txt"
DEFAULT_OUTPUT_DIR = Path("/media/masteren/Elements SE/直播下载")
CLEAN_OUTPUT_DIR = DEFAULT_OUTPUT_DIR / "视频"
ARCHIVE_FILE = PROJECT_DIR / "downloaded.txt"
CLEAN_ARCHIVE_FILE = PROJECT_DIR / "cleaned-parts.txt"
LOG_DIR = PROJECT_DIR / "logs"
SEGMENT_FINISHED = 124
PART_TIME_RE = re.compile(r"(?P<date>\d{4}-\d{2}-\d{2}) (?P<hour>\d{2})_(?P<minute>\d{2})")
BILIBILI_API_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Referer": "https://live.bilibili.com/",
}
BILIBILI_QUALITIES = [30000, 20000, 25000, 15000, 10000, 400, 250, 150, 80]
BILIBILI_FORMAT_PRIORITY = [
    ("http_stream", "flv", "avc"),
    ("http_hls", "ts", "avc"),
    ("http_hls", "fmp4", "avc"),
    ("http_stream", "flv", "hevc"),
    ("http_hls", "ts", "hevc"),
    ("http_hls", "fmp4", "hevc"),
]
BILIBILI_ERRORS = (RuntimeError, TimeoutError, urllib.error.URLError)


def is_bilibili_live_url(url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    return host == "live.bilibili.com" or host.endswith(".live.bilibili.com")


def http_json(url: str) -> dict[str, object]:
    request = urllib.request.Request(url, headers=BILIBILI_API_HEADERS)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Bilibili API request failed: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("Bilibili API returned invalid JSON") from exc


def bilibili_room_id(url: str) -> int:
    parsed = urlparse(url)
    path_room = parsed.path.strip("/").split("/")[0]
    query_room = parse_qs(parsed.query).get("room_id", [""])[0]
    room = path_room or query_room
    if not room.isdigit():
        raise RuntimeError("Bilibili live URL must contain a numeric room id")
    return int(room)


def bilibili_real_room_id(room_id: int) -> int:
    data = http_json(f"https://api.live.bilibili.com/room/v1/Room/room_init?id={room_id}")
    if data.get("code") != 0:
        raise RuntimeError(f"Bilibili room lookup failed: {data.get('message')}")
    room_data = data.get("data") or {}
    if not isinstance(room_data, dict):
        raise RuntimeError("Bilibili room lookup returned invalid data")
    if room_data.get("live_status") != 1:
        raise RuntimeError("Bilibili room is not currently live")
    if room_data.get("encrypted"):
        raise RuntimeError("Bilibili room is encrypted or requires access")
    return int(room_data.get("room_id") or room_id)


def bilibili_room_info(room_id: int) -> dict[str, str]:
    data = http_json(f"https://api.live.bilibili.com/room/v1/Room/get_info?id={room_id}")
    if data.get("code") != 0:
        raise RuntimeError(f"Bilibili room info failed: {data.get('message')}")
    room_info = data.get("data") if isinstance(data.get("data"), dict) else {}
    uid = room_info.get("uid")
    owner = f"bilibili_{room_id}"
    if uid:
        master = http_json(f"https://api.live.bilibili.com/live_user/v1/Master/info?uid={uid}")
        if master.get("code") == 0 and isinstance(master.get("data"), dict):
            master_info = master["data"].get("info")
            if isinstance(master_info, dict):
                owner = str(master_info.get("uname") or owner)
    return {
        "owner": owner,
        "title": str(room_info.get("title") or f"room_{room_id}"),
    }


def safe_name(value: str, fallback: str) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\r\n]+", "_", value).strip(" ._")
    return cleaned[:80] or fallback


def bilibili_play_info(room_id: int, quality: int) -> dict[str, object]:
    query = (
        "https://api.live.bilibili.com/xlive/web-room/v2/index/getRoomPlayInfo"
        f"?room_id={room_id}&protocol=0,1&format=0,1,2&codec=0,1&qn={quality}"
        "&platform=web&ptype=8&dolby=5&panorama=1"
    )
    data = http_json(query)
    if data.get("code") != 0:
        raise RuntimeError(f"Bilibili play info failed: {data.get('message')}")
    payload = data.get("data")
    if not isinstance(payload, dict):
        raise RuntimeError("Bilibili play info returned invalid data")
    return payload


def choose_bilibili_stream(room_id: int) -> tuple[str, str]:
    last_error: Exception | None = None
    for quality in BILIBILI_QUALITIES:
        try:
            data = bilibili_play_info(room_id, quality)
            streams = (
                data.get("playurl_info", {})
                .get("playurl", {})
                .get("stream", [])
            )
            if not isinstance(streams, list):
                continue
            for protocol_name, format_name, codec_name in BILIBILI_FORMAT_PRIORITY:
                protocol = next(
                    (
                        item
                        for item in streams
                        if isinstance(item, dict) and item.get("protocol_name") == protocol_name
                    ),
                    None,
                )
                formats = protocol.get("format", []) if isinstance(protocol, dict) else []
                fmt = next(
                    (
                        item
                        for item in formats
                        if isinstance(item, dict) and item.get("format_name") == format_name
                    ),
                    None,
                )
                codecs = fmt.get("codec", []) if isinstance(fmt, dict) else []
                codec = next(
                    (
                        item
                        for item in codecs
                        if isinstance(item, dict) and item.get("codec_name") == codec_name
                    ),
                    None,
                )
                url_info = codec.get("url_info", []) if isinstance(codec, dict) else []
                if not codec or not url_info:
                    continue
                source = url_info[0]
                stream_url = str(source.get("host", "")) + str(codec.get("base_url", "")) + str(
                    source.get("extra", "")
                )
                current_qn = codec.get("current_qn") or quality
                desc = f"{format_name}/{codec_name}/qn{current_qn}"
                return stream_url, desc
        except BILIBILI_ERRORS as exc:
            last_error = exc
    raise RuntimeError(f"No usable Bilibili stream found: {last_error}")


def read_streams(path: Path) -> list[str]:
    if not path.exists():
        raise FileNotFoundError(f"Missing stream list: {path}")

    streams: list[str] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        streams.append(line)
    return streams


def ensure_output_dir(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(f"Cannot create output directory: {path}") from exc


def stream_slug(url: str) -> str:
    parsed = urlparse(url)
    name = parsed.path.strip("/").split("/")[-1] or parsed.netloc or "stream"
    slug = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").lower()
    return slug or "stream"


def clean_name_for_part(source: Path, slug: str, part_number: int) -> str:
    match = PART_TIME_RE.search(source.name)
    if match:
        date = match.group("date")
        hour = match.group("hour")
        minute = match.group("minute")
    else:
        timestamp = time.localtime(source.stat().st_mtime)
        date = time.strftime("%Y-%m-%d", timestamp)
        hour = time.strftime("%H", timestamp)
        minute = time.strftime("%M", timestamp)
    return f"{date}_{hour}-{minute}_{slug}_part{part_number:02d}.mp4"


def cleaned_sources() -> set[str]:
    if not CLEAN_ARCHIVE_FILE.exists():
        return set()
    return {
        line.split("\t", 1)[0]
        for line in CLEAN_ARCHIVE_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }


def remember_cleaned(source: Path, clean_path: Path) -> None:
    with CLEAN_ARCHIVE_FILE.open("a", encoding="utf-8") as archive:
        archive.write(f"{source}\t{clean_path}\n")


def finalize_finished_parts(output_dir: Path, slug: str) -> None:
    clean_dir = output_dir / "视频" / slug
    clean_dir.mkdir(parents=True, exist_ok=True)
    already_cleaned = cleaned_sources()

    sources: list[Path] = []
    for pattern in ("*.mp4.part", "*.fmp4.part", "*.fmp4"):
        sources.extend(output_dir.rglob(pattern))
    sources = sorted(
        {
            path
            for path in sources
            if (output_dir / "视频") not in path.parents and str(path) not in already_cleaned
        },
        key=lambda path: (path.stat().st_mtime, str(path)),
    )
    if not sources:
        return

    existing_count = len(list(clean_dir.glob(f"*_{slug}_part*.mp4")))
    for index, source in enumerate(sources, start=existing_count + 1):
        clean_path = clean_dir / clean_name_for_part(source, slug, index)
        if clean_path.exists():
            remember_cleaned(source, clean_path)
            continue
        print(f"Creating clean mp4: {clean_path}", flush=True)
        result = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(source),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(clean_path),
            ],
            check=False,
        )
        if result.returncode != 0:
            print(f"Could not finalize {source}", file=sys.stderr)
            clean_path.unlink(missing_ok=True)
        else:
            remember_cleaned(source, clean_path)


def build_command(
    url: str,
    output_dir: Path,
    wait_minutes: int,
    live_from_start: bool,
) -> list[str]:
    output_template = str(
        output_dir / "%(uploader|unknown)s/%(title).200B [%(id)s] %(upload_date>%Y-%m-%d)s.%(ext)s"
    )

    live_option = "--live-from-start" if live_from_start else "--no-live-from-start"
    command = [
        sys.executable,
        "-m",
        "yt_dlp",
        live_option,
    ]
    if is_bilibili_live_url(url):
        command.extend(["--compat-options", "allow-unsafe-ext"])
    command.extend(
        [
            "--wait-for-video",
            str(wait_minutes),
            "--no-overwrites",
        ]
    )
    if not is_bilibili_live_url(url):
        command.extend(["--download-archive", str(ARCHIVE_FILE)])
    command.extend(
        [
            "--paths",
            str(output_dir),
            "--merge-output-format",
            "mp4",
            "--output",
            output_template,
            url,
        ]
    )
    return command


def run_command(command: list[str], segment_seconds: int) -> int:
    process = subprocess.Popen(
        command,
        cwd=PROJECT_DIR,
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
        start_new_session=True,
    )

    try:
        return process.wait(timeout=segment_seconds)
    except subprocess.TimeoutExpired:
        print("Segment time reached; finalizing this part...", flush=True)
        os.killpg(process.pid, signal.SIGINT)
        try:
            process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=30)
        return SEGMENT_FINISHED


def build_bilibili_ffmpeg_command(
    stream_url: str,
    clean_dir: Path,
    room_id: int,
    segment_seconds: int,
) -> list[str]:
    output_path = clean_dir / f"{time.strftime('%Y-%m-%d_%H-%M-%S')}_bilibili_{room_id}.mp4"
    return [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "info",
        "-user_agent",
        BILIBILI_API_HEADERS["User-Agent"],
        "-headers",
        f"Referer: {BILIBILI_API_HEADERS['Referer']}\r\n",
        "-reconnect",
        "1",
        "-reconnect_streamed",
        "1",
        "-reconnect_delay_max",
        "3",
        "-i",
        stream_url,
        "-t",
        str(segment_seconds),
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        str(output_path),
    ]


def record_bilibili_stream(url: str, output_dir: Path, wait_minutes: int, segment_seconds: int) -> int:
    room_id = bilibili_room_id(url)
    deadline = time.monotonic() + wait_minutes * 60
    recorded_any = False
    while True:
        try:
            real_room_id = bilibili_real_room_id(room_id)
            info = bilibili_room_info(real_room_id)
            stream_url, stream_desc = choose_bilibili_stream(real_room_id)
            owner = safe_name(info["owner"], f"bilibili_{real_room_id}")
            clean_dir = output_dir / "视频" / owner
            clean_dir.mkdir(parents=True, exist_ok=True)
            print(
                f"Bilibili live: room={real_room_id} owner={owner} stream={stream_desc}",
                flush=True,
            )
            result = run_command(
                build_bilibili_ffmpeg_command(stream_url, clean_dir, real_room_id, segment_seconds),
                segment_seconds + 90,
            )
            if result in {0, SEGMENT_FINISHED}:
                recorded_any = True
                print("Starting the next Bilibili segment...", flush=True)
                time.sleep(5)
                continue
            return result
        except BILIBILI_ERRORS as exc:
            message = str(exc)
            if "not currently live" in message and recorded_any:
                print("Bilibili live ended.", flush=True)
                return 0
            retryable = "not currently live" in message or "API request failed" in message
            if not retryable or time.monotonic() >= deadline:
                print(message, file=sys.stderr)
                return 1
            print(f"{message}; waiting 30 seconds: {url}", flush=True)
            time.sleep(30)


def record_stream(url: str, output_dir: Path, wait_minutes: int, segment_seconds: int) -> int:
    if is_bilibili_live_url(url):
        return record_bilibili_stream(url, output_dir, wait_minutes, segment_seconds)

    slug = stream_slug(url)
    finalize_finished_parts(output_dir, slug)

    while True:
        print(f"Checking: {url}", flush=True)
        result = run_command(
            build_command(url, output_dir, wait_minutes, live_from_start=True),
            segment_seconds,
        )
        if result != 0 and result != SEGMENT_FINISHED:
            print("Retrying from the current live position...", flush=True)
            result = run_command(
                build_command(url, output_dir, wait_minutes, live_from_start=False),
                segment_seconds,
            )

        if result == SEGMENT_FINISHED:
            finalize_finished_parts(output_dir, slug)
            print("Starting the next 30-minute part...", flush=True)
            time.sleep(5)
            continue

        finalize_finished_parts(output_dir, slug)
        return result


def run_once(
    streams: list[str],
    output_dir: Path,
    wait_minutes: int,
    segment_seconds: int,
) -> int:
    if not streams:
        print(f"No streams configured in {STREAMS_FILE}")
        return 0

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    ensure_output_dir(output_dir)

    failures = 0
    for url in streams:
        result = record_stream(url, output_dir, wait_minutes, segment_seconds)
        if result != 0:
            failures += 1
            print(f"recording exited with {result}: {url}", file=sys.stderr)

    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Download live streams to Elements SE.")
    parser.add_argument(
        "--streams",
        type=Path,
        default=STREAMS_FILE,
        help=f"Stream URL list, default: {STREAMS_FILE}",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"Download folder, default: {DEFAULT_OUTPUT_DIR}",
    )
    parser.add_argument(
        "--wait-minutes",
        type=int,
        default=5,
        help="How long yt-dlp should wait when a configured live is not online yet.",
    )
    parser.add_argument(
        "--segment-minutes",
        type=int,
        default=30,
        help="Split live recordings into this many minutes per part.",
    )
    parser.add_argument(
        "--finalize-only",
        action="store_true",
        help="Only create clean mp4 copies from finished .part files.",
    )
    args = parser.parse_args()

    if not args.output_dir.parent.exists():
        print(
            f"Output drive is not mounted: {args.output_dir.parent}",
            file=sys.stderr,
        )
        return 2

    try:
        streams = read_streams(args.streams)
    except OSError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if args.finalize_only:
        for url in streams:
            finalize_finished_parts(args.output_dir, stream_slug(url))
        return 0

    return run_once(streams, args.output_dir, args.wait_minutes, args.segment_minutes * 60)


if __name__ == "__main__":
    raise SystemExit(main())
