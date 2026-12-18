import io
import re
import sqlite3
from pathlib import Path
from functools import wraps

import pandas as pd
from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.security import check_password_hash

from event_app.database import get_db
from event_app.services import (
    check_in,
    guest_by_token,
    guest_json,
    normalize_mobile,
    process_upload,
    send_guest_email,
)

bp = Blueprint("main", __name__)


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "admin_id" not in session:
            return redirect(url_for("main.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


@bp.app_context_processor
def inject_globals():
    return {"event": current_app.config["EVENT_CONFIG"]}


@bp.route("/login", methods=("GET", "POST"))
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_db().execute(
            "SELECT * FROM admin_users WHERE username=?", (username,)
        ).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["admin_id"] = user["id"]
            session["username"] = user["username"]
            next_url = request.args.get("next", "")
            if not next_url.startswith("/") or next_url.startswith("//"):
                next_url = url_for("main.dashboard")
            return redirect(next_url)
        flash("Invalid username or password.", "danger")
    return render_template("login.html")


@bp.post("/logout")
@login_required
def logout():
    session.clear()
    return redirect(url_for("main.login"))


@bp.get("/")
@login_required
def dashboard():
    db = get_db()
    stats = db.execute(
        """SELECT COUNT(*) AS registrations,
        COALESCE(SUM(attendance_confirmed=1),0) AS confirmed,
        COALESCE(SUM(attendance_confirmed=0),0) AS non_attending,
        COALESCE(SUM(qr_status='GENERATED'),0) AS qr_generated,
        COALESCE(SUM(email_status='SENT'),0) AS emails_sent,
        COALESCE(SUM(email_status='FAILED'),0) AS emails_failed,
        COALESCE(SUM(checkin_status='CHECKED_IN'),0) AS checked_in,
        COALESCE(SUM(attendance_confirmed=1 AND checkin_status='PENDING'),0) AS pending_checkin,
        COALESCE(SUM(drinking_preference='DRINKING'),0) AS drinking,
        COALESCE(SUM(drinking_preference='NON_DRINKING'),0) AS non_drinking
        FROM guests"""
    ).fetchone()
    uploads = db.execute(
        "SELECT * FROM upload_history ORDER BY id DESC LIMIT 8"
    ).fetchall()
    return render_template("dashboard.html", stats=stats, uploads=uploads)


@bp.post("/upload")
@login_required
def upload():
    file = request.files.get("workbook")
    if not file or not file.filename:
        flash("Choose an Excel workbook to upload.", "warning")
        return redirect(url_for("main.dashboard"))
    if not file.filename.lower().endswith((".xlsx", ".xlsm")):
        flash("Upload an .xlsx or .xlsm Excel workbook.", "warning")
        return redirect(url_for("main.dashboard"))
    try:
        summary = process_upload(file)
    except ValueError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("main.dashboard"))
    except Exception:
        current_app.logger.exception("Excel registration upload failed")
        flash("The workbook could not be processed. Check the server log for details.", "danger")
        return redirect(url_for("main.dashboard"))
    session["last_upload"] = summary
    return redirect(url_for("main.upload_result", upload_id=summary["upload_id"]))


@bp.get("/uploads/<int:upload_id>")
@login_required
def upload_result(upload_id):
    db = get_db()
    upload_row = db.execute(
        "SELECT * FROM upload_history WHERE id=?", (upload_id,)
    ).fetchone()
    if upload_row is None:
        abort(404)
    rows = db.execute(
        "SELECT * FROM upload_rows WHERE upload_id=? ORDER BY row_number",
        (upload_id,),
    ).fetchall()
    return render_template("upload_result.html", upload=upload_row, rows=rows)


@bp.get("/uploads/<int:upload_id>/report.xlsx")
@login_required
def upload_report(upload_id):
    db = get_db()
    upload_row = db.execute(
        "SELECT * FROM upload_history WHERE id=?", (upload_id,)
    ).fetchone()
    if upload_row is None:
        abort(404)
    rows = db.execute(
        """SELECT row_number AS 'Excel Row', guest_name AS 'Guest Name',
        email AS 'Email', status AS 'Status', detail AS 'Details'
        FROM upload_rows WHERE upload_id=? ORDER BY row_number""",
        (upload_id,),
    ).fetchall()
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        pd.DataFrame([dict(row) for row in rows]).to_excel(
            writer, index=False, sheet_name="Processing Report"
        )
    output.seek(0)
    return send_file(
        output,
        as_attachment=True,
        download_name=f"upload-{upload_id}-report.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@bp.get("/guests")
@login_required
def guests():
    db = get_db()
    search = request.args.get("q", "").strip()
    drinking = request.args.get("drinking", "")
    email_status = request.args.get("email_status", "")
    checkin_status = request.args.get("checkin_status", "")
    filters, values = [], []
    if search:
        digits = normalize_mobile(search)
        filters.append("(name LIKE ? OR email LIKE ? OR normalized_mobile LIKE ?)")
        values.extend((f"%{search}%", f"%{search.lower()}%", f"%{digits}%"))
    if drinking in ("DRINKING", "NON_DRINKING"):
        filters.append("drinking_preference=?")
        values.append(drinking)
    if email_status in ("PENDING", "SENT", "FAILED", "NOT_REQUIRED"):
        filters.append("email_status=?")
        values.append(email_status)
    if checkin_status in ("PENDING", "CHECKED_IN"):
        filters.append("checkin_status=?")
        values.append(checkin_status)
    where = (" WHERE " + " AND ".join(filters)) if filters else ""
    rows = db.execute(
        f"SELECT * FROM guests{where} ORDER BY name COLLATE NOCASE LIMIT 500",
        values,
    ).fetchall()
    return render_template(
        "guests.html",
        guests=rows,
        filters={
            "q": search,
            "drinking": drinking,
            "email_status": email_status,
            "checkin_status": checkin_status,
        },
    )


@bp.post("/guests/<int:guest_id>/edit")
@login_required
def edit_guest(guest_id):
    db = get_db()
    guest = db.execute("SELECT * FROM guests WHERE id=?", (guest_id,)).fetchone()
    if guest is None:
        abort(404)
    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    mobile = request.form.get("mobile", "").strip()
    normalized_mobile = normalize_mobile(mobile)
    preference = request.form.get("drinking_preference")
    if not name or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or not normalized_mobile:
        flash("Name, valid email, and mobile number are required.", "danger")
        return redirect(url_for("main.guests"))
    if preference not in ("DRINKING", "NON_DRINKING"):
        flash("Select a valid drinking preference.", "danger")
        return redirect(url_for("main.guests"))
    try:
        db.execute(
            """UPDATE guests SET name=?, email=?, mobile=?, normalized_mobile=?,
            drinking_preference=?, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
            WHERE id=?""",
            (name, email, mobile, normalized_mobile, preference, guest_id),
        )
    except sqlite3.IntegrityError:
        flash("That email or mobile number belongs to another guest.", "danger")
    else:
        flash(f"Updated details for {name}.", "success")
    return redirect(url_for("main.guests"))


@bp.post("/guests/<int:guest_id>/retry-email")
@login_required
def retry_email(guest_id):
    guest = get_db().execute("SELECT * FROM guests WHERE id=?", (guest_id,)).fetchone()
    if guest is None:
        abort(404)
    if guest["email_status"] == "SENT":
        flash("This guest's email was already sent; it will not be resent.", "warning")
    elif guest["email_status"] in ("NOT_REQUIRED", "SENDING"):
        flash("This guest's email cannot be retried in its current state.", "warning")
    else:
        result = send_guest_email(guest_id)
        flash(
            "Email sent successfully." if result == "sent" else "Email delivery failed; see guest status for details.",
            "success" if result == "sent" else "danger",
        )
    return redirect(url_for("main.guests"))


@bp.post("/guests/<int:guest_id>/resend-email")
@login_required
def resend_email(guest_id):
    guest = get_db().execute("SELECT * FROM guests WHERE id=?", (guest_id,)).fetchone()
    if guest is None:
        abort(404)
    if guest["email_status"] != "SENT":
        flash("Only guests whose email was already sent can be resent.", "warning")
    else:
        result = send_guest_email(guest_id, force=True)
        flash(
            f"Entry pass re-sent to {guest['email']}." if result == "sent" else "Resend failed; the earlier delivery record was kept.",
            "success" if result == "sent" else "danger",
        )
    return redirect(url_for("main.guests"))


@bp.get("/qr/<int:guest_id>")
@login_required
def qr_image(guest_id):
    guest = get_db().execute(
        "SELECT qr_token FROM guests WHERE id=? AND qr_status='GENERATED'",
        (guest_id,),
    ).fetchone()
    if guest is None:
        abort(404)
    return send_file(
        Path(current_app.config["QR_DIR"]).resolve() / f"{guest['qr_token']}.png",
        mimetype="image/png",
    )


@bp.get("/gate")
@login_required
def gate():
    return render_template("gate.html")


@bp.get("/api/guest/token/<token>")
@login_required
def api_guest_token(token):
    guest = guest_by_token(token)
    if guest is None:
        return jsonify(error="INVALID QR CODE – GUEST NOT FOUND"), 404
    if guest["checkin_status"] == "CHECKED_IN":
        return jsonify(guest=guest_json(guest), status="already_checked_in"), 409
    return jsonify(guest=guest_json(guest), status="ready")


@bp.get("/api/guests/search")
@login_required
def api_guest_search():
    query = request.args.get("q", "").strip()
    if len(query) < 2:
        return jsonify(guests=[])
    mobile = normalize_mobile(query)
    rows = get_db().execute(
        """SELECT * FROM guests WHERE attendance_confirmed=1
        AND (name LIKE ? OR email LIKE ? OR normalized_mobile LIKE ?)
        ORDER BY name COLLATE NOCASE LIMIT 20""",
        (f"%{query}%", f"%{query.lower()}%", f"%{mobile}%"),
    ).fetchall()
    return jsonify(guests=[guest_json(row) for row in rows])


@bp.post("/api/guest/<int:guest_id>/checkin")
@login_required
def api_checkin(guest_id):
    payload = request.get_json(silent=True) or {}
    override = bool(payload.get("override"))
    result, guest = check_in(guest_id, session.get("username"), override)
    if result == "not_found":
        return jsonify(error="INVALID QR CODE – GUEST NOT FOUND"), 404
    if result == "already_checked_in":
        return jsonify(error="ALREADY CHECKED IN", guest=guest_json(guest)), 409
    return jsonify(status="checked_in", guest=guest_json(guest))
