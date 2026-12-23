#!/bin/sh
# 在线备份 finance.db（SQLCipher 加密库，备份保持密文；WAL 模式下也安全）
# 用法：在项目目录执行 sudo sh nas/backup.sh
set -e
CONTAINER="${FINANCE_CONTAINER:-ahjk-finance}"
KEEP="${FINANCE_BACKUP_KEEP:-30}"

sudo docker exec -i "$CONTAINER" python - <<'PY'
import os, time
from sqlcipher3 import dbapi2 as sqlcipher

ts = time.strftime("%Y%m%d-%H%M%S")
backup_dir = "/data/backup"
os.makedirs(backup_dir, exist_ok=True)
dst_path = f"{backup_dir}/finance_{ts}.db"

key = ""
key_file = os.environ.get("FINANCE_DB_KEY_FILE") or "/data/.dbkey"
if os.path.exists(key_file):
    key = open(key_file, encoding="utf-8").read().strip().splitlines()[0].strip()
if not key:
    key = (os.environ.get("FINANCE_DB_KEY") or "").strip()
if not key:
    raise SystemExit("找不到数据库密钥（%s 不存在且未设置 FINANCE_DB_KEY）" % key_file)

src = sqlcipher.connect("/data/finance.db", timeout=30)
src.execute('PRAGMA key = "x\'%s\'"' % key)
dst = sqlcipher.connect(dst_path, timeout=30)
dst.execute('PRAGMA key = "x\'%s\'"' % key)
src.backup(dst)
dst.close()
src.close()
print("备份完成（密文）：/data/backup/finance_%s.db" % ts)
PY

# 保留最近 N 份，清理更早的（只动 data/backup/ 下自己生成的 finance_*.db）
sudo docker exec -i "$CONTAINER" python - "$KEEP" <<'PY'
import glob, os, sys
keep = int(sys.argv[1])
files = sorted(glob.glob("/data/backup/finance_*.db"), key=os.path.getmtime, reverse=True)
for f in files[keep:]:
    os.remove(f)
    print("已清理旧备份：", f)
print(f"现有备份 {len(files[:keep])} 份")
PY
