import re
import secrets
import smtplib
import sqlite3
import ssl
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

import pandas as pd
import qrcode
from flask import current_app, render_template

from event_app.database import get_db


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_mobile(value):
    raw = str(value or "").strip()
    if raw.endswith(".0") and raw[:-2].isdigit():
        raw = raw[:-2]
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


def _text(value):
    return "" if pd.isna(value) else str(value).strip()


def _record_result(row_num, guest_name, email, status, detail):
    return {
        "row_number": row_num,
        "guest_name": guest_name,
        "email": email,
        "status": status,
        "detail": detail,
    }


def _parse_workbook(file_storage):
    try:
        frame = pd.read_excel(file_storage, engine="openpyxl", dtype=str)
    except Exception as exc:
        raise ValueError(f"Unable to read Excel file: {exc}") from exc
    expected = current_app.config["EXCEL_COLUMN_MAPPING"]
    missing = [column for column in expected.values() if column not in frame.columns]
    if missing:
        raise ValueError("Missing required Excel column(s): " + ", ".join(missing))
    return frame, expected


def _get_or_create_guest(record):
    db = get_db()
    email, mobile = record["email"], record["normalized_mobile"]
    by_email = db.execute("SELECT * FROM guests WHERE email=?", (email,)).fetchone()
    by_mobile = db.execute(
        "SELECT * FROM guests WHERE normalized_mobile=?", (mobile,)
    ).fetchone()
    if by_email and by_mobile and by_email["id"] != by_mobile["id"]:
        return "invalid", "Email and mobile number match different existing guests", None
    guest = by_email or by_mobile
    if guest:
        if guest["email"] != email and guest["normalized_mobile"] != mobile:
            return "invalid", "Existing guest identity could not be verified", None
        try:
            db.execute(
                """UPDATE guests SET name=?, mobile=?, normalized_mobile=?, email=?,
                attendance_confirmed=?, drinking_preference=?,
                email_status=CASE
                    WHEN attendance_confirmed=0 AND ?=1 AND email_status='NOT_REQUIRED'
                    THEN 'PENDING' ELSE email_status END,
                updated_at=?
                WHERE id=?""",
                (
                    record["name"],
                    record["mobile"],
                    mobile,
                    email,
                    record["attending"],
                    record["drinking_preference"],
                    record["attending"],
                    _now(),
                    guest["id"],
                ),
            )
        except sqlite3.IntegrityError:
            return "invalid", "Updated contact details conflict with another guest", None
        return "existing", "Previously processed guest; QR and email were not duplicated", guest["id"]

    identifier = email
    try:
        cursor = db.execute(
            """INSERT INTO guests
            (guest_identifier, name, mobile, normalized_mobile, email,
             attendance_confirmed, drinking_preference, email_status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                identifier,
                record["name"],
                record["mobile"],
                mobile,
                email,
                record["attending"],
                record["drinking_preference"],
                "PENDING" if record["attending"] else "NOT_REQUIRED",
            ),
        )
    except sqlite3.IntegrityError:
        return "invalid", "Email or mobile number conflicts with another guest", None
    return "new", "New registration", cursor.lastrowid


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _create_qr(guest_id):
    db = get_db()
    guest = db.execute("SELECT * FROM guests WHERE id=?", (guest_id,)).fetchone()
    if not guest or not guest["attendance_confirmed"] or guest["qr_status"] == "GENERATED":
        return False
    token = guest["qr_token"] or secrets.token_urlsafe(32)
    qr_path = Path(current_app.config["QR_DIR"]) / f"{token}.png"
    try:
        image = qrcode.make(token)
        image.save(qr_path)
        db.execute(
            """UPDATE guests SET qr_token=?, qr_image_path=?, qr_status='GENERATED',
            updated_at=? WHERE id=?""",
            (token, str(qr_path), _now(), guest_id),
        )
        return True
    except Exception:
        db.execute(
            """UPDATE guests SET qr_token=?, qr_status='FAILED', updated_at=?
            WHERE id=?""",
            (token, _now(), guest_id),
        )
        raise


def send_guest_email(guest_id, force=False):
    db = get_db()
    db.execute("BEGIN IMMEDIATE")
    guest = db.execute("SELECT * FROM guests WHERE id=?", (guest_id,)).fetchone()
    blocked = ("SENDING", "NOT_REQUIRED") if force else ("SENT", "SENDING", "NOT_REQUIRED")
    if not guest or guest["email_status"] in blocked:
        db.rollback()
        return "skipped"
    resend = force and guest["email_status"] == "SENT"
    if guest["qr_status"] != "GENERATED":
        db.execute(
            """UPDATE guests SET email_status='FAILED',
            email_last_error='QR code has not been generated', updated_at=? WHERE id=?""",
            (_now(), guest_id),
        )
        db.commit()
        return "failed"
    db.execute(
        """UPDATE guests SET email_status='SENDING', email_attempts=email_attempts+1,
        email_last_error=NULL, updated_at=? WHERE id=?""",
        (_now(), guest_id),
    )
    db.commit()
    guest = db.execute("SELECT * FROM guests WHERE id=?", (guest_id,)).fetchone()
    try:
        _deliver_email(guest)
    except (OSError, smtplib.SMTPException, ValueError) as exc:
        db.execute(
            """UPDATE guests SET email_status=?, email_last_error=?, updated_at=?
            WHERE id=?""",
            ("SENT" if resend else "FAILED", str(exc)[:1000], _now(), guest_id),
        )
        return "failed"
    db.execute(
        """UPDATE guests SET email_status='SENT', email_sent_at=?, email_last_error=NULL,
        updated_at=? WHERE id=?""",
        (_now(), _now(), guest_id),
    )
    return "sent"


def _deliver_email(guest):
    host = current_app.config.get("SMTP_HOST")
    sender = current_app.config.get("SMTP_FROM_EMAIL")
    if not host or not sender:
        raise ValueError("SMTP is not configured; set SMTP_HOST and SMTP_FROM_EMAIL")
    port = int(current_app.config.get("SMTP_PORT", 587))
    username = current_app.config.get("SMTP_USERNAME")
    password = current_app.config.get("SMTP_PASSWORD")
    from_name = current_app.config.get("SMTP_FROM_NAME") or "LBG Pune Event Team"
    event = current_app.config["EVENT_CONFIG"]
    preference = (
        "Drinking" if guest["drinking_preference"] == "DRINKING" else "Non-Drinking"
    )
    message = EmailMessage()
    message["Subject"] = "Your Entry Pass – " + event["name"]
    message["From"] = f"{from_name} <{sender}>"
    message["To"] = guest["email"]
    message.set_content(
        f"""Hello {guest['name']},

We are excited to have you join us for the {event['name']}!

Your event entry pass is attached to this email.

Event Details
Event: {event['name']}
Date: {event['date']}
Time: {event['time']}
Venue: {event['venue']}, {event['city']}

Your Registration Details
Name: {guest['name']}
Mobile: {guest['mobile']}
Drinking Preference: {preference}

Entry Instructions
- Please carry this QR code with you.
- Present the QR code at the venue entrance.
- Our event team will scan your QR code and verify your registration.
- You will receive the appropriate wristband based on your registered drinking preference.

We look forward to celebrating with you!

Regards,
LBG Pune Event Organizing Team
"""
    )
    message.add_alternative(
        render_template(
            "email_pass.html", guest=guest, event=event, preference=preference
        ),
        subtype="html",
    )
    qr_file = Path(current_app.config["QR_DIR"]) / f"{guest['qr_token']}.png"
    message.get_payload()[1].add_related(
        qr_file.read_bytes(), maintype="image", subtype="png", cid="<entry-qr>",
        filename="entry-pass.png", disposition="inline",
    )
    context = ssl.create_default_context()
    if current_app.config.get("SMTP_USE_SSL", False):
        with smtplib.SMTP_SSL(host, port, context=context, timeout=20) as smtp:
            if username:
                smtp.login(username, password or "")
            smtp.send_message(message)
    else:
        with smtplib.SMTP(host, port, timeout=20) as smtp:
            smtp.ehlo()
            if current_app.config.get("SMTP_USE_TLS", True):
                smtp.starttls(context=context)
                smtp.ehlo()
            if username:
                smtp.login(username, password or "")
            smtp.send_message(message)


def process_upload(file_storage):
    frame, columns = _parse_workbook(file_storage)
    db = get_db()
    upload_id = db.execute(
        "INSERT INTO upload_history (filename, total_records) VALUES (?, ?)",
        (Path(file_storage.filename or "upload.xlsx").name, len(frame)),
    ).lastrowid
    summary = {
        "upload_id": upload_id,
        "filename": Path(file_storage.filename or "upload.xlsx").name,
        "total_records": len(frame),
        "new_guests": 0,
        "skipped_guests": 0,
        "non_attending": 0,
        "invalid_records": 0,
        "emails_sent": 0,
        "emails_failed": 0,
        "qr_generated": 0,
        "rows": [],
    }
    seen = {}
    for row_number, row in enumerate(frame.to_dict(orient="records"), start=2):
        name = _text(row.get(columns["name"]))
        email = _text(row.get(columns["email"])).lower()
        mobile = _text(row.get(columns["mobile"]))
        attendance = _text(row.get(columns["attendance"]))
        drinking = _text(row.get(columns["drinking"]))
        issues = []
        if not name:
            issues.append("Full Name is required")
        if not email:
            issues.append("Email is required")
        elif not EMAIL_RE.fullmatch(email):
            issues.append("Email format is invalid")
        normalized_mobile = normalize_mobile(mobile)
        if not mobile or not normalized_mobile:
            issues.append("Employee Mobile Number is required")
        attendance_values = current_app.config["ATTENDANCE_VALUES"]
        if attendance not in (attendance_values["attending"], attendance_values["not_attending"]):
            issues.append("Attendance response is missing or invalid")
        drinking_values = current_app.config["DRINKING_VALUES"]
        if drinking not in (drinking_values["drinking"], drinking_values["non_drinking"]):
            issues.append("Drinking preference is missing or invalid")
        if issues:
            result = _record_result(row_number, name, email, "INVALID", "; ".join(issues))
            summary["invalid_records"] += 1
            summary["rows"].append(result)
            continue

        identity = email or normalized_mobile
        fingerprint = (
            email,
            normalized_mobile,
            name.casefold(),
            attendance,
            drinking,
        )
        if identity in seen:
            if seen[identity] != fingerprint:
                result = _record_result(
                    row_number, name, email, "INVALID",
                    "Duplicate identity has conflicting contact details",
                )
                summary["invalid_records"] += 1
            else:
                result = _record_result(row_number, name, email, "SKIPPED", "Duplicate row in this spreadsheet")
                summary["skipped_guests"] += 1
            summary["rows"].append(result)
            continue
        seen[identity] = fingerprint

        attending = attendance == attendance_values["attending"]
        record = {
            "name": name,
            "email": email,
            "mobile": mobile,
            "normalized_mobile": normalized_mobile,
            "attending": int(attending),
            "drinking_preference": (
                "DRINKING" if drinking == drinking_values["drinking"] else "NON_DRINKING"
            ),
        }
        db.execute("BEGIN IMMEDIATE")
        try:
            status, detail, guest_id = _get_or_create_guest(record)
            db.commit()
        except Exception:
            db.rollback()
            raise
        if status == "invalid":
            summary["invalid_records"] += 1
            result = _record_result(row_number, name, email, "INVALID", detail)
            summary["rows"].append(result)
            continue
        if not attending:
            summary["non_attending"] += 1
            result = _record_result(row_number, name, email, "NOT ATTENDING", detail)
            summary["rows"].append(result)
            continue
        if status == "new":
            summary["new_guests"] += 1
        else:
            summary["skipped_guests"] += 1

        guest = db.execute("SELECT * FROM guests WHERE id=?", (guest_id,)).fetchone()
        if guest["qr_status"] != "GENERATED":
            try:
                if _create_qr(guest_id):
                    summary["qr_generated"] += 1
            except Exception:
                result = _record_result(row_number, name, email, "QR FAILED", "Could not generate QR code")
                summary["rows"].append(result)
                continue
        email_result = send_guest_email(guest_id)
        if email_result != "skipped":
            time.sleep(current_app.config.get("EMAIL_DELAY_SECONDS", 0))
        if email_result == "sent":
            summary["emails_sent"] += 1
        elif email_result == "failed":
            summary["emails_failed"] += 1
        result = _record_result(
            row_number, name, email,
            "PROCESSED" if email_result != "failed" else "EMAIL FAILED",
            "New QR and email processed" if status == "new" else detail,
        )
        summary["rows"].append(result)
    db.execute(
        """UPDATE upload_history SET new_guests=?, skipped_guests=?, non_attending=?,
        invalid_records=?, emails_sent=?, emails_failed=?, qr_generated=? WHERE id=?""",
        (
            summary["new_guests"], summary["skipped_guests"], summary["non_attending"],
            summary["invalid_records"], summary["emails_sent"], summary["emails_failed"],
            summary["qr_generated"], upload_id,
        ),
    )
    for result in summary["rows"]:
        db.execute(
            """INSERT INTO upload_rows
            (upload_id, row_number, guest_name, email, status, detail)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (
                upload_id, result["row_number"], result["guest_name"], result["email"],
                result["status"], result["detail"],
            ),
        )
    return summary


def check_in(guest_id, staff_user, allow_override=False):
    db = get_db()
    db.execute("BEGIN IMMEDIATE")
    guest = db.execute("SELECT * FROM guests WHERE id=?", (guest_id,)).fetchone()
    if not guest or not guest["attendance_confirmed"]:
        db.rollback()
        return "not_found", None
    if guest["checkin_status"] == "CHECKED_IN":
        if not allow_override:
            db.rollback()
            return "already_checked_in", dict(guest)
        db.execute(
            """INSERT INTO checkin_audit (guest_id, action, staff_user, remarks)
            VALUES (?, 'OVERRIDE_RECHECKIN', ?, 'Administrator override')""",
            (guest_id, staff_user),
        )
    now = _now()
    preference = guest["drinking_preference"]
    db.execute(
        """UPDATE guests SET checkin_status='CHECKED_IN', checkin_at=?,
        checkin_drinking_preference=?, wristband_status='ISSUED', wristband_type=?,
        updated_at=? WHERE id=?""",
        (now, preference, preference, now, guest_id),
    )
    db.execute(
        "INSERT INTO checkin_audit (guest_id, action, staff_user) VALUES (?, ?, ?)",
        (guest_id, "CHECKIN_CONFIRMED", staff_user),
    )
    db.commit()
    updated = db.execute("SELECT * FROM guests WHERE id=?", (guest_id,)).fetchone()
    return "checked_in", dict(updated)


def guest_by_token(token):
    return get_db().execute(
        "SELECT * FROM guests WHERE qr_token=? AND qr_status='GENERATED' AND attendance_confirmed=1",
        (token,),
    ).fetchone()


def guest_json(guest):
    if guest is None:
        return None
    result = dict(guest)
    result.pop("qr_token", None)
    result.pop("qr_image_path", None)
    return result
