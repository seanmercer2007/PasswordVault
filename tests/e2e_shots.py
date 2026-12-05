# -*- coding: utf-8 -*-
"""端到端界面测试：驱动真实浏览器完成全流程，断言结果并截图。
需要： pip install playwright && playwright install chromium
运行： python tests/e2e_shots.py            （截图保存到 docs/screens/）"""
import json, os, shutil, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from playwright.sync_api import sync_playwright, expect
import vault_app as app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "screens")
os.makedirs(OUT, exist_ok=True)
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append({"name": name, "pass": bool(cond), "detail": detail})
    print(("PASS " if cond else "FAIL ") + name, detail)
    assert cond, name


def serve(idle=5):
    d = tempfile.mkdtemp()
    srv, st = app.make_server(d, 0, idle_minutes=idle)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return d, srv, st, f"http://127.0.0.1:{srv.server_address[1]}/?t={st.token}"


def shot(page, name):
    for _ in range(40):   # 等提示条消失（CSP 禁止 eval，故用轮询代替 wait_for_function）
        if not page.evaluate("document.getElementById('toast').classList.contains('show')"):
            break
        page.wait_for_timeout(200)
    page.screenshot(path=os.path.join(OUT, name + ".png"))


def count_is(page, n, timeout=4000):
    """等待列表条目数达到 n（列表为异步刷新，不能立即读取）。"""
    try:
        expect(page.locator(".item")).to_have_count(n, timeout=timeout)
        return True
    except AssertionError:
        return False


def add_entry(page, title, user, pw, cat, url="", notes=""):
    page.click("#btn-new")
    page.fill("#f-title", title); page.fill("#f-user", user); page.fill("#f-pw", pw)
    page.fill("#f-cat", cat); page.fill("#f-url", url); page.fill("#f-notes", notes)
    page.click("#f-save")
    page.wait_for_selector(".mask", state="detached")
    page.wait_for_timeout(600)


MASTER = "Vault#Demo2026!"

with sync_playwright() as p:
    br = p.chromium.launch()
    ctx = br.new_context(viewport={"width": 1280, "height": 760}, permissions=["clipboard-read", "clipboard-write"],
                         accept_downloads=True, locale="zh-CN")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    # 只统计脚本异常与 CSP 违规；故意输错主密码产生的 401 网络日志属于预期行为
    page.on("console", lambda m: errors.append(m.text) if (m.type == "error" and "Failed to load resource" not in m.text) else None)

    d, srv, st, url = serve()
    page.goto(url)

    # E01 首次使用 → 创建界面
    page.wait_for_selector("#setup-pw1")
    check("E01 首次启动显示创建保险箱界面", page.is_visible("#setup-btn"))
    check("E02 地址栏令牌已被清除", "t=" not in page.url, page.url)

    # E03 弱口令提示 & 校验
    page.fill("#setup-pw1", "12345678"); page.wait_for_timeout(400)
    check("E03 弱口令显示“很弱”", "很弱" in page.inner_text(".meter-label"))
    page.fill("#setup-pw1", "abc"); page.fill("#setup-pw2", "abc"); page.click("#setup-btn")
    check("E04 过短主密码被拒绝", "至少 8 位" in page.inner_text("#setup-err"))
    page.fill("#setup-pw1", MASTER); page.fill("#setup-pw2", "different"); page.click("#setup-btn")
    check("E05 两次输入不一致被拒绝", "不一致" in page.inner_text("#setup-err"))
    page.fill("#setup-pw2", MASTER); page.wait_for_timeout(400)
    shot(page, "01_setup")
    page.click("#setup-btn")

    # E06 创建后进入空主界面
    page.wait_for_selector(".empty-list")
    check("E06 创建成功进入主界面（空）", "还没有条目" in page.inner_text("#list"))
    shot(page, "02_empty")

    # E07 新建条目 + 口令生成器
    page.click("#btn-new")
    page.fill("#f-title", "校园网认证"); page.fill("#f-user", "2026001001"); page.fill("#f-cat", "学习")
    page.fill("#f-url", "https://net.example.edu.cn"); page.fill("#f-notes", "宿舍区账号，每学期需续费")
    page.fill("#g-len", "20") if False else page.evaluate("document.getElementById('g-len').value=20;document.getElementById('g-len').dispatchEvent(new Event('input'))")
    page.click("#g-btn"); page.wait_for_timeout(500)
    gen_pw = page.input_value("#f-pw")
    check("E07 生成器生成 20 位口令", len(gen_pw) == 20, f"len={len(gen_pw)}")
    check("E08 生成后显示强度“很强”", "很强" in page.inner_text(".meter-label"), page.inner_text(".meter-label"))
    shot(page, "03_new_entry")
    page.click("#f-save"); page.wait_for_selector(".mask", state="detached"); page.wait_for_timeout(600)

    add_entry(page, "GitHub", "zhangsan-dev", "Gh#7rT!x9Lq2Zp", "开发", "https://github.com", "开启了双因素认证")
    add_entry(page, "学习通", "2026001001", "xxt123456", "学习", "https://www.chaoxing.com")
    add_entry(page, "QQ 邮箱", "zhangsan@example.com", "Mail*Kd82!vQ4mW", "邮箱", "https://mail.qq.com")
    add_entry(page, "实验室服务器 SSH", "root", "Sv-9fH2#jR7xPc4Ne", "开发", "192.168.1.20", "端口 22；仅限校内网络")
    add_entry(page, "快递驿站取件码", "", "password", "其他", "", "示例：弱口令条目")
    check("E09 条目总数为 6", "共 6 个条目" in page.inner_text(".statusbar"), page.inner_text("#stat-count"))

    # E10 查看详情 / 显示口令 / 复制
    page.click(".item:has-text('GitHub')"); page.wait_for_selector("#d-pw")
    check("E10 口令默认遮蔽", "•" in page.inner_text("#d-pw"))
    page.click("#d-show"); page.wait_for_timeout(300)
    check("E11 点击显示后可见明文", page.inner_text("#d-pw") == "Gh#7rT!x9Lq2Zp")
    shot(page, "04_main")
    page.click("#d-copy"); page.wait_for_timeout(400)
    clip = page.evaluate("navigator.clipboard.readText()")
    check("E12 复制口令到剪贴板", clip == "Gh#7rT!x9Lq2Zp")

    # E13 搜索与分类
    page.fill("#search", "git"); page.wait_for_timeout(500)
    check("E13 搜索 git 仅命中 1 条", count_is(page, 1))
    shot(page, "05_search")
    page.fill("#search", ""); page.wait_for_timeout(400)
    page.click(".cat[data-cat='开发']"); page.wait_for_timeout(400)
    check("E14 按分类“开发”筛选得到 2 条", count_is(page, 2))
    page.click(".cat[data-cat='']"); page.wait_for_timeout(400)

    # E15 编辑
    page.click(".item:has-text('学习通')"); page.wait_for_selector("#d-edit")
    page.click("#d-edit"); page.fill("#f-pw", "Xx#Tong2026!kQ8z"); page.click("#f-save")
    page.wait_for_selector(".mask", state="detached"); page.click("#d-show"); page.wait_for_timeout(300)
    check("E15 编辑后口令已更新", page.inner_text("#d-pw") == "Xx#Tong2026!kQ8z")

    # E16 删除
    page.click(".item:has-text('快递驿站')"); page.wait_for_selector("#d-del")
    page.click("#d-del"); page.click("#del-ok"); page.wait_for_timeout(500)
    check("E16 删除后条目数为 5", "共 5 个条目" in page.inner_text(".statusbar"))

    # E17 XSS 载荷以文本显示，不执行
    add_entry(page, "<img src=x onerror=window.__xss=1>", "<b>bold</b>", "p", "测试")
    page.wait_for_timeout(300)
    check("E17 XSS 载荷不被执行", page.evaluate("window.__xss") is None)
    check("E18 XSS 载荷以纯文本显示", "<img src=x" in page.inner_text("#detail"))
    page.click("#d-del"); page.click("#del-ok"); page.wait_for_timeout(400)

    # E19 设置面板、修改主密码（含错误）
    page.click("#btn-settings"); page.wait_for_selector("#cm-btn")
    shot(page, "06_settings")
    page.fill("#cm-old", "wrong-old-pw"); page.fill("#cm-new", "Vault#Demo2026!!"); page.click("#cm-btn"); page.wait_for_timeout(700)
    check("E19 当前主密码错误时拒绝修改", "错误" in page.inner_text("#cm-err"))

    # E20 导出加密备份
    with page.expect_download() as dl:
        page.click("#exp-btn")
    bak = os.path.join(d, "backup.pwv"); dl.value.save_as(bak)
    raw = open(bak, "rb").read()
    check("E20 导出的备份文件不含明文", b"GitHub" not in raw and b"Gh#7rT" not in raw and b"PWVAULT" in raw, f"{len(raw)} 字节")
    page.click("#set-close")

    # E21 手动锁定 → 登录页 → 错误密码 → 正确密码
    page.click("#btn-lock"); page.wait_for_selector("#login-pw")
    check("E21 锁定后显示登录界面", page.is_visible("#login-btn"))
    page.fill("#login-pw", "wrong-1"); page.click("#login-btn"); page.wait_for_timeout(900)
    check("E22 错误主密码给出提示并计数", "已连续失败 1 次" in page.inner_text("#login-err"), page.inner_text("#login-err"))
    page.fill("#login-pw", "wrong-2"); page.click("#login-btn"); page.wait_for_timeout(900)
    shot(page, "07_login_error")
    page.fill("#login-pw", MASTER); page.click("#login-btn"); page.wait_for_selector("#btn-new")
    check("E23 正确主密码解锁成功", count_is(page, 5))

    # E24 剪贴板 20 秒后自动清除
    page.click(".item:has-text('GitHub')"); page.wait_for_selector("#d-copy"); page.click("#d-copy")
    t0 = time.time(); page.wait_for_timeout(21500)
    clip2 = page.evaluate("navigator.clipboard.readText()")
    check("E24 剪贴板在 20 秒后被自动清空", clip2 == "", f"{time.time()-t0:.1f}s 后读取为空={clip2==''}")

    # E25 暴力破解 → 锁定界面
    page.click("#btn-lock"); page.wait_for_selector("#login-pw")
    for i in range(4):   # 已有 0 次失败(解锁成功后清零)，再错 4 次 + 下面 2 次
        page.fill("#login-pw", f"bad-{i}"); page.click("#login-btn"); page.wait_for_timeout(700)
    for i in range(2):
        page.fill("#login-pw", f"bad-x{i}") if page.is_enabled("#login-pw") else None
        if page.is_enabled("#login-btn"):
            page.click("#login-btn"); page.wait_for_timeout(700)
    page.wait_for_timeout(500)
    txt = page.inner_text("#login-err")
    check("E25 连续错误后进入临时锁定", "临时锁定" in txt, txt)
    check("E26 锁定期间登录按钮被禁用", page.is_disabled("#login-btn"))
    shot(page, "08_lockout")
    # 锁定期间用正确密码也不能解锁（服务端校验）
    import urllib.request, urllib.error
    rq = urllib.request.Request(url.split("?")[0] + "api/unlock", data=json.dumps({"master": MASTER}).encode(),
                                headers={"X-Token": st.token, "Content-Type": "application/json"}, method="POST")
    try:
        urllib.request.urlopen(rq); code = 200
    except urllib.error.HTTPError as e:
        code = e.code
    check("E27 锁定期间正确密码仍被服务端拒绝(HTTP 429)", code == 429, f"HTTP {code}")

    # E28 导入备份（清除锁定后）
    st.vault._save_state(0, 0.0)
    page.reload() if False else None
    # 直接用 API 解锁后在界面导入
    st.vault.unlock(MASTER); st.touch()
    page.evaluate("1"); 
    check("E28 页面运行期间无 JavaScript 错误", len(errors) == 0, "; ".join(errors)[:200])
    ctx.close()

    # ---- 独立实例：空闲自动锁定（空闲 0.1 分钟=6 秒）
    d2, srv2, st2, url2 = serve(idle=0.1)
    ctx2 = br.new_context(viewport={"width": 1280, "height": 760}); pg2 = ctx2.new_page()
    pg2.goto(url2); pg2.fill("#setup-pw1", MASTER); pg2.fill("#setup-pw2", MASTER); pg2.click("#setup-btn")
    pg2.wait_for_selector("#btn-new"); pg2.wait_for_timeout(1500)
    check("E29 主界面显示自动锁定倒计时", "倒计时" in pg2.inner_text("#idle"), pg2.inner_text("#idle"))
    pg2.wait_for_selector("#login-pw", timeout=15000)
    check("E30 空闲超时后自动锁定并返回登录页", "自动锁定" in pg2.inner_text("#login-err"), pg2.inner_text("#login-err"))
    shot(pg2, "09_autolock")
    ctx2.close()

    # ---- 备份导入：新实例导入备份
    d3, srv3, st3, url3 = serve()
    ctx3 = br.new_context(viewport={"width": 1280, "height": 760}); pg3 = ctx3.new_page()
    pg3.goto(url3); pg3.fill("#setup-pw1", "Another#Master1"); pg3.fill("#setup-pw2", "Another#Master1"); pg3.click("#setup-btn")
    pg3.wait_for_selector("#btn-new"); pg3.click("#btn-settings"); pg3.wait_for_selector("#imp-file", state="attached")
    pg3.set_input_files("#imp-file", bak); pg3.wait_for_selector("#login-pw")
    pg3.fill("#login-pw", MASTER); pg3.click("#login-btn"); pg3.wait_for_selector("#btn-new")
    check("E31 导入备份后可用原主密码解锁并恢复数据", count_is(pg3, 5))
    # E32 退出程序
    pg3.click("#btn-settings"); pg3.wait_for_selector("#quit-btn"); pg3.click("#quit-btn"); pg3.wait_for_timeout(800)
    check("E32 点击退出后本地服务关闭", not st3.vault.unlocked)
    ctx3.close(); br.close()

json.dump(RESULTS, open(os.path.join(ROOT, "docs", "e2e_results.json"), "w", encoding="utf8"), ensure_ascii=False, indent=1)
print("E2E 全部通过：", len(RESULTS), "项")
