import sqlite3
from pathlib import Path

import click
from flask import current_app, g


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS admin_users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS guests (
    id INTEGER PRIMARY KEY,
    guest_identifier TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    mobile TEXT NOT NULL,
    normalized_mobile TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL UNIQUE,
    attendance_confirmed INTEGER NOT NULL CHECK (attendance_confirmed IN (0, 1)),
    drinking_preference TEXT CHECK (drinking_preference IN ('DRINKING', 'NON_DRINKING')),
    qr_token TEXT UNIQUE,
    qr_image_path TEXT,
    qr_status TEXT NOT NULL DEFAULT 'NOT_CREATED'
        CHECK (qr_status IN ('NOT_CREATED', 'PENDING', 'GENERATED', 'FAILED')),
    email_status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (email_status IN ('PENDING', 'SENDING', 'SENT', 'FAILED', 'NOT_REQUIRED')),
    email_sent_at TEXT,
    email_attempts INTEGER NOT NULL DEFAULT 0,
    email_last_error TEXT,
    checkin_status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (checkin_status IN ('PENDING', 'CHECKED_IN')),
    checkin_at TEXT,
    checkin_drinking_preference TEXT,
    wristband_status TEXT NOT NULL DEFAULT 'NOT_ISSUED'
        CHECK (wristband_status IN ('NOT_ISSUED', 'ISSUED')),
    wristband_type TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_guests_name ON guests(name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_guests_mobile ON guests(normalized_mobile);
CREATE INDEX IF NOT EXISTS idx_guests_email_status ON guests(email_status);
CREATE INDEX IF NOT EXISTS idx_guests_checkin_status ON guests(checkin_status);
CREATE TABLE IF NOT EXISTS upload_history (
    id INTEGER PRIMARY KEY,
    filename TEXT NOT NULL,
    uploaded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    total_records INTEGER NOT NULL DEFAULT 0,
    new_guests INTEGER NOT NULL DEFAULT 0,
    skipped_guests INTEGER NOT NULL DEFAULT 0,
    non_attending INTEGER NOT NULL DEFAULT 0,
    invalid_records INTEGER NOT NULL DEFAULT 0,
    emails_sent INTEGER NOT NULL DEFAULT 0,
    emails_failed INTEGER NOT NULL DEFAULT 0,
    qr_generated INTEGER NOT NULL DEFAULT 0,
    processing_status TEXT NOT NULL DEFAULT 'COMPLETED'
);
CREATE TABLE IF NOT EXISTS checkin_audit (
    id INTEGER PRIMARY KEY,
    guest_id INTEGER NOT NULL REFERENCES guests(id),
    action TEXT NOT NULL,
    staff_user TEXT,
    timestamp TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    remarks TEXT
);
CREATE TABLE IF NOT EXISTS upload_rows (
    id INTEGER PRIMARY KEY,
    upload_id INTEGER NOT NULL REFERENCES upload_history(id) ON DELETE CASCADE,
    row_number INTEGER NOT NULL,
    guest_name TEXT,
    email TEXT,
    status TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_upload_rows_upload ON upload_rows(upload_id);
"""


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(
            current_app.config["DATABASE"], timeout=30, isolation_level=None
        )
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        g.db.execute("PRAGMA busy_timeout = 30000")
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.execute("PRAGMA journal_mode = WAL")
    db.executescript(SCHEMA)
    # Recover claims left behind by a process that stopped during SMTP delivery.
    db.execute(
        """UPDATE guests SET email_status='FAILED',
        email_last_error='Previous delivery process stopped before completion',
        updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
        WHERE email_status='SENDING'"""
    )


@click.command("init-db")
def init_db_command():
    init_db()
    click.echo("Initialized the event database.")


@click.command("create-admin")
@click.argument("username")
def create_admin_command(username):
    from getpass import getpass
    from werkzeug.security import generate_password_hash

    password = getpass("Admin password: ")
    if len(password) < 12:
        raise click.ClickException("Password must contain at least 12 characters.")
    db = get_db()
    try:
        db.execute(
            "INSERT INTO admin_users (username, password_hash) VALUES (?, ?)",
            (username.strip(), generate_password_hash(password)),
        )
    except sqlite3.IntegrityError as exc:
        raise click.ClickException("That username already exists.") from exc
    click.echo(f"Created admin user {username.strip()}.")


def init_app(app):
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    Path(app.config["QR_DIR"]).mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
    app.cli.add_command(create_admin_command)
