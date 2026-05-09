#!/usr/bin/env python3
"""Download configured live streams to the Elements SE drive."""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent
STREAMS_FILE = PROJECT_DIR / "streams.txt"
DEFAULT_OUTPUT_DIR = Path("/media/masteren/Elements SE/直播下载")
ARCHIVE_FILE = PROJECT_DIR / "downloaded.txt"
LOG_DIR = PROJECT_DIR / "logs"
SEGMENT_FINISHED = 124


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
    return [
        sys.executable,
        "-m",
        "yt_dlp",
        live_option,
        "--wait-for-video",
        str(wait_minutes),
        "--no-overwrites",
        "--download-archive",
        str(ARCHIVE_FILE),
        "--paths",
        str(output_dir),
        "--merge-output-format",
        "mp4",
        "--output",
        output_template,
        url,
    ]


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
            print("Starting the next 30-minute part...", flush=True)
            time.sleep(5)
            continue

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

    return run_once(streams, args.output_dir, args.wait_minutes, args.segment_minutes * 60)


if __name__ == "__main__":
    raise SystemExit(main())
