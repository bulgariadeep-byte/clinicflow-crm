import csv
import io
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import date, timedelta
from typing import Deque, Dict, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app import config
from app.auth import create_access_token, hash_password, require_admin, verify_password
from app.db import db_session, init_db, log_audit, now_iso
from app.notifications import dispatch_alert
from app.schemas import (
    AppointmentCreate,
    ChangePasswordRequest,
    AppointmentUpdate,
    LeadCreate,
    LeadUpdate,
    LoginRequest,
    ServiceCreate,
    ServiceUpdate,
    SettingsUpdate,
)

# Simple sliding-window rate limiter keyed by (ip, bucket)
_rate_buckets: Dict[str, Deque[float]] = defaultdict(deque)


def check_rate_limit(request: Request, bucket: str, limit: int = config.RATE_LIMIT_PER_MINUTE, window_seconds: int = 60) -> None:
    ip = request.client.host if request.client else "unknown"
    key = f"{bucket}:{ip}"
    now = time.time()
    q = _rate_buckets[key]
    while q and q[0] <= now - window_seconds:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please wait a minute and try again.",
        )
    q.append(now)


def get_active_slots(settings: Dict[str, str]):
    raw = (settings.get("booking_slots") or "").strip()
    if not raw:
        return list(config.TIME_SLOTS)
    parsed = [x.strip() for x in raw.split(",") if len(x.strip()) == 5 and ":" in x.strip()]
    return parsed if parsed else list(config.TIME_SLOTS)


def get_settings_map(conn) -> Dict[str, str]:
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    return {r["key"]: r["value"] for r in rows}


def generate_reference_code(conn) -> str:
    for _ in range(15):
        code = f"CF-{secrets.randbelow(90000) + 10000}"
        if not conn.execute("SELECT 1 FROM appointments WHERE reference_code = ?", (code,)).fetchone():
            return code
    return f"CF-{int(time.time()) % 1000000}"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db(seed_demo=True)
    yield


app = FastAPI(
    title="ClinicFlow CRM API",
    version="2.1.0",
    description="Commercial-grade bilingual medical landing, smart booking, and patient CRM platform.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


if config.STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(config.STATIC_DIR)), name="static")


# ---------------------------------------------------------------------------
# Frontend Pages
# ---------------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def serve_landing():
    return FileResponse(str(config.STATIC_DIR / "index.html"))


@app.get("/admin", include_in_schema=False)
def serve_admin():
    return FileResponse(str(config.STATIC_DIR / "admin.html"))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
@app.get("/api/v1/health")
def health_check():
    with db_session() as conn:
        appts = conn.execute("SELECT COUNT(*) FROM appointments").fetchone()[0]
        services = conn.execute("SELECT COUNT(*) FROM services WHERE active = 1").fetchone()[0]
    return {
        "status": "ok",
        "service": "clinicflow-crm",
        "version": "2.1.0",
        "active_services": services,
        "total_appointments": appts,
        "timestamp": now_iso(),
    }


@app.get("/api/v1/clinic/public")
def get_public_clinic():
    with db_session() as conn:
        settings = get_settings_map(conn)
        for secret_key in ("alert_webhook_url", "whatsapp_api_url", "whatsapp_api_token"):
            settings.pop(secret_key, None)
        services = [
            dict(r)
            for r in conn.execute("SELECT * FROM services WHERE active = 1 ORDER BY id ASC").fetchall()
        ]
    return {"clinic": settings, "services": services, "time_slots": get_active_slots(settings)}


@app.get("/api/v1/services")
def list_public_services():
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM services WHERE active = 1 ORDER BY id ASC").fetchall()
    return {"items": [dict(r) for r in rows]}


@app.get("/api/v1/doctors")
def list_public_doctors():
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT doctor_name, GROUP_CONCAT(DISTINCT specialty_ar) AS specialties_ar,
                   GROUP_CONCAT(DISTINCT specialty_en) AS specialties_en,
                   COUNT(*) AS service_count
            FROM services
            WHERE active = 1 AND TRIM(doctor_name) != ''
            GROUP BY doctor_name
            ORDER BY doctor_name ASC
            """
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@app.get("/api/v1/slots")
def get_available_slots(
    target_date: str = Query(..., alias="date"),
    doctor: Optional[str] = Query(default=None),
    service_id: Optional[int] = Query(default=None),
):
    if len(target_date) != 10:
        raise HTTPException(status_code=400, detail="Date must be YYYY-MM-DD")
    resolved_doctor = (doctor or "").strip()
    with db_session() as conn:
        if not resolved_doctor and service_id:
            svc = conn.execute("SELECT doctor_name FROM services WHERE id = ?", (service_id,)).fetchone()
            if svc:
                resolved_doctor = (svc["doctor_name"] or "").strip()
        if resolved_doctor:
            booked_rows = conn.execute(
                """
                SELECT time_slot FROM appointments
                WHERE appointment_date = ? AND LOWER(TRIM(doctor_name)) = LOWER(TRIM(?))
                  AND status NOT IN ('cancelled')
                """,
                (target_date, resolved_doctor),
            ).fetchall()
        else:
            booked_rows = conn.execute(
                """
                SELECT time_slot FROM appointments
                WHERE appointment_date = ? AND status NOT IN ('cancelled')
                """,
                (target_date,),
            ).fetchall()
    booked = {r["time_slot"] for r in booked_rows}
    with db_session() as conn2:
        active_slots = get_active_slots(get_settings_map(conn2))
    slots = [{"time": t, "available": t not in booked} for t in active_slots]
    return {"date": target_date, "doctor": resolved_doctor or None, "slots": slots, "booked_count": len(booked)}


@app.post("/api/v1/appointments", status_code=status.HTTP_201_CREATED)
def create_appointment(payload: AppointmentCreate, request: Request):
    check_rate_limit(request, "appt_create")
    with db_session() as conn:
        service = conn.execute(
            "SELECT * FROM services WHERE id = ? AND active = 1", (payload.service_id,)
        ).fetchone()
        if not service:
            raise HTTPException(status_code=404, detail="Selected service not found or inactive")

        doctor = payload.doctor_name.strip() if payload.doctor_name else (service["doctor_name"] or "").strip()
        conflict = conn.execute(
            """
            SELECT id, reference_code FROM appointments
            WHERE appointment_date = ? AND time_slot = ?
              AND LOWER(TRIM(doctor_name)) = LOWER(TRIM(?))
              AND status NOT IN ('cancelled')
            """,
            (payload.appointment_date, payload.time_slot, doctor),
        ).fetchone()
        if conflict:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This doctor's time slot is already booked. Please select another time.",
            )

        ref = generate_reference_code(conn)
        ts = now_iso()
        cur = conn.execute(
            """
            INSERT INTO appointments (
                reference_code, patient_name, phone, email, service_id, doctor_name,
                appointment_date, time_slot, urgency, status, price_snapshot, currency,
                notes, source, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?, ?, ?, ?, ?)
            """,
            (
                ref,
                payload.patient_name,
                payload.phone,
                (payload.email or "").strip(),
                service["id"],
                doctor,
                payload.appointment_date,
                payload.time_slot,
                payload.urgency,
                service["price"],
                service["currency"],
                (payload.notes or "").strip(),
                (payload.source or "web").strip(),
                ts,
                ts,
            ),
        )
        appt_id = cur.lastrowid
        settings = get_settings_map(conn)
        log_audit(conn, "public", "create_appointment", "appointment", ref, f"{payload.patient_name} | {payload.appointment_date} {payload.time_slot}")

        row = conn.execute(
            """
            SELECT a.*, s.name_ar AS service_name_ar, s.name_en AS service_name_en
            FROM appointments a
            JOIN services s ON s.id = a.service_id
            WHERE a.id = ?
            """,
            (appt_id,),
        ).fetchone()

    dispatch_alert(
        event_type="new_appointment",
        title=f"New {payload.urgency.upper()} Booking ({ref})",
        content=f"{payload.patient_name} - {service['name_ar']} on {payload.appointment_date} at {payload.time_slot}",
        metadata={"reference_code": ref, "phone": payload.phone, "urgency": payload.urgency},
        webhook_url=settings.get("alert_webhook_url", ""),
        whatsapp_api_url=settings.get("whatsapp_api_url", "") if settings.get("whatsapp_auto_enabled") == "true" else "",
        whatsapp_api_token=settings.get("whatsapp_api_token", ""),
    )
    return {"appointment": dict(row), "message": "Appointment created successfully"}


@app.get("/api/v1/appointments/lookup")
def lookup_appointment(ref: str = Query(..., min_length=4, max_length=32)):
    code = ref.strip().upper()
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT a.reference_code, a.patient_name, a.doctor_name, a.appointment_date,
                   a.time_slot, a.urgency, a.status, a.price_snapshot, a.currency,
                   a.created_at, s.name_ar AS service_name_ar, s.name_en AS service_name_en
            FROM appointments a
            JOIN services s ON s.id = a.service_id
            WHERE UPPER(a.reference_code) = ?
            """,
            (code,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="No appointment found for this reference code")
    return {"appointment": dict(row)}


@app.post("/api/v1/leads", status_code=status.HTTP_201_CREATED)
def create_lead(payload: LeadCreate, request: Request):
    check_rate_limit(request, "lead_create")
    ts = now_iso()
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO leads (
                full_name, phone, topic, message, priority, status, notes, source, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'new', '', ?, ?, ?)
            """,
            (
                payload.full_name.strip(),
                payload.phone.strip(),
                payload.topic.strip(),
                (payload.message or "").strip(),
                payload.priority,
                (payload.source or "landing_callback").strip(),
                ts,
                ts,
            ),
        )
        lead_id = cur.lastrowid
        settings = get_settings_map(conn)
        log_audit(conn, "public", "create_lead", "lead", str(lead_id), f"{payload.full_name} | {payload.topic}")
        row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()

    dispatch_alert(
        event_type="new_lead",
        title=f"New Lead: {payload.topic}",
        content=f"{payload.full_name} ({payload.phone}) — priority: {payload.priority}",
        metadata={"lead_id": lead_id, "priority": payload.priority, "phone": payload.phone},
        webhook_url=settings.get("alert_webhook_url", ""),
        whatsapp_api_url=settings.get("whatsapp_api_url", "") if settings.get("whatsapp_auto_enabled") == "true" else "",
        whatsapp_api_token=settings.get("whatsapp_api_token", ""),
    )
    return {"lead": dict(row), "message": "Inquiry received successfully"}


# ---------------------------------------------------------------------------
# Auth API
# ---------------------------------------------------------------------------
@app.post("/api/v1/auth/login")
def login(payload: LoginRequest, response: Response):
    with db_session() as conn:
        user = conn.execute(
            "SELECT id, email, full_name, role, password_hash FROM users WHERE LOWER(email) = LOWER(?)",
            (payload.email.strip(),),
        ).fetchone()
        if not user or not verify_password(payload.password, user["password_hash"]):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
        token = create_access_token(user["id"], user["email"], user["role"])
        log_audit(conn, user["email"], "login", "user", str(user["id"]), "Admin logged in")

    response.set_cookie(
        key="cf_token",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=config.TOKEN_TTL_SECONDS,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"id": user["id"], "email": user["email"], "full_name": user["full_name"], "role": user["role"]},
    }


@app.post("/api/v1/auth/logout")
def logout(response: Response):
    response.delete_cookie("cf_token")
    return {"status": "ok"}


@app.post("/api/v1/auth/change-password")
def change_password(payload: ChangePasswordRequest, admin: dict = Depends(require_admin)):
    with db_session() as conn:
        user = conn.execute("SELECT id, password_hash FROM users WHERE id = ?", (admin["sub"],)).fetchone()
        if not user or not verify_password(payload.current_password, user["password_hash"]):
            raise HTTPException(status_code=400, detail="Current password is incorrect")
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(payload.new_password), admin["sub"]))
        log_audit(conn, admin["email"], "change_password", "user", str(admin["sub"]), "Admin updated password")
    return {"status": "ok", "message": "Password updated successfully"}


@app.get("/api/v1/auth/me")
def me(admin: dict = Depends(require_admin)):
    return {"user": admin}


# ---------------------------------------------------------------------------
# Protected Admin CRM API
# ---------------------------------------------------------------------------
@app.get("/api/v1/admin/overview")
def admin_overview(_admin: dict = Depends(require_admin)):
    today_str = date.today().isoformat()
    with db_session() as conn:
        total_appts = conn.execute("SELECT COUNT(*) FROM appointments").fetchone()[0]
        today_appts = conn.execute(
            "SELECT COUNT(*) FROM appointments WHERE appointment_date = ? AND status != 'cancelled'",
            (today_str,),
        ).fetchone()[0]
        pending_count = conn.execute("SELECT COUNT(*) FROM appointments WHERE status = 'new'").fetchone()[0]
        confirmed_count = conn.execute("SELECT COUNT(*) FROM appointments WHERE status = 'confirmed'").fetchone()[0]
        completed_count = conn.execute("SELECT COUNT(*) FROM appointments WHERE status = 'completed'").fetchone()[0]
        urgent_count = conn.execute(
            "SELECT COUNT(*) FROM appointments WHERE urgency = 'urgent' AND status IN ('new', 'confirmed')"
        ).fetchone()[0]
        new_leads = conn.execute("SELECT COUNT(*) FROM leads WHERE status = 'new'").fetchone()[0]
        potential_revenue = conn.execute(
            "SELECT COALESCE(SUM(price_snapshot), 0) FROM appointments WHERE status IN ('new', 'confirmed', 'completed')"
        ).fetchone()[0]
        completed_revenue = conn.execute(
            "SELECT COALESCE(SUM(price_snapshot), 0) FROM appointments WHERE status = 'completed'"
        ).fetchone()[0]

        status_rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM appointments GROUP BY status"
        ).fetchall()
        status_breakdown = {r["status"]: r["cnt"] for r in status_rows}

        days = []
        for offset in range(-3, 4):
            d = (date.today() + timedelta(days=offset)).isoformat()
            cnt = conn.execute(
                "SELECT COUNT(*) FROM appointments WHERE appointment_date = ? AND status != 'cancelled'",
                (d,),
            ).fetchone()[0]
            days.append({"date": d, "label": d[5:], "count": cnt})

    conversion_rate = round((completed_count / total_appts) * 100, 1) if total_appts else 0.0
    return {
        "kpis": {
            "total_appointments": total_appts,
            "today_appointments": today_appts,
            "pending_confirmations": pending_count,
            "confirmed_appointments": confirmed_count,
            "completed_appointments": completed_count,
            "urgent_active": urgent_count,
            "new_leads": new_leads,
            "potential_revenue": round(potential_revenue, 2),
            "completed_revenue": round(completed_revenue, 2),
            "conversion_rate": conversion_rate,
        },
        "status_breakdown": status_breakdown,
        "daily_trend": days,
    }


@app.get("/api/v1/admin/appointments")
def admin_list_appointments(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    urgency: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    target_date: Optional[str] = Query(default=None, alias="date"),
    _admin: dict = Depends(require_admin),
):
    sql = """
        SELECT a.*, s.name_ar AS service_name_ar, s.name_en AS service_name_en
        FROM appointments a
        JOIN services s ON s.id = a.service_id
        WHERE 1=1
    """
    params = []
    if status_filter and status_filter != "all":
        sql += " AND a.status = ?"
        params.append(status_filter)
    if urgency and urgency != "all":
        sql += " AND a.urgency = ?"
        params.append(urgency)
    if target_date:
        sql += " AND a.appointment_date = ?"
        params.append(target_date)
    if q and q.strip():
        like = f"%{q.strip()}%"
        sql += " AND (a.patient_name LIKE ? OR a.phone LIKE ? OR a.reference_code LIKE ?)"
        params.extend([like, like, like])
    sql += " ORDER BY a.created_at DESC LIMIT 200"

    with db_session() as conn:
        rows = conn.execute(sql, params).fetchall()
    return {"items": [dict(r) for r in rows]}


@app.patch("/api/v1/admin/appointments/{appt_id}")
def admin_update_appointment(appt_id: int, payload: AppointmentUpdate, admin: dict = Depends(require_admin)):
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM appointments WHERE id = ?", (appt_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Appointment not found")

        new_date = payload.appointment_date or existing["appointment_date"]
        new_slot = payload.time_slot or existing["time_slot"]
        new_status = payload.status or existing["status"]

        new_doctor = payload.doctor_name if payload.doctor_name is not None else existing["doctor_name"]
        if (new_date != existing["appointment_date"] or new_slot != existing["time_slot"] or new_doctor != existing["doctor_name"]) and new_status != "cancelled":
            conflict = conn.execute(
                """
                SELECT id FROM appointments
                WHERE appointment_date = ? AND time_slot = ?
                  AND LOWER(TRIM(doctor_name)) = LOWER(TRIM(?))
                  AND id != ? AND status != 'cancelled'
                """,
                (new_date, new_slot, new_doctor, appt_id),
            ).fetchone()
            if conflict:
                raise HTTPException(status_code=409, detail="Target slot is already booked")

        new_payment_status = payload.payment_status or existing["payment_status"]
        new_payment_ref = payload.payment_ref if payload.payment_ref is not None else existing["payment_ref"]
        conn.execute(
            """
            UPDATE appointments
            SET status = ?, notes = ?, doctor_name = ?, appointment_date = ?, time_slot = ?,
                payment_status = ?, payment_ref = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_status,
                payload.notes if payload.notes is not None else existing["notes"],
                payload.doctor_name if payload.doctor_name is not None else existing["doctor_name"],
                new_date,
                new_slot,
                new_payment_status,
                new_payment_ref,
                now_iso(),
                appt_id,
            ),
        )
        log_audit(conn, admin["email"], "update_appointment", "appointment", existing["reference_code"], f"status={new_status} slot={new_date} {new_slot}")
        row = conn.execute(
            """
            SELECT a.*, s.name_ar AS service_name_ar, s.name_en AS service_name_en
            FROM appointments a
            JOIN services s ON s.id = a.service_id
            WHERE a.id = ?
            """,
            (appt_id,),
        ).fetchone()
    return {"appointment": dict(row)}


@app.delete("/api/v1/admin/appointments/{appt_id}")
def admin_delete_appointment(appt_id: int, admin: dict = Depends(require_admin)):
    with db_session() as conn:
        existing = conn.execute("SELECT reference_code FROM appointments WHERE id = ?", (appt_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Appointment not found")
        conn.execute("DELETE FROM appointments WHERE id = ?", (appt_id,))
        log_audit(conn, admin["email"], "delete_appointment", "appointment", existing["reference_code"], "Deleted record")
    return {"deleted": True, "id": appt_id}


@app.get("/api/v1/admin/leads")
def admin_list_leads(status_filter: Optional[str] = Query(default=None, alias="status"), _admin: dict = Depends(require_admin)):
    sql = "SELECT * FROM leads WHERE 1=1"
    params = []
    if status_filter and status_filter != "all":
        sql += " AND status = ?"
        params.append(status_filter)
    sql += " ORDER BY created_at DESC LIMIT 200"
    with db_session() as conn:
        rows = conn.execute(sql, params).fetchall()
    return {"items": [dict(r) for r in rows]}


@app.patch("/api/v1/admin/leads/{lead_id}")
def admin_update_lead(lead_id: int, payload: LeadUpdate, admin: dict = Depends(require_admin)):
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Lead not found")
        new_status = payload.status or existing["status"]
        new_priority = payload.priority or existing["priority"]
        new_notes = payload.notes if payload.notes is not None else existing["notes"]
        conn.execute(
            "UPDATE leads SET status = ?, priority = ?, notes = ?, updated_at = ? WHERE id = ?",
            (new_status, new_priority, new_notes, now_iso(), lead_id),
        )
        log_audit(conn, admin["email"], "update_lead", "lead", str(lead_id), f"status={new_status} priority={new_priority}")
        row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
    return {"lead": dict(row)}


@app.get("/api/v1/admin/services")
def admin_list_services(_admin: dict = Depends(require_admin)):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM services ORDER BY id ASC").fetchall()
    return {"items": [dict(r) for r in rows]}


@app.post("/api/v1/admin/services", status_code=status.HTTP_201_CREATED)
def admin_create_service(payload: ServiceCreate, admin: dict = Depends(require_admin)):
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO services (
                name_ar, name_en, specialty_ar, specialty_en, description_ar, description_en,
                doctor_name, price, currency, duration_minutes, active, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.name_ar,
                payload.name_en,
                payload.specialty_ar,
                payload.specialty_en,
                payload.description_ar or "",
                payload.description_en or "",
                payload.doctor_name or "",
                payload.price,
                payload.currency,
                payload.duration_minutes,
                1 if payload.active else 0,
                now_iso(),
            ),
        )
        sid = cur.lastrowid
        log_audit(conn, admin["email"], "create_service", "service", str(sid), payload.name_en)
        row = conn.execute("SELECT * FROM services WHERE id = ?", (sid,)).fetchone()
    return {"service": dict(row)}


@app.patch("/api/v1/admin/services/{service_id}")
def admin_update_service(service_id: int, payload: ServiceUpdate, admin: dict = Depends(require_admin)):
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM services WHERE id = ?", (service_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Service not found")
        conn.execute(
            """
            UPDATE services
            SET name_ar = ?, name_en = ?, price = ?, duration_minutes = ?, doctor_name = ?, active = ?
            WHERE id = ?
            """,
            (
                payload.name_ar if payload.name_ar is not None else existing["name_ar"],
                payload.name_en if payload.name_en is not None else existing["name_en"],
                payload.price if payload.price is not None else existing["price"],
                payload.duration_minutes if payload.duration_minutes is not None else existing["duration_minutes"],
                payload.doctor_name if payload.doctor_name is not None else existing["doctor_name"],
                (1 if payload.active else 0) if payload.active is not None else existing["active"],
                service_id,
            ),
        )
        log_audit(conn, admin["email"], "update_service", "service", str(service_id), "Updated service")
        row = conn.execute("SELECT * FROM services WHERE id = ?", (service_id,)).fetchone()
    return {"service": dict(row)}


@app.get("/api/v1/admin/settings")
def admin_get_settings(_admin: dict = Depends(require_admin)):
    with db_session() as conn:
        return {"settings": get_settings_map(conn)}


@app.put("/api/v1/admin/settings")
def admin_update_settings(payload: SettingsUpdate, admin: dict = Depends(require_admin)):
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    with db_session() as conn:
        for k, v in updates.items():
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (k, str(v).strip()),
            )
        log_audit(conn, admin["email"], "update_settings", "settings", "clinic", ",".join(sorted(updates.keys())))
        return {"settings": get_settings_map(conn)}


@app.get("/api/v1/admin/audit-logs")
def admin_audit_logs(_admin: dict = Depends(require_admin)):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 100").fetchall()
    return {"items": [dict(r) for r in rows]}


@app.get("/api/v1/admin/export.csv")
def admin_export_csv(_admin: dict = Depends(require_admin)):
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT a.reference_code, a.patient_name, a.phone, a.email, s.name_en AS service,
                   a.doctor_name, a.appointment_date, a.time_slot, a.urgency, a.status,
                   a.price_snapshot, a.currency, a.source, a.notes, a.created_at
            FROM appointments a
            JOIN services s ON s.id = a.service_id
            ORDER BY a.created_at DESC
            """
        ).fetchall()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Reference", "Patient", "Phone", "Email", "Service", "Doctor", "Date", "Time", "Urgency", "Status", "Price", "Currency", "Source", "Notes", "CreatedAt"])
    for r in rows:
        writer.writerow(list(r))
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=clinicflow_appointments.csv"},
    )


@app.post("/api/v1/admin/notifications/test")
def admin_test_notification(admin: dict = Depends(require_admin)):
    with db_session() as conn:
        settings = get_settings_map(conn)
        log_audit(conn, admin["email"], "test_notification", "system", "webhook", "Manual notification test")
    record = dispatch_alert(
        event_type="test_alert",
        title="ClinicFlow Test Alert",
        content="Notification pipeline is active and verified.",
        metadata={"triggered_by": admin["email"]},
        webhook_url=settings.get("alert_webhook_url", ""),
        whatsapp_api_url=settings.get("whatsapp_api_url", "") if settings.get("whatsapp_auto_enabled") == "true" else "",
        whatsapp_api_token=settings.get("whatsapp_api_token", ""),
    )
    return {"status": "dispatched", "record": record}
