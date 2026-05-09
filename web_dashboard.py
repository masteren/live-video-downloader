#!/usr/bin/env python3
"""Small LAN dashboard for the live downloader."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse


PROJECT_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR = Path("/media/masteren/Elements SE/直播下载")
STREAMS_FILE = PROJECT_DIR / "streams.txt"
HOST = "0.0.0.0"
PORT = 8080

NETWORK_SNAPSHOT: dict[str, tuple[float, int, int]] = {}


def run_text(command: list[str]) -> str:
    result = subprocess.run(command, text=True, capture_output=True, check=False)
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


def process_lines() -> list[str]:
    result = subprocess.run(
        ["pgrep", "-af", "live_downloader.py|yt_dlp|ffmpeg"],
        text=True,
        capture_output=True,
        check=False,
    )
    return [line for line in result.stdout.splitlines() if "pgrep -af" not in line]


def latest_files() -> list[dict[str, object]]:
    if not DOWNLOAD_DIR.exists():
        return []
    files = sorted(
        [path for path in DOWNLOAD_DIR.rglob("*") if path.is_file()],
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )[:12]
    items = []
    for path in files:
        stat = path.stat()
        items.append(
            {
                "name": path.name,
                "folder": str(path.parent.relative_to(DOWNLOAD_DIR)),
                "size": stat.st_size,
                "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime)),
            }
        )
    return items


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


def status_payload() -> dict[str, object]:
    return {
        "recorder": service_state("live-video-downloader.service"),
        "timer": service_state("live-video-downloader.timer"),
        "web": service_state("live-video-dashboard.service"),
        "streams": configured_streams(),
        "processes": process_lines(),
        "files": latest_files(),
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
    :root { color-scheme: light; --bg: #f6f7f9; --panel: #fff; --text: #1d232b; --muted: #64707d; --line: #d9dee5; --good: #127a4d; --warn: #a15d00; --bad: #a32929; --blue: #1f5fbf; }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background: var(--bg); color: var(--text); }
    header { padding: 18px 22px; border-bottom: 1px solid var(--line); background: #fff; display: flex; align-items: center; justify-content: space-between; gap: 12px; }
    h1 { margin: 0; font-size: 22px; font-weight: 700; }
    main { padding: 18px; max-width: 1180px; margin: 0 auto; }
    .grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
    .wide { grid-column: span 2; }
    section { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 14px; }
    h2 { margin: 0 0 10px; font-size: 15px; }
    .value { font-size: 26px; font-weight: 700; line-height: 1.1; }
    .sub { color: var(--muted); font-size: 13px; margin-top: 4px; overflow-wrap: anywhere; }
    .status { display: inline-flex; align-items: center; gap: 6px; font-weight: 700; }
    .dot { width: 10px; height: 10px; border-radius: 50%; background: var(--muted); }
    .active .dot, .activating .dot { background: var(--good); }
    .inactive .dot, .failed .dot { background: var(--bad); }
    .controls { display: flex; flex-wrap: wrap; gap: 8px; }
    button { border: 1px solid var(--line); background: #fff; color: var(--text); border-radius: 6px; min-height: 34px; padding: 0 12px; font-weight: 650; cursor: pointer; }
    button.primary { background: var(--blue); border-color: var(--blue); color: #fff; }
    button.danger { border-color: #d8a0a0; color: var(--bad); }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 8px 6px; border-bottom: 1px solid var(--line); vertical-align: top; }
    th { color: var(--muted); font-weight: 700; }
    code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; overflow-wrap: anywhere; }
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
      <section class="wide"><h2>配置链接</h2><div id="streams" class="sub">-</div></section>
      <section class="wide"><h2>资源</h2><div class="value" id="memory">-</div><div class="sub" id="disk">-</div></section>
      <section class="wide"><h2>录制进程</h2><div id="processes" class="sub">-</div></section>
      <section class="wide"><h2>最近文件</h2><table><thead><tr><th>时间</th><th>大小</th><th>位置</th></tr></thead><tbody id="files"></tbody></table></section>
    </div>
  </main>
  <script>
    const fmtBytes = (n) => {
      if (n == null) return '-';
      const units = ['B', 'KB', 'MB', 'GB', 'TB'];
      let value = n, i = 0;
      while (value >= 1024 && i < units.length - 1) { value /= 1024; i++; }
      return `${value.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
    };
    const fmtMbps = (n) => n == null ? '采样中' : `${n.toFixed(2)} Mbps`;
    function setStatus(id, value) {
      const el = document.getElementById(id);
      el.className = `status ${value}`;
      el.querySelector('span:last-child').textContent = value;
    }
    async function refresh() {
      const data = await fetch('/api/status', {cache: 'no-store'}).then(r => r.json());
      document.getElementById('updated').textContent = `更新时间 ${data.time}`;
      setStatus('recorder', data.recorder);
      setStatus('timer', data.timer);
      const net = data.network[0] || {};
      document.getElementById('rx').textContent = fmtMbps(net.rx_mbps);
      document.getElementById('tx').textContent = `上传 ${fmtMbps(net.tx_mbps)} · ${net.name || '-'}`;
      document.getElementById('load').textContent = data.load.load.map(v => v.toFixed(2)).join(' / ');
      document.getElementById('memory').textContent = `${fmtBytes(data.load.memory_used)} / ${fmtBytes(data.load.memory_total)}`;
      document.getElementById('disk').textContent = `磁盘可用 ${fmtBytes(data.load.disk_free)}，已用 ${fmtBytes(data.load.disk_used)}`;
      document.getElementById('streams').innerHTML = data.streams.length ? data.streams.map(s => `<code>${s}</code>`).join('<br>') : '-';
      document.getElementById('processes').innerHTML = data.processes.length ? data.processes.map(p => `<code>${p}</code>`).join('<br>') : '没有录制进程';
      document.getElementById('files').innerHTML = data.files.map(f => `<tr><td>${f.mtime}</td><td>${fmtBytes(f.size)}</td><td><code>${f.folder}/${f.name}</code></td></tr>`).join('');
    }
    document.querySelectorAll('button[data-action]').forEach(btn => {
      btn.addEventListener('click', async () => {
        await fetch(`/api/${btn.dataset.action}`, {method: 'POST'});
        setTimeout(refresh, 700);
      });
    });
    refresh();
    setInterval(refresh, 3000);
  </script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def send_json(self, payload: object, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/":
            body = HTML.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/status":
            self.send_json(status_payload())
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path.startswith("/api/"):
            status, message = control(path.removeprefix("/api/"))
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
