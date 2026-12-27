#!/usr/bin/env python3
"""轻量 Python Web 服务：健康检查 + 状态页 + 带令牌保护的 pip3 包管理接口。

环境变量：
  PORT         监听端口（DeployVera 会自动注入，默认 8000）
  ADMIN_TOKEN  管理令牌。pip 安装接口必须带请求头 X-Admin-Token: <令牌>。
               未设置时 pip 安装接口禁用（防止公网任意装包）。
"""
import json
import os
import platform
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

START = time.time()
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")


def run(cmd, timeout=120):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)[-4000:]


def pip_list():
    code, out = run([sys.executable, "-m", "pip", "list", "--format=json"], 60)
    try:
        return json.loads(out) if code == 0 else []
    except Exception:
        return []


class Handler(BaseHTTPRequestHandler):
    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _html(self, text):
        body = text.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/health"):
            up = int(time.time() - START)
            self._html(
                f"<h1>Python Docker 运行中</h1>"
                f"<p>Python {platform.python_version()} · {platform.system()} {platform.machine()}</p>"
                f"<p>已运行 {up} 秒 · pip3 可用</p>"
                f"<p>接口：<a href='/api/status'>/api/status</a> · "
                f"<a href='/api/pip/list'>/api/pip/list</a></p>"
            )
        elif path == "/api/status":
            self._json({
                "ok": True,
                "python": platform.python_version(),
                "platform": platform.platform(),
                "uptime_seconds": int(time.time() - START),
                "pip_install_enabled": bool(ADMIN_TOKEN),
            })
        elif path == "/api/pip/list":
            self._json({"packages": pip_list()})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        if path != "/api/pip/install":
            return self._json({"error": "not found"}, 404)
        if not ADMIN_TOKEN:
            return self._json({"error": "ADMIN_TOKEN 未设置，pip 安装接口已禁用"}, 403)
        if self.headers.get("X-Admin-Token") != ADMIN_TOKEN:
            return self._json({"error": "令牌错误"}, 401)
        length = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
            pkgs = data["packages"]
            assert isinstance(pkgs, list) and pkgs and all(
                isinstance(p, str) and p.replace("-", "").replace("_", "").replace(".", "").replace("=", "").replace("<", "").replace(">", "").isalnum()
                for p in pkgs
            )
        except Exception:
            return self._json({"error": "请求体应为 {\"packages\": [\"requests\", ...]}"}, 400)
        code, out = run([sys.executable, "-m", "pip", "install", "--no-cache-dir", *pkgs], 300)
        self._json({"ok": code == 0, "output": out}, 200 if code == 0 else 500)

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print(f"listening on 0.0.0.0:{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
