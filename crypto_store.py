# -*- coding: utf-8 -*-
"""数据加密与密钥管理（v2.0.0）。

1. 数据库密钥：SQLCipher 4 全库加密使用的 256-bit 密钥（64 位十六进制）。
   来源优先级：
     - 环境变量 ``FINANCE_DB_KEY``（直接给出 64 位十六进制密钥）；
     - 密钥文件 ``FINANCE_DB_KEY_FILE``（默认与数据库同目录的 ``.dbkey``，权限 600）。
   规则：
     - 全新库（库文件不存在或为空）/ 明文旧库：没有密钥时自动生成并写入密钥文件；
     - 已加密库但找不到密钥：拒绝启动（不自动生成新密钥、不建空库），避免误把原库当空库覆盖；
     - 已加密库但密钥不对：连接校验时报错，拒绝启动。
2. 敏感字段加密（TOTP 密钥）：由主密钥派生子密钥，AES-256-GCM，值带 ``enc:v1:`` 前缀；
   解密时遇到无前缀的旧明文原样返回（兼容升级前的存量数据，启动时由迁移统一加密）。
3. 会话签名密钥：移出数据库，独立文件 ``.session_key``（或 ``FINANCE_SESSION_SECRET``）。
4. 明文库自动迁移：检测 SQLite 明文文件头 → ``sqlcipher_export`` 导出到加密临时库 → 完整性/行数校验
   → 原明文库留存到 ``backup/finance_pre_encrypt_*.db`` → 原子替换主库。
"""
import base64
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlcipher3 import dbapi2 as sqlcipher_db

PLAINTEXT_HEADER = b"SQLite format 3\x00"
ENC_PREFIX = "enc:v1:"
KEY_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_SECRET_AAD = b"ahjk-secret-v1"
_SECRET_SUBKEY_TAG = b"ahjk-secret-subkey-v1"


class CryptoError(RuntimeError):
    """加密/密钥相关的可预期错误（启动时应明确提示，不建空库）。"""


class DbKeyError(CryptoError):
    pass


class DbKeyMissingError(DbKeyError):
    pass


class DbKeyMismatchError(DbKeyError):
    pass


class MigrationError(CryptoError):
    pass


# ---------------------------------------------------------------- 运行状态
_ACTIVE_KEY = ""
_STATUS = {
    "encrypted": False,
    "key_fp": "",
    "key_source": "",
    "migrated": False,
}


def get_active_key() -> str:
    """当前进程使用的数据库主密钥（须在 connect 之后调用；未初始化时按 DB_PATH 解析）。"""
    global _ACTIVE_KEY
    if _ACTIVE_KEY:
        return _ACTIVE_KEY
    from db import DB_PATH  # 延迟导入，避免循环依赖

    info = ensure_ready(DB_PATH)
    _ACTIVE_KEY = info["key"]
    return _ACTIVE_KEY


def set_active_key(key: str):
    global _ACTIVE_KEY
    _ACTIVE_KEY = key or ""


def set_status(info: dict):
    if not info:
        return
    _STATUS["encrypted"] = True
    _STATUS["key_fp"] = info.get("key_fp") or ""
    _STATUS["key_source"] = info.get("key_source") or ""
    _STATUS["migrated"] = bool(info.get("migrated"))


def get_status() -> dict:
    return dict(_STATUS)


# ---------------------------------------------------------------- 密钥文件
def generate_db_key() -> str:
    return secrets.token_hex(32)


def normalize_key(raw) -> str:
    s = str(raw or "").strip()
    if not KEY_HEX_RE.match(s):
        raise DbKeyError("数据库密钥格式无效：应为 64 位十六进制字符")
    return s.lower()


def key_fingerprint(key_hex: str) -> str:
    import hashlib

    return hashlib.sha256(str(key_hex or "").encode("utf-8")).hexdigest()[:8]


def db_key_path(db_path) -> Path:
    """数据库密钥文件路径：FINANCE_DB_KEY_FILE 优先，默认为数据库同目录 .dbkey。"""
    env = (os.environ.get("FINANCE_DB_KEY_FILE") or "").strip()
    if env:
        return Path(env).expanduser()
    return Path(db_path).resolve().parent / ".dbkey"


def session_key_path(db_path) -> Path:
    """会话签名密钥文件路径：FINANCE_SESSION_KEY_FILE 优先，默认为数据库同目录 .session_key。"""
    env = (os.environ.get("FINANCE_SESSION_KEY_FILE") or "").strip()
    if env:
        return Path(env).expanduser()
    return Path(db_path).resolve().parent / ".session_key"


def _write_private_file(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def write_key_file(path, key: str):
    _write_private_file(Path(path), normalize_key(key) + "\n")


def _read_key_file(path: Path) -> str:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as e:
        raise DbKeyError(f"无法读取密钥文件 {path}：{e}") from None
    # 允许文件里有多行/注释空行，取第一个非空行并校验
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if not lines:
        raise DbKeyError(f"密钥文件 {path} 为空")
    return normalize_key(lines[0])


def resolve_key(db_path, allow_generate=False):
    """解析数据库密钥，返回 (key_hex, 来源说明)。

    allow_generate=True 时，环境变量与密钥文件都没有的情况下生成新密钥写入密钥文件；
    否则抛 DbKeyMissingError（已加密库找不到密钥，绝不生成新密钥冒充）。
    """
    db_path = Path(db_path)
    env_key = (os.environ.get("FINANCE_DB_KEY") or "").strip()
    if env_key:
        return normalize_key(env_key), "环境变量 FINANCE_DB_KEY"
    path = db_key_path(db_path)
    if path.exists():
        return _read_key_file(path), f"文件 {path}"
    if not allow_generate:
        raise DbKeyMissingError(
            "数据库已加密，但找不到密钥：请恢复密钥文件 "
            f"{path}（或设置环境变量 FINANCE_DB_KEY）后再启动。为避免数据丢失，本次启动已中止，未对数据库做任何写入。"
        )
    key = generate_db_key()
    try:
        write_key_file(path, key)
    except OSError as e:
        raise DbKeyError(f"无法写入密钥文件 {path}：{e}") from None
    return key, f"新生成 {path}"


def load_or_create_session_secret(db_path) -> str:
    """会话签名密钥：环境变量 FINANCE_SESSION_SECRET > 独立文件 .session_key（自动生成）。"""
    env = (os.environ.get("FINANCE_SESSION_SECRET") or "").strip()
    if env:
        return env
    path = session_key_path(db_path)
    if path.exists():
        try:
            s = path.read_text(encoding="utf-8").strip()
        except OSError:
            s = ""
        if s:
            return s
    secret = secrets.token_hex(32)
    try:
        _write_private_file(path, secret + "\n")
    except OSError:
        pass
    return secret


# ---------------------------------------------------------------- 敏感字段加密
def _secret_subkey(key_hex: str) -> bytes:
    import hashlib

    return hashlib.sha256(bytes.fromhex(normalize_key(key_hex)) + _SECRET_SUBKEY_TAG).digest()


def encrypt_secret(plain, key_hex=None) -> str:
    """加密敏感字段（AES-256-GCM）；空串返回空串，已加密（enc:v1: 前缀）原样返回。"""
    if plain is None:
        return ""
    s = str(plain)
    if not s or s.startswith(ENC_PREFIX):
        return s
    key = key_hex or get_active_key()
    nonce = os.urandom(12)
    ct = AESGCM(_secret_subkey(key)).encrypt(nonce, s.encode("utf-8"), _SECRET_AAD)
    return ENC_PREFIX + base64.urlsafe_b64encode(nonce + ct).decode("ascii")


def decrypt_secret(value, key_hex=None):
    """解密敏感字段；无 enc:v1: 前缀视为旧明文原样返回；密文解密失败抛 ValueError。"""
    if value is None:
        return ""
    s = str(value)
    if not s or not s.startswith(ENC_PREFIX):
        return s
    key = key_hex or get_active_key()
    try:
        blob = base64.urlsafe_b64decode(s[len(ENC_PREFIX):].encode("ascii"))
        nonce, ct = blob[:12], blob[12:]
        return AESGCM(_secret_subkey(key)).decrypt(nonce, ct, _SECRET_AAD).decode("utf-8")
    except Exception:
        raise ValueError("无法解密敏感字段（密钥不匹配或数据已损坏）") from None


# ---------------------------------------------------------------- 数据库文件判定与连接
def is_plaintext_db(path) -> bool:
    """文件头是否为明文 SQLite（SQLite format 3\\0）。"""
    try:
        with open(path, "rb") as f:
            return f.read(16) == PLAINTEXT_HEADER
    except OSError:
        return False


def connect_encrypted(db_path, key_hex: str, timeout=20):
    """用指定密钥打开 SQLCipher 数据库连接（不做任何建库/迁移判断）。"""
    conn = sqlcipher_db.connect(str(db_path), timeout=timeout)
    try:
        conn.execute(f"PRAGMA key = \"x'{normalize_key(key_hex)}'\"")
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except sqlcipher_db.DatabaseError:
        conn.close()
        raise DbKeyMismatchError(
            "数据库密钥不正确（或库文件已损坏）：请确认密钥文件与数据库匹配后再启动。本次启动已中止，未对数据库做任何写入。"
        ) from None
    return conn


# ---------------------------------------------------------------- 迁移相关
def _sql_str(path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def _table_counts_plain(path):
    conn = sqlite3.connect(str(path), timeout=30)
    try:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall()]
        out = {}
        for n in names:
            q = '"' + str(n).replace('"', '""') + '"'
            out[n] = conn.execute(f"SELECT COUNT(*) FROM {q}").fetchone()[0]
        return out
    finally:
        conn.close()


def _table_counts_encrypted(path, key_hex):
    conn = connect_encrypted(path, key_hex, timeout=30)
    try:
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall()]
        out = {}
        for n in names:
            q = '"' + str(n).replace('"', '""') + '"'
            out[n] = conn.execute(f"SELECT COUNT(*) FROM {q}").fetchone()[0]
        return out
    finally:
        conn.close()


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suf = path.stem, path.suffix
    i = 2
    while True:
        cand = path.with_name(f"{stem}_{i}{suf}")
        if not cand.exists():
            return cand
        i += 1


def migrate_plaintext_db(db_path, key_hex: str) -> Path:
    """把明文 SQLite 库迁移为 SQLCipher 加密库；返回留存的原明文备份路径。失败时不改动原库。"""
    db_path = Path(db_path)
    key = normalize_key(key_hex)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = db_path.parent / "backup"
    tmp = db_path.with_name(db_path.name + ".enc_tmp")
    for suf in ("", "-wal", "-shm"):
        p = Path(str(tmp) + suf)
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass
    try:
        # 1) WAL checkpoint，确保主库文件自包含全部数据
        try:
            c = sqlite3.connect(str(db_path), timeout=30)
            try:
                row = c.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                busy = int(row[0]) if row else 0
            finally:
                c.close()
        except sqlite3.Error as e:
            raise MigrationError(f"明文库 WAL checkpoint 失败：{e}") from None
        if busy != 0:
            raise MigrationError("数据库正被其他进程占用，无法完成加密迁移；请停掉占用进程后重试")

        # 2) 导出到加密临时库
        enc = sqlcipher_db.connect(str(tmp), timeout=30)
        try:
            enc.execute(f"PRAGMA key = \"x'{key}'\"")
            enc.execute(f"ATTACH DATABASE {_sql_str(db_path)} AS plaintext KEY ''")
            enc.execute("SELECT sqlcipher_export('main', 'plaintext')")
            enc.execute("DETACH DATABASE plaintext")
            enc.commit()
            ic = enc.execute("PRAGMA integrity_check").fetchone()
            if not ic or str(ic[0]).lower() != "ok":
                raise MigrationError(f"迁移后完整性校验失败：{ic[0] if ic else '无结果'}")
        finally:
            enc.close()

        # 3) 逐表行数比对
        old_counts = _table_counts_plain(db_path)
        new_counts = _table_counts_encrypted(tmp, key)
        if old_counts != new_counts:
            diff = {k: (old_counts.get(k), new_counts.get(k)) for k in set(old_counts) | set(new_counts)
                    if old_counts.get(k) != new_counts.get(k)}
            raise MigrationError(f"迁移前后逐表行数不一致：{diff}")

        # 4) 留存原明文库到 backup/
        backup_dir.mkdir(parents=True, exist_ok=True)
        pre = _unique_path(backup_dir / f"finance_pre_encrypt_{stamp}.db")
        try:
            shutil.copy2(str(db_path), str(pre))
        except OSError as e:
            raise MigrationError(f"无法留存明文备份：{e}") from None

        # 5) 原子替换主库（先清理旧 WAL/SHM，避免新库配旧日志损坏）
        for suf in ("-wal", "-shm"):
            p = Path(str(db_path) + suf)
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass
        os.replace(str(tmp), str(db_path))
        try:
            marker = db_path.parent / ".encrypted"
            marker.write_text(
                json.dumps({
                    "version": "2.0.0",
                    "migrated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "pre_encrypt_backup": pre.name,
                    "key_fp": key_fingerprint(key),
                }, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass
        return pre
    except CryptoError:
        raise
    except Exception as e:  # noqa: BLE001
        raise MigrationError(f"明文库加密迁移失败（原数据库未改动）：{e}") from None
    finally:
        # 成功时 tmp 已被 os.replace 移走；失败时清理临时文件
        for suf in ("", "-wal", "-shm"):
            p = Path(str(tmp) + suf)
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass


def ensure_ready(db_path) -> dict:
    """启动/建连前确保密钥就绪与库已加密；返回 {key, key_fp, key_source, encrypted, migrated}。"""
    db_path = Path(db_path)
    try:
        exists = db_path.exists() and db_path.stat().st_size > 0
    except OSError:
        exists = False
    plaintext = exists and is_plaintext_db(db_path)
    if exists and not plaintext:
        # 已加密库：必须已有密钥，绝不自动生成
        key, source = resolve_key(db_path, allow_generate=False)
        info = {
            "key": key, "key_fp": key_fingerprint(key), "key_source": source,
            "encrypted": True, "migrated": False,
        }
        set_status(info)
        return info
    key, source = resolve_key(db_path, allow_generate=True)
    migrated = False
    if plaintext:
        migrate_plaintext_db(db_path, key)
        migrated = True
    info = {
        "key": key, "key_fp": key_fingerprint(key), "key_source": source,
        "encrypted": True, "migrated": migrated,
    }
    set_status(info)
    return info


# ---------------------------------------------------------------- rekey
def rekey_database(db_path, old_key: str, new_key: str, backup_dir=None) -> Path:
    """换密钥：先做加密备份，再 PRAGMA rekey，最后用新密钥校验；返回备份路径。"""
    db_path = Path(db_path)
    old_key = normalize_key(old_key)
    new_key = normalize_key(new_key)
    if old_key == new_key:
        raise DbKeyError("新密钥与当前密钥相同，无需更换")
    if not db_path.exists():
        raise DbKeyError(f"数据库文件不存在：{db_path}")
    bdir = Path(backup_dir) if backup_dir else db_path.parent / "backup"
    bdir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    bk = _unique_path(bdir / f"finance_rekey_{stamp}.db")
    src = connect_encrypted(db_path, old_key, timeout=30)
    try:
        try:
            src.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        except sqlcipher_db.Error:
            pass
        dst = connect_encrypted(bk, old_key, timeout=30)
        try:
            src.backup(dst)
        finally:
            dst.close()
        # 验证备份可读
        chk = connect_encrypted(bk, old_key, timeout=30)
        try:
            ic = chk.execute("PRAGMA integrity_check").fetchone()
            if not ic or str(ic[0]).lower() != "ok":
                raise DbKeyError("换密钥前的备份校验失败，已中止")
        finally:
            chk.close()
        # 换密钥
        try:
            src.execute(f"PRAGMA rekey = \"x'{new_key}'\"")
            src.commit()
        except sqlcipher_db.Error as e:
            raise DbKeyError(f"PRAGMA rekey 执行失败：{e}") from None
    finally:
        src.close()
    # 用新密钥校验
    chk = connect_encrypted(db_path, new_key, timeout=30)
    try:
        ic = chk.execute("PRAGMA integrity_check").fetchone()
        if not ic or str(ic[0]).lower() != "ok":
            raise DbKeyError("换密钥后完整性校验失败，请用备份恢复")
        try:
            chk.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        except sqlcipher_db.Error:
            pass
    finally:
        chk.close()
    return bk
