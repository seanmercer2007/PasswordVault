# -*- coding: utf-8 -*-
"""系统演示录像：用真实浏览器按操作流程演示全部功能，叠加中文字幕与鼠标指示，录制为视频，并顺带截取说明书用图。
需要： pip install playwright && playwright install chromium ；转 mp4 需要 ffmpeg
运行： python tests/record_demo.py      输出： docs/demo/demo.mp4（无 ffmpeg 时为 demo.webm）、docs/screens/*.png"""
import glob, json, math, os, random, shutil, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from playwright.sync_api import sync_playwright, expect
import vault_app as app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOTS = os.path.join(ROOT, "docs", "screens")
DEMO = os.path.join(ROOT, "docs", "demo")
os.makedirs(SHOTS, exist_ok=True); os.makedirs(DEMO, exist_ok=True)
TMPV = tempfile.mkdtemp()
MASTER = "Vault#Demo2026!"

OVERLAY_JS = """
(() => {
  if (document.getElementById('demo-cap')) return;
  const NS = 'http://www.w3.org/2000/svg';
  function mk(w, h, vb, shapes, ox, oy) {
    const s = document.createElementNS(NS, 'svg');
    s.setAttribute('width', w); s.setAttribute('height', h); s.setAttribute('viewBox', vb);
    s.style.position = 'absolute'; s.style.left = ox + 'px'; s.style.top = oy + 'px'; s.style.display = 'none';
    s.style.overflow = 'visible';
    shapes.forEach(p => { const e = document.createElementNS(NS, p.t); for (const k in p.a) e.setAttribute(k, p.a[k]); s.appendChild(e); });
    return s;
  }
  const c = document.createElement('div'); c.id = 'demo-cursor';
  Object.assign(c.style, {position:'fixed', left:'-80px', top:'-80px', width:'0', height:'0', pointerEvents:'none', zIndex:'99999'});
  // 箭头（热点在左上角）
  const arrow = mk(18, 28, '0 0 12 19', [{t:'polygon', a:{points:'0.6,0.6 0.6,15.4 4.1,12.3 6.7,18.2 9,17.2 6.5,11.4 11.2,11.4',
    fill:'#ffffff', stroke:'#000000', 'stroke-width':'1.1', 'stroke-linejoin':'round'}}], 0, 0);
  // 文字光标 I-beam（热点在中心）
  const ibeam = mk(10, 26, '0 0 9 20', [
    {t:'path', a:{d:'M1.5 1h6M4.5 1v18M1.5 19h6', stroke:'#ffffff', 'stroke-width':'3.4', fill:'none', 'stroke-linecap':'round'}},
    {t:'path', a:{d:'M1.5 1h6M4.5 1v18M1.5 19h6', stroke:'#000000', 'stroke-width':'1.3', fill:'none', 'stroke-linecap':'round'}}], -5, -13);
  // 手形（链接/可点击元素，热点在食指指尖）
  const hand = mk(24, 29, '0 0 20 24', [{t:'path', a:{d:'M7.5 1.2c-1 0-1.8.8-1.8 1.8v8.2L4.3 9.7c-.7-.8-1.9-.8-2.6-.1-.6.6-.6 1.5-.1 2.2l3.4 5.4c1 1.6 2.4 3 4.6 3h4.4c2.3 0 4-1.8 4-4v-5.2c0-1-.8-1.8-1.7-1.8-.5 0-.9.2-1.2.5-.2-.8-.9-1.3-1.7-1.3-.6 0-1.1.3-1.4.7-.3-.7-.9-1.1-1.6-1.1-.4 0-.7.1-1 .3V3c0-1-.8-1.8-1.8-1.8z',
    fill:'#ffffff', stroke:'#000000', 'stroke-width':'1', 'stroke-linejoin':'round'}}], -9, -1);
  [arrow, ibeam, hand].forEach(x => c.appendChild(x));
  arrow.style.display = 'block';
  document.body.appendChild(c);
  function mode(x, y) {
    const el = document.elementFromPoint(x, y);
    let m = 'arrow';
    if (el) {
      const cur = getComputedStyle(el).cursor;
      if (cur === 'pointer') m = 'hand';
      else if (cur === 'text') m = 'ibeam';
    }
    arrow.style.display = m === 'arrow' ? 'block' : 'none';
    ibeam.style.display = m === 'ibeam' ? 'block' : 'none';
    hand.style.display = m === 'hand' ? 'block' : 'none';
  }
  document.addEventListener('mousemove', e => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; mode(e.clientX, e.clientY); }, true);

  const cap = document.createElement('div'); cap.id = 'demo-cap';
  Object.assign(cap.style, {position:'fixed', left:'50%', bottom:'44px', transform:'translateX(-50%)', maxWidth:'86%',
    padding:'10px 24px', background:'rgba(18,28,48,.88)', color:'#fff', borderRadius:'10px', zIndex:'99998',
    pointerEvents:'none', textAlign:'center', display:'none', fontSize:'18px', fontWeight:'600', lineHeight:'1.5',
    fontFamily:'"Microsoft YaHei","Noto Sans CJK SC",sans-serif', boxShadow:'0 4px 18px rgba(0,0,0,.3)'});
  document.body.appendChild(cap);
  const ov = document.createElement('div'); ov.id = 'demo-file';
  Object.assign(ov.style, {position:'fixed', inset:'0', background:'rgba(12,20,36,.96)', zIndex:'99990', display:'none',
    padding:'48px 70px', color:'#cfe3ff', overflow:'hidden'});
  document.body.appendChild(ov);
})()
"""

page = None


def cap(text, secs=2.2):
    page.evaluate("t => { const c = document.getElementById('demo-cap'); c.textContent = t; c.style.display = 'block'; }", text)
    page.wait_for_timeout(int(secs * 1000))


def cap_off():
    page.evaluate("document.getElementById('demo-cap').style.display = 'none'")


def shot(name, keep_toast=False):
    """截图：临时隐藏字幕与鼠标指示；默认等提示条消失。"""
    if not keep_toast:
        for _ in range(40):
            if not page.evaluate("document.getElementById('toast').classList.contains('show')"):
                break
            page.wait_for_timeout(200)
    page.evaluate("document.getElementById('demo-cap').style.visibility='hidden';document.getElementById('demo-cursor').style.visibility='hidden'")
    page.screenshot(path=os.path.join(SHOTS, name + ".png"))
    page.evaluate("document.getElementById('demo-cap').style.visibility='visible';document.getElementById('demo-cursor').style.visibility='visible'")


random.seed(2026)
MOUSE = [640.0, 360.0]


def _move(x, y):
    """沿三次贝塞尔曲线（带缓入缓出和轻微抖动）移动，模拟真人操作鼠标。"""
    x0, y0 = MOUSE
    dx, dy = x - x0, y - y0
    dist = math.hypot(dx, dy)
    if dist < 2:
        return
    nx, ny = -dy / dist, dx / dist
    off = random.uniform(-0.14, 0.14) * dist
    c1 = (x0 + dx * 0.30 + nx * off, y0 + dy * 0.30 + ny * off)
    c2 = (x0 + dx * 0.72 + nx * off * 0.4, y0 + dy * 0.72 + ny * off * 0.4)
    steps = max(16, min(48, int(dist / 13)))
    for i in range(1, steps + 1):
        t = i / steps
        e = t * t * (3 - 2 * t)
        bx = (1 - e) ** 3 * x0 + 3 * (1 - e) ** 2 * e * c1[0] + 3 * (1 - e) * e ** 2 * c2[0] + e ** 3 * x
        by = (1 - e) ** 3 * y0 + 3 * (1 - e) ** 2 * e * c1[1] + 3 * (1 - e) * e ** 2 * c2[1] + e ** 3 * y
        if i < steps:
            bx += random.uniform(-0.5, 0.5); by += random.uniform(-0.5, 0.5)
        page.mouse.move(bx, by)
        page.wait_for_timeout(random.randint(11, 19))
    MOUSE[:] = [x, y]


def go(sel, pause=0.25):
    box = page.locator(sel).first.bounding_box()
    x = box["x"] + box["width"] * random.uniform(0.35, 0.65)
    y = box["y"] + box["height"] * random.uniform(0.35, 0.65)
    _move(x, y)
    page.wait_for_timeout(int(pause * 1000 * random.uniform(0.8, 1.3)))


def click(sel, pause=0.25):
    go(sel, pause)
    page.mouse.down(); page.wait_for_timeout(random.randint(70, 130)); page.mouse.up()


def human_type(text, base=70):
    for ch in text:
        page.keyboard.type(ch)
        d = max(32, random.gauss(base, 18))
        if ch in " ，。@.-/_:#": d += random.uniform(25, 80)
        page.wait_for_timeout(int(d))


def typ(sel, text, delay=70):
    click(sel, 0.12)
    human_type(text, delay)


def clear_field(sel):
    click(sel, 0.12)
    page.keyboard.press("Control+A"); page.wait_for_timeout(120); page.keyboard.press("Delete"); page.wait_for_timeout(150)


def n_items(n, timeout=5000):
    expect(page.locator(".item")).to_have_count(n, timeout=timeout)


def add_entry(title, user, pw, cat, url="", notes="", base=70):
    click("#btn-new", 0.3)
    page.wait_for_selector("#f-title")
    typ("#f-title", title, base)
    if user: typ("#f-user", user, base)
    typ("#f-pw", pw, base)
    clear_field("#f-cat"); human_type(cat, base)
    if url: typ("#f-url", url, int(base * 0.6))
    if notes: typ("#f-notes", notes, base)
    page.wait_for_timeout(500)
    click("#f-save", 0.3)
    page.wait_for_selector(".mask", state="detached")


d = tempfile.mkdtemp()
srv, st = app.make_server(d, 0, idle_minutes=5)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_address[1]}/?t={st.token}"

with sync_playwright() as p:
    br = p.chromium.launch()
    ctx = br.new_context(viewport={"width": 1280, "height": 720}, record_video_dir=TMPV,
                         record_video_size={"width": 1280, "height": 720}, accept_downloads=True,
                         permissions=["clipboard-read", "clipboard-write"], locale="zh-CN")
    page = ctx.new_page()
    page.goto(url)
    page.wait_for_selector("#setup-pw1")
    page.evaluate(OVERLAY_JS)
    page.mouse.move(640, 360)

    # ---- 片头
    page.mouse.move(640, 360)
    cap("口令与机密信息存储系统（口令保险箱）· 功能演示", 3)
    cap("AES-256-GCM 认证加密 · PBKDF2-HMAC-SHA256 密钥派生 · 本地离线运行", 3)

    # ---- 1 创建保险箱
    cap("① 首次使用：创建保险箱并设置主密码", 2)
    typ("#setup-pw1", "12345678", 90)
    page.wait_for_timeout(800)
    cap("输入弱口令时，强度条实时提示“很弱”", 2.4)
    shot("11_setup_weak")
    clear_field("#setup-pw1")
    human_type(MASTER, 80)
    page.wait_for_timeout(700)
    cap("换成强主密码，强度提升为“很强”（主密码无法找回，务必牢记）", 2.6)
    typ("#setup-pw2", MASTER, 70)
    page.wait_for_timeout(500)
    click("#setup-btn", 0.4)
    page.wait_for_selector(".empty-list")
    cap("创建成功，进入主界面（目前还没有条目）", 2.2)

    # ---- 2 新建条目 + 生成器
    cap("② 新建条目：填写标题、用户名、分类、网址和备注", 2)
    click("#btn-new", 0.3); page.wait_for_selector("#f-title")
    typ("#f-title", "校园网认证", 110); typ("#f-user", "zhangsan2026", 70)
    clear_field("#f-cat"); human_type("学习", 110)
    typ("#f-url", "https://net.example.edu.cn", 45)
    typ("#f-notes", "宿舍区账号，每学期需缴费", 80)
    cap("使用口令生成器：调节长度、选择字符类型", 2)
    page.evaluate("const e=document.getElementById('g-len');e.value=20;e.dispatchEvent(new Event('input'))")
    page.wait_for_timeout(600)
    click("#g-btn", 0.3); page.wait_for_timeout(1000)
    cap("一键生成 20 位随机口令（使用操作系统安全随机数），并显示强度", 3)
    shot("12_generator")
    click("#f-save", 0.3); page.wait_for_selector(".mask", state="detached"); n_items(1)

    cap("继续添加日常使用的账号（以下均为演示用虚构数据）", 2)
    add_entry("教务管理系统", "zhangsan", "Jw@San#5821", "学习", "https://jw.example.edu.cn", "选课与成绩查询", base=75)
    n_items(2)
    add_entry("GitHub", "zhangsan-dev", "Gh#7rT!x9Lq2Zp", "开发", "https://github.com", "已开启双因素认证", base=65)
    n_items(3)
    add_entry("中国大学MOOC", "zhangsan@example.com", "Mooc!Ky63$rZw8", "学习", "https://www.icourse163.org", base=55)
    n_items(4)
    add_entry("哔哩哔哩", "zhangsan_bili", "bili123456", "娱乐", "https://www.bilibili.com", base=55)
    n_items(5)
    add_entry("QQ 邮箱", "zhangsan@example.com", "Mail*Kd82!vQ4mW", "邮箱", "https://mail.qq.com", base=55)
    n_items(6)
    add_entry("支付宝", "13800000000", "Pay#4sLm9!eXq7Vd", "金融", "https://www.alipay.com", "支付密码单独设置，勿与登录密码相同", base=55)
    n_items(7)
    add_entry("快递驿站取件码", "", "password", "其他", "", "示例：故意使用的弱口令", base=55)
    n_items(8)
    cap("列表右侧圆点表示口令强度：红色最弱，绿色最强", 3)

    # ---- 3 查看、显示、复制
    cap("③ 查看条目：口令默认遮蔽，不会被旁人一眼看到", 2)
    click(".item:has-text('GitHub')", 0.5); page.wait_for_selector("#d-pw"); page.wait_for_timeout(600)
    shot("13_detail_hidden")
    click("#d-show", 0.4); page.wait_for_timeout(600)
    cap("点击“显示”后才展示明文，并给出强度评估", 2.4)
    click("#d-copy", 0.4); page.wait_for_timeout(600)
    shot("14_copy_toast", keep_toast=True)
    cap("点击“复制”：20 秒后程序自动清空剪贴板，防止口令残留", 3)

    # ---- 4 搜索与分类
    cap("④ 搜索与分类：快速找到需要的条目", 1.8)
    typ("#search", "git", 120); page.wait_for_timeout(800); n_items(1)
    cap("输入关键字即时搜索（标题 / 用户名 / 网址）", 2.2)
    shot("15_search")
    clear_field("#search"); page.wait_for_timeout(600); n_items(8)
    click(".cat[data-cat='学习']", 0.4); n_items(3)
    cap("点击左侧分类即可按类别筛选", 2.2)
    shot("16_category")
    click(".cat[data-cat='']", 0.4); n_items(8)

    # ---- 5 编辑与删除
    cap("⑤ 编辑与删除条目", 1.6)
    click(".item:has-text('哔哩哔哩')", 0.4); page.wait_for_selector("#d-edit")
    click("#d-edit", 0.4); page.wait_for_selector("#f-pw"); page.wait_for_timeout(600)
    shot("17_edit")
    cap("修改弱口令：直接替换为更强的口令", 2)
    clear_field("#f-pw"); human_type("Bili#Ty2026!pQ9x", 65)
    page.wait_for_timeout(700)
    click("#f-save", 0.3); page.wait_for_selector(".mask", state="detached"); page.wait_for_timeout(800)
    cap("保存后强度由“弱”变为“很强”", 2.2)
    click(".item:has-text('快递驿站')", 0.4); page.wait_for_selector("#d-del")
    click("#d-del", 0.4); page.wait_for_selector("#del-ok"); page.wait_for_timeout(500)
    shot("18_delete_confirm")
    cap("删除前需要二次确认，避免误操作", 2.2)
    click("#del-ok", 0.4); n_items(7)

    # ---- 6 设置
    cap("⑥ 设置：修改主密码、加密备份与恢复、安全参数", 2)
    click("#btn-settings", 0.4); page.wait_for_selector("#exp-btn"); page.wait_for_timeout(700)
    shot("19_settings_full")
    with page.expect_download() as dl:
        click("#exp-btn", 0.4)
    dl.value.save_as(os.path.join(d, "vault-backup.pwv"))
    page.wait_for_timeout(600)
    cap("导出的备份文件本身就是加密文件，需要主密码才能打开", 3)
    click("#set-close", 0.4); page.wait_for_timeout(600)

    # ---- 7 磁盘文件
    cap("⑦ 保险箱文件内容：磁盘上只有密文，看不到任何明文", 2)
    raw = open(os.path.join(d, "vault.dat"), encoding="utf-8").read()
    if len(raw) > 1100:
        raw = raw[:1100] + "\n  ……（后面都是 Base64 编码的密文）"
    page.evaluate("""t => { const o = document.getElementById('demo-file'); o.textContent = '';
        const h = document.createElement('div'); h.textContent = 'vault.dat（磁盘上的保险箱文件）'; h.style.fontSize = '24px';
        h.style.marginBottom = '18px'; h.style.color = '#fff'; o.appendChild(h);
        const pre = document.createElement('pre'); pre.textContent = t; pre.style.fontSize = '16px'; pre.style.whiteSpace = 'pre-wrap';
        pre.style.wordBreak = 'break-all'; pre.style.fontFamily = 'Consolas,monospace'; o.appendChild(pre); o.style.display = 'block'; }""", raw)
    page.wait_for_timeout(600)
    shot("20_vault_file")
    cap("口令、用户名、标题全部加密；头部参数受 GCM 认证保护，篡改会被发现", 4.5)
    page.evaluate("document.getElementById('demo-file').style.display='none'")
    page.wait_for_timeout(500)

    # ---- 8 锁定与解锁
    cap("⑧ 锁定与解锁", 1.6)
    click("#btn-lock", 0.4); page.wait_for_selector("#login-pw"); page.wait_for_timeout(700)
    cap("锁定后需要重新输入主密码（空闲 5 分钟也会自动锁定）", 2.4)
    typ("#login-pw", "wrong-1", 90); click("#login-btn", 0.3); page.wait_for_timeout(1100)
    cap("输错主密码：提示失败并记录失败次数", 2.2)
    shot("21_login_error")
    clear_field("#login-pw"); human_type(MASTER, 75); page.wait_for_timeout(300); click("#login-btn", 0.3)
    page.wait_for_selector("#btn-new"); n_items(7)
    cap("输入正确的主密码，解锁成功，数据完好", 2.4)

    # ---- 9 防暴力破解
    cap("⑨ 防暴力破解：连续输错主密码", 2)
    click("#btn-lock", 0.4); page.wait_for_selector("#login-pw")
    for i in range(6):
        clear_field("#login-pw"); human_type(f"guess{i}9", 60); click("#login-btn", 0.15); page.wait_for_timeout(900)
    page.wait_for_timeout(500)
    cap("连续输错超过 5 次：进入临时锁定，30 秒起逐次翻倍（最长 15 分钟）", 3)
    shot("22_lockout")
    cap("锁定期间即使输入正确的主密码也会被拒绝，并且锁定状态在重启后依然有效", 3.5)

    # ---- 片尾
    cap("演示结束 · 全部数据均以 AES-256-GCM 加密保存在本地文件中", 3.5)
    cap_off(); page.wait_for_timeout(600)
    video = page.video
    ctx.close()
    vpath = video.path()
    br.close()

# ---- 转为 mp4（Windows 自带播放器可直接播放）
out_webm = os.path.join(DEMO, "demo.webm")
shutil.copy(vpath, out_webm)
mp4 = os.path.join(DEMO, "demo.mp4")
ff = shutil.which("ffmpeg")
if ff:
    subprocess.check_call([ff, "-y", "-loglevel", "error", "-i", out_webm, "-c:v", "libx264", "-pix_fmt", "yuv420p",
                           "-crf", "23", "-preset", "medium", "-r", "25", "-movflags", "+faststart", mp4])
    print("已生成", mp4)
else:
    print("未找到 ffmpeg，已保留 webm：", out_webm)
shutil.rmtree(TMPV, ignore_errors=True)
