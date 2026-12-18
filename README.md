# LBG Pune Event Desk

A Flask and SQLite application for importing event registrations, generating unique QR entry passes, emailing them, and checking guests in with wristband tracking.

## Requirements

- Python 3.10+
- SMTP account for sending entry passes
- HTTPS for mobile camera access when deployed (localhost works without HTTPS)

## Local setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Set a private `SECRET_KEY` and fill in the SMTP values in `.env`; it is loaded automatically at startup. On a hosted platform, use its environment-variable settings instead.

Initialize the database and create the first administrator:

```bash
flask --app app init-db
flask --app app create-admin organizer
```

The admin command prompts for a password and requires at least 12 characters. Start the app:

```bash
flask --app app run --debug
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000), sign in, and upload an `.xlsx` or `.xlsm` workbook. Gate staff sign into the same authenticated application and open **Gate check-in**.

Without SMTP credentials, processing still creates the QR pass and records the email as failed with the configuration error. Configure SMTP and retry from the guest list.

## Excel input

The workbook must contain these exact headings:

- `Email`
- `Full Name`
- `Employee Mobile Number`
- `Will you be attending the Year-End Celebration?`
- `Will you be consuming alcohol at the event?`

Attendance responses must be `Yes, I'll be attending` or `No, I won't be attending`; drinking responses must be `Yes` or `No`. Leading and trailing whitespace is ignored. Missing or unexpected values are reported for manual review.

The mappings, accepted responses, event details, and persistent-data location are centralized in [config.py](config.py).

## Data persistence and deployment

SQLite and QR image files are written under `EVENT_DATA_DIR` (default: `./data`). **Mount persistent storage at this location** on a hosted platform. Back up the directory as one unit. Losing it also loses registration, delivery, and check-in history. Set:

- `SECRET_KEY`: long, randomly generated secret
- `EVENT_DATA_DIR`: path on the persistent disk
- `COOKIE_SECURE=true` when serving the app over HTTPS
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, and optionally `SMTP_FROM_NAME`
- `SMTP_USE_TLS=true` for SMTP STARTTLS, or `SMTP_USE_SSL=true` for implicit TLS (do not enable both)

For a Render-style deployment, create a Python web service with `gunicorn app:app`, attach a persistent disk, and set `EVENT_DATA_DIR` to its mount path. Run `flask --app app init-db` once against the persistent disk, then create the admin with `flask --app app create-admin <username>` from a one-off shell. Do not expose the database or QR directory as public static files.

The app uses SQLite WAL mode, a busy timeout, parameterized SQL, database uniqueness constraints, and immediate transactions for identity changes and check-in. Email sending is claimed in SQLite before SMTP submission; only a successful SMTP submission is marked `SENT`. An already-sent entry pass is not resent on later uploads.

## Tests

```bash
pytest
```
