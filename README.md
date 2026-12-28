# ClinicFlow CRM

A production-ready, bilingual (**Arabic RTL / English LTR**) medical landing page, smart appointment booking engine, and full clinic CRM platform built with **FastAPI**, **SQLite (WAL)**, and vanilla modern HTML/CSS/JS (zero build-step fragility).

## ✨ Key Features

- **Public Booking Portal (`/`)**
  - Bilingual Arabic (`RTL`) & English (`LTR`) instant toggle
  - Live service catalog & pricing loaded from SQLite
  - Conflict-free slot picker (returns HTTP `409 Conflict` on double-booking attempts)
  - Instant booking confirmation modal with unique reference code (`CF-XXXXX`) & 1-click WhatsApp link
  - Appointment status lookup by reference code
  - Quick callback / lead capture form
- **Admin Clinic CRM (`/admin`)**
  - Salted PBKDF2 password hashing + HMAC-signed token authentication
  - Live KPI dashboard & 7-day SVG booking trend chart
  - Searchable, filterable Appointments table (`new` → `confirmed` → `completed` → `cancelled`)
  - Leads Inbox with priority badges & WhatsApp outreach links
  - Services & pricing manager (create / activate / deactivate live)
  - Clinic settings, CSV export, audit logs, and real-time webhook / phone notification dispatch
- **REST API (`/docs`)**
  - Auto-documented OpenAPI endpoints under `/api/v1/`
  - Sliding-window rate limiting & HTTP security headers

## 🚀 Quick Start

```bash
pip install -r requirements.txt
cp .env.example .env
./start.sh
```

- Booking portal: `http://127.0.0.1:8099/`
- Admin CRM: `http://127.0.0.1:8099/admin`
- OpenAPI Docs: `http://127.0.0.1:8099/docs`

> Default local demo login: `admin@clinicflow.local` / `ClinicFlow@2026`. Always change `CLINICFLOW_ADMIN_PASSWORD` and `CLINICFLOW_SECRET_KEY` before production deployment.

## 🧪 Automated Tests

```bash
python3 -m unittest tests/test_clinicflow.py -v
```

Covers health checks, public catalog & slot availability, booking creation, double-booking `409` prevention, reference lookup, lead capture, auth guards (`401`), service/settings CRUD, CSV export, notification dispatch, and audit logs (`5/5 OK`).

## 🇸🇩 نبذة بالعربية

منصة **ClinicFlow CRM** هي نظام متكامل للعيادات والمراكز الطبية يجمع بين صفحة هبوط طبية احترافية، محرك حجز ذكي يمنع تعارض المواعيد، لوحة تحكم CRM كاملة، وتصدير CSV، وتنبيهات فورية عبر Webhook أو الهاتف، مع دعم كامل للعربية (RTL) والإنجليزية (LTR).
