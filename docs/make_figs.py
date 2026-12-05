# -*- coding: utf-8 -*-
"""生成报告用图（黑白灰风格）。运行： python docs/make_figs.py"""
import json, os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Polygon

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "figs"); os.makedirs(OUT, exist_ok=True)
for f in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "C:/Windows/Fonts/msyh.ttc"):
    if os.path.exists(f):
        fm.fontManager.addfont(f)
        plt.rcParams["font.family"] = fm.FontProperties(fname=f).get_name(); break
plt.rcParams["axes.unicode_minus"] = False
FS = 9
W = 5.9   # 约 15 cm


def box(ax, x, y, w, h, text, fc="#f2f2f2", ec="#222", fs=FS, bold=False, lw=1.0):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.01,rounding_size=0.015", fc=fc, ec=ec, lw=lw))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, fontweight="bold" if bold else "normal", linespacing=1.4)


def arrow(ax, p1, p2, text=None, both=False, fs=8, off=(0, 0.02)):
    ax.add_patch(FancyArrowPatch(p1, p2, arrowstyle="<|-|>" if both else "-|>", mutation_scale=9, lw=1.0, color="#222"))
    if text:
        ax.text((p1[0] + p2[0]) / 2 + off[0], (p1[1] + p2[1]) / 2 + off[1], text, ha="center", va="bottom", fontsize=fs)


def new(h):
    fig = plt.figure(figsize=(W, h), dpi=220)
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
    return fig, ax


# ---------- 图1 总体架构 ----------
fig, ax = new(3.9)
ax.add_patch(FancyBboxPatch((0.03, 0.74), 0.94, 0.22, boxstyle="round,pad=0.005,rounding_size=0.01", fc="white", ec="#555", ls="--", lw=0.8))
ax.text(0.05, 0.935, "表示层（浏览器）", fontsize=8, va="top")
for i, t in enumerate(["初始化/登录\n界面", "条目管理\n列表·详情·搜索", "口令生成器\n强度条", "设置/备份\n关于"]):
    box(ax, 0.06 + i * 0.225, 0.765, 0.2, 0.12, t, fs=8)
ax.add_patch(FancyBboxPatch((0.03, 0.34), 0.94, 0.30, boxstyle="round,pad=0.005,rounding_size=0.01", fc="white", ec="#555", ls="--", lw=0.8))
ax.text(0.05, 0.625, "服务层（vault_app.py，仅监听 127.0.0.1）", fontsize=8, va="top")
for i, t in enumerate(["会话令牌 + Host 校验", "路由与参数校验", "安全响应头（CSP 等）", "空闲超时自动锁定"]):
    box(ax, 0.06 + i * 0.225, 0.37, 0.2, 0.12, t, fs=8)
ax.add_patch(FancyBboxPatch((0.03, 0.02), 0.94, 0.24, boxstyle="round,pad=0.005,rounding_size=0.01", fc="white", ec="#555", ls="--", lw=0.8))
ax.text(0.05, 0.245, "核心层（vault_core.py）", fontsize=8, va="top")
for i, t in enumerate(["PBKDF2 密钥派生", "AES-256-GCM\n加解密", "防暴力破解\n指数退避", "口令生成\n强度估计"]):
    box(ax, 0.06 + i * 0.225, 0.045, 0.2, 0.12, t, fs=8)
arrow(ax, (0.5, 0.74), (0.5, 0.645), "HTTP/JSON（X-Token）", both=True, off=(0.17, 0.0))
arrow(ax, (0.5, 0.34), (0.5, 0.265), "函数调用", both=True, off=(0.1, 0.0))
fig.savefig(os.path.join(OUT, "fig_arch.png")); plt.close(fig)

# ---------- 图2 解锁流程 ----------
fig, ax = new(4.6)
def diamond(cx, cy, w, h, text):
    ax.add_patch(Polygon([(cx, cy + h / 2), (cx + w / 2, cy), (cx, cy - h / 2), (cx - w / 2, cy)], fc="#f2f2f2", ec="#222", lw=1.0))
    ax.text(cx, cy, text, ha="center", va="center", fontsize=8, linespacing=1.3)
box(ax, 0.30, 0.91, 0.40, 0.07, "输入主密码，请求解锁", fs=8)
diamond(0.5, 0.78, 0.46, 0.13, "处于锁定期？")
box(ax, 0.30, 0.60, 0.40, 0.07, "读取文件并校验头部\n（魔数/版本/迭代次数范围）", fs=8)
box(ax, 0.30, 0.47, 0.40, 0.07, "PBKDF2 派生 256 位密钥", fs=8)
diamond(0.5, 0.34, 0.46, 0.13, "AES-GCM 认证\n解密是否成功？")
box(ax, 0.30, 0.10, 0.40, 0.07, "解锁成功：失败计数清零\n密钥仅保存在内存", fs=8, fc="#d9d9d9")
box(ax, 0.77, 0.52, 0.21, 0.09, "返回 HTTP 429\n提示剩余秒数", fs=8, fc="#d9d9d9")
box(ax, 0.77, 0.14, 0.21, 0.11, "失败计数 +1\n超过 5 次则按\n指数退避锁定", fs=8, fc="#d9d9d9")
box(ax, 0.02, 0.60, 0.20, 0.07, "格式非法：拒绝", fs=8, fc="#d9d9d9")
arrow(ax, (0.5, 0.91), (0.5, 0.845))
arrow(ax, (0.5, 0.715), (0.5, 0.67), "否", off=(0.03, 0.0))
arrow(ax, (0.73, 0.78), (0.875, 0.61), "是", off=(0.0, 0.0))
arrow(ax, (0.5, 0.60), (0.5, 0.54))
arrow(ax, (0.30, 0.635), (0.22, 0.635), "非法", off=(0.0, 0.015))
arrow(ax, (0.5, 0.47), (0.5, 0.405))
arrow(ax, (0.5, 0.275), (0.5, 0.17), "是", off=(0.03, 0.0))
arrow(ax, (0.73, 0.34), (0.875, 0.25), "否", off=(0.0, 0.0))
fig.savefig(os.path.join(OUT, "fig_flow.png")); plt.close(fig)

# ---------- 图3 文件结构 ----------
fig, ax = new(2.4)
ax.text(0.5, 0.95, "vault.dat（JSON 文本，二进制字段为 Base64）", ha="center", fontsize=9, fontweight="bold")
ax.add_patch(FancyBboxPatch((0.04, 0.22), 0.60, 0.60, boxstyle="round,pad=0.005,rounding_size=0.01", fc="#ececec", ec="#222", lw=1.0))
ax.text(0.34, 0.77, "头部（明文，但被 GCM 认证）", ha="center", fontsize=8.5, fontweight="bold")
for i, t in enumerate(["magic = PWVAULT", "version = 1", "kdf = PBKDF2-HMAC-SHA256", "iterations = 600000", "salt（16 字节随机）"]):
    ax.text(0.07, 0.68 - i * 0.087, t, fontsize=8.5, family="monospace" if i < 4 else None)
box(ax, 0.68, 0.55, 0.28, 0.20, "nonce\n12 字节随机\n每次保存重新生成", fs=8.5)
box(ax, 0.68, 0.24, 0.28, 0.24, "ciphertext\nAES-256-GCM 密文\n+ 16 字节认证标签", fs=8.5, fc="#d9d9d9")
ax.add_patch(FancyArrowPatch((0.34, 0.22), (0.34, 0.10), arrowstyle="-|>", mutation_scale=9, lw=1, color="#222"))
ax.text(0.34, 0.04, "头部规范化 JSON 作为 AAD 参与认证", ha="center", fontsize=8.5)
ax.add_patch(FancyArrowPatch((0.64, 0.38), (0.68, 0.38), arrowstyle="-|>", mutation_scale=7, lw=0.8, color="#222"))
fig.savefig(os.path.join(OUT, "fig_format.png")); plt.close(fig)

# ---------- 图4 KDF 迭代次数 vs 耗时 ----------
B = json.load(open(os.path.join(HERE, "benchmark.json"), encoding="utf8"))
xs = [r["iterations"] / 1000 for r in B["kdf"]]
ys = [r["median_s"] for r in B["kdf"]]
fig = plt.figure(figsize=(W, 2.9), dpi=220)
ax = fig.add_axes([0.11, 0.17, 0.85, 0.74])
ax.plot(xs, ys, "-o", color="black", lw=1.2, ms=4)
offs = [(-4, 8), (6, -14), (-10, 8), (-4, 8), (0, 8), (-14, 6)]
for (x, y), o in zip(zip(xs, ys), offs):
    ax.annotate(f"{y:.3f}", (x, y), textcoords="offset points", xytext=o, ha="center", fontsize=8)
ax.axvline(600, color="#666", ls="--", lw=0.8)
ax.text(612, max(ys) * 0.12, "默认 600000 次", fontsize=8, color="#333")
ax.set_xlabel("PBKDF2 迭代次数 / 千次", fontsize=FS); ax.set_ylabel("单次密钥派生耗时 / s", fontsize=FS)
ax.tick_params(labelsize=8); ax.grid(True, ls=":", lw=0.5)
ax.set_ylim(0, max(ys) * 1.18)
fig.savefig(os.path.join(OUT, "fig_kdf.png")); plt.close(fig)
print("figs ok:", os.listdir(OUT))
