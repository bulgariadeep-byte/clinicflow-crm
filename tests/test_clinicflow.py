import os
import tempfile
import unittest
from pathlib import Path

# Point app config to an isolated temp directory before importing app
_tmp = tempfile.TemporaryDirectory()
os.environ["CLINICFLOW_DATA_DIR"] = _tmp.name
os.environ["CLINICFLOW_DB_PATH"] = str(Path(_tmp.name) / "test.db")
os.environ["CLINICFLOW_ALERT_WEBHOOK_URL"] = ""
os.environ["CLINICFLOW_DISABLE_PHONE_NOTIFY"] = "1"

from fastapi.testclient import TestClient  # noqa: E402
from app import config  # noqa: E402
from app.db import init_db  # noqa: E402
from app.main import app  # noqa: E402


class TestClinicFlowCRM(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db(seed_demo=True)
        cls.client = TestClient(app)

    def _login(self):
        r = self.client.post(
            "/api/v1/auth/login",
            json={"email": config.ADMIN_DEFAULT_EMAIL, "password": config.ADMIN_DEFAULT_PASSWORD},
        )
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["access_token"]

    def test_01_health_and_pages(self):
        r = self.client.get("/api/v1/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/admin").status_code, 200)

    def test_02_public_clinic_and_slots(self):
        r = self.client.get("/api/v1/clinic/public")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertGreaterEqual(len(data["services"]), 6)
        self.assertNotIn("alert_webhook_url", data["clinic"])

        sr = self.client.get("/api/v1/slots?date=2027-01-15")
        self.assertEqual(sr.status_code, 200)
        self.assertTrue(len(sr.json()["slots"]) > 5)

    def test_03_booking_lifecycle_and_double_booking_block(self):
        payload = {
            "patient_name": "Ali Hassan",
            "phone": "+249912000111",
            "email": "ali@example.com",
            "service_id": 1,
            "appointment_date": "2027-01-20",
            "time_slot": "10:00",
            "urgency": "priority",
            "notes": "First visit",
        }
        r1 = self.client.post("/api/v1/appointments", json=payload)
        self.assertEqual(r1.status_code, 201, r1.text)
        ref = r1.json()["appointment"]["reference_code"]
        self.assertTrue(ref.startswith("CF-"))

        # Same slot must fail with 409 Conflict
        r2 = self.client.post("/api/v1/appointments", json=payload)
        self.assertEqual(r2.status_code, 409, r2.text)

        # Lookup must return booking
        rl = self.client.get(f"/api/v1/appointments/lookup?ref={ref}")
        self.assertEqual(rl.status_code, 200, rl.text)
        self.assertEqual(rl.json()["appointment"]["patient_name"], "Ali Hassan")

        # Slot must show unavailable
        rs = self.client.get("/api/v1/slots?date=2027-01-20")
        slot_map = {s["time"]: s["available"] for s in rs.json()["slots"]}
        self.assertFalse(slot_map["10:00"])

    def test_04_lead_creation(self):
        r = self.client.post(
            "/api/v1/leads",
            json={
                "full_name": "Sara Omar",
                "phone": "+249912999888",
                "topic": "Dental Whitening Offer",
                "message": "Please call after 5pm",
                "priority": "high",
            },
        )
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(r.json()["lead"]["status"], "new")

    def test_05_admin_auth_guard_and_crud(self):
        # Unauthenticated must be blocked
        self.assertEqual(self.client.get("/api/v1/admin/overview").status_code, 401)
        # Wrong password must be rejected
        bad = self.client.post("/api/v1/auth/login", json={"email": config.ADMIN_DEFAULT_EMAIL, "password": "wrong"})
        self.assertEqual(bad.status_code, 401)

        token = self._login()
        headers = {"Authorization": f"Bearer {token}"}

        ov = self.client.get("/api/v1/admin/overview", headers=headers)
        self.assertEqual(ov.status_code, 200)
        self.assertGreaterEqual(ov.json()["kpis"]["total_appointments"], 5)

        # Create & toggle service
        sc = self.client.post(
            "/api/v1/admin/services",
            headers=headers,
            json={
                "name_ar": "فحص نظر",
                "name_en": "Eye Exam",
                "specialty_ar": "العيون",
                "specialty_en": "Ophthalmology",
                "doctor_name": "Dr. Nabil",
                "price": 55,
                "duration_minutes": 25,
                "active": True,
            },
        )
        self.assertEqual(sc.status_code, 201, sc.text)
        sid = sc.json()["service"]["id"]
        st = self.client.patch(f"/api/v1/admin/services/{sid}", headers=headers, json={"active": False})
        self.assertEqual(st.status_code, 200)
        self.assertEqual(st.json()["service"]["active"], 0)

        # Update settings
        su = self.client.put("/api/v1/admin/settings", headers=headers, json={"phone": "+249900001122"})
        self.assertEqual(su.status_code, 200)
        self.assertEqual(su.json()["settings"]["phone"], "+249900001122")

        # CSV export
        csv_r = self.client.get("/api/v1/admin/export.csv", headers=headers)
        self.assertEqual(csv_r.status_code, 200)
        self.assertIn("Reference,Patient,Phone", csv_r.text)

        # Test notification log dispatch
        nt = self.client.post("/api/v1/admin/notifications/test", headers=headers)
        self.assertEqual(nt.status_code, 200)
        self.assertEqual(nt.json()["status"], "dispatched")

        # Verify audit log populated
        al = self.client.get("/api/v1/admin/audit-logs", headers=headers)
        self.assertEqual(al.status_code, 200)
        self.assertGreater(len(al.json()["items"]), 0)


    def test_06_per_doctor_independent_scheduling(self):
        dr = self.client.get("/api/v1/doctors")
        self.assertEqual(dr.status_code, 200)
        self.assertGreaterEqual(len(dr.json()["items"]), 2)

        r1 = self.client.post("/api/v1/appointments", json={
            "patient_name": "Patient One", "phone": "+249911110001", "service_id": 1,
            "appointment_date": "2027-03-10", "time_slot": "11:00", "urgency": "normal",
        })
        self.assertEqual(r1.status_code, 201, r1.text)

        r2 = self.client.post("/api/v1/appointments", json={
            "patient_name": "Patient Two", "phone": "+249911110002", "service_id": 2,
            "appointment_date": "2027-03-10", "time_slot": "11:00", "urgency": "normal",
        })
        self.assertEqual(r2.status_code, 201, r2.text)

        r3 = self.client.post("/api/v1/appointments", json={
            "patient_name": "Patient Three", "phone": "+249911110003", "service_id": 1,
            "appointment_date": "2027-03-10", "time_slot": "11:00", "urgency": "normal",
        })
        self.assertEqual(r3.status_code, 409, r3.text)

        s1 = {s["time"]: s["available"] for s in self.client.get("/api/v1/slots?date=2027-03-10&service_id=1").json()["slots"]}
        s3 = {s["time"]: s["available"] for s in self.client.get("/api/v1/slots?date=2027-03-10&service_id=3").json()["slots"]}
        self.assertFalse(s1["11:00"])
        self.assertTrue(s3["11:00"])
        self.assertEqual(self.client.get("/api/v1/health").json()["version"], "2.1.0")

    def test_07_self_configurable_v21(self):
        token = self._login()
        headers = {"Authorization": f"Bearer {token}"}

        # Update branding, custom slots, payment, and private WhatsApp API token
        r = self.client.put("/api/v1/admin/settings", headers=headers, json={
            "primary_color": "#1d4ed8",
            "booking_slots": "08:00,08:30,09:00",
            "payment_enabled": "true",
            "payment_link": "https://pay.example.com/clinic",
            "whatsapp_auto_enabled": "true",
            "whatsapp_api_url": "https://wa.example.com/send",
            "whatsapp_api_token": "super-secret-wa-token",
        })
        self.assertEqual(r.status_code, 200)

        # Public endpoint must reflect branding & custom slots, but NEVER leak secret tokens!
        pub = self.client.get("/api/v1/clinic/public").json()
        self.assertEqual(pub["clinic"]["primary_color"], "#1d4ed8")
        self.assertEqual(pub["clinic"]["payment_enabled"], "true")
        self.assertEqual(pub["time_slots"], ["08:00", "08:30", "09:00"])
        self.assertNotIn("whatsapp_api_token", pub["clinic"])
        self.assertNotIn("whatsapp_api_url", pub["clinic"])
        self.assertNotIn("alert_webhook_url", pub["clinic"])

        # Payment status tracking on appointment PATCH
        appts = self.client.get("/api/v1/admin/appointments", headers=headers).json()["items"]
        aid = appts[0]["id"]
        pu = self.client.patch(f"/api/v1/admin/appointments/{aid}", headers=headers, json={"payment_status": "paid", "payment_ref": "TX-991"})
        self.assertEqual(pu.status_code, 200)
        self.assertEqual(pu.json()["appointment"]["payment_status"], "paid")
        self.assertEqual(pu.json()["appointment"]["payment_ref"], "TX-991")

        # Self-service password change roundtrip
        cp = self.client.post("/api/v1/auth/change-password", headers=headers, json={
            "current_password": config.ADMIN_DEFAULT_PASSWORD,
            "new_password": "NewStrongPassword@2026",
        })
        self.assertEqual(cp.status_code, 200)
        # Restore original password for test stability
        self.client.post("/api/v1/auth/change-password", headers=headers, json={
            "current_password": "NewStrongPassword@2026",
            "new_password": config.ADMIN_DEFAULT_PASSWORD,
        })
        self.assertEqual(self.client.get("/api/v1/health").json()["version"], "2.1.0")

if __name__ == "__main__":
    unittest.main(verbosity=2)
