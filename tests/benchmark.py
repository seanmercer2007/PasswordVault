# -*- coding: utf-8 -*-
"""性能与安全参数测量。运行： python tests/benchmark.py   结果写入 docs/benchmark.json"""
import json, math, os, platform, shutil, statistics, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import vault_core as vc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
R = {"env": {"python": platform.python_version(), "os": platform.platform(), "cpu": platform.processor() or platform.machine(),
             "cpus": os.cpu_count()}}

# 1. KDF 迭代次数 vs 派生耗时
rows = []
salt = os.urandom(16)
for it in (100_000, 200_000, 300_000, 600_000, 1_000_000, 2_000_000):
    ts = []
    for _ in range(5):
        t = time.perf_counter(); vc.derive_key("Master#2026", salt, it); ts.append(time.perf_counter() - t)
    rows.append({"iterations": it, "median_s": round(statistics.median(ts), 4), "min_s": round(min(ts), 4), "max_s": round(max(ts), 4)})
R["kdf"] = rows
rate = 600_000 / [r for r in rows if r["iterations"] == 600_000][0]["median_s"]   # HMAC 次数/秒
guesses_per_s = 1 / [r for r in rows if r["iterations"] == 600_000][0]["median_s"]
R["guesses_per_s_single_core"] = round(guesses_per_s, 2)

# 2. 条目规模 vs 解锁/保存耗时与文件大小
d = tempfile.mkdtemp()
scal = []
for n in (10, 100, 1000, 5000):
    p = os.path.join(d, f"v{n}.dat")
    v = vc.Vault(p)                      # 默认 600000 次迭代
    v.create("Master#2026")
    for i in range(n):
        v.entries.append({"id": f"{i:032x}", "title": f"站点{i}", "username": f"user{i}@example.com",
                          "password": vc.generate_password(20), "url": f"https://site{i}.example.com",
                          "notes": "备注内容" * 5, "category": "默认", "created": 0, "updated": 0})
    t = time.perf_counter(); v.save(); t_save = time.perf_counter() - t
    v.lock()
    t = time.perf_counter(); v.unlock("Master#2026"); t_unlock = time.perf_counter() - t
    t = time.perf_counter(); res = v.search("site4"); t_search = time.perf_counter() - t
    scal.append({"entries": n, "file_kb": round(os.path.getsize(p) / 1024, 1), "save_ms": round(t_save * 1000, 1),
                 "unlock_s": round(t_unlock, 3), "search_ms": round(t_search * 1000, 2)})
shutil.rmtree(d, ignore_errors=True)
R["scale"] = scal

# 3. 口令生成器均匀性：仅小写字母，26 类，卡方检验（df=25，α=0.05 临界值 37.652）
N = 260_000
cnt = {}
for _ in range(N // 64):
    for c in vc.generate_password(64, upper=False, digits=False, symbols=False):
        cnt[c] = cnt.get(c, 0) + 1
total = sum(cnt.values())
exp = total / 26
chi2 = sum((cnt.get(chr(97 + i), 0) - exp) ** 2 / exp for i in range(26))
R["uniformity"] = {"samples": total, "chi2": round(chi2, 2), "df": 25, "critical_0.05": 37.652,
                   "min_freq": round(min(cnt.values()) / total * 100, 3), "max_freq": round(max(cnt.values()) / total * 100, 3),
                   "expected_pct": round(100 / 26, 3)}

# 4. 生成口令的强度估计
ent = {}
for L in (8, 12, 16, 20, 32):
    bits = [vc.estimate_strength(vc.generate_password(L))["bits"] for _ in range(200)]
    ent[L] = round(statistics.mean(bits), 1)
R["generated_entropy_bits"] = ent

# 5. 暴力破解代价估算（单核 CPU，离线猜测每秒 guesses_per_s 次；期望需遍历一半空间）
def years(bits): return (2 ** (bits - 1)) / guesses_per_s / (3600 * 24 * 365)
cases = [("8 位纯数字", 8 * math.log2(10)), ("8 位小写字母", 8 * math.log2(26)), ("8 位大小写+数字", 8 * math.log2(62)),
         ("10 位大小写+数字+符号", 10 * math.log2(94)), ("12 位大小写+数字+符号", 12 * math.log2(94)),
         ("16 位大小写+数字+符号", 16 * math.log2(94))]
R["bruteforce"] = [{"case": n, "bits": round(b, 1), "years_single_core": years(b)} for n, b in cases]

# 6. 代码规模
loc = {}
for f in ("vault_core.py", "vault_app.py", "web/app.js", "web/style.css", "web/index.html",
          "tests/test_core.py", "tests/test_api.py", "tests/e2e_shots.py", "tests/benchmark.py"):
    loc[f] = sum(1 for _ in open(os.path.join(ROOT, f), encoding="utf8"))
R["loc"] = loc

json.dump(R, open(os.path.join(ROOT, "docs", "benchmark.json"), "w", encoding="utf8"), ensure_ascii=False, indent=1)
print(json.dumps(R, ensure_ascii=False, indent=1))
