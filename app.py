#!/usr/bin/env python3
"""Python Web 服务：状态页 + pip3 管理 + 文件上传 + 后台任务自动运行/崩溃重启。

环境变量：
  PORT         监听端口（DeployVera 自动注入，默认 8000）
  ADMIN_TOKEN  管理令牌。装包/上传/运行接口必须带请求头 X-Admin-Token。
  AUTO_RUN     启动时自动运行 uploads/ 下的文件名，默认 main_task.py（不存在则跳过）

接口：
  GET  /                      状态页
  GET  /api/status            状态 JSON
  GET  /api/pip/list          已装包列表
  POST /api/pip/install       {"packages":["flask"]}        需令牌
  POST /api/upload?name=x.py  请求体为文件原始内容           需令牌
  GET  /api/files             uploads/ 文件列表
  POST /api/run               {"file":"x.py"} 后台运行      需令牌
  POST /api/stop              {"file":"x.py"} 停止后台任务  需令牌
  GET  /api/logs?file=x.py    查看后台任务日志尾部
后台任务崩溃后自动重启（间隔 5 秒，1 小时内最多重启 20 次防死循环）。
"""
import json
import os
import platform
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

START = time.time()
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
BASE = os.path.dirname(os.path.abspath(__file__))
UPLOADS = os.path.join(BASE, "uploads")
os.makedirs(UPLOADS, exist_ok=True)

tasks = {}          # name -> {"proc": Popen, "restarts": [timestamps], "stop": bool}
tasks_lock = threading.Lock()


def safe_name(name):
    name = os.path.basename(name or "")
    return name if name and all(c.isalnum() or c in "._-" for c in name) else None


def task_worker(name):
    path = os.path.join(UPLOADS, name)
    log_path = os.path.join(UPLOADS, name + ".log")
    while True:
        with tasks_lock:
            t = tasks.get(name)
            if not t or t["stop"]:
                return
            now = time.time()
            t["restarts"] = [x for x in t["restarts"] if now - x < 3600]
            if len(t["restarts"]) >= 20:
                with open(log_path, "a") as f:
                    f.write("\n[watchdog] 1小时内重启超过20次，停止自动重启，请检查代码\n")
                return
            t["restarts"].append(now)
        with open(log_path, "a") as log:
            log.write(f"\n[watchdog] 启动 {name} {time.strftime('%F %T')}\n")
            log.flush()
            proc = subprocess.Popen([sys.executable, "-u", path],
                                    stdout=log, stderr=subprocess.STDOUT, cwd=UPLOADS)
        with tasks_lock:
            if name in tasks:
                tasks[name]["proc"] = proc
        proc.wait()
        with tasks_lock:
            if not tasks.get(name) or tasks[name]["stop"]:
                return
        with open(log_path, "a") as f:
            f.write(f"[watchdog] {name} 退出 code={proc.returncode}，5秒后重启\n")
        time.sleep(5)


def start_task(name):
    with tasks_lock:
        t = tasks.get(name)
        if t and t.get("proc") and t["proc"].poll() is None and not t["stop"]:
            return False, "已在运行"
        tasks[name] = {"proc": None, "restarts": [], "stop": False}
    threading.Thread(target=task_worker, args=(name,), daemon=True).start()
    return True, "已启动，崩溃自动重启"


def stop_task(name):
    with tasks_lock:
        t = tasks.get(name)
        if not t:
            return False, "任务不存在"
        t["stop"] = True
        proc = t.get("proc")
    if proc and proc.poll() is None:
        proc.terminate()
    return True, "已停止"


def run_cmd(cmd, timeout=120):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)[-4000:]


ADMIN_HTML = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Python Docker 管理</title>
<style>body{font-family:system-ui,sans-serif;max-width:760px;margin:24px auto;padding:0 16px;line-height:1.6}
input,button{font-size:16px;padding:8px;margin:4px 0}button{cursor:pointer}
pre{background:#111;color:#0f0;padding:12px;overflow:auto;max-height:300px;white-space:pre-wrap}
.card{border:1px solid #ccc;border-radius:8px;padding:16px;margin:16px 0}</style></head><body>
<h1>Python Docker 管理面板</h1>
<div id="login" class="card"><h2>登录</h2>
<input type="password" id="token" placeholder="输入管理令牌 ADMIN_TOKEN" style="width:80%">
<button onclick="login()">登录</button><p id="loginmsg"></p></div>
<div id="panel" style="display:none">
<div class="card"><h2>状态</h2><button onclick="status()">刷新状态</button><pre id="out"></pre></div>
<div class="card"><h2>安装 Python 包 (pip3)</h2>
<input id="pkgs" placeholder="如 flask pandas==2.2.0" style="width:70%">
<button onclick="install()">安装</button></div>
<div class="card"><h2>上传文件</h2>
<input type="file" id="file"><button onclick="upload()">上传</button>
<button onclick="files()">文件列表</button></div>
<div class="card"><h2>后台运行</h2>
<input id="runfile" value="main_task.py" style="width:50%">
<button onclick="runTask()">运行</button><button onclick="stopTask()">停止</button>
<button onclick="logs()">看日志</button></div>
</div>
<script>
const out=t=>document.getElementById('out').textContent=typeof t==='string'?t:JSON.stringify(t,null,2);
async function api(path,opt){const r=await fetch(path,opt);const d=await r.json().catch(()=>({}));out(d);return d}
async function login(){const t=document.getElementById('token').value;
 const r=await fetch('/admin/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:t})});
 if(r.ok){document.getElementById('login').style.display='none';document.getElementById('panel').style.display='block';status()}
 else document.getElementById('loginmsg').textContent='令牌错误'}
// 已登录 cookie 时直接进面板
fetch('/api/files').then(r=>{if(r.ok){document.getElementById('login').style.display='none';document.getElementById('panel').style.display='block';status()}});
const status=()=>api('/api/status');
const files=()=>api('/api/files');
const install=()=>{out('安装中，请稍等...');api('/api/pip/install',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({packages:document.getElementById('pkgs').value.trim().split(/\s+/)})})};
async function upload(){const f=document.getElementById('file').files[0];if(!f)return out('先选文件');
 const buf=await f.arrayBuffer();api('/api/upload?name='+encodeURIComponent(f.name),{method:'POST',body:buf})}
const runTask=()=>api('/api/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({file:document.getElementById('runfile').value})});
const stopTask=()=>api('/api/stop',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({file:document.getElementById('runfile').value})});
const logs=()=>api('/api/logs?file='+encodeURIComponent(document.getElementById('runfile').value));
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth(self):
        if not ADMIN_TOKEN:
            self._json({"error": "ADMIN_TOKEN 未设置，管理接口已禁用"}, 403)
            return False
        cookie = self.headers.get("Cookie") or ""
        cookie_token = ""
        for part in cookie.split(";"):
            part = part.strip()
            if part.startswith("admin_token="):
                cookie_token = part[len("admin_token="):]
        if self.headers.get("X-Admin-Token") != ADMIN_TOKEN and cookie_token != ADMIN_TOKEN:
            self._json({"error": "令牌错误"}, 401)
            return False
        return True

    def _body(self):
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))

    def do_GET(self):
        u = urlparse(self.path)
        path, q = u.path, parse_qs(u.query)
        if path == "/admin":
            body = ADMIN_HTML.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path in ("/", "/health"):
            up = int(time.time() - START)
            running = [n for n, t in tasks.items()
                       if t.get("proc") and t["proc"].poll() is None]
            body = (f"<h1>Python Docker 运行中</h1>"
                    f"<p>Python {platform.python_version()} · 已运行 {up} 秒 · pip3 可用</p>"
                    f"<p>后台任务：{running or '无'}</p>"
                    f"<p><a href='/admin'>管理面板（需令牌登录）</a></p><p><a href='/api/status'>/api/status</a> · "
                    f"<a href='/api/pip/list'>/api/pip/list</a> · "
                    f"<a href='/api/files'>/api/files</a></p>").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/status":
            self._json({"ok": True, "python": platform.python_version(),
                        "uptime_seconds": int(time.time() - START),
                        "pip_install_enabled": bool(ADMIN_TOKEN),
                        "tasks": {n: {"running": bool(t.get("proc") and t["proc"].poll() is None),
                                      "restarts_1h": len(t["restarts"])}
                                  for n, t in tasks.items()}})
        elif path == "/api/pip/list":
            if not self._auth():
                return
            code, out = run_cmd([sys.executable, "-m", "pip", "list", "--format=json"], 60)
            try:
                pkgs = json.loads(out) if code == 0 else []
            except Exception:
                pkgs = []
            self._json({"packages": pkgs})
        elif path == "/api/files":
            if not self._auth():
                return
            files = [{"name": f, "size": os.path.getsize(os.path.join(UPLOADS, f))}
                     for f in sorted(os.listdir(UPLOADS))]
            self._json({"files": files})
        elif path == "/api/logs":
            if not self._auth():
                return
            name = safe_name((q.get("file") or [""])[0])
            log_path = os.path.join(UPLOADS, (name or "") + ".log")
            if not name or not os.path.exists(log_path):
                return self._json({"error": "日志不存在"}, 404)
            with open(log_path, errors="replace") as f:
                self._json({"file": name, "log_tail": f.read()[-4000:]})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        u = urlparse(self.path)
        path, q = u.path, parse_qs(u.query)
        if path == "/admin/login":
            try:
                token = json.loads(self._body() or b"{}").get("token", "")
            except Exception:
                token = ""
            if ADMIN_TOKEN and token == ADMIN_TOKEN:
                body = b'{"ok":true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Set-Cookie", f"admin_token={ADMIN_TOKEN}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self._json({"error": "令牌错误"}, 401)
            return
        if not self._auth():
            return
        if path == "/api/pip/install":
            try:
                pkgs = json.loads(self._body() or b"{}")["packages"]
                assert isinstance(pkgs, list) and pkgs and all(
                    isinstance(p, str) and all(c.isalnum() or c in "-_.=<>!~[]" for c in p)
                    for p in pkgs)
            except Exception:
                return self._json({"error": '请求体应为 {"packages":["requests"]}'}, 400)
            code, out = run_cmd([sys.executable, "-m", "pip", "install",
                                 "--no-cache-dir", *pkgs], 300)
            self._json({"ok": code == 0, "output": out}, 200 if code == 0 else 500)
        elif path == "/api/upload":
            name = safe_name((q.get("name") or [""])[0])
            if not name:
                return self._json({"error": "用 ?name=文件名，只允许字母数字 . _ -"}, 400)
            data = self._body()
            if len(data) > 50 * 1024 * 1024:
                return self._json({"error": "文件超过 50MB"}, 413)
            with open(os.path.join(UPLOADS, name), "wb") as f:
                f.write(data)
            self._json({"ok": True, "name": name, "size": len(data)})
        elif path in ("/api/run", "/api/stop"):
            try:
                name = safe_name(json.loads(self._body() or b"{}")["file"])
                assert name and name.endswith(".py")
            except Exception:
                return self._json({"error": '请求体应为 {"file":"x.py"}'}, 400)
            if path == "/api/run" and not os.path.exists(os.path.join(UPLOADS, name)):
                return self._json({"error": "文件不存在，先上传"}, 404)
            ok, msg = start_task(name) if path == "/api/run" else stop_task(name)
            self._json({"ok": ok, "message": msg})
        else:
            self._json({"error": "not found"}, 404)

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


if __name__ == "__main__":
    auto = safe_name(os.environ.get("AUTO_RUN", "main_task.py"))
    if auto and os.path.exists(os.path.join(UPLOADS, auto)):
        start_task(auto)
        print(f"auto-run {auto}", flush=True)
    port = int(os.environ.get("PORT", "8000"))
    print(f"listening on 0.0.0.0:{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
