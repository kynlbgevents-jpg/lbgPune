# PRD: Event Guest Registration, QR Code Generation & Gate Check-in System

**Project:** LBG Pune Year End Celebrations 2026  
**Document Type:** Product Requirements Document  
**Objective:** Build a simple, production-ready event guest management and QR-based check-in application.

## 1. Objective

Develop a lightweight web application that processes an Excel spreadsheet containing event registrations, generates unique QR codes for confirmed attendees, emails the QR codes to respective guests, and provides a browser-based scanning interface at the event venue to manage check-ins and drinking/non-drinking wristband distribution.

The application must support multiple Excel uploads as new registrations continue to arrive.

**Critical requirement:** Previously processed guests must never receive duplicate QR codes or duplicate emails when the Excel file is uploaded again.

## 2. Technology Stack

Use a simple Python-based architecture:

- Backend: Python + Flask
- Database: SQLite
- Excel processing: Pandas + OpenPyXL
- QR generation: Python `qrcode`
- Email delivery: SMTP (configurable)
- Frontend: HTML, Bootstrap 5, JavaScript
- QR scanning: HTML5 browser camera scanner using a suitable JavaScript QR scanning library
- Deployment: Render / PythonAnywhere or equivalent

Avoid unnecessary frameworks, microservices, external databases, and infrastructure complexity.

The application should be easy to run locally and deploy to a hosted environment.

## 3. Excel Input Processing

### 3.1 Exact Excel Column Names

The application must read the following exact column headers from the uploaded Excel file:

| Application Field | Exact Excel Column Header |
|---|---|
| Email | `Email` |
| Name | `Full Name` |
| Mobile Number | `Employee Mobile Number` |
| Attendance Confirmation | `Will you be attending the Year-End Celebration?` |
| Drinking Preference | `Will you be consuming alcohol at the event?` |

The application must use these exact column names.

Do not implement intelligent column detection, fuzzy matching, AI-based mapping, or automatic column identification.

Keep these column names configurable in a central configuration file for future changes.

### 3.2 Attendance Response Processing

The column `Will you be attending the Year-End Celebration?` will contain one of the following exact responses:

- `Yes, I'll be attending`
- `No, I won't be attending`

Processing rules:

- `Yes, I'll be attending` → Eligible for QR generation and email delivery.
- `No, I won't be attending` → Skip processing.
- Blank or any other response → Flag the record for manual review.

### 3.3 Drinking Preference Processing

The column `Will you be consuming alcohol at the event?` will contain:

- `Yes`
- `No`

Processing rules:

- `Yes` → `DRINKING`
- `No` → `NON_DRINKING`
- Blank or any other response → Flag the record for manual review.

Do not automatically assign a drinking or non-drinking preference when the response is missing or invalid.

### 3.4 Validation

Before processing, validate that all five configured columns exist in the uploaded Excel file.

If any required column is missing, stop processing and display a clear error identifying the missing column.

Validate individual records for:
- Full Name: Mandatory.
- Email: Mandatory and valid email format.
- Employee Mobile Number: Mandatory.
- Attendance response: Must match one of the accepted values.
- Drinking preference: Must match Yes or No.

Invalid records must be reported separately and must not receive QR codes or emails.

### 3.5 Final Configuration

```python
EXCEL_COLUMN_MAPPING = {
    "email": "Email",
    "name": "Full Name",
    "mobile": "Employee Mobile Number",
    "attendance": "Will you be attending the Year-End Celebration?",
    "drinking": "Will you be consuming alcohol at the event?"
}

ATTENDANCE_VALUES = {
    "attending": "Yes, I'll be attending",
    "not_attending": "No, I won't be attending"
}

DRINKING_VALUES = {
    "drinking": "Yes",
    "non_drinking": "No"
}
```

Comparison should trim leading/trailing whitespace but otherwise use the configured response values. Do not silently interpret unexpected values.

## 4. Incremental Processing & Duplicate Prevention

This is one of the most important functional requirements.

Registrations will continue throughout the registration period. The administrator may upload an updated Excel file multiple times.

The system must maintain a persistent record of every guest processed.

### 4.1 Guest identification

Use a normalized, unique guest identifier based on email address, with normalized mobile number as a fallback when email is unavailable.

Normalize email addresses to lowercase and mobile numbers consistently before comparison.

Where identity is ambiguous or conflicting, flag the record for manual review instead of creating a duplicate guest.

### 4.2 Processing rules

For every Excel upload:

1. Read all records.
2. Validate the mandatory fields.
3. Identify guests who have confirmed attendance.
4. Compare each eligible guest against existing database records.
5. Identify genuinely new eligible registrations.
6. Generate QR codes only for new guests.
7. Send emails only to guests whose QR email has not previously been sent successfully.
8. Persist all processing statuses in SQLite.

### 4.3 Processing scenarios

| Scenario | Expected behaviour |
|---|---|
| New guest, attending | Generate QR and send email |
| Existing guest, email already sent | Skip completely |
| Existing guest, email not sent due to previous failure | Retry email delivery |
| Existing guest, attendance previously No, now Yes | Process as a new eligible attendee |
| Existing guest, drinking preference updated | Update database, do not regenerate QR or resend email |
| Existing guest, mobile/email details updated | Update existing record where identity can be verified; do not resend email |
| New guest, attendance No | Skip |
| Duplicate guest within the same Excel | Process only once |
| Missing email address | Flag for correction; do not attempt email delivery |

### 4.4 Idempotency

Enforce uniqueness at the database level.

Maintain separate statuses for:

- QR generation
- Email delivery
- Event check-in
- Wristband issuance

A successful email delivery must be recorded permanently against the guest record.

Uploading the same spreadsheet repeatedly must not generate duplicate guest records or send duplicate emails.

Do not rely solely on in-memory processing or Excel-based tracking.

## 5. QR Code Generation

Generate a unique, cryptographically random guest token for every eligible guest.

The QR code must contain only an opaque guest identifier/token, not directly expose personal information.

The backend will use this token to retrieve the guest's details from SQLite.

Guest information associated with each QR code:

- Full Name
- Mobile Number
- Email Address
- Drinking Preference
- Guest ID
- QR Token

QR requirements:

- Generate a unique QR code per guest.
- Save the QR image in a persistent application directory.
- Store the QR token and image path in SQLite.
- QR codes must remain valid throughout the event.
- Never generate a new QR token for an already registered guest.

## 6. Automated Email Delivery

Immediately after successful QR generation, send an email to the guest's registered email address.

### 6.1 Email configuration

SMTP configuration must be externalized through environment variables.

Example:

```env
SMTP_HOST=
SMTP_PORT=
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_FROM_EMAIL=
SMTP_FROM_NAME=
```

Support TLS/SSL as appropriate for the configured SMTP provider.

### 6.2 Email content

**Subject:** Your Entry Pass – LBG Pune Year End Celebrations 2026

Email body:

Hello {Guest Name},

We are excited to have you join us for the LBG Pune Year End Celebrations 2026!

Your event entry pass is attached to this email.

**Event Details**

Event: LBG Pune Year End Celebrations 2026  
Date: 18 December 2026  
Time: 7:00 PM onwards  
Venue: Rio Kitchen And Bar, Pune

**Your Registration Details**

Name: {Guest Name}  
Mobile: {Mobile Number}  
Drinking Preference: {Drinking / Non-Drinking}

**Entry Instructions**

- Please carry this QR code with you.
- Present the QR code at the venue entrance.
- Our event team will scan your QR code and verify your registration.
- You will receive the appropriate wristband based on your registered drinking preference.

We look forward to celebrating with you!

Regards,  
LBG Pune Event Organizing Team

### 6.3 Email attachment

Attach the guest's unique QR code as a PNG image.

Optionally, embed the QR image inline within the email as well.

### 6.4 Email delivery tracking

Maintain the following information:

- Email status: PENDING / SENT / FAILED
- Email sent timestamp
- Number of attempts
- Last error message

Only mark an email as SENT after successful SMTP submission.

Failed emails must remain eligible for retry without regenerating the QR code.

Provide an admin option to retry failed emails.

Do not automatically resend emails that have already been successfully submitted.

## 7. Admin Dashboard

Provide a simple authenticated admin dashboard.

### 7.1 Dashboard metrics

Display:

- Total unique registrations
- Total confirmed attendees
- Total non-attending guests
- Total QR codes generated
- Total emails successfully sent
- Total failed emails
- Total checked-in guests
- Total pending check-ins
- Total drinking guests
- Total non-drinking guests

### 7.2 Excel upload

Provide an upload interface.

After uploading:

- Show the uploaded filename.
- Display total records found.
- Display new eligible registrations.
- Display previously processed records skipped.
- Display non-attending guests skipped.
- Display invalid records.
- Display QR codes generated.
- Display emails sent successfully.
- Display email failures.

Show a processing summary after each upload.

Allow downloading a processing report in Excel format.

### 7.3 Guest management

Provide a searchable guest list.

Columns:

- Guest Name
- Mobile Number
- Email
- Attendance Confirmation
- Drinking Preference
- QR Generation Status
- Email Status
- Check-in Status
- Check-in Time
- Wristband Status

Allow searching by guest name, mobile number, or email.

Provide filters for drinking preference, email status, and check-in status.

Allow an administrator to manually retry failed emails and manually correct guest details.

## 8. Venue Gate Check-in Application

Create a separate, mobile-first check-in interface optimized for smartphones.

The interface must work through a mobile browser and use the phone's rear camera for scanning.

### 8.1 Scanner interface

The main screen should have:

- Event name
- Camera scanning window
- Scan QR Code instruction
- Manual guest search option

When a QR code is scanned:

1. Extract the guest token.
2. Validate the token against the backend.
3. Retrieve guest information.
4. Display guest details.
5. Allow the gate staff to confirm check-in.

### 8.2 Guest verification screen

Display:

- Guest Name
- Mobile Number
- Email
- Drinking Preference

Make the drinking preference highly visible.

Use distinct visual indicators:

**DRINKING**

Display a prominent green indicator and the instruction:

ISSUE DRINKING BAND

**NON-DRINKING**

Display a prominent blue indicator and the instruction:

ISSUE NON-DRINKING BAND

### 8.3 Check-in operation

Provide a clear action button:

CONFIRM CHECK-IN & BAND ISSUED

On confirmation:

- Mark the guest as checked in.
- Record check-in timestamp.
- Record the drinking preference at check-in.
- Mark the appropriate wristband as issued.
- Record which staff member performed the check-in, if staff authentication is enabled.

### 8.4 Duplicate check-in protection

If an already checked-in QR code is scanned:

Display a prominent warning:

ALREADY CHECKED IN

Show the previous check-in timestamp and wristband issuance status.

Do not allow a second check-in through the normal workflow.

Provide an administrator override for exceptional cases, with an audit log.

### 8.5 Invalid QR codes

If the QR code is invalid, expired, or unknown:

Display:

INVALID QR CODE – GUEST NOT FOUND

Do not allow check-in.

### 8.6 Manual check-in

If a guest does not have their QR code:

Allow gate staff to search using their mobile number or name.

Display matching guest details and allow the same verification and check-in process.

## 9. Database Design

Use SQLite with appropriate indexes and uniqueness constraints.

Suggested tables:

### Guests

- id
- guest_identifier
- name
- mobile
- email
- attendance_confirmed
- drinking_preference
- qr_token
- qr_image_path
- qr_status
- email_status
- email_sent_at
- email_attempts
- email_last_error
- checkin_status
- checkin_at
- wristband_status
- wristband_type
- created_at
- updated_at

### Upload History

- id
- filename
- uploaded_at
- total_records
- new_guests
- skipped_guests
- invalid_records
- emails_sent
- emails_failed
- processing_status

### Check-in Audit

- id
- guest_id
- action
- staff_user
- timestamp
- remarks

### Admin Users

- id
- username
- password_hash
- created_at

Add suitable indexes and foreign keys.

## 10. Security & Reliability

- Protect the admin dashboard with authentication.
- Store passwords as secure hashes.
- Keep SMTP credentials in environment variables.
- Never embed guest personal information directly in QR codes.
- Use cryptographically random QR tokens.
- Validate all incoming QR tokens on the backend.
- Prevent duplicate check-ins using database transactions and uniqueness constraints.
- Protect against simultaneous scans of the same guest.
- Persist SQLite database and QR image files across application restarts and deployments.
- Use HTTPS in production because camera access from mobile browsers generally requires a secure context.
- Maintain an audit trail for check-in and wristband issuance.

## 11. Application Configuration

Keep event details, Excel column mapping, SMTP configuration, and application settings configurable.

Example:

```python
EVENT_CONFIG = {
    "name": "LBG Pune Year End Celebrations 2026",
    "date": "18 December 2026",
    "time": "7:00 PM onwards",
    "venue": "Rio Kitchen And Bar",
    "city": "Pune"
}

EXCEL_COLUMN_MAPPING = {
    "name": "Name",
    "mobile": "Mobile Number",
    "email": "Email",
    "attendance": "Will you be attending?",
    "drinking": "Will you be drinking?"
}
```

No hardcoded event details throughout the application.

## 12. UI/UX Requirements

The application should have a clean, professional, lightweight design.

Admin dashboard:
- Desktop-friendly.
- Light theme.
- Simple data tables and summary cards.
- Straightforward Excel upload workflow.

Gate check-in:
- Mobile-first.
- Large buttons and readable text.
- Minimal navigation.
- High-contrast drinking/non-drinking indicators.
- Fast scanning and verification.
- Avoid unnecessary animations or complex UI elements.

The gate staff should be able to complete a check-in within a few seconds.

## 13. Deployment & Execution

Provide:

- Complete application source code.
- `requirements.txt`.
- `.env.example`.
- Database initialization scripts.
- Configurable event and Excel column mappings.
- README with local setup instructions.
- Deployment instructions.
- Persistent storage configuration for SQLite and QR images.
- Admin account initialization procedure.

The application must support simultaneous admin uploads and gate check-ins without database corruption.

## 14. Acceptance Criteria

The implementation is complete only when all the following work:

1. Admin can upload an Excel file.
2. Configured column names are correctly mapped.
3. Only confirmed attendees are processed.
4. Every eligible guest receives one unique QR code.
5. QR codes are emailed automatically.
6. Uploading the same Excel file again does not resend emails.
7. Uploading an updated Excel file processes only newly eligible registrations and retries previously failed emails.
8. Updated guest information does not result in duplicate QR codes.
9. Admin can view guest and email processing statuses.
10. Gate staff can scan QR codes using a smartphone.
11. Guest details and drinking preference are displayed correctly.
12. Correct wristband type is clearly indicated.
13. Check-in and wristband issuance are recorded.
14. Duplicate check-ins are prevented.
15. Manual guest lookup and check-in work.
16. Dashboard statistics reflect actual database records.
17. Application data persists across restarts and deployments.
18. The application is usable on both desktop and mobile devices.

## 15. Implementation Instructions to Coding Agent

Build the complete application directly against this PRD.

Do not introduce unnecessary features, architectural complexity, or additional infrastructure.

Prioritize correctness of incremental Excel processing, email deduplication, QR token validation, and gate check-in.

Implement proper error handling and database transactions.

Do not use Excel as the application's database. SQLite must be the source of truth for all guest processing and check-in statuses.

Do not mark emails as sent before successful SMTP submission.

Do not regenerate QR codes for previously registered guests.

Deliver a fully functional, deployable application with a clean UI and setup documentation.

**The goal is a simple, reliable event registration and entry management system that the organizing team can operate without technical assistance.**