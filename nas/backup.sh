#!/bin/sh
# 在线备份 finance.db（SQLite 备份 API，WAL 模式下也安全）
# 用法：在项目目录执行 sudo sh nas/backup.sh
set -e
CONTAINER="${FINANCE_CONTAINER:-ahjk-finance}"
KEEP="${FINANCE_BACKUP_KEEP:-30}"

sudo docker exec -i "$CONTAINER" python - <<'PY'
import sqlite3, time, os
ts = time.strftime("%Y%m%d-%H%M%S")
backup_dir = "/data/backup"
os.makedirs(backup_dir, exist_ok=True)
dst_path = f"{backup_dir}/finance_{ts}.db"
src = sqlite3.connect("/data/finance.db", timeout=30)
dst = sqlite3.connect(dst_path)
src.backup(dst)
dst.close()
src.close()
print("备份完成：/data/backup/finance_%s.db" % ts)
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
