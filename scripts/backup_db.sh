#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DB_PATH="${CLINICFLOW_DB_PATH:-$ROOT_DIR/data/clinicflow.db}"
BACKUP_DIR="${CLINICFLOW_BACKUP_DIR:-$ROOT_DIR/data/backups}"
KEEP="${CLINICFLOW_BACKUP_KEEP:-14}"

mkdir -p "$BACKUP_DIR"
[ -f "$DB_PATH" ] || { echo "ERROR: Database not found at $DB_PATH" >&2; exit 1; }

OUT="$BACKUP_DIR/clinicflow_$(date -u +%Y%m%d_%H%M%S).db"
python3 - "$DB_PATH" "$OUT" << 'PY'
import sqlite3, sys
src, dst = sqlite3.connect(sys.argv[1]), sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
src.close(); dst.close()
print(f"BACKUP_OK: {sys.argv[2]}")
PY
ls -1t "$BACKUP_DIR"/clinicflow_*.db 2>/dev/null | tail -n +$((KEEP + 1)) | xargs -r rm -f
echo "BACKUP_COUNT: $(ls -1 "$BACKUP_DIR"/clinicflow_*.db 2>/dev/null | wc -l)"
