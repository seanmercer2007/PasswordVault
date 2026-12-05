# -*- coding: utf-8 -*-
"""
vault_app.py —— 口令与机密信息存储系统：本地服务与启动器

运行方式：  python vault_app.py          （自动打开浏览器）
可选参数：  --data 目录   --port 端口   --idle 分钟   --no-browser

安全措施
  * 仅监听 127.0.0.1，外部网络无法访问；
  * 每次启动生成随机会话令牌，所有 /api/ 请求必须携带（防止本机其他网页/程序越权调用）；
  * 校验 Host 头（防 DNS 重绑定）；
  * 严格的 CSP、X-Frame-Options、no-store 等响应头；
  * 空闲超时自动锁定。
"""
import argparse
import json
import os
import secrets
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import vault_core as vc

APP_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
WEB_DIR = os.path.join(APP_DIR, "web")
SELF_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))

MIME = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".ico": "image/x-icon"}


def load_author():
    """读取作者信息（班级、姓名、专业），显示在“关于”页面。"""
    p = os.path.join(SELF_DIR, "author.json")
    default = {"class": "XXX", "name": "XXX", "major": "XXX"}
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        default.update({k: str(d[k]) for k in default if k in d})
    except (OSError, ValueError):
        pass
    return default


class AppState:
    def __init__(self, data_dir, idle_minutes, iterations=vc.DEFAULT_ITERATIONS):
        os.makedirs(data_dir, exist_ok=True)
        self.vault = vc.Vault(os.path.join(data_dir, "vault.dat"), iterations=iterations)
        self.token = secrets.token_urlsafe(32)
        self.idle_seconds = int(idle_minutes * 60)
        self.last_active = time.time()
        self.lock = threading.RLock()
        self.author = load_author()
        self.server = None

    def touch(self):
        self.last_active = time.time()

    def check_idle(self):
        if self.vault.unlocked and time.time() - self.last_active > self.idle_seconds:
            self.vault.lock()
            return True
        return False


class Handler(BaseHTTPRequestHandler):
    server_version = "PasswordVault/1.0"
    protocol_version = "HTTP/1.1"
    state: AppState = None

    # 关闭默认访问日志，避免把路径写到控制台
    def log_message(self, fmt, *args):
        pass

    # -------- 通用工具
    def _headers_common(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")

    def _send(self, code, body: bytes, ctype, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self._headers_common()
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _err(self, code, msg, **kw):
        d = {"ok": False, "error": msg}
        d.update(kw)
        self._json(code, d)

    def _host_ok(self):
        host = self.headers.get("Host", "")
        port = self.server.server_address[1]
        return host in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 5 * 1024 * 1024:
            raise ValueError("请求体过大")
        raw = self.rfile.read(n) if n else b"{}"
        return json.loads(raw.decode("utf-8") or "{}")

    # -------- 路由
    def do_GET(self):
        if not self._host_ok():
            return self._err(403, "非法 Host")
        u = urlparse(self.path)
        if u.path.startswith("/api/"):
            return self._api("GET", u)
        return self._static(u.path)

    def do_POST(self):
        if not self._host_ok():
            return self._err(403, "非法 Host")
        u = urlparse(self.path)
        if not u.path.startswith("/api/"):
            return self._err(404, "未找到")
        return self._api("POST", u)

    def _static(self, path):
        if path in ("", "/"):
            path = "/index.html"
        name = os.path.normpath(path.lstrip("/"))
        full = os.path.normpath(os.path.join(WEB_DIR, name))
        # 防路径穿越
        if not (full == WEB_DIR or full.startswith(WEB_DIR + os.sep)) or not os.path.isfile(full):
            return self._err(404, "未找到")
        ext = os.path.splitext(full)[1].lower()
        with open(full, "rb") as f:
            self._send(200, f.read(), MIME.get(ext, "application/octet-stream"))

    def _api(self, method, u):
        st = self.state
        if not secrets.compare_digest(self.headers.get("X-Token", "").encode("utf-8", "replace"), st.token.encode("utf-8")):
            return self._err(401, "令牌无效")
        path = u.path
        qs = parse_qs(u.query)
        try:
            with st.lock:
                if st.check_idle():
                    pass  # 已因空闲被锁定，下面按“未解锁”处理
                data = self._body() if method == "POST" else {}
                return self._dispatch(method, path, qs, data)
        except vc.VaultLocked as e:
            return self._err(429, str(e), locked_seconds=e.seconds)
        except vc.WrongPassword as e:
            return self._err(401, str(e), fails=st.vault.failed_attempts())
        except vc.VaultNotUnlocked:
            return self._err(401, "保险箱已锁定", locked=True)
        except vc.VaultError as e:
            return self._err(400, str(e))
        except (ValueError, KeyError, TypeError) as e:
            return self._err(400, f"请求参数错误: {e}")

    def _dispatch(self, method, path, qs, d):
        st, v = self.state, self.state.vault
        if method == "GET" and path == "/api/status":
            return self._json(200, {"ok": True, "exists": v.exists(), "unlocked": v.unlocked,
                                    "locked_seconds": v.lock_remaining() if v.exists() else 0,
                                    "fails": v.failed_attempts() if v.exists() else 0,
                                    "idle_seconds": st.idle_seconds,
                                    "remaining_idle": max(0, int(st.idle_seconds - (time.time() - st.last_active))) if v.unlocked else 0,
                                    "author": st.author,
                                    "count": len(v.entries) if v.unlocked else None})
        if method == "POST" and path == "/api/setup":
            v.create(str(d.get("master", "")))
            st.touch()
            return self._json(200, {"ok": True})
        if method == "POST" and path == "/api/unlock":
            v.unlock(str(d.get("master", "")))
            st.touch()
            return self._json(200, {"ok": True})
        if method == "POST" and path == "/api/lock":
            v.lock()
            return self._json(200, {"ok": True})
        if method == "POST" and path == "/api/strength":
            return self._json(200, {"ok": True, **vc.estimate_strength(str(d.get("password", "")))})
        if method == "POST" and path == "/api/generate":
            pw = vc.generate_password(int(d.get("length", 16)), bool(d.get("upper", True)),
                                      bool(d.get("lower", True)), bool(d.get("digits", True)),
                                      bool(d.get("symbols", True)), bool(d.get("no_ambiguous", False)))
            return self._json(200, {"ok": True, "password": pw, **vc.estimate_strength(pw)})
        if method == "POST" and path == "/api/quit":
            self._json(200, {"ok": True})
            v.lock()
            threading.Thread(target=st.server.shutdown, daemon=True).start()
            return

        # 以下接口必须已解锁
        if not v.unlocked:
            raise vc.VaultNotUnlocked()
        st.touch()
        if method == "POST" and path == "/api/ping":
            return self._json(200, {"ok": True})
        if method == "GET" and path == "/api/entries":
            q = (qs.get("q") or [""])[0]
            cat = (qs.get("category") or [""])[0]
            items = []
            for e in v.search(q, cat):
                items.append({"id": e["id"], "title": e["title"], "username": e["username"], "url": e["url"],
                              "category": e["category"], "updated": e["updated"],
                              "level": vc.estimate_strength(e["password"])["level"]})
            return self._json(200, {"ok": True, "items": items, "categories": v.categories(), "total": len(v.entries)})
        if method == "GET" and path == "/api/entry":
            return self._json(200, {"ok": True, "entry": v.get_entry((qs.get("id") or [""])[0])})
        if method == "POST" and path == "/api/entry":
            fields = {k: str(d.get(k, "")) for k in ("title", "username", "password", "url", "notes", "category")}
            for k, lim in (("title", 200), ("username", 200), ("password", 1000), ("url", 500),
                           ("notes", 5000), ("category", 50)):
                if len(fields[k]) > lim:
                    raise ValueError(f"{k} 过长")
            if d.get("id"):
                e = v.update_entry(str(d["id"]), **fields)
            else:
                e = v.add_entry(**fields)
            return self._json(200, {"ok": True, "id": e["id"]})
        if method == "POST" and path == "/api/entry/delete":
            v.delete_entry(str(d.get("id", "")))
            return self._json(200, {"ok": True})
        if method == "POST" and path == "/api/change_master":
            v.change_master(str(d.get("old", "")), str(d.get("new", "")))
            return self._json(200, {"ok": True})
        if method == "GET" and path == "/api/export":
            data = v.export_bytes()
            return self._send(200, data, "application/octet-stream",
                              {"Content-Disposition": 'attachment; filename="vault-backup.pwv"'})
        if method == "POST" and path == "/api/import":
            v.import_bytes(str(d.get("content", "")).encode("utf-8"))
            return self._json(200, {"ok": True})
        return self._err(404, "未找到接口")


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # 浏览器关闭页面/刷新时会主动断开连接，属于正常现象，不打印堆栈
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError, ConnectionAbortedError)):
            return
        super().handle_error(request, client_address)


def make_server(data_dir, port=0, idle_minutes=5, iterations=vc.DEFAULT_ITERATIONS):
    state = AppState(data_dir, idle_minutes, iterations)
    handler = type("BoundHandler", (Handler,), {"state": state})
    srv = QuietServer(("127.0.0.1", port), handler)
    state.server = srv
    return srv, state


def default_data_dir():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "PasswordVault")


def main():
    ap = argparse.ArgumentParser(description="口令与机密信息存储系统")
    ap.add_argument("--data", default=default_data_dir(), help="数据目录（保险箱文件存放位置）")
    ap.add_argument("--port", type=int, default=0, help="监听端口，0 表示自动选择")
    ap.add_argument("--idle", type=float, default=5, help="空闲自动锁定时间（分钟）")
    ap.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    a = ap.parse_args()
    srv, state = make_server(a.data, a.port, a.idle)
    port = srv.server_address[1]
    url = f"http://127.0.0.1:{port}/?t={state.token}"
    print("=" * 60)
    print(" 口令与机密信息存储系统 已启动")
    print(f" 数据目录：{a.data}")
    print(f" 访问地址：{url}")
    print(" 关闭本窗口或在网页中点击“退出程序”即可结束。")
    print("=" * 60)
    if not a.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        state.vault.lock()
        srv.server_close()


if __name__ == "__main__":
    main()
