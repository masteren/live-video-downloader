#!/usr/bin/env python3
"""Small LAN dashboard for the live downloader."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import urllib.error
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from live_downloader import (
    bilibili_real_room_id,
    bilibili_room_id,
    bilibili_room_info,
    choose_bilibili_stream,
    is_bilibili_live_url,
)


PROJECT_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR = Path("/media/masteren/Elements SE/直播下载")
STREAMS_FILE = PROJECT_DIR / "streams.txt"
HOST = "0.0.0.0"
PORT = 8080

NETWORK_SNAPSHOT: dict[str, tuple[float, int, int]] = {}
BILIBILI_ERRORS = (RuntimeError, TimeoutError, urllib.error.URLError)


def run_text(command: list[str], timeout: int = 10) -> str:
    result = subprocess.run(
        command,
        text=True,
        capture_output=True,
        check=False,
        timeout=timeout,
    )
    return result.stdout.strip() or result.stderr.strip()


def service_state(name: str) -> str:
    state = run_text(["systemctl", "--user", "is-active", name])
    return state or "unknown"


def configured_streams() -> list[str]:
    if not STREAMS_FILE.exists():
        return []
    streams = []
    for raw_line in STREAMS_FILE.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line and not line.startswith("#"):
            streams.append(line)
    return streams


def write_streams(streams: list[str]) -> None:
    unique_streams = []
    for stream in streams:
        cleaned = stream.strip()
        if cleaned and cleaned not in unique_streams:
            unique_streams.append(cleaned)
    body = [
        "# Put one live/video/channel URL per line.",
        "# Lines starting with # are ignored.",
        "#",
        "# Examples:",
        "# https://www.youtube.com/watch?v=LIVE_VIDEO_ID",
        "# https://www.youtube.com/@CHANNEL_NAME/live",
        "",
        *unique_streams,
        "",
    ]
    STREAMS_FILE.write_text("\n".join(body), encoding="utf-8")


def validate_stream(url: str) -> dict[str, object]:
    url = url.strip()
    if not url:
        return {"ok": False, "reason": "空链接", "message": "请输入直播间或视频链接"}

    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return {"ok": False, "reason": "格式错误", "message": "链接需要以 http:// 或 https:// 开头"}

    if is_bilibili_live_url(url):
        try:
            room_id = bilibili_room_id(url)
            real_room_id = bilibili_real_room_id(room_id)
            info = bilibili_room_info(real_room_id)
            _, stream_desc = choose_bilibili_stream(real_room_id)
            return {
                "ok": True,
                "reason": "可用",
                "message": (
                    f"B站直播间 {real_room_id} 正在直播，主播 {info['owner']}，"
                    f"可用流 {stream_desc}"
                ),
            }
        except BILIBILI_ERRORS as exc:
            message = str(exc)
            if "numeric room id" in message:
                return {"ok": False, "reason": "格式错误", "message": "B站链接里没有数字直播间号"}
            if "not currently live" in message:
                return {"ok": False, "reason": "未开播", "message": "B站直播间有效，但当前没有直播"}
            if "encrypted" in message or "requires access" in message:
                return {"ok": False, "reason": "需要权限", "message": "这个 B站直播间可能需要权限或被加密"}
            if "No usable Bilibili stream" in message:
                return {"ok": False, "reason": "无可用流", "message": "B站返回了直播状态，但没有可录制的视频流"}
            if "API request failed" in message:
                return {"ok": False, "reason": "网络问题", "message": "连接 B站 API 失败，稍后再试"}
            return {"ok": False, "reason": "检测失败", "message": message[-300:]}

    command = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--simulate",
        "--skip-download",
        "--no-wait-for-video",
    ]
    host = parsed.netloc.lower()
    if host == "live.bilibili.com" or host.endswith(".live.bilibili.com"):
        command.extend(["--compat-options", "allow-unsafe-ext"])
    command.append(url)

    try:
        result = subprocess.run(
            command,
            cwd=PROJECT_DIR,
            text=True,
            capture_output=True,
            check=False,
            timeout=25,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "reason": "检测超时", "message": "平台响应太慢，稍后再试"}

    combined = "\n".join([result.stdout.strip(), result.stderr.strip()]).strip()
    output = combined.splitlines()
    important = [
        line
        for line in output
        if "ERROR:" in line or "WARNING:" in line or "not currently live" in line
    ]
    message = (important or output or ["OK"])[-1]
    if result.returncode == 0:
        return {"ok": True, "reason": "可用", "message": "链接可解析，当前可以下载或等待直播"}

    lower_output = combined.lower()
    if "not currently live" in lower_output or "is not live" in lower_output:
        reason = "未开播"
        user_message = "链接有效，但主播当前没有直播"
    elif "does not exist" in lower_output or "not found" in lower_output or "404" in lower_output:
        reason = "频道不存在"
        user_message = "平台返回频道不存在，可能是链接写错或频道已改名"
    elif "unsupported url" in lower_output or "unsupported site" in lower_output:
        reason = "平台不支持"
        user_message = "yt-dlp 暂不支持这个链接或平台"
    elif "login" in lower_output or "private" in lower_output or "subscriber" in lower_output:
        reason = "需要权限"
        user_message = "可能需要登录、订阅或额外权限才能访问"
    elif (
        "timed out" in lower_output
        or "connection" in lower_output
        or "network" in lower_output
        or "temporary failure" in lower_output
        or "unable to download" in lower_output
    ):
        reason = "网络问题"
        user_message = "网络连接或平台请求失败，稍后再试"
    else:
        reason = "检测失败"
        user_message = "yt-dlp 无法解析这个链接"
    return {"ok": False, "reason": reason, "message": user_message, "detail": message[-500:]}


def format_elapsed(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds} 秒"
    minutes, sec = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} 分 {sec:02d} 秒"
    hours, minute = divmod(minutes, 60)
    return f"{hours} 小时 {minute:02d} 分"


def stream_label(url: str | None) -> str:
    if not url:
        return "录制任务"
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = parsed.path.strip("/")
    if host == "live.bilibili.com" and path:
        return f"Bilibili 直播间 {path.split('/')[0]}"
    if host.endswith("twitch.tv") and path:
        return f"Twitch {path.split('/')[0]}"
    if path:
        return f"{host} / {path[:48]}"
    return host or "直播链接"


def command_parts(command: str) -> list[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def first_url(parts: list[str]) -> str | None:
    for part in parts:
        if part.startswith(("http://", "https://")):
            return part
    return None


def bilibili_target_from_output(parts: list[str]) -> str | None:
    for part in reversed(parts):
        if "/直播下载/" not in part:
            continue
        path = Path(part.removeprefix("file:"))
        match = re.search(r"_bilibili_(\d+)\.mp4$", path.name)
        if match:
            return f"Bilibili 直播间 {match.group(1)}"
    return None


def output_path_from_command(command: str) -> Path | None:
    match = re.search(r"(?:file:)?(/media/.*?\.(?:mp4|mkv|ts|flv|fmp4)(?:\.part)?)", command)
    if not match:
        return None
    return Path(match.group(1).removeprefix("file:"))


def target_from_output_path(path: Path) -> str:
    match = re.search(r"_bilibili_(\d+)\.mp4$", path.name)
    if match:
        return f"Bilibili 直播间 {match.group(1)}"
    if path.parent.name:
        return path.parent.name
    return "整理视频文件"


def process_rows() -> list[dict[str, object]]:
    result = subprocess.run(
        ["ps", "-eo", "pid=,etimes=,pcpu=,pmem=,args=", "ww"],
        text=True,
        capture_output=True,
        check=False,
    )
    rows: list[dict[str, object]] = []
    for line in result.stdout.splitlines():
        stripped = line.strip()
        if not stripped or "ps -eo" in stripped:
            continue
        columns = stripped.split(None, 4)
        if len(columns) < 5:
            continue
        pid, elapsed, cpu, mem, command = columns
        if "live_downloader.py" not in command and "yt_dlp" not in command and "ffmpeg" not in command:
            continue
        if "web_dashboard.py" in command:
            continue

        parts = command_parts(command)
        url = first_url(parts)
        role = "录制器"
        target = "调度录制任务"
        detail = "分段、等待开播、整理文件"
        if "yt_dlp" in command:
            role = "下载器"
            target = stream_label(url)
            detail = "正在连接或下载直播流"
        elif "ffmpeg" in command:
            role = "封装器"
            output_path = output_path_from_command(command)
            if output_path:
                target = target_from_output_path(output_path)
                detail = f"写入 {output_path.name}"
            else:
                target = bilibili_target_from_output(parts) or "整理视频文件"
                detail = "正在生成 MP4"

        rows.append(
            {
                "pid": int(pid),
                "role": role,
                "target": target,
                "detail": detail,
                "elapsed": format_elapsed(int(float(elapsed))),
                "cpu": float(cpu),
                "memory": float(mem),
            }
        )
    rows.sort(key=lambda row: (str(row["role"]) != "录制器", int(row["pid"])))
    return rows


def format_mtime(path: Path) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(path.stat().st_mtime))


def folder_summary() -> list[dict[str, object]]:
    if not DOWNLOAD_DIR.exists():
        return []
    folders = [path for path in DOWNLOAD_DIR.iterdir() if path.is_dir()]
    folders.sort(key=lambda path: (path.name != "视频", path.name.lower()))
    summaries = []
    for folder in folders:
        files = [path for path in folder.rglob("*") if path.is_file()]
        size = sum(path.stat().st_size for path in files)
        mtime = max((path.stat().st_mtime for path in files), default=folder.stat().st_mtime)
        summaries.append(
            {
                "name": folder.name,
                "file_count": len(files),
                "size": size,
                "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(mtime)),
            }
        )
    return summaries


def safe_folder(folder: str) -> Path:
    target = (DOWNLOAD_DIR / folder).resolve()
    root = DOWNLOAD_DIR.resolve()
    if target != root and root not in target.parents:
        raise ValueError("invalid folder")
    return target


def list_folder(folder: str) -> dict[str, object]:
    target = safe_folder(folder)
    if not target.exists() or not target.is_dir():
        return {"folder": folder, "dirs": [], "files": []}

    dirs = []
    files = []
    for path in sorted(target.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower())):
        stat = path.stat()
        item = {
            "name": path.name,
            "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime)),
        }
        if path.is_dir():
            rel = str(path.relative_to(DOWNLOAD_DIR))
            item["folder"] = rel
            item["file_count"] = len([child for child in path.rglob("*") if child.is_file()])
            dirs.append(item)
        else:
            item["size"] = stat.st_size
            files.append(item)
    return {"folder": folder, "dirs": dirs, "files": files}


def network_speed() -> list[dict[str, object]]:
    now = time.monotonic()
    speeds = []
    for iface in Path("/sys/class/net").iterdir():
        name = iface.name
        if name == "lo":
            continue
        rx_path = iface / "statistics" / "rx_bytes"
        tx_path = iface / "statistics" / "tx_bytes"
        if not rx_path.exists() or not tx_path.exists():
            continue
        rx = int(rx_path.read_text())
        tx = int(tx_path.read_text())
        old = NETWORK_SNAPSHOT.get(name)
        NETWORK_SNAPSHOT[name] = (now, rx, tx)
        if not old:
            speeds.append({"name": name, "rx_mbps": None, "tx_mbps": None})
            continue
        old_time, old_rx, old_tx = old
        elapsed = max(now - old_time, 0.001)
        speeds.append(
            {
                "name": name,
                "rx_mbps": (rx - old_rx) * 8 / elapsed / 1_000_000,
                "tx_mbps": (tx - old_tx) * 8 / elapsed / 1_000_000,
            }
        )
    return speeds


def load_info() -> dict[str, object]:
    load1, load5, load15 = os.getloadavg()
    memory = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, value = line.split(":", 1)
        memory[key] = int(value.strip().split()[0]) * 1024
    total = memory.get("MemTotal", 0)
    available = memory.get("MemAvailable", 0)
    disk = shutil.disk_usage(DOWNLOAD_DIR if DOWNLOAD_DIR.exists() else PROJECT_DIR)
    return {
        "load": [load1, load5, load15],
        "memory_total": total,
        "memory_used": max(total - available, 0),
        "disk_total": disk.total,
        "disk_used": disk.used,
        "disk_free": disk.free,
    }


def journal_logs() -> list[str]:
    output = run_text(
        [
            "journalctl",
            "--user",
            "-u",
            "live-video-downloader.service",
            "-u",
            "live-video-dashboard.service",
            "-n",
            "180",
            "--no-pager",
            "--output",
            "short-iso",
        ],
        timeout=10,
    )
    if not output or output.strip() == "-- No entries --" or "No journal files were found" in output:
        output = "\n\n".join(
            [
                run_text(["systemctl", "--user", "status", "live-video-downloader.service", "--no-pager"]),
                run_text(["systemctl", "--user", "status", "live-video-dashboard.service", "--no-pager"]),
            ]
        )
    return output.splitlines()[-180:] if output else []


def status_payload() -> dict[str, object]:
    return {
        "recorder": service_state("live-video-downloader.service"),
        "timer": service_state("live-video-downloader.timer"),
        "web": service_state("live-video-dashboard.service"),
        "streams": configured_streams(),
        "processes": process_rows(),
        "folders": folder_summary(),
        "network": network_speed(),
        "load": load_info(),
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def control(action: str) -> tuple[int, str]:
    commands: dict[str, list[list[str]]] = {
        "start-recorder": [["systemctl", "--user", "start", "live-video-downloader.service"]],
        "stop-recorder": [
            ["systemctl", "--user", "stop", "live-video-downloader.service"],
            ["systemctl", "--user", "reset-failed", "live-video-downloader.service"],
        ],
        "start-timer": [["systemctl", "--user", "start", "live-video-downloader.timer"]],
        "stop-timer": [["systemctl", "--user", "stop", "live-video-downloader.timer"]],
    }
    action_commands = commands.get(action)
    if not action_commands:
        return HTTPStatus.BAD_REQUEST, "unknown action"
    output = "ok"
    for command in action_commands:
        result = subprocess.run(command, text=True, capture_output=True, check=False)
        output = result.stdout.strip() or result.stderr.strip() or output
        if result.returncode != 0:
            return HTTPStatus.INTERNAL_SERVER_ERROR, output
    return HTTPStatus.OK, output


HTML = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Live Downloader</title>
  <style>
    :root { color-scheme: light; --bg: #f6f7f9; --panel: #fff; --text: #1d232b; --muted: #64707d; --line: #d9dee5; --good: #127a4d; --bad: #a32929; --blue: #1f5fbf; --soft: #eef3fb; }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background: var(--bg); color: var(--text); }
    header { padding: 18px 22px; border-bottom: 1px solid var(--line); background: #fff; display: flex; align-items: center; justify-content: space-between; gap: 12px; }
    h1 { margin: 0; font-size: 22px; font-weight: 700; }
    main { padding: 18px; max-width: 1240px; margin: 0 auto; }
    .grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
    .wide { grid-column: span 2; }
    .full { grid-column: 1 / -1; }
    section { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 14px; }
    h2 { margin: 0 0 10px; font-size: 15px; }
    .value { font-size: 26px; font-weight: 700; line-height: 1.1; }
    .sub { color: var(--muted); font-size: 13px; margin-top: 4px; overflow-wrap: anywhere; }
    .status { display: inline-flex; align-items: center; gap: 6px; font-weight: 700; }
    .dot { width: 10px; height: 10px; border-radius: 50%; background: var(--muted); }
    .active .dot, .activating .dot { background: var(--good); }
    .inactive .dot, .failed .dot { background: var(--bad); }
    .controls, .row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
    button { border: 1px solid var(--line); background: #fff; color: var(--text); border-radius: 6px; min-height: 34px; padding: 0 12px; font-weight: 650; cursor: pointer; }
    button.primary { background: var(--blue); border-color: var(--blue); color: #fff; }
    button.danger { border-color: #d8a0a0; color: var(--bad); }
    input { min-height: 34px; border: 1px solid var(--line); border-radius: 6px; padding: 0 10px; font: inherit; }
    input.url { flex: 1 1 360px; min-width: 220px; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 8px 6px; border-bottom: 1px solid var(--line); vertical-align: top; }
    th { color: var(--muted); font-weight: 700; }
    code, pre { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; overflow-wrap: anywhere; }
    pre { margin: 0; max-height: 360px; overflow: auto; background: #111821; color: #dce6f0; border-radius: 6px; padding: 10px; white-space: pre-wrap; }
    .process-list { display: grid; gap: 8px; }
    .process-card { border: 1px solid var(--line); border-radius: 8px; padding: 10px; background: #fbfcfe; }
    .process-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 6px; }
    .process-title { font-weight: 750; overflow-wrap: anywhere; }
    .badge { flex: 0 0 auto; border: 1px solid var(--line); border-radius: 999px; padding: 2px 8px; font-size: 12px; font-weight: 700; color: var(--blue); background: var(--soft); }
    .metrics { display: flex; flex-wrap: wrap; gap: 8px; color: var(--muted); font-size: 12px; }
    .empty { color: var(--muted); padding: 12px 0; }
    .folders { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 10px; }
    .folder { border: 1px solid var(--line); background: var(--soft); border-radius: 8px; padding: 12px; cursor: pointer; }
    .folder strong { display: block; margin-bottom: 6px; }
    .message { min-height: 20px; color: var(--muted); }
    .ok { color: var(--good); }
    .no { color: var(--bad); }
    @media (max-width: 860px) { .grid { grid-template-columns: 1fr; } .wide { grid-column: auto; } header { align-items: flex-start; flex-direction: column; } }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Live Downloader</h1>
      <div class="sub" id="updated">加载中</div>
    </div>
    <div class="controls">
      <button class="primary" data-action="start-recorder">开始录制</button>
      <button class="danger" data-action="stop-recorder">停止录制</button>
      <button data-action="start-timer">开启自动检查</button>
      <button data-action="stop-timer">关闭自动检查</button>
    </div>
  </header>
  <main>
    <div class="grid">
      <section><h2>录制服务</h2><div id="recorder" class="status"><span class="dot"></span><span>-</span></div><div class="sub">当前录制进程状态</div></section>
      <section><h2>自动检查</h2><div id="timer" class="status"><span class="dot"></span><span>-</span></div><div class="sub">systemd timer</div></section>
      <section><h2>下载速度</h2><div class="value" id="rx">-</div><div class="sub" id="tx">上传 -</div></section>
      <section><h2>系统负载</h2><div class="value" id="load">-</div><div class="sub">1 / 5 / 15 分钟</div></section>
      <section class="wide"><h2>资源</h2><div class="value" id="memory">-</div><div class="sub" id="disk">-</div></section>
      <section class="wide"><h2>录制进程</h2><div id="processes" class="sub">-</div></section>

      <section class="full">
        <h2>配置链接</h2>
        <div class="row">
          <input class="url" id="new-stream" placeholder="https://www.twitch.tv/channel">
          <button id="validate-new">检测</button>
          <button class="primary" id="add-stream">添加</button>
        </div>
        <div class="message" id="stream-message"></div>
        <table>
          <thead><tr><th>链接</th><th>检测结果</th><th>操作</th></tr></thead>
          <tbody id="streams"></tbody>
        </table>
      </section>

      <section class="full">
        <h2>文件夹</h2>
        <div class="folders" id="folders"></div>
      </section>

      <section class="full">
        <h2 id="folder-title">文件</h2>
        <table>
          <thead><tr><th>名称</th><th>大小/数量</th><th>更新时间</th></tr></thead>
          <tbody id="folder-files"></tbody>
        </table>
      </section>

      <section class="full">
        <h2>日志</h2>
        <div class="controls"><button id="refresh-logs">刷新日志</button></div>
        <pre id="logs">加载中</pre>
      </section>
    </div>
  </main>
  <script>
    let currentFolder = '';
    let streamValidation = {};
    const fmtBytes = (n) => {
      if (n == null) return '-';
      const units = ['B', 'KB', 'MB', 'GB', 'TB'];
      let value = n, i = 0;
      while (value >= 1024 && i < units.length - 1) { value /= 1024; i++; }
      return `${value.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
    };
    const fmtMbps = (n) => n == null ? '采样中' : `${n.toFixed(2)} Mbps`;
    const escapeHtml = (s) => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    function setStatus(id, value) {
      const el = document.getElementById(id);
      el.className = `status ${value}`;
      el.querySelector('span:last-child').textContent = value;
    }
    async function api(path, options = {}) {
      const response = await fetch(path, {cache: 'no-store', ...options});
      const data = await response.json();
      if (!response.ok) throw new Error(data.message || 'request failed');
      return data;
    }
    async function refresh() {
      const data = await api('/api/status');
      document.getElementById('updated').textContent = `更新时间 ${data.time}`;
      setStatus('recorder', data.recorder);
      setStatus('timer', data.timer);
      const net = data.network.find(n => n.name === 'eth0') || data.network[0] || {};
      document.getElementById('rx').textContent = fmtMbps(net.rx_mbps);
      document.getElementById('tx').textContent = `上传 ${fmtMbps(net.tx_mbps)} · ${net.name || '-'}`;
      document.getElementById('load').textContent = data.load.load.map(v => v.toFixed(2)).join(' / ');
      document.getElementById('memory').textContent = `${fmtBytes(data.load.memory_used)} / ${fmtBytes(data.load.memory_total)}`;
      document.getElementById('disk').textContent = `磁盘可用 ${fmtBytes(data.load.disk_free)}，已用 ${fmtBytes(data.load.disk_used)}`;
      renderProcesses(data.processes);
      renderStreams(data.streams);
      renderFolders(data.folders);
    }
    function renderStreams(streams) {
      document.getElementById('streams').innerHTML = streams.map((url, index) => {
        const result = streamValidation[url];
        const resultHtml = result ? `<span class="${result.ok ? 'ok' : 'no'}">${escapeHtml(result.reason || (result.ok ? '可用' : '不可用'))}</span><div class="sub">${escapeHtml(result.message)}</div>${result.detail ? `<div class="sub">${escapeHtml(result.detail)}</div>` : ''}` : '<span class="sub">未检测</span>';
        return `<tr>
          <td><input class="url" id="stream-${index}" value="${escapeHtml(url)}"></td>
          <td>${resultHtml}</td>
          <td class="controls">
            <button onclick="validateExisting(${index})">检测</button>
            <button onclick="saveStream(${index})">保存</button>
            <button class="danger" onclick="removeStream(${index})">删除</button>
          </td>
        </tr>`;
      }).join('');
    }
    function renderFolders(folders) {
      document.getElementById('folders').innerHTML = folders.map(folder => `
        <div class="folder" onclick="openFolder('${encodeURIComponent(folder.name)}')">
          <strong>${escapeHtml(folder.name)}</strong>
          <div class="sub">${folder.file_count} 个文件 · ${fmtBytes(folder.size)}</div>
          <div class="sub">${folder.mtime}</div>
        </div>
      `).join('');
    }
    function renderProcesses(processes) {
      const el = document.getElementById('processes');
      if (!processes.length) {
        el.innerHTML = '<div class="empty">没有录制进程</div>';
        return;
      }
      el.innerHTML = `<div class="process-list">${processes.map(process => `
        <div class="process-card">
          <div class="process-head">
            <div class="process-title">${escapeHtml(process.target)}</div>
            <span class="badge">${escapeHtml(process.role)}</span>
          </div>
          <div class="sub">${escapeHtml(process.detail)}</div>
          <div class="metrics">
            <span>PID ${process.pid}</span>
            <span>运行 ${escapeHtml(process.elapsed)}</span>
            <span>CPU ${Number(process.cpu).toFixed(1)}%</span>
            <span>内存 ${Number(process.memory).toFixed(1)}%</span>
          </div>
        </div>
      `).join('')}</div>`;
    }
    async function openFolder(encodedFolder) {
      currentFolder = decodeURIComponent(encodedFolder || '');
      const data = await api(`/api/files?folder=${encodeURIComponent(currentFolder)}`);
      document.getElementById('folder-title').textContent = currentFolder ? `文件 · ${currentFolder}` : '文件';
      const rows = [
        ...data.dirs.map(dir => `<tr onclick="openFolder('${encodeURIComponent(dir.folder)}')" style="cursor:pointer"><td>[文件夹] ${escapeHtml(dir.name)}</td><td>${dir.file_count} 个文件</td><td>${dir.mtime}</td></tr>`),
        ...data.files.map(file => `<tr><td>${escapeHtml(file.name)}</td><td>${fmtBytes(file.size)}</td><td>${file.mtime}</td></tr>`)
      ];
      document.getElementById('folder-files').innerHTML = rows.join('') || '<tr><td colspan="3" class="sub">空文件夹</td></tr>';
    }
    async function refreshLogs() {
      const data = await api('/api/logs');
      document.getElementById('logs').textContent = data.logs.join('\\n') || '暂无日志';
    }
    async function validateUrl(url) {
      document.getElementById('stream-message').textContent = '检测中...';
      const result = await api('/api/validate', {method: 'POST', body: JSON.stringify({url})});
      document.getElementById('stream-message').textContent = result.ok ? '检测结果：可用' : `检测结果：${result.reason} - ${result.message}`;
      document.getElementById('stream-message').className = `message ${result.ok ? 'ok' : 'no'}`;
      streamValidation[url] = result;
      await refresh();
      return result;
    }
    async function validateExisting(index) {
      const url = document.getElementById(`stream-${index}`).value.trim();
      await validateUrl(url);
    }
    async function saveStream(index) {
      const url = document.getElementById(`stream-${index}`).value.trim();
      await api('/api/streams', {method: 'POST', body: JSON.stringify({action: 'update', index, url})});
      await validateUrl(url);
    }
    async function removeStream(index) {
      await api('/api/streams', {method: 'POST', body: JSON.stringify({action: 'remove', index})});
      await refresh();
    }
    document.getElementById('validate-new').addEventListener('click', async () => {
      await validateUrl(document.getElementById('new-stream').value.trim());
    });
    document.getElementById('add-stream').addEventListener('click', async () => {
      const url = document.getElementById('new-stream').value.trim();
      const result = await validateUrl(url);
      await api('/api/streams', {method: 'POST', body: JSON.stringify({action: 'add', url})});
      document.getElementById('new-stream').value = '';
      document.getElementById('stream-message').textContent = result.ok ? '已添加，检测结果：可用' : `已添加，检测结果：${result.reason}（${result.message}）`;
      await refresh();
    });
    document.getElementById('refresh-logs').addEventListener('click', refreshLogs);
    document.querySelectorAll('button[data-action]').forEach(btn => {
      btn.addEventListener('click', async () => {
        await api(`/api/${btn.dataset.action}`, {method: 'POST'});
        setTimeout(refresh, 700);
      });
    });
    refresh().then(() => openFolder('视频'));
    refreshLogs();
    setInterval(refresh, 3000);
    setInterval(refreshLogs, 15000);
  </script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def read_json(self) -> dict[str, object]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def send_json(self, payload: object, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            body = HTML.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path == "/api/status":
            self.send_json(status_payload())
            return
        if parsed.path == "/api/files":
            folder = parse_qs(parsed.query).get("folder", [""])[0]
            try:
                self.send_json(list_folder(folder))
            except ValueError:
                self.send_json({"message": "invalid folder"}, HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/logs":
            self.send_json({"logs": journal_logs()})
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/streams":
            payload = self.read_json()
            streams = configured_streams()
            action = str(payload.get("action", ""))
            if action == "add":
                url = str(payload.get("url", "")).strip()
                if not url:
                    self.send_json({"message": "empty URL"}, HTTPStatus.BAD_REQUEST)
                    return
                streams.append(url)
            elif action == "update":
                index = int(payload.get("index", -1))
                if index < 0 or index >= len(streams):
                    self.send_json({"message": "invalid index"}, HTTPStatus.BAD_REQUEST)
                    return
                streams[index] = str(payload.get("url", "")).strip()
            elif action == "remove":
                index = int(payload.get("index", -1))
                if index < 0 or index >= len(streams):
                    self.send_json({"message": "invalid index"}, HTTPStatus.BAD_REQUEST)
                    return
                streams.pop(index)
            else:
                self.send_json({"message": "unknown action"}, HTTPStatus.BAD_REQUEST)
                return
            write_streams(streams)
            self.send_json({"streams": configured_streams()})
            return
        if parsed.path == "/api/validate":
            payload = self.read_json()
            self.send_json(validate_stream(str(payload.get("url", ""))))
            return
        if parsed.path.startswith("/api/"):
            status, message = control(parsed.path.removeprefix("/api/"))
            self.send_json({"message": message}, status)
            return
        self.send_error(HTTPStatus.NOT_FOUND)


def main() -> int:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Dashboard listening on http://{HOST}:{PORT}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
