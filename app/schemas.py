import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

PHONE_RE = re.compile(r"^[+0-9][0-9\s\-()]{6,20}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^\d{2}:\d{2}$")


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=4, max_length=120)
    new_password: str = Field(..., min_length=6, max_length=120)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=120)
    password: str = Field(..., min_length=4, max_length=120)


class AppointmentCreate(BaseModel):
    patient_name: str = Field(..., min_length=2, max_length=120)
    phone: str = Field(..., min_length=7, max_length=25)
    email: Optional[str] = Field(default="", max_length=120)
    service_id: int = Field(..., ge=1)
    doctor_name: Optional[str] = Field(default="", max_length=120)
    appointment_date: str = Field(...)
    time_slot: str = Field(...)
    urgency: Literal["normal", "priority", "urgent"] = "normal"
    notes: Optional[str] = Field(default="", max_length=600)
    source: Optional[str] = Field(default="web", max_length=50)

    @field_validator("patient_name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Patient name is too short")
        return v

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, v: str) -> str:
        v = v.strip()
        if not PHONE_RE.match(v):
            raise ValueError("Invalid phone number format")
        return v

    @field_validator("appointment_date")
    @classmethod
    def valid_date(cls, v: str) -> str:
        v = v.strip()
        if not DATE_RE.match(v):
            raise ValueError("Date must be YYYY-MM-DD")
        return v

    @field_validator("time_slot")
    @classmethod
    def valid_time(cls, v: str) -> str:
        v = v.strip()
        if not TIME_RE.match(v):
            raise ValueError("Time slot must be HH:MM")
        return v


class AppointmentUpdate(BaseModel):
    status: Optional[Literal["new", "confirmed", "completed", "cancelled", "no_show"]] = None
    notes: Optional[str] = Field(default=None, max_length=600)
    doctor_name: Optional[str] = Field(default=None, max_length=120)
    appointment_date: Optional[str] = None
    time_slot: Optional[str] = None
    payment_status: Optional[Literal["unpaid", "pending", "paid", "refunded"]] = None
    payment_ref: Optional[str] = Field(default=None, max_length=120)


class LeadCreate(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    phone: str = Field(..., min_length=7, max_length=25)
    topic: str = Field(..., min_length=2, max_length=120)
    message: Optional[str] = Field(default="", max_length=800)
    priority: Literal["low", "medium", "high"] = "medium"
    source: Optional[str] = Field(default="landing_callback", max_length=50)

    @field_validator("phone")
    @classmethod
    def valid_phone(cls, v: str) -> str:
        v = v.strip()
        if not PHONE_RE.match(v):
            raise ValueError("Invalid phone number format")
        return v


class LeadUpdate(BaseModel):
    status: Optional[Literal["new", "contacted", "qualified", "converted", "archived"]] = None
    priority: Optional[Literal["low", "medium", "high"]] = None
    notes: Optional[str] = Field(default=None, max_length=600)


class ServiceCreate(BaseModel):
    name_ar: str = Field(..., min_length=2, max_length=120)
    name_en: str = Field(..., min_length=2, max_length=120)
    specialty_ar: str = Field(..., min_length=2, max_length=80)
    specialty_en: str = Field(..., min_length=2, max_length=80)
    description_ar: Optional[str] = Field(default="", max_length=400)
    description_en: Optional[str] = Field(default="", max_length=400)
    doctor_name: Optional[str] = Field(default="Dr. Sarah Al-Mansour", max_length=120)
    price: float = Field(..., ge=0, le=100000)
    currency: str = Field(default="USD", max_length=8)
    duration_minutes: int = Field(default=30, ge=10, le=240)
    active: bool = True


class ServiceUpdate(BaseModel):
    name_ar: Optional[str] = None
    name_en: Optional[str] = None
    price: Optional[float] = Field(default=None, ge=0, le=100000)
    duration_minutes: Optional[int] = Field(default=None, ge=10, le=240)
    doctor_name: Optional[str] = None
    active: Optional[bool] = None


class SettingsUpdate(BaseModel):
    clinic_name_ar: Optional[str] = None
    clinic_name_en: Optional[str] = None
    tagline_ar: Optional[str] = None
    tagline_en: Optional[str] = None
    phone: Optional[str] = None
    whatsapp: Optional[str] = None
    address_ar: Optional[str] = None
    address_en: Optional[str] = None
    working_hours_ar: Optional[str] = None
    working_hours_en: Optional[str] = None
    alert_webhook_url: Optional[str] = None
    primary_color: Optional[str] = None
    currency: Optional[str] = None
    booking_slots: Optional[str] = None
    payment_enabled: Optional[str] = None
    payment_link: Optional[str] = None
    payment_instructions_ar: Optional[str] = None
    payment_instructions_en: Optional[str] = None
    whatsapp_auto_enabled: Optional[str] = None
    whatsapp_api_url: Optional[str] = None
    whatsapp_api_token: Optional[str] = None
    auto_reminder_hours: Optional[str] = None
