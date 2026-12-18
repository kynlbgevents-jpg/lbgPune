import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env", override=True)
DATA_DIR = (BASE_DIR / Path(os.environ.get("EVENT_DATA_DIR", "data")).expanduser()).resolve()

EVENT_CONFIG = {
    "name": "LBG Pune Year End Celebrations 2026",
    "date": "18 December 2026",
    "time": "7:00 PM onwards",
    "venue": "Rio Kitchen And Bar",
    "city": "Pune",
}

EXCEL_COLUMN_MAPPING = {
    "email": "Email",
    "name": "Full Name",
    "mobile": "Employee Mobile Number",
    "attendance": "Will you be attending the Year-End Celebration?",
    "drinking": "Will you be consuming alcohol at the event?",
}

ATTENDANCE_VALUES = {
    "attending": "Yes, I'll be attending",
    "not_attending": "No, I won't be attending",
}

DRINKING_VALUES = {"drinking": "Yes", "non_drinking": "No"}


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY")
    DATABASE = DATA_DIR / "event.sqlite3"
    QR_DIR = DATA_DIR / "qr_codes"
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "").lower() == "true"
    SMTP_HOST = os.environ.get("SMTP_HOST")
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
    SMTP_USERNAME = os.environ.get("SMTP_USERNAME")
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD")
    SMTP_FROM_EMAIL = os.environ.get("SMTP_FROM_EMAIL")
    SMTP_FROM_NAME = os.environ.get("SMTP_FROM_NAME")
    SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", "true").lower() == "true"
    EMAIL_DELAY_SECONDS = float(os.environ.get("EMAIL_DELAY_SECONDS", "2"))
    SMTP_USE_SSL = os.environ.get("SMTP_USE_SSL", "false").lower() == "true"
    EVENT_CONFIG = EVENT_CONFIG
    EXCEL_COLUMN_MAPPING = EXCEL_COLUMN_MAPPING
    ATTENDANCE_VALUES = ATTENDANCE_VALUES
    DRINKING_VALUES = DRINKING_VALUES
