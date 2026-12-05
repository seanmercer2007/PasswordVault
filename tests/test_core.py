# -*- coding: utf-8 -*-
"""核心模块单元测试。运行： python -m unittest tests.test_core -v"""
import base64, json, os, shutil, sys, tempfile, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import vault_core as vc

FAST = vc.MIN_ITERATIONS   # 测试用较少迭代以加快速度


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.p = os.path.join(self.d, "v.dat")
        self.v = vc.Vault(self.p, iterations=FAST)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def mk(self, pw="Master#2026"):
        self.v.create(pw)
        return pw

    # T01 创建并解锁
    def test_create_unlock_roundtrip(self):
        pw = self.mk()
        self.v.add_entry("邮箱", "me@x.com", "p@ss", "https://mail.x.com", "备注", "邮箱")
        self.v.lock()
        self.assertFalse(self.v.unlocked)
        v2 = vc.Vault(self.p, iterations=FAST)
        v2.unlock(pw)
        self.assertEqual(len(v2.entries), 1)
        self.assertEqual(v2.entries[0]["password"], "p@ss")

    # T02 文件中不出现明文
    def test_no_plaintext_on_disk(self):
        self.mk()
        self.v.add_entry("银行卡", "zhangsan", "SuperSecret-9981", "", "", "金融")
        raw = open(self.p, "rb").read()
        for s in (b"SuperSecret-9981", b"zhangsan", "银行卡".encode()):
            self.assertNotIn(s, raw)

    # T03 错误主密码
    def test_wrong_password(self):
        self.mk()
        self.v.lock()
        with self.assertRaises(vc.WrongPassword):
            self.v.unlock("wrong-password")
        self.assertEqual(self.v.failed_attempts(), 1)

    # T04 密文篡改被检测
    def test_ciphertext_tamper(self):
        pw = self.mk()
        self.v.add_entry("a", "b", "c")
        doc = json.load(open(self.p))
        ct = bytearray(base64.b64decode(doc["ciphertext"]))
        ct[5] ^= 0x01
        doc["ciphertext"] = base64.b64encode(bytes(ct)).decode()
        json.dump(doc, open(self.p, "w"))
        self.v.lock()
        with self.assertRaises(vc.WrongPassword):
            self.v.unlock(pw)

    # T05 头部篡改（改盐）被 AAD 检测
    def test_header_tamper_salt(self):
        pw = self.mk()
        doc = json.load(open(self.p))
        salt = bytearray(base64.b64decode(doc["salt"]))
        salt[0] ^= 0xFF
        doc["salt"] = base64.b64encode(bytes(salt)).decode()
        json.dump(doc, open(self.p, "w"))
        self.v.lock()
        with self.assertRaises(vc.WrongPassword):
            self.v.unlock(pw)

    # T06 迭代次数降级被拒绝
    def test_iteration_downgrade_rejected(self):
        pw = self.mk()
        doc = json.load(open(self.p))
        doc["iterations"] = 1000
        json.dump(doc, open(self.p, "w"))
        self.v.lock()
        with self.assertRaises(vc.VaultCorrupted):
            self.v.unlock(pw)

    # T07 迭代次数过大被拒绝（防 DoS）
    def test_iteration_dos_rejected(self):
        pw = self.mk()
        doc = json.load(open(self.p))
        doc["iterations"] = 10 ** 9
        json.dump(doc, open(self.p, "w"))
        self.v.lock()
        t = time.time()
        with self.assertRaises(vc.VaultCorrupted):
            self.v.unlock(pw)
        self.assertLess(time.time() - t, 1.0)

    # T08 每次保存 nonce 都不同
    def test_nonce_unique(self):
        self.mk()
        seen = set()
        for i in range(20):
            self.v.add_entry(f"e{i}")
            seen.add(json.load(open(self.p))["nonce"])
        self.assertEqual(len(seen), 20)

    # T09 同一主密码两个保险箱盐不同
    def test_salt_unique(self):
        self.mk("Same-Master-1")
        p2 = os.path.join(self.d, "v2.dat")
        v2 = vc.Vault(p2, iterations=FAST)
        v2.create("Same-Master-1")
        self.assertNotEqual(json.load(open(self.p))["salt"], json.load(open(p2))["salt"])

    # T10 增删改查
    def test_crud(self):
        self.mk()
        e = self.v.add_entry("GitHub", "u", "p", "https://github.com", "", "开发")
        self.v.update_entry(e["id"], password="newp", notes="n")
        self.assertEqual(self.v.get_entry(e["id"])["password"], "newp")
        self.assertEqual(len(self.v.search("git")), 1)
        self.assertEqual(len(self.v.search("", "开发")), 1)
        self.assertEqual(len(self.v.search("不存在")), 0)
        self.v.delete_entry(e["id"])
        self.assertEqual(len(self.v.entries), 0)
        with self.assertRaises(vc.VaultError):
            self.v.delete_entry("nope")

    # T11 空标题被拒绝
    def test_empty_title(self):
        self.mk()
        with self.assertRaises(vc.VaultError):
            self.v.add_entry("   ")

    # T12 主密码太短
    def test_short_master(self):
        with self.assertRaises(vc.VaultError):
            self.v.create("short")

    # T13 修改主密码
    def test_change_master(self):
        pw = self.mk()
        self.v.add_entry("x", "y", "z")
        with self.assertRaises(vc.WrongPassword):
            self.v.change_master("bad", "NewMaster#1")
        self.v.change_master(pw, "NewMaster#1")
        self.v.lock()
        with self.assertRaises(vc.WrongPassword):
            self.v.unlock(pw)
        self.v.unlock("NewMaster#1")
        self.assertEqual(self.v.entries[0]["password"], "z")

    # T14 防暴力破解：5 次免费，第 6 次起锁定
    def test_lockout(self):
        self.mk()
        self.v.lock()
        for i in range(5):
            with self.assertRaises(vc.WrongPassword):
                self.v.unlock("bad-%d" % i)
        with self.assertRaises(vc.VaultLocked) as cm:
            self.v.unlock("bad-6")
        self.assertGreater(cm.exception.seconds, 0)
        # 锁定期间即使密码正确也被拒绝
        with self.assertRaises(vc.VaultLocked):
            self.v.unlock("Master#2026")

    # T15 锁定状态持久化（重新实例化后仍有效）
    def test_lockout_persistent(self):
        self.mk()
        self.v.lock()
        for i in range(6):
            try:
                self.v.unlock("bad")
            except vc.VaultError:
                pass
        v2 = vc.Vault(self.p, iterations=FAST)
        with self.assertRaises(vc.VaultLocked):
            v2.unlock("Master#2026")

    # T16 成功解锁清零失败计数
    def test_fail_counter_reset(self):
        pw = self.mk()
        self.v.lock()
        for i in range(3):
            with self.assertRaises(vc.WrongPassword):
                self.v.unlock("bad")
        self.v.unlock(pw)
        self.assertEqual(self.v.failed_attempts(), 0)

    # T17 备份导出/导入
    def test_export_import(self):
        pw = self.mk()
        self.v.add_entry("a", "b", "c")
        data = self.v.export_bytes()
        self.v.add_entry("later")
        self.v.import_bytes(data)
        self.assertFalse(self.v.unlocked)
        self.v.unlock(pw)
        self.assertEqual(len(self.v.entries), 1)

    # T18 导入非法文件被拒绝
    def test_import_garbage(self):
        self.mk()
        for bad in (b"not json", b"{}", json.dumps({"magic": "X"}).encode()):
            with self.assertRaises(vc.VaultCorrupted):
                self.v.import_bytes(bad)

    # T19 未解锁不能操作
    def test_not_unlocked(self):
        self.mk()
        self.v.lock()
        with self.assertRaises(vc.VaultNotUnlocked):
            self.v.add_entry("x")
        with self.assertRaises(vc.VaultNotUnlocked):
            self.v.search()

    # T20 保存产生 .bak 且无遗留 .tmp
    def test_atomic_write(self):
        self.mk()
        self.v.add_entry("a")
        self.assertTrue(os.path.isfile(self.p + ".bak"))
        self.assertFalse(os.path.exists(self.p + ".tmp"))


class GeneratorTests(unittest.TestCase):
    # T21 长度与字符类
    def test_length_and_classes(self):
        for n in (8, 16, 32, 64, 128):
            for _ in range(50):
                p = vc.generate_password(n)
                self.assertEqual(len(p), n)
                self.assertTrue(any(c.islower() for c in p))
                self.assertTrue(any(c.isupper() for c in p))
                self.assertTrue(any(c.isdigit() for c in p))
                self.assertTrue(any(c in vc.SYMBOLS for c in p))

    # T22 仅数字
    def test_digits_only(self):
        p = vc.generate_password(12, upper=False, lower=False, symbols=False)
        self.assertTrue(p.isdigit())

    # T23 排除易混淆字符
    def test_no_ambiguous(self):
        for _ in range(200):
            p = vc.generate_password(32, no_ambiguous=True)
            self.assertFalse(any(c in vc.AMBIGUOUS for c in p))

    # T24 非法参数
    def test_invalid(self):
        with self.assertRaises(ValueError):
            vc.generate_password(4)
        with self.assertRaises(ValueError):
            vc.generate_password(16, False, False, False, False)

    # T25 不重复
    def test_uniqueness(self):
        s = {vc.generate_password(16) for _ in range(2000)}
        self.assertEqual(len(s), 2000)


class StrengthTests(unittest.TestCase):
    # T26 强度分级
    def test_levels(self):
        self.assertEqual(vc.estimate_strength("password")["level"], 0)
        self.assertEqual(vc.estimate_strength("123456")["level"], 0)
        self.assertLessEqual(vc.estimate_strength("abc12345")["level"], 1)
        self.assertGreaterEqual(vc.estimate_strength("Xk9#mP2$vL7qR4!z")["level"], 3)
        self.assertEqual(vc.estimate_strength("")["level"], 0)

    # T27 单调性：加长口令熵不降低
    def test_monotonic(self):
        a = vc.estimate_strength("Xk9#mP2$")["bits"]
        b = vc.estimate_strength("Xk9#mP2$vL7qR4!z")["bits"]
        self.assertGreater(b, a)


if __name__ == "__main__":
    unittest.main(verbosity=2)
