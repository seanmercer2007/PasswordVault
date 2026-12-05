# -*- coding: utf-8 -*-
"""
vault_core.py —— 口令与机密信息存储系统：核心加密与存储模块

安全设计要点
  1. 密钥派生：主密码经 PBKDF2-HMAC-SHA256（默认 600000 次迭代，16 字节随机盐）派生 256 位密钥。
  2. 加密：AES-256-GCM（认证加密），每次保存都重新生成 12 字节随机 nonce。
  3. 头部认证：文件头（魔数、版本、KDF 名称、迭代次数、盐）作为 AAD 参与认证，篡改即解密失败。
  4. 原子写入：先写临时文件再 os.replace，并保留一份 .bak，避免写入中断造成数据损坏。
  5. 防暴力破解：连续输错主密码后，按指数退避锁定，计数持久化到 .state 文件。
"""
import base64
import hashlib
import json
import math
import os
import secrets
import string
import time
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = "PWVAULT"
VERSION = 1
KDF_NAME = "PBKDF2-HMAC-SHA256"
DEFAULT_ITERATIONS = 600_000
MIN_ITERATIONS = 100_000       # 低于此值视为被降级/篡改，拒绝处理
MAX_ITERATIONS = 10_000_000    # 高于此值拒绝处理，防止恶意文件造成拒绝服务
SALT_LEN = 16
NONCE_LEN = 12
MIN_MASTER_LEN = 8

# 防暴力破解策略
FREE_ATTEMPTS = 5          # 前 5 次错误不锁定
BASE_LOCK_SECONDS = 30     # 第 6 次错误起锁定 30 秒，之后每次翻倍
MAX_LOCK_SECONDS = 900     # 最长锁定 15 分钟


class VaultError(Exception):
    """保险箱相关错误的基类。"""


class WrongPassword(VaultError):
    """主密码错误（或密文被篡改——两者在 GCM 下不可区分）。"""


class VaultCorrupted(VaultError):
    """文件格式不合法。"""


class VaultLocked(VaultError):
    """因多次输错主密码而被临时锁定。"""

    def __init__(self, seconds):
        super().__init__(f"尝试次数过多，请 {seconds} 秒后再试")
        self.seconds = seconds


class VaultNotUnlocked(VaultError):
    pass


def _b64e(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def _b64d(s: str) -> bytes:
    return base64.b64decode(s.encode("ascii"), validate=True)


def derive_key(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, dklen=32)


def _aad(header: dict) -> bytes:
    """被认证的头部字段，使用规范化 JSON 保证两端一致。"""
    core = {k: header[k] for k in ("magic", "version", "kdf", "iterations", "salt")}
    return json.dumps(core, sort_keys=True, separators=(",", ":")).encode("utf-8")


# ----------------------------------------------------------------- 口令工具
AMBIGUOUS = "O0oIl1|"
SYMBOLS = "!@#$%^&*()-_=+[]{};:,.?/"

_COMMON = {
    "password", "123456", "12345678", "123456789", "qwerty", "abc123", "111111",
    "iloveyou", "admin", "letmein", "welcome", "monkey", "dragon", "123123",
    "password1", "qwerty123", "1q2w3e4r", "000000", "passw0rd", "admin123",
    "88888888", "66666666", "woaini", "5201314", "a123456", "a12345678",
}


def generate_password(length=16, upper=True, lower=True, digits=True,
                      symbols=True, no_ambiguous=False) -> str:
    """用 secrets（操作系统 CSPRNG）生成随机口令，并保证每个已选字符类至少出现一次。"""
    if not (8 <= length <= 128):
        raise ValueError("长度应在 8 到 128 之间")
    pools = []
    if upper:
        pools.append(string.ascii_uppercase)
    if lower:
        pools.append(string.ascii_lowercase)
    if digits:
        pools.append(string.digits)
    if symbols:
        pools.append(SYMBOLS)
    if not pools:
        raise ValueError("至少选择一种字符类型")
    if no_ambiguous:
        pools = ["".join(c for c in p if c not in AMBIGUOUS) for p in pools]
    allchars = "".join(pools)
    chars = [secrets.choice(p) for p in pools]
    chars += [secrets.choice(allchars) for _ in range(length - len(chars))]
    # Fisher-Yates 洗牌，使用 CSPRNG
    for i in range(len(chars) - 1, 0, -1):
        j = secrets.randbelow(i + 1)
        chars[i], chars[j] = chars[j], chars[i]
    return "".join(chars)


def estimate_strength(password: str) -> dict:
    """基于字符池大小的熵估计，并对常见口令、重复、顺序字符做扣减。返回 bits/level/label。"""
    if not password:
        return {"bits": 0.0, "level": 0, "label": "空"}
    pool = 0
    if any(c.islower() for c in password):
        pool += 26
    if any(c.isupper() for c in password):
        pool += 26
    if any(c.isdigit() for c in password):
        pool += 10
    if any(c in SYMBOLS for c in password):
        pool += len(SYMBOLS)
    if any(not (c.isascii()) for c in password):
        pool += 100
    if pool == 0:
        pool = 10
    bits = len(password) * math.log2(pool)
    # 扣减：重复字符
    unique_ratio = len(set(password)) / len(password)
    bits *= (0.5 + 0.5 * unique_ratio)
    # 扣减：连续递增/递减序列
    seq = 0
    for a, b in zip(password, password[1:]):
        if abs(ord(a) - ord(b)) == 1:
            seq += 1
    bits -= 2.5 * seq
    if password.lower() in _COMMON:
        bits = min(bits, 10.0)
    bits = max(bits, 0.0)
    if bits < 28:
        level, label = 0, "很弱"
    elif bits < 40:
        level, label = 1, "弱"
    elif bits < 60:
        level, label = 2, "中等"
    elif bits < 80:
        level, label = 3, "强"
    else:
        level, label = 4, "很强"
    return {"bits": round(bits, 1), "level": level, "label": label}


# ------------------------------------------------------------------ 保险箱
class Vault:
    def __init__(self, path: str, iterations: int = DEFAULT_ITERATIONS):
        self.path = path
        self.state_path = path + ".state"
        self.iterations = iterations
        self._key = None
        self._header = None
        self.entries = []   # list[dict]

    # ---- 状态
    def exists(self) -> bool:
        return os.path.isfile(self.path)

    @property
    def unlocked(self) -> bool:
        return self._key is not None

    # ---- 防暴力破解状态
    def _load_state(self):
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                s = json.load(f)
            return int(s.get("fails", 0)), float(s.get("locked_until", 0))
        except (OSError, ValueError, TypeError):
            return 0, 0.0

    def _save_state(self, fails, locked_until):
        try:
            with open(self.state_path, "w", encoding="utf-8") as f:
                json.dump({"fails": fails, "locked_until": locked_until}, f)
        except OSError:
            pass

    def lock_remaining(self) -> int:
        _, until = self._load_state()
        return max(0, int(math.ceil(until - time.time())))

    def _register_failure(self):
        fails, _ = self._load_state()
        fails += 1
        until = 0.0
        if fails > FREE_ATTEMPTS:
            delay = min(BASE_LOCK_SECONDS * (2 ** (fails - FREE_ATTEMPTS - 1)), MAX_LOCK_SECONDS)
            until = time.time() + delay
        self._save_state(fails, until)

    def failed_attempts(self) -> int:
        return self._load_state()[0]

    # ---- 创建 / 解锁
    def create(self, master: str):
        if self.exists():
            raise VaultError("保险箱已存在")
        if len(master) < MIN_MASTER_LEN:
            raise VaultError(f"主密码至少 {MIN_MASTER_LEN} 位")
        salt = secrets.token_bytes(SALT_LEN)
        self._header = {"magic": MAGIC, "version": VERSION, "kdf": KDF_NAME,
                        "iterations": self.iterations, "salt": _b64e(salt)}
        self._key = derive_key(master, salt, self.iterations)
        self.entries = []
        self.save()
        self._save_state(0, 0.0)

    def _read_file(self, path=None):
        try:
            with open(path or self.path, "r", encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError) as e:
            raise VaultCorrupted("保险箱文件无法读取或格式错误") from e
        return self._validate(doc)

    @staticmethod
    def _validate(doc):
        try:
            if doc["magic"] != MAGIC or doc["version"] != VERSION or doc["kdf"] != KDF_NAME:
                raise VaultCorrupted("不支持的文件类型或版本")
            it = doc["iterations"]
            if not isinstance(it, int) or not (MIN_ITERATIONS <= it <= MAX_ITERATIONS):
                raise VaultCorrupted("KDF 迭代次数不在允许范围内")
            salt = _b64d(doc["salt"])
            nonce = _b64d(doc["nonce"])
            ct = _b64d(doc["ciphertext"])
            if len(salt) != SALT_LEN or len(nonce) != NONCE_LEN or len(ct) < 16:
                raise VaultCorrupted("文件字段长度不合法")
        except (KeyError, TypeError, ValueError) as e:
            raise VaultCorrupted("文件缺少必要字段或编码错误") from e
        return doc

    def unlock(self, master: str):
        remain = self.lock_remaining()
        if remain > 0:
            raise VaultLocked(remain)
        doc = self._read_file()
        key = derive_key(master, _b64d(doc["salt"]), doc["iterations"])
        try:
            plain = AESGCM(key).decrypt(_b64d(doc["nonce"]), _b64d(doc["ciphertext"]), _aad(doc))
        except InvalidTag:
            self._register_failure()
            remain = self.lock_remaining()
            if remain > 0:
                raise VaultLocked(remain)
            raise WrongPassword("主密码错误（或文件已被篡改）")
        try:
            data = json.loads(plain.decode("utf-8"))
            entries = data["entries"]
        except (ValueError, KeyError) as e:
            raise VaultCorrupted("解密后的数据结构不合法") from e
        self._key = key
        self._header = {k: doc[k] for k in ("magic", "version", "kdf", "iterations", "salt")}
        self.entries = entries
        self._save_state(0, 0.0)

    def lock(self):
        self._key = None
        self._header = None
        self.entries = []

    # ---- 保存
    def save(self):
        if not self.unlocked:
            raise VaultNotUnlocked("保险箱未解锁")
        nonce = secrets.token_bytes(NONCE_LEN)
        plain = json.dumps({"entries": self.entries}, ensure_ascii=False).encode("utf-8")
        ct = AESGCM(self._key).encrypt(nonce, plain, _aad(self._header))
        doc = dict(self._header)
        doc["nonce"] = _b64e(nonce)
        doc["ciphertext"] = _b64e(ct)
        tmp = self.path + ".tmp"
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        if os.path.isfile(self.path):
            try:
                with open(self.path, "rb") as s, open(self.path + ".bak", "wb") as d:
                    d.write(s.read())
            except OSError:
                pass
        os.replace(tmp, self.path)

    # ---- 条目增删改查
    def _need(self):
        if not self.unlocked:
            raise VaultNotUnlocked("保险箱未解锁")

    def add_entry(self, title, username="", password="", url="", notes="", category="默认") -> dict:
        self._need()
        if not title.strip():
            raise VaultError("标题不能为空")
        now = int(time.time())
        e = {"id": uuid.uuid4().hex, "title": title.strip(), "username": username,
             "password": password, "url": url, "notes": notes,
             "category": (category or "默认").strip() or "默认",
             "created": now, "updated": now}
        self.entries.append(e)
        self.save()
        return e

    def update_entry(self, eid, **fields) -> dict:
        self._need()
        for e in self.entries:
            if e["id"] == eid:
                for k in ("title", "username", "password", "url", "notes", "category"):
                    if k in fields:
                        e[k] = fields[k]
                if not e["title"].strip():
                    raise VaultError("标题不能为空")
                e["category"] = (e["category"] or "默认").strip() or "默认"
                e["updated"] = int(time.time())
                self.save()
                return e
        raise VaultError("条目不存在")

    def delete_entry(self, eid):
        self._need()
        n = len(self.entries)
        self.entries = [e for e in self.entries if e["id"] != eid]
        if len(self.entries) == n:
            raise VaultError("条目不存在")
        self.save()

    def get_entry(self, eid):
        self._need()
        for e in self.entries:
            if e["id"] == eid:
                return e
        raise VaultError("条目不存在")

    def search(self, q="", category=""):
        self._need()
        q = (q or "").strip().lower()
        out = []
        for e in self.entries:
            if category and e["category"] != category:
                continue
            if q and not any(q in str(e.get(k, "")).lower() for k in ("title", "username", "url", "category")):
                continue
            out.append(e)
        out.sort(key=lambda x: x["title"].lower())
        return out

    def categories(self):
        self._need()
        cats = {}
        for e in self.entries:
            cats[e["category"]] = cats.get(e["category"], 0) + 1
        return cats

    # ---- 修改主密码
    def change_master(self, old: str, new: str):
        self._need()
        if len(new) < MIN_MASTER_LEN:
            raise VaultError(f"新主密码至少 {MIN_MASTER_LEN} 位")
        doc = self._read_file()
        check = derive_key(old, _b64d(doc["salt"]), doc["iterations"])
        if not secrets.compare_digest(check, self._key):
            raise WrongPassword("当前主密码错误")
        salt = secrets.token_bytes(SALT_LEN)
        self._header = {"magic": MAGIC, "version": VERSION, "kdf": KDF_NAME,
                        "iterations": self.iterations, "salt": _b64e(salt)}
        self._key = derive_key(new, salt, self.iterations)
        self.save()

    # ---- 备份 / 恢复（备份文件本身就是加密文件）
    def export_bytes(self) -> bytes:
        with open(self.path, "rb") as f:
            return f.read()

    def import_bytes(self, data: bytes):
        """用备份内容替换当前保险箱文件。仅校验格式，不解密；导入后需用备份对应的主密码重新解锁。"""
        try:
            doc = json.loads(data.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as e:
            raise VaultCorrupted("备份文件格式错误") from e
        self._validate(doc)
        tmp = self.path + ".import"
        with open(tmp, "wb") as f:
            f.write(data)
        if os.path.isfile(self.path):
            with open(self.path, "rb") as s, open(self.path + ".bak", "wb") as d:
                d.write(s.read())
        os.replace(tmp, self.path)
        self.lock()
        self._save_state(0, 0.0)
