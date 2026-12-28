#!/usr/bin/env python3
"""Initialize a clean production SQLite database with zero demo bookings or leads."""
import os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import config
from app.db import db_session, init_db

def main() -> None:
    target = Path(os.getenv("CLINICFLOW_DB_PATH", str(config.DB_PATH)))
    if "--force" in sys.argv and target.exists():
        target.unlink()
        for suf in ("-wal", "-shm"):
            p = Path(str(target) + suf)
            if p.exists(): p.unlink()
    target.parent.mkdir(parents=True, exist_ok=True)
    init_db(db_path=target, seed_demo=False)
    with db_session(target) as conn:
        appts = conn.execute("SELECT COUNT(*) FROM appointments").fetchone()[0]
        leads = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
        users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    print(f"CLEAN_DB_OK: {target} (users={users}, appointments={appts}, leads={leads})")

if __name__ == "__main__":
    main()
