import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("CLINICFLOW_DATA_DIR", str(BASE_DIR / "data")))
STATIC_DIR = BASE_DIR / "static"
DB_PATH = Path(os.getenv("CLINICFLOW_DB_PATH", str(DATA_DIR / "clinicflow.db")))
ALERTS_LOG = DATA_DIR / "alerts.jsonl"

SECRET_KEY = os.getenv("CLINICFLOW_SECRET_KEY", "cf-dev-change-this-secret-2026-9a7f3c1e")
TOKEN_TTL_SECONDS = int(os.getenv("CLINICFLOW_TOKEN_TTL", str(60 * 60 * 12)))
ADMIN_DEFAULT_EMAIL = os.getenv("CLINICFLOW_ADMIN_EMAIL", "admin@clinicflow.local")
ADMIN_DEFAULT_PASSWORD = os.getenv("CLINICFLOW_ADMIN_PASSWORD", "ClinicFlow@2026")
PORT = int(os.getenv("CLINICFLOW_PORT", "8099"))
HOST = os.getenv("CLINICFLOW_HOST", "0.0.0.0")
ALERT_WEBHOOK_URL = os.getenv("CLINICFLOW_ALERT_WEBHOOK_URL", "").strip()
RATE_LIMIT_PER_MINUTE = int(os.getenv("CLINICFLOW_RATE_LIMIT", "30"))

TIME_SLOTS = [
    "09:00", "09:30", "10:00", "10:30", "11:00", "11:30",
    "12:00", "13:00", "13:30", "14:00", "14:30", "15:00",
    "16:00", "16:30", "17:00", "17:30", "18:00", "18:30",
    "19:00", "19:30", "20:00"
]

DATA_DIR.mkdir(parents=True, exist_ok=True)

CORS_ORIGINS = [o.strip() for o in os.getenv("CLINICFLOW_CORS_ORIGINS", "*").split(",") if o.strip()]
