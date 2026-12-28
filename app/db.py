import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Iterator

from app import config
from app.auth import hash_password


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_connection(db_path=None) -> sqlite3.Connection:
    path = str(db_path or config.DB_PATH)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def db_session(db_path=None) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path=None, seed_demo: bool = True) -> None:
    with db_session(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                full_name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'admin',
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS services (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name_ar TEXT NOT NULL,
                name_en TEXT NOT NULL,
                specialty_ar TEXT NOT NULL,
                specialty_en TEXT NOT NULL,
                description_ar TEXT DEFAULT '',
                description_en TEXT DEFAULT '',
                doctor_name TEXT DEFAULT '',
                price REAL NOT NULL DEFAULT 0,
                currency TEXT NOT NULL DEFAULT 'USD',
                duration_minutes INTEGER NOT NULL DEFAULT 30,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS appointments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reference_code TEXT UNIQUE NOT NULL,
                patient_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                email TEXT DEFAULT '',
                service_id INTEGER NOT NULL,
                doctor_name TEXT DEFAULT '',
                appointment_date TEXT NOT NULL,
                time_slot TEXT NOT NULL,
                urgency TEXT NOT NULL DEFAULT 'normal',
                status TEXT NOT NULL DEFAULT 'new',
                price_snapshot REAL NOT NULL DEFAULT 0,
                currency TEXT NOT NULL DEFAULT 'USD',
                notes TEXT DEFAULT '',
                source TEXT DEFAULT 'web',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (service_id) REFERENCES services(id)
            );

            CREATE INDEX IF NOT EXISTS idx_appt_date_slot ON appointments(appointment_date, time_slot);
            CREATE INDEX IF NOT EXISTS idx_appt_doctor_date_slot ON appointments(doctor_name, appointment_date, time_slot);
            CREATE INDEX IF NOT EXISTS idx_appt_status ON appointments(status);
            CREATE INDEX IF NOT EXISTS idx_appt_ref ON appointments(reference_code);

            CREATE TABLE IF NOT EXISTS leads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                topic TEXT NOT NULL,
                message TEXT DEFAULT '',
                priority TEXT NOT NULL DEFAULT 'medium',
                status TEXT NOT NULL DEFAULT 'new',
                notes TEXT DEFAULT '',
                source TEXT DEFAULT 'landing_callback',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor TEXT NOT NULL,
                action TEXT NOT NULL,
                entity TEXT NOT NULL,
                entity_id TEXT DEFAULT '',
                details TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );
            """
        )


        # v2.1 safe schema migration for payment tracking
        existing_cols = {r["name"] for r in conn.execute("PRAGMA table_info(appointments)").fetchall()}
        if "payment_status" not in existing_cols:
            conn.execute("ALTER TABLE appointments ADD COLUMN payment_status TEXT NOT NULL DEFAULT 'unpaid'")
        if "payment_ref" not in existing_cols:
            conn.execute("ALTER TABLE appointments ADD COLUMN payment_ref TEXT DEFAULT ''")

        # Ensure default admin user
        existing_admin = conn.execute("SELECT id FROM users WHERE email = ?", (config.ADMIN_DEFAULT_EMAIL,)).fetchone()
        if not existing_admin:
            conn.execute(
                "INSERT INTO users (email, full_name, role, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    config.ADMIN_DEFAULT_EMAIL,
                    "Clinic Director",
                    "admin",
                    hash_password(config.ADMIN_DEFAULT_PASSWORD),
                    now_iso(),
                ),
            )

        # Ensure default settings
        default_settings = {
            "clinic_name_ar": "مركز النخبة الطبي التخصصي",
            "clinic_name_en": "Elite Care Medical Center",
            "tagline_ar": "رعاية طبية دقيقة بحجز فوري ومتابعة رقمية ذكية على مدار الساعة",
            "tagline_en": "Precision clinical care with instant online booking and smart 24/7 follow-up",
            "phone": "+249 912 345 678",
            "whatsapp": "249912345678",
            "address_ar": "بورتسودان - حي المطار، برج النخبة الطبي، الطابق الثالث",
            "address_en": "Port Sudan — Airport District, Elite Medical Tower, 3rd Floor",
            "working_hours_ar": "السبت - الخميس: 09:00 صباحاً - 08:30 مساءً",
            "working_hours_en": "Sat - Thu: 09:00 AM - 08:30 PM",
                        "alert_webhook_url": config.ALERT_WEBHOOK_URL,
            "primary_color": "#0f766e",
            "currency": "USD",
            "booking_slots": ",".join(config.TIME_SLOTS),
            "payment_enabled": "false",
            "payment_link": "",
            "payment_instructions_ar": "يمكنك الدفع في العيادة أو عبر التحويل البنكي / رابط الدفع قبل الموعد.",
            "payment_instructions_en": "Pay at the clinic or via bank transfer / payment link before your visit.",
            "whatsapp_auto_enabled": "false",
            "whatsapp_api_url": "",
            "whatsapp_api_token": "",
            "auto_reminder_hours": "24",
        }
        for k, v in default_settings.items():
            conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

        if seed_demo:
            svc_count = conn.execute("SELECT COUNT(*) FROM services").fetchone()[0]
            if svc_count == 0:
                ts = now_iso()
                services = [
                    ("استشارة أسنان شاملة + فحص رقمي", "Comprehensive Dental Consultation", "طب الأسنان", "Dentistry", "فحص كامل للأسنان واللثة مع خطة علاجية مفصلة وأشعة أولية.", "Full oral exam, gum assessment, and personalized treatment plan.", "د. سارة المنصور", 45, "USD", 30, 1, ts),
                    ("تبييض الأسنان بالليزر", "Laser Teeth Whitening", "تجميل الأسنان", "Cosmetic Dentistry", "جلسة آمنة لتفتيح لون الأسنان حتى 6 درجات في زيارة واحدة.", "Safe single-visit whitening up to 6 shades brighter.", "د. عمر خالد", 180, "USD", 60, 1, ts),
                    ("كشف جلدية وتنظيف بشرة طبي", "Dermatology & Medical Facial", "الجلدية والتجميل", "Dermatology", "تشخيص حالات البشرة مع خطة عناية وجلسة تنظيف عميق طبية.", "Clinical skin evaluation plus deep medical cleansing.", "د. ريم يوسف", 75, "USD", 45, 1, ts),
                    ("استشارة باطنية وفحص شامل", "Internal Medicine Checkup", "الباطنية", "Internal Medicine", "تقييم صحي متكامل وضغط وسكر وقراءة نتائج التحاليل المخبرية.", "Full physical checkup, vitals review, and lab interpretation.", "د. أحمد التجاني", 60, "USD", 30, 1, ts),
                    ("متابعة أطفال وتطعيمات", "Pediatric Consultation", "طب الأطفال", "Pediatrics", "فحص النمو الدوري، متابعة التطعيمات، واستشارات التغذية.", "Growth tracking, immunization checks, and nutrition guidance.", "د. مريم حسن", 50, "USD", 30, 1, ts),
                    ("تخطيط قلب واستشارة قلبية", "Cardiology & ECG Screening", "القلب والأوعية", "Cardiology", "فحص تخطيط القلب الكهربائي مع قراءة فورية من استشاري القلب.", "12-lead ECG test with immediate specialist consultation.", "د. طارق إبراهيم", 120, "USD", 40, 1, ts),
                ]
                conn.executemany(
                    """
                    INSERT INTO services (
                        name_ar, name_en, specialty_ar, specialty_en,
                        description_ar, description_en, doctor_name,
                        price, currency, duration_minutes, active, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    services,
                )

            appt_count = conn.execute("SELECT COUNT(*) FROM appointments").fetchone()[0]
            if appt_count == 0:
                today = date.today()
                tomorrow = today + timedelta(days=1)
                ts = now_iso()
                demo_appts = [
                    ("CF-10421", "خالد عثمان", "+249911223344", "khaled@example.com", 1, "د. سارة المنصور", today.isoformat(), "10:00", "normal", "confirmed", 45, "USD", "فحص دوري", "web", ts, ts),
                    ("CF-10422", "منى عبدالرحمن", "+249922334455", "", 2, "د. عمر خالد", today.isoformat(), "11:30", "priority", "new", 180, "USD", "استفسرت عن الحساسية بعد التبييض", "whatsapp", ts, ts),
                    ("CF-10423", "ياسر محمد علي", "+249933445566", "", 6, "د. طارق إبراهيم", today.isoformat(), "14:00", "urgent", "confirmed", 120, "USD", "ألم خفيف عند المجهود", "web", ts, ts),
                    ("CF-10424", "هبة السيد", "+249944556677", "", 3, "د. ريم يوسف", tomorrow.isoformat(), "16:30", "normal", "completed", 75, "USD", "تمت الجلسة بنجاح", "instagram", ts, ts),
                ]
                conn.executemany(
                    """
                    INSERT INTO appointments (
                        reference_code, patient_name, phone, email, service_id, doctor_name,
                        appointment_date, time_slot, urgency, status, price_snapshot, currency,
                        notes, source, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    demo_appts,
                )

            lead_count = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
            if lead_count == 0:
                ts = now_iso()
                demo_leads = [
                    ("أمل مصطفى", "+249955667788", "أسعار تبييض الأسنان", "هل يوجد عرض لجلستين مع التنظيف؟", "high", "new", "", "landing_callback", ts, ts),
                    ("مصعب أحمد", "+249966778899", "تأمين طبي", "هل تقبلون بطاقة التأمين الطبي للشركات؟", "medium", "contacted", "تم التواصل وتوضيح القائمة", "web_form", ts, ts),
                ]
                conn.executemany(
                    """
                    INSERT INTO leads (
                        full_name, phone, topic, message, priority, status, notes, source, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    demo_leads,
                )


def log_audit(conn: sqlite3.Connection, actor: str, action: str, entity: str, entity_id: str = "", details: str = "") -> None:
    conn.execute(
        "INSERT INTO audit_logs (actor, action, entity, entity_id, details, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (actor, action, entity, str(entity_id), details[:500], now_iso()),
    )
