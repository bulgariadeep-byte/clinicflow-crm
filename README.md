# ClinicFlow CRM (v2.0)

Bilingual (**Arabic RTL / English LTR**) medical landing page, **per-doctor independent booking engine**, and clinic CRM built with **FastAPI**, **SQLite (WAL)**, and Docker.

## ✨ What's New in v2.0

- **Per-Doctor Independent Scheduling**: Multiple doctors accept bookings at the same hour independently (`GET /api/v1/doctors` + `GET /api/v1/slots?date=...&service_id=...`), while double-booking the same doctor returns `409 Conflict`.
- **Docker Production Packaging**: `Dockerfile`, `docker-compose.yml`, `.dockerignore`, non-root user, and healthcheck.
- **WAL-Safe Online Backups**: `scripts/backup_db.sh` creates timestamped SQLite backups without downtime and keeps the newest 14 copies.
- **Clean Production DB Init**: `scripts/init_clean_db.py` creates a zero-demo-data database for real client handoff.
- **Configurable CORS**: Lock `CLINICFLOW_CORS_ORIGINS` to the client's domain in production.

## 🚀 Quick Start (Docker)

```bash
cp .env.example .env
docker compose up -d --build
```

## 🛠️ Local Start & Ops

```bash
./start.sh
./status.sh
./scripts/backup_db.sh
python3 scripts/init_clean_db.py --force
```

## 🧪 Tests

```bash
python3 -m unittest tests/test_clinicflow.py -v
```
