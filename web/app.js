/* 口令与机密信息存储系统 —— 前端
 * 所有用户数据一律通过 textContent / value 写入 DOM，不使用 innerHTML 拼接，避免 XSS。
 */
(function () {
  "use strict";

  // ---- 会话令牌：从 URL 取出后立即从地址栏移除，只保存在内存中
  var params = new URLSearchParams(location.search);
  var TOKEN = params.get("t") || "";
  history.replaceState(null, "", location.pathname);

  var CLIP_CLEAR_SECONDS = 20;
  var state = { status: null, items: [], cats: {}, total: 0, category: "", q: "", selected: null, showPw: false };
  var clipTimer = null;
  var lastPing = 0;

  // ---------------------------------------------------------------- 工具
  function h(tag, attrs, kids) {
    var el = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        var v = attrs[k];
        if (k === "class") el.className = v;
        else if (k === "text") el.textContent = v;
        else if (k.slice(0, 2) === "on") el.addEventListener(k.slice(2), v);
        else if (v !== false && v !== null && v !== undefined) el.setAttribute(k, v === true ? "" : v);
      });
    }
    (kids || []).forEach(function (c) {
      if (c === null || c === undefined) return;
      el.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    });
    return el;
  }

  function svgShield(size) {
    var ns = "http://www.w3.org/2000/svg";
    var s = document.createElementNS(ns, "svg");
    s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("width", size || 24); s.setAttribute("height", size || 24);
    var p = document.createElementNS(ns, "path");
    p.setAttribute("d", "M12 2 4 5v6c0 5 3.4 9.4 8 11 4.6-1.6 8-6 8-11V5l-8-3zm-1 14-4-4 1.4-1.4L11 13.2l4.6-4.6L17 10l-6 6z");
    p.setAttribute("fill", "#fff");
    s.appendChild(p);
    return s;
  }

  function logo(sub) {
    return h("div", { class: "logo" }, [
      h("div", { class: "mark" }, [svgShield(26)]),
      h("div", null, [h("h1", { text: "口令保险箱" }), h("p", { text: sub || "口令与机密信息存储系统" })])
    ]);
  }

  function api(method, path, body) {
    var opt = { method: method, headers: { "X-Token": TOKEN } };
    if (body !== undefined) { opt.body = JSON.stringify(body); opt.headers["Content-Type"] = "application/json"; }
    return fetch(path, opt).then(function (r) {
      return r.json().then(function (j) { j.httpStatus = r.status; return j; });
    });
  }

  function toast(msg) {
    var t = document.getElementById("toast");
    t.textContent = msg; t.classList.add("show");
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { t.classList.remove("show"); }, 2400);
  }

  function copyText(text, what) {
    function done() {
      toast("已复制" + what + "，" + CLIP_CLEAR_SECONDS + " 秒后自动清除剪贴板");
      clearTimeout(clipTimer);
      clipTimer = setTimeout(function () {
        if (navigator.clipboard) navigator.clipboard.writeText("").catch(function () {});
      }, CLIP_CLEAR_SECONDS * 1000);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () { toast("复制失败，请手动复制"); });
    } else {
      var ta = h("textarea", { class: "offscreen" }); ta.value = text;
      document.body.appendChild(ta); ta.select();
      try { document.execCommand("copy"); done(); } catch (e) { toast("复制失败"); }
      document.body.removeChild(ta);
    }
  }

  function fmtTime(ts) {
    var d = new Date(ts * 1000);
    function p(n) { return (n < 10 ? "0" : "") + n; }
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) + " " + p(d.getHours()) + ":" + p(d.getMinutes());
  }

  function meter(level, label) {
    return [h("div", { class: "meter l" + level }, [h("i"), h("i"), h("i"), h("i"), h("i")]),
            h("div", { class: "meter-label", text: label })];
  }

  function bindStrength(input, box) {
    var seq = 0;
    function upd() {
      var my = ++seq, v = input.value;
      if (!v) { box.replaceChildren(); return; }
      api("POST", "/api/strength", { password: v }).then(function (r) {
        if (my !== seq || !r.ok) return;
        box.replaceChildren.apply(box, meter(r.level, "强度：" + r.label + "（约 " + r.bits + " 位熵）"));
      });
    }
    input.addEventListener("input", upd);
    return upd;
  }

  var root = document.getElementById("app");
  function mount(el) { root.replaceChildren(el); }

  // ---------------------------------------------------------------- 初始化 / 登录
  function renderSetup() {
    var pw1 = h("input", { type: "password", id: "setup-pw1", autocomplete: "new-password", placeholder: "至少 8 位" });
    var pw2 = h("input", { type: "password", id: "setup-pw2", autocomplete: "new-password", placeholder: "再次输入主密码" });
    var sbox = h("div");
    var err = h("div", { class: "err", id: "setup-err" });
    bindStrength(pw1, sbox);
    [pw1, pw2].forEach(function (el) { el.addEventListener("input", function () { err.textContent = ""; }); });
    function submit() {
      err.textContent = "";
      if (pw1.value.length < 8) { err.textContent = "主密码至少 8 位"; return; }
      if (pw1.value !== pw2.value) { err.textContent = "两次输入不一致"; return; }
      btn.disabled = true;
      api("POST", "/api/setup", { master: pw1.value }).then(function (r) {
        btn.disabled = false;
        if (!r.ok) { err.textContent = r.error; return; }
        pw1.value = pw2.value = "";
        toast("保险箱创建成功");
        boot();
      });
    }
    var btn = h("button", { class: "btn primary", id: "setup-btn", text: "创建保险箱", onclick: submit });
    pw2.addEventListener("keydown", function (e) { if (e.key === "Enter") submit(); });
    mount(h("div", { class: "auth" }, [h("div", { class: "auth-card" }, [
      logo("首次使用：创建你的保险箱"),
      h("label", { class: "f", text: "设置主密码" }), pw1, sbox,
      h("label", { class: "f", text: "确认主密码" }), pw2,
      h("div", { class: "muted hint", text: "主密码无法找回。忘记主密码将无法解密已保存的数据，请牢记。" }),
      err, btn, authFoot()
    ])]));
    pw1.focus();
  }

  function authorParts(a, withLabel) {
    var parts = [];
    if (a.class) parts.push(withLabel ? "班级：" + a.class : a.class);
    if (a.name) parts.push(withLabel ? "姓名：" + a.name : a.name);
    if (a.major) parts.push(withLabel ? "专业：" + a.major : a.major);
    return parts;
  }

  function authFoot() {
    var a = (state.status && state.status.author) || {};
    return h("div", { class: "auth-foot", text: ["AES-256-GCM · PBKDF2-HMAC-SHA256"].concat(authorParts(a, false)).join("    ") });
  }

  var lockTimer = null;
  function renderLogin(msg) {
    var pw = h("input", { type: "password", id: "login-pw", autocomplete: "current-password", placeholder: "输入主密码" });
    var err = h("div", { class: "err", id: "login-err", text: msg || "" });
    var btn = h("button", { class: "btn primary", id: "login-btn", text: "解锁" });
    function setLockUI(sec) {
      clearInterval(lockTimer);
      if (sec > 0) {
        btn.disabled = true; pw.disabled = true;
        var left = sec;
        err.textContent = "尝试次数过多，已临时锁定，请 " + left + " 秒后再试";
        lockTimer = setInterval(function () {
          left--;
          if (left <= 0) { clearInterval(lockTimer); btn.disabled = false; pw.disabled = false; err.textContent = ""; pw.focus(); }
          else err.textContent = "尝试次数过多，已临时锁定，请 " + left + " 秒后再试";
        }, 1000);
      }
    }
    function submit() {
      if (!pw.value) { err.textContent = "请输入主密码"; return; }
      btn.disabled = true; err.textContent = "正在验证…";
      api("POST", "/api/unlock", { master: pw.value }).then(function (r) {
        btn.disabled = false;
        if (r.ok) { pw.value = ""; boot(); return; }
        pw.value = ""; pw.focus();
        if (r.httpStatus === 429) { setLockUI(r.locked_seconds); return; }
        err.textContent = r.error + (r.fails ? "（已连续失败 " + r.fails + " 次）" : "");
      });
    }
    btn.addEventListener("click", submit);
    pw.addEventListener("keydown", function (e) { if (e.key === "Enter") submit(); });
    mount(h("div", { class: "auth" }, [h("div", { class: "auth-card" }, [
      logo("请输入主密码解锁"),
      h("label", { class: "f", text: "主密码" }), pw, err, btn, authFoot()
    ])]));
    if (state.status && state.status.locked_seconds > 0) setLockUI(state.status.locked_seconds);
    else pw.focus();
  }

  // ---------------------------------------------------------------- 主界面
  function renderMain() {
    var search = h("input", { type: "search", id: "search", placeholder: "搜索标题 / 用户名 / 网址…", class: "search" });
    search.value = state.q;
    search.addEventListener("input", function () { state.q = search.value; loadEntries(); });
    var idle = h("div", { class: "idle", id: "idle" });
    var top = h("div", { class: "topbar" }, [
      logo(), search, idle,
      h("button", { class: "btn primary", id: "btn-new", text: "＋ 新建条目", onclick: function () { openEntryModal(null); } }),
      h("button", { class: "btn", id: "btn-settings", text: "设置", onclick: openSettings }),
      h("button", { class: "btn", id: "btn-lock", text: "锁定", onclick: function () { api("POST", "/api/lock", {}).then(boot); } })
    ]);
    var a = state.status.author;
    var shell = h("div", { class: "shell" }, [
      top,
      h("div", { class: "main" }, [
        h("div", { class: "side", id: "side" }),
        h("div", { class: "list", id: "list" }),
        h("div", { class: "detail", id: "detail" })
      ]),
      h("div", { class: "statusbar" }, [
        h("span", { id: "stat-count" }),
        h("span", { text: authorParts(a, true).join("    ") })
      ])
    ]);
    mount(shell);
    loadEntries();
  }

  function loadEntries() {
    var qs = "?q=" + encodeURIComponent(state.q) + "&category=" + encodeURIComponent(state.category);
    api("GET", "/api/entries" + qs).then(function (r) {
      if (!r.ok) { if (r.locked || r.httpStatus === 401) boot("已锁定，请重新输入主密码"); return; }
      state.items = r.items; state.cats = r.categories; state.total = r.total;
      drawSide(); drawList(); drawDetail();
      var sc = document.getElementById("stat-count");
      if (sc) sc.textContent = "共 " + r.total + " 个条目 · 当前显示 " + r.items.length + " 个";
    });
  }

  function drawSide() {
    var side = document.getElementById("side");
    if (!side) return;
    var kids = [h("h4", { text: "分类" })];
    function cat(name, label, n) {
      return h("div", { class: "cat" + (state.category === name ? " on" : ""), "data-cat": name,
        onclick: function () { state.category = name; state.selected = null; loadEntries(); } },
        [h("span", { text: label }), h("span", { class: "n", text: String(n) })]);
    }
    kids.push(cat("", "全部", state.total));
    Object.keys(state.cats).sort().forEach(function (c) { kids.push(cat(c, c, state.cats[c])); });
    side.replaceChildren.apply(side, kids);
  }

  function drawList() {
    var list = document.getElementById("list");
    if (!list) return;
    if (!state.items.length) {
      list.replaceChildren(h("div", { class: "empty-list", text: state.total ? "没有匹配的条目" : "还没有条目，点击右上角“新建条目”开始吧" }));
      return;
    }
    var kids = state.items.map(function (it) {
      return h("div", { class: "item" + (state.selected === it.id ? " on" : ""), "data-id": it.id,
        onclick: function () { state.selected = it.id; state.showPw = false; drawList(); drawDetail(); } }, [
        h("div", { class: "avatar", text: (it.title[0] || "?").toUpperCase() }),
        h("div", { class: "info" }, [h("div", { class: "t", text: it.title }), h("div", { class: "u", text: it.username || it.url || it.category })]),
        h("span", { class: "dot l" + it.level, title: "口令强度" })
      ]);
    });
    list.replaceChildren.apply(list, kids);
  }

  function drawDetail() {
    var box = document.getElementById("detail");
    if (!box) return;
    if (!state.selected || !state.items.some(function (i) { return i.id === state.selected; })) {
      box.replaceChildren(h("div", { class: "empty" }, [h("div", { class: "big-icon", text: "🔐" }), h("div", { text: "选择左侧条目以查看详情" })]));
      return;
    }
    api("GET", "/api/entry?id=" + encodeURIComponent(state.selected)).then(function (r) {
      if (!r.ok) return;
      var e = r.entry;
      function field(k, valEl, extra) {
        return h("div", { class: "field" }, [h("div", { class: "k", text: k }), valEl].concat(extra || []));
      }
      var pwEl = h("div", { class: "v mono", id: "d-pw", text: state.showPw ? e.password : "••••••••••••" });
      var strengthBox = h("div");
      var card = h("div", { class: "card" }, [
        field("用户名", h("div", { class: "v", id: "d-user", text: e.username || "—" }),
          e.username ? [h("button", { class: "btn small", text: "复制", onclick: function () { copyText(e.username, "用户名"); } })] : []),
        field("口令", pwEl, [
          h("button", { class: "btn small", id: "d-show", text: state.showPw ? "隐藏" : "显示", onclick: function () { state.showPw = !state.showPw; drawDetail(); } }),
          h("button", { class: "btn small", id: "d-copy", text: "复制", onclick: function () { copyText(e.password, "口令"); } })]),
        field("强度", strengthBox),
        field("网址", h("div", { class: "v", text: e.url || "—" })),
        field("备注", h("div", { class: "v prewrap", text: e.notes || "—" })),
        field("时间", h("div", { class: "v muted", text: "创建 " + fmtTime(e.created) + "    更新 " + fmtTime(e.updated) }))
      ]);
      box.replaceChildren(
        h("h2", { text: e.title }), h("span", { class: "badge", text: e.category }), card,
        h("div", { class: "actions" }, [
          h("button", { class: "btn", id: "d-edit", text: "编辑", onclick: function () { openEntryModal(e); } }),
          h("button", { class: "btn danger", id: "d-del", text: "删除", onclick: function () { confirmDelete(e); } })
        ]));
      api("POST", "/api/strength", { password: e.password }).then(function (s) {
        strengthBox.parentNode && strengthBox.replaceChildren.apply(strengthBox, meter(s.level, s.label + "（约 " + s.bits + " 位熵）"));
      });
    });
  }

  // ---------------------------------------------------------------- 弹窗
  function modal(content) {
    var mask = h("div", { class: "mask" }, [h("div", { class: "modal" }, content)]);
    mask.addEventListener("mousedown", function (e) { if (e.target === mask) close(); });
    function close() { if (mask.parentNode) mask.parentNode.removeChild(mask); }
    document.body.appendChild(mask);
    return close;
  }

  function openEntryModal(e) {
    var isEdit = !!e;
    var f = {
      title: h("input", { type: "text", id: "f-title", maxlength: 200 }),
      username: h("input", { type: "text", id: "f-user", maxlength: 200, autocomplete: "off" }),
      password: h("input", { type: "text", id: "f-pw", maxlength: 1000, autocomplete: "off" }),
      url: h("input", { type: "text", id: "f-url", maxlength: 500 }),
      category: h("input", { type: "text", id: "f-cat", maxlength: 50, list: "cat-list" }),
      notes: h("textarea", { id: "f-notes", maxlength: 5000 })
    };
    if (e) { Object.keys(f).forEach(function (k) { f[k].value = e[k] || ""; }); } else { f.category.value = state.category || "默认"; }
    var dl = h("datalist", { id: "cat-list" }, Object.keys(state.cats).map(function (c) { return h("option", { value: c }); }));
    var sbox = h("div");
    var upd = bindStrength(f.password, sbox);
    upd();
    var err = h("div", { class: "err", id: "f-err" });

    // 口令生成器
    var len = h("input", { type: "range", min: 8, max: 64, value: 16, id: "g-len" });
    var lenLab = h("span", { text: "16", id: "g-len-label" });
    len.addEventListener("input", function () { lenLab.textContent = len.value; });
    function chk(id, label, on) { var c = h("input", { type: "checkbox", id: id }); c.checked = on; return [c, h("label", { class: "c" }, [c, label])]; }
    var cu = chk("g-up", "大写字母", true), cl = chk("g-low", "小写字母", true), cd = chk("g-dig", "数字", true),
        cs = chk("g-sym", "符号", true), ca = chk("g-amb", "排除易混淆字符", false);
    var genBtn = h("button", { class: "btn small", id: "g-btn", type: "button", text: "生成随机口令", onclick: function () {
      api("POST", "/api/generate", { length: +len.value, upper: cu[0].checked, lower: cl[0].checked, digits: cd[0].checked,
        symbols: cs[0].checked, no_ambiguous: ca[0].checked }).then(function (r) {
        if (!r.ok) { err.textContent = r.error; return; }
        err.textContent = ""; f.password.value = r.password; upd();
      });
    } });
    var gen = h("div", { class: "gen" }, [
      h("div", { class: "row" }, [h("span", { text: "长度" }), h("div", { class: "grow" }, [len]), lenLab, genBtn]),
      h("div", { class: "opts" }, [cu[1], cl[1], cd[1], cs[1], ca[1]])
    ]);

    var close;
    var saveBtn = h("button", { class: "btn primary", id: "f-save", text: "保存", onclick: function () {
      err.textContent = "";
      var body = { id: e ? e.id : undefined };
      Object.keys(f).forEach(function (k) { body[k] = f[k].value; });
      if (!body.title.trim()) { err.textContent = "标题不能为空"; return; }
      api("POST", "/api/entry", body).then(function (r) {
        if (!r.ok) { err.textContent = r.error; return; }
        close(); state.selected = r.id; state.showPw = false; toast(isEdit ? "已保存修改" : "已添加条目"); loadEntries();
      });
    } });
    close = modal([
      h("h3", { text: isEdit ? "编辑条目" : "新建条目" }),
      h("label", { class: "f", text: "标题 *" }), f.title,
      h("div", { class: "row" }, [
        h("div", { class: "grow" }, [h("label", { class: "f", text: "用户名" }), f.username]),
        h("div", { class: "grow" }, [h("label", { class: "f", text: "分类" }), f.category, dl])]),
      h("label", { class: "f", text: "口令" }), f.password, sbox, gen,
      h("label", { class: "f", text: "网址" }), f.url,
      h("label", { class: "f", text: "备注（可存放机密信息）" }), f.notes,
      err,
      h("div", { class: "foot" }, [h("button", { class: "btn", id: "f-cancel", text: "取消", onclick: function () { close(); } }), saveBtn])
    ]);
    f.title.focus();
  }

  function confirmDelete(e) {
    var close = modal([
      h("h3", { text: "删除条目" }),
      h("p", { text: "确定要删除“" + e.title + "”吗？此操作不可撤销。" }),
      h("div", { class: "foot" }, [
        h("button", { class: "btn", id: "del-cancel", text: "取消", onclick: function () { close(); } }),
        h("button", { class: "btn danger", id: "del-ok", text: "确认删除", onclick: function () {
          api("POST", "/api/entry/delete", { id: e.id }).then(function () { close(); state.selected = null; toast("已删除"); loadEntries(); });
        } })])
    ]);
  }

  function openSettings() {
    var a = state.status.author;
    var old = h("input", { type: "password", id: "cm-old", autocomplete: "current-password" });
    var nw = h("input", { type: "password", id: "cm-new", autocomplete: "new-password", placeholder: "至少 8 位" });
    var sbox = h("div"); bindStrength(nw, sbox);
    var err = h("div", { class: "err", id: "cm-err" });
    var fileIn = h("input", { type: "file", id: "imp-file", accept: ".pwv,.dat,application/octet-stream", class: "hidden" });
    var close;
    fileIn.addEventListener("change", function () {
      var file = fileIn.files[0]; if (!file) return;
      var rd = new FileReader();
      rd.onload = function () {
        api("POST", "/api/import", { content: String(rd.result) }).then(function (r) {
          if (!r.ok) { err.textContent = "导入失败：" + r.error; return; }
          close(); toast("导入成功，请用备份对应的主密码解锁"); boot();
        });
      };
      rd.readAsText(file);
    });
    close = modal([
      h("h3", { text: "设置" }),
      h("div", { class: "sec-title", text: "修改主密码" }),
      h("label", { class: "f", text: "当前主密码" }), old,
      h("label", { class: "f", text: "新主密码" }), nw, sbox,
      h("div", { class: "row mt12" }, [
        h("button", { class: "btn primary small", id: "cm-btn", text: "修改主密码", onclick: function () {
          err.textContent = "";
          api("POST", "/api/change_master", { old: old.value, new: nw.value }).then(function (r) {
            if (!r.ok) { err.textContent = r.error; return; }
            old.value = nw.value = ""; sbox.replaceChildren(); toast("主密码已修改，数据已用新密钥重新加密");
          });
        } })]),
      err,
      h("div", { class: "sec-title", text: "加密备份与恢复" }),
      h("div", { class: "muted hint2", text: "备份文件本身就是加密文件，需用对应的主密码才能解锁。导入会替换当前保险箱。" }),
      h("div", { class: "row" }, [
        h("a", { class: "btn small", id: "exp-btn", href: "#", text: "导出加密备份", onclick: function (ev) {
          ev.preventDefault();
          fetch("/api/export", { headers: { "X-Token": TOKEN } }).then(function (r) { return r.blob(); }).then(function (b) {
            var url = URL.createObjectURL(b);
            var l = h("a", { href: url, download: "vault-backup.pwv" }); document.body.appendChild(l); l.click(); document.body.removeChild(l);
            setTimeout(function () { URL.revokeObjectURL(url); }, 2000); toast("已导出加密备份");
          });
        } }),
        h("button", { class: "btn small", id: "imp-btn", text: "导入备份…", onclick: function () { fileIn.click(); } }), fileIn]),
      h("div", { class: "sec-title", text: "安全参数与关于" }),
      h("div", { class: "kv" }, [h("span", { text: "数据加密" }), h("span", { text: "AES-256-GCM" })]),
      h("div", { class: "kv" }, [h("span", { text: "密钥派生" }), h("span", { text: "PBKDF2-HMAC-SHA256，600000 次迭代" })]),
      h("div", { class: "kv" }, [h("span", { text: "空闲自动锁定" }), h("span", { text: Math.round(state.status.idle_seconds / 60) + " 分钟" })]),
      h("div", { class: "kv" }, [h("span", { text: "剪贴板自动清除" }), h("span", { text: CLIP_CLEAR_SECONDS + " 秒" })]),
      h("div", { class: "kv" }, [h("span", { text: "作者" }), h("span", { id: "about-author", text: authorParts(a, false).join(" / ") || "—" })]),
      h("div", { class: "foot" }, [
        h("button", { class: "btn danger", id: "quit-btn", text: "退出程序", onclick: function () {
          api("POST", "/api/quit", {}).then(function () {
            mount(h("div", { class: "auth" }, [h("div", { class: "auth-card" }, [logo("程序已退出"), h("p", { class: "muted", text: "保险箱已锁定，本地服务已关闭，可以关闭此页面。" })])]));
          });
        } }),
        h("button", { class: "btn", id: "set-close", text: "关闭", onclick: function () { close(); } })])
    ]);
  }

  // ---------------------------------------------------------------- 启动 / 轮询
  function boot(msg) {
    return api("GET", "/api/status").then(function (r) {
      if (!r.ok) { mount(h("div", { class: "auth" }, [h("div", { class: "auth-card" }, [logo("无法连接"), h("p", { text: "会话令牌无效，请从程序控制台输出的地址重新打开。" })])])); return; }
      state.status = r;
      document.querySelectorAll(".mask").forEach(function (m) { m.remove(); });
      if (!r.exists) renderSetup();
      else if (!r.unlocked) renderLogin(typeof msg === "string" ? msg : "");
      else renderMain();
    });
  }

  setInterval(function () {
    if (!state.status || !state.status.unlocked) return;
    api("GET", "/api/status").then(function (r) {
      if (!r.ok) return;
      state.status = r;
      if (!r.unlocked) { boot("因长时间无操作，保险箱已自动锁定"); return; }
      var el = document.getElementById("idle");
      if (el) { var m = Math.floor(r.remaining_idle / 60), s = r.remaining_idle % 60; el.textContent = "自动锁定倒计时 " + m + ":" + (s < 10 ? "0" : "") + s; }
    });
  }, 1000);

  ["mousemove", "keydown", "click"].forEach(function (ev) {
    document.addEventListener(ev, function () {
      var now = Date.now();
      if (state.status && state.status.unlocked && now - lastPing > 10000) { lastPing = now; api("POST", "/api/ping", {}); }
    }, true);
  });

  boot();
})();
