from io import BytesIO

import pandas as pd
import pytest
from werkzeug.datastructures import FileStorage
from werkzeug.security import generate_password_hash

from event_app import create_app
from event_app.database import get_db, init_db
from event_app.services import check_in, normalize_mobile, process_upload


@pytest.fixture()
def app(tmp_path, monkeypatch):
    app = create_app(
        {
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "SECRET_KEY": "test-key",
            "DATABASE": str(tmp_path / "event.sqlite3"),
            "QR_DIR": str(tmp_path / "qr"),
            "SMTP_HOST": "smtp.example.test",
            "SMTP_FROM_EMAIL": "events@example.test",
            "EMAIL_DELAY_SECONDS": 0,
        }
    )
    with app.app_context():
        init_db()
    monkeypatch.setattr("event_app.services._deliver_email", lambda guest: None)
    return app


def workbook_file(records, filename="guests.xlsx"):
    frame = pd.DataFrame(records)
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        frame.to_excel(writer, index=False)
    output.seek(0)
    return FileStorage(stream=output, filename=filename)


def record(email="ada@example.com", name="Ada Lovelace", mobile="0412345678",
           attendance="Yes, I'll be attending", drinking="Yes"):
    return {
        "Email": email,
        "Full Name": name,
        "Employee Mobile Number": mobile,
        "Will you be attending the Year-End Celebration?": attendance,
        "Will you be consuming alcohol at the event?": drinking,
    }


def test_repeated_upload_does_not_duplicate_qr_or_email(app):
    with app.app_context():
        first = process_upload(workbook_file([record()]))
        second = process_upload(workbook_file([record()]))
        guest = get_db().execute("SELECT * FROM guests").fetchone()

        assert first["new_guests"] == 1
        assert first["qr_generated"] == 1
        assert first["emails_sent"] == 1
        assert second["new_guests"] == 0
        assert second["skipped_guests"] == 1
        assert second["qr_generated"] == 0
        assert second["emails_sent"] == 0
        assert guest["qr_status"] == "GENERATED"
        assert guest["email_status"] == "SENT"
        assert guest["email_attempts"] == 1


def test_non_attending_guest_can_later_confirm_and_receive_one_pass(app):
    with app.app_context():
        process_upload(
            workbook_file([record(attendance="No, I won't be attending")])
        )
        result = process_upload(workbook_file([record()]))
        guest = get_db().execute("SELECT * FROM guests").fetchone()

        assert result["new_guests"] == 0
        assert result["qr_generated"] == 1
        assert result["emails_sent"] == 1
        assert guest["attendance_confirmed"] == 1
        assert guest["qr_status"] == "GENERATED"
        assert guest["email_status"] == "SENT"


def test_invalid_rows_are_reported_without_guest_creation(app):
    with app.app_context():
        result = process_upload(
            workbook_file([record(email="not-an-email"), record(drinking="Maybe")])
        )

        assert result["invalid_records"] == 2
        assert get_db().execute("SELECT COUNT(*) FROM guests").fetchone()[0] == 0


def test_conflicting_duplicates_in_one_workbook_are_flagged(app):
    with app.app_context():
        result = process_upload(
            workbook_file([record(), record(drinking="No")])
        )

        assert result["invalid_records"] == 1
        assert result["qr_generated"] == 1
        assert get_db().execute("SELECT COUNT(*) FROM guests").fetchone()[0] == 1


def test_duplicate_checkin_does_not_issue_a_second_band(app):
    with app.app_context():
        process_upload(workbook_file([record()]))
        guest = get_db().execute("SELECT * FROM guests").fetchone()
        first_result, checked_in = check_in(guest["id"], "organizer")
        second_result, previous = check_in(guest["id"], "organizer")

        assert first_result == "checked_in"
        assert checked_in["wristband_status"] == "ISSUED"
        assert checked_in["wristband_type"] == "DRINKING"
        assert second_result == "already_checked_in"
        assert previous["checkin_at"] == checked_in["checkin_at"]
        assert get_db().execute("SELECT COUNT(*) FROM checkin_audit").fetchone()[0] == 1


def test_missing_column_is_rejected_before_upload_is_recorded(app):
    with app.app_context():
        bad = workbook_file([{"Email": "a@example.com"}])
        with pytest.raises(ValueError, match="Missing required Excel column"):
            process_upload(bad)
        assert get_db().execute("SELECT COUNT(*) FROM upload_history").fetchone()[0] == 0


def test_failed_email_retries_without_regenerating_qr(app, monkeypatch):
    with app.app_context():
        def fail_delivery(_guest):
            raise ValueError("SMTP unavailable")

        monkeypatch.setattr(
            "event_app.services._deliver_email", fail_delivery
        )
        first = process_upload(workbook_file([record()]))
        guest = get_db().execute("SELECT * FROM guests").fetchone()
        token = guest["qr_token"]
        assert first["emails_failed"] == 1
        assert guest["email_status"] == "FAILED"

        monkeypatch.setattr("event_app.services._deliver_email", lambda guest: None)
        second = process_upload(workbook_file([record()]))
        guest = get_db().execute("SELECT * FROM guests").fetchone()

        assert second["emails_sent"] == 1
        assert second["qr_generated"] == 0
        assert guest["qr_token"] == token
        assert guest["email_status"] == "SENT"
        assert guest["email_attempts"] == 2


def test_mobile_normalization_handles_country_and_local_prefixes():
    assert normalize_mobile("+91 98765-43210") == "9876543210"
    assert normalize_mobile("09876543210") == "9876543210"
    assert normalize_mobile("9876543210.0") == "9876543210"


def test_authenticated_admin_and_gate_pages_render(app):
    with app.app_context():
        get_db().execute(
            "INSERT INTO admin_users (username, password_hash) VALUES (?, ?)",
            ("organizer", generate_password_hash("correct-horse-battery")),
        )
    client = app.test_client()
    response = client.post(
        "/login",
        data={"username": "organizer", "password": "correct-horse-battery"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert b"Dashboard" in response.data
    assert client.get("/guests").status_code == 200
    assert client.get("/gate").status_code == 200
