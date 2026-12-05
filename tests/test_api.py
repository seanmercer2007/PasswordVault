# -*- coding: utf-8 -*-
"""本地服务接口与安全头测试。运行： python -m unittest tests.test_api -v"""
import http.client, json, os, shutil, sys, tempfile, threading, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import vault_app as app
import vault_core as vc


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        cls.srv, cls.st = app.make_server(cls.d, 0, idle_minutes=0.05, iterations=vc.MIN_ITERATIONS)  # 空闲 3 秒
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close()
        shutil.rmtree(cls.d, ignore_errors=True)

    def req(self, method, path, body=None, token=True, host=None, raw=False):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": host or f"127.0.0.1:{self.port}"}
        if token:
            h["X-Token"] = self.st.token
        data = None
        if body is not None:
            data = json.dumps(body); h["Content-Type"] = "application/json"
        c.request(method, path, data, h)
        r = c.getresponse(); b = r.read(); hd = dict(r.getheaders()); c.close()
        if raw:
            return r.status, hd, b
        try:
            return r.status, json.loads(b.decode())
        except ValueError:
            return r.status, b

    def reset(self):
        self.st.vault.lock()
        for f in os.listdir(self.d):
            os.remove(os.path.join(self.d, f))

    # A01 无令牌被拒绝
    def test_token_required(self):
        s, j = self.req("GET", "/api/status", token=False)
        self.assertEqual(s, 401)

    # A02 错误令牌被拒绝
    def test_bad_token(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("GET", "/api/status", headers={"X-Token": "x" * 43})
        self.assertEqual(c.getresponse().status, 401)

    # A03 非法 Host（DNS 重绑定）被拒绝
    def test_host_header(self):
        s, j = self.req("GET", "/api/status", host="evil.example.com")
        self.assertEqual(s, 403)

    # A04 路径穿越
    def test_path_traversal(self):
        for p in ("/../vault_core.py", "/..%2fvault_core.py", "/%2e%2e/vault_core.py", "/../../etc/passwd"):
            s, hd, b = self.req("GET", p, token=False, raw=True)
            self.assertEqual(s, 404, p)
            self.assertNotIn(b"PBKDF2", b)

    # A05 安全响应头
    def test_security_headers(self):
        s, hd, b = self.req("GET", "/", token=False, raw=True)
        self.assertEqual(s, 200)
        low = {k.lower(): v for k, v in hd.items()}
        self.assertIn("default-src 'self'", low["content-security-policy"])
        self.assertEqual(low["x-frame-options"], "DENY")
        self.assertEqual(low["x-content-type-options"], "nosniff")
        self.assertEqual(low["cache-control"], "no-store")

    # A06 完整流程
    def test_full_flow(self):
        self.reset()
        s, j = self.req("GET", "/api/status"); self.assertFalse(j["exists"])
        s, j = self.req("POST", "/api/setup", {"master": "short"}); self.assertEqual(s, 400)
        s, j = self.req("POST", "/api/setup", {"master": "Master#2026"}); self.assertTrue(j["ok"])
        s, j = self.req("POST", "/api/entry", {"title": "邮箱", "username": "a@b.c", "password": "Xk9#mP2$vL7q", "category": "邮箱"})
        eid = j["id"]
        s, j = self.req("GET", "/api/entries?q=" + __import__("urllib.parse").parse.quote("邮")); self.assertEqual(len(j["items"]), 1)
        self.assertNotIn("password", j["items"][0])          # 列表不含口令
        s, j = self.req("GET", f"/api/entry?id={eid}"); self.assertEqual(j["entry"]["password"], "Xk9#mP2$vL7q")
        s, j = self.req("POST", "/api/entry", {"id": eid, "title": "邮箱2", "password": "n"}); self.assertTrue(j["ok"])
        s, j = self.req("POST", "/api/entry/delete", {"id": eid}); self.assertTrue(j["ok"])
        self.req("POST", "/api/lock", {})
        s, j = self.req("GET", "/api/entries"); self.assertEqual(s, 401)   # 锁定后拒绝
        s, j = self.req("POST", "/api/unlock", {"master": "Master#2026"}); self.assertTrue(j["ok"])

    # A07 错误口令 401，反复错误 429
    def test_lockout_api(self):
        self.reset()
        self.req("POST", "/api/setup", {"master": "Master#2026"}); self.req("POST", "/api/lock", {})
        codes = [self.req("POST", "/api/unlock", {"master": "bad%d" % i})[0] for i in range(7)]
        self.assertEqual(codes[:5], [401] * 5)
        self.assertEqual(codes[5], 429)
        s, j = self.req("POST", "/api/unlock", {"master": "Master#2026"})
        self.assertEqual(s, 429); self.assertGreater(j["locked_seconds"], 0)

    # A08 空闲超时自动锁定
    def test_idle_timeout(self):
        self.reset()
        self.req("POST", "/api/setup", {"master": "Master#2026"})
        s, j = self.req("GET", "/api/entries"); self.assertEqual(s, 200)
        time.sleep(3.6)
        s, j = self.req("GET", "/api/entries"); self.assertEqual(s, 401)
        s, j = self.req("GET", "/api/status"); self.assertFalse(j["unlocked"])

    # A09 XSS 载荷按原样保存/返回（前端使用 textContent 渲染）
    def test_xss_payload_roundtrip(self):
        self.reset()
        self.req("POST", "/api/setup", {"master": "Master#2026"})
        payload = "<script>alert(1)</script><img src=x onerror=alert(2)>"
        s, j = self.req("POST", "/api/entry", {"title": payload, "notes": payload})
        s, j = self.req("GET", f"/api/entry?id={j['id']}")
        self.assertEqual(j["entry"]["title"], payload)
        # 静态页面不含内联脚本
        s, hd, b = self.req("GET", "/index.html", token=False, raw=True)
        self.assertNotIn(b"onerror", b)

    # A10 超长字段被拒绝
    def test_field_limit(self):
        self.reset()
        self.req("POST", "/api/setup", {"master": "Master#2026"})
        s, j = self.req("POST", "/api/entry", {"title": "x" * 201})
        self.assertEqual(s, 400)

    # A11 畸形 JSON
    def test_bad_json(self):
        self.reset()
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("POST", "/api/setup", "{not json", {"X-Token": self.st.token, "Content-Type": "application/json"})
        self.assertEqual(c.getresponse().status, 400)

    # A12 导出/导入
    def test_export_import(self):
        self.reset()
        self.req("POST", "/api/setup", {"master": "Master#2026"})
        self.req("POST", "/api/entry", {"title": "keep"})
        s, hd, b = self.req("GET", "/api/export", raw=True)
        self.assertEqual(s, 200); self.assertNotIn(b"keep", b)
        self.req("POST", "/api/entry", {"title": "later"})
        s, j = self.req("POST", "/api/import", {"content": b.decode()}); self.assertTrue(j["ok"])
        s, j = self.req("GET", "/api/entries"); self.assertEqual(s, 401)
        self.req("POST", "/api/unlock", {"master": "Master#2026"})
        s, j = self.req("GET", "/api/entries"); self.assertEqual(j["total"], 1)
        s, j = self.req("POST", "/api/import", {"content": "garbage"}); self.assertEqual(s, 400)

    # A13 口令生成接口
    def test_generate_api(self):
        self.reset()
        self.req("POST", "/api/setup", {"master": "Master#2026"})
        s, j = self.req("POST", "/api/generate", {"length": 24, "symbols": False})
        self.assertEqual(len(j["password"]), 24)
        s, j = self.req("POST", "/api/generate", {"length": 3}); self.assertEqual(s, 400)

    # A14 仅监听回环地址
    def test_loopback_only(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
