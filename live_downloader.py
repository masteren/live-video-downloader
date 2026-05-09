#!/usr/bin/env python3
"""Download configured live streams to the Elements SE drive."""

from __future__ import annotations

import argparse
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse


PROJECT_DIR = Path(__file__).resolve().parent
STREAMS_FILE = PROJECT_DIR / "streams.txt"
DEFAULT_OUTPUT_DIR = Path("/media/masteren/Elements SE/直播下载")
CLEAN_OUTPUT_DIR = DEFAULT_OUTPUT_DIR / "视频"
ARCHIVE_FILE = PROJECT_DIR / "downloaded.txt"
CLEAN_ARCHIVE_FILE = PROJECT_DIR / "cleaned-parts.txt"
LOG_DIR = PROJECT_DIR / "logs"
SEGMENT_FINISHED = 124
PART_TIME_RE = re.compile(r"(?P<date>\d{4}-\d{2}-\d{2}) (?P<hour>\d{2})_(?P<minute>\d{2})")


def is_bilibili_live_url(url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    return host == "live.bilibili.com" or host.endswith(".live.bilibili.com")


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


def record_stream(url: str, output_dir: Path, wait_minutes: int, segment_seconds: int) -> int:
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
            print(f"yt-dlp exited with {result}: {url}", file=sys.stderr)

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
