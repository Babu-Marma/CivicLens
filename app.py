from flask import (
    Flask, render_template, request, redirect,
    url_for, session, flash, abort
)
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from ai.classifier import classify_complaint, assess_priority

import os
import sqlite3
import uuid
import re
import logging
from difflib import SequenceMatcher
from datetime import datetime
from features import init_features, translate


# =========================================================
# APPLICATION & SECURITY CONFIGURATION
# =========================================================

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
DATABASE = os.path.join(BASE_DIR, "database", "civiclens.db")

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(os.path.dirname(DATABASE), exist_ok=True)

app = Flask(__name__)

# Set SECRET_KEY in the terminal/environment before deployment.
# The fallback is only for local demonstration.
app.secret_key = os.environ.get(
    "SECRET_KEY",
    "LOCAL-DEMO-ONLY-change-this-before-deployment"
)

app.config.update(
    UPLOAD_FOLDER=UPLOAD_FOLDER,
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,  # Maximum request size: 5 MB
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Enable this only when the site is served over HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1"
)

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_CATEGORIES = {
    "Water Supply", "Electricity", "Road & Transport",
    "Sanitation", "Public Safety", "Healthcare", "General"
}
ALLOWED_STATUSES = {"Submitted", "In Progress", "Resolved"}

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("civiclens")


def current_timestamp():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_db_connection():
    conn = sqlite3.connect(DATABASE, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# =========================================================
# AUTHORIZATION DECORATORS
# =========================================================

def login_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if "admin_id" not in session:
            flash("Please login as administrator.", "warning")
            return redirect(url_for("admin_login"))
        return function(*args, **kwargs)
    return wrapper


def citizen_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if "citizen_id" not in session:
            flash("Please login to continue.", "warning")
            return redirect(url_for("citizen_login"))
        return function(*args, **kwargs)
    return wrapper


# =========================================================
# DATABASE INITIALIZATION & SAFE MIGRATIONS
# =========================================================

def init_db():
    conn = get_db_connection()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS complaints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                complaint_id TEXT UNIQUE,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                location TEXT NOT NULL,
                description TEXT NOT NULL,
                evidence TEXT,
                status TEXT DEFAULT 'Submitted',
                created_at TEXT,
                ai_category TEXT,
                priority TEXT,
                duplicate_of TEXT,
                duplicate_score REAL DEFAULT 0,
                citizen_id INTEGER
            )
        """)

        complaint_columns = {
            row["name"] for row in
            conn.execute("PRAGMA table_info(complaints)").fetchall()
        }

        migrations = {
            "ai_category": "ALTER TABLE complaints ADD COLUMN ai_category TEXT",
            "priority": "ALTER TABLE complaints ADD COLUMN priority TEXT",
            "duplicate_of": "ALTER TABLE complaints ADD COLUMN duplicate_of TEXT",
            "duplicate_score": "ALTER TABLE complaints ADD COLUMN duplicate_score REAL DEFAULT 0",
            "citizen_id": "ALTER TABLE complaints ADD COLUMN citizen_id INTEGER"
        }

        for column, sql in migrations.items():
            if column not in complaint_columns:
                conn.execute(sql)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS citizens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                phone TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS admins (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                complaint_id TEXT NOT NULL,
                admin_id INTEGER,
                admin_username TEXT,
                old_status TEXT,
                new_status TEXT,
                changed_at TEXT
            )
        """)

        admin_count = conn.execute(
            "SELECT COUNT(*) FROM admins"
        ).fetchone()[0]

        if admin_count == 0:
            default_username = os.environ.get("ADMIN_USERNAME", "admin")
            default_password = os.environ.get("ADMIN_PASSWORD", "CivicLens@2026")

            conn.execute("""
                INSERT INTO admins (username, password_hash, created_at)
                VALUES (?, ?, ?)
            """, (
                default_username,
                generate_password_hash(default_password),
                current_timestamp()
            ))
            logger.warning(
                "Created default demo admin. Change its password before deployment."
            )

        conn.commit()
    except Exception:
        conn.rollback()
        logger.exception("Database initialization failed")
        raise
    finally:
        conn.close()


# =========================================================
# TEXT PROCESSING & DUPLICATE DETECTION
# =========================================================

def normalize_text(text):
    text = (text or "").lower().strip()
    return re.sub(r"\s+", " ", text)


def calculate_similarity(text1, text2):
    text1 = translate(text1)
    text2 = translate(text2)

    text1 = normalize_text(text1)
    text2 = normalize_text(text2)

    if not text1 or not text2:
        return 0.0

    sequence_score = SequenceMatcher(None, text1, text2).ratio()
    words1 = set(text1.split())
    words2 = set(text2.split())

    union = words1 | words2
    jaccard_score = len(words1 & words2) / len(union) if union else 0.0

    return sequence_score * 0.65 + jaccard_score * 0.35


def detect_duplicate(category, ai_category, location, description):
    conn = get_db_connection()
    try:
        existing = conn.execute("""
            SELECT complaint_id, category, ai_category, location, description
            FROM complaints
            ORDER BY id DESC
            LIMIT 500
        """).fetchall()
    finally:
        conn.close()

    best_match = None
    highest_score = 0.0

    for complaint in existing:
        text_score = calculate_similarity(
            description, complaint["description"]
        )

        category_match = (
            ai_category == complaint["ai_category"]
            or category == complaint["category"]
        )
        location_match = (
            normalize_text(location) ==
            normalize_text(complaint["location"])
        )

        score = text_score * 80
        if category_match:
            score += 10
        if location_match:
            score += 10
        score = min(score, 100)

        if score > highest_score:
            highest_score = score
            best_match = complaint["complaint_id"]

    if best_match and highest_score >= 65:
        return best_match, round(highest_score, 2)

    return None, round(highest_score, 2)


# =========================================================
# UPLOAD VALIDATION
# =========================================================

def has_valid_image_signature(file_storage, extension):
    """Check basic file signatures; extension alone is not trusted."""
    header = file_storage.stream.read(12)
    file_storage.stream.seek(0)

    if extension in {".jpg", ".jpeg"}:
        return header.startswith(b"\xff\xd8\xff")
    if extension == ".png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    if extension == ".webp":
        return (
            len(header) >= 12
            and header[:4] == b"RIFF"
            and header[8:12] == b"WEBP"
        )
    return False


def save_evidence(file_storage):
    if not file_storage or not file_storage.filename:
        return None

    safe_name = secure_filename(file_storage.filename)
    extension = os.path.splitext(safe_name)[1].lower()

    if extension not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValueError("Only JPG, JPEG, PNG and WEBP images are allowed.")

    if not has_valid_image_signature(file_storage, extension):
        raise ValueError("The uploaded file does not appear to be a valid image.")

    filename = f"{uuid.uuid4().hex}{extension}"
    destination = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    file_storage.save(destination)
    return filename


# =========================================================
# HOME
# =========================================================

@app.route("/")
def home():
    return render_template("index.html")


# =========================================================
# CITIZEN REGISTRATION
# =========================================================

@app.route("/citizen/register", methods=["GET", "POST"])
def citizen_register():
    if "citizen_id" in session:
        return redirect(url_for("citizen_dashboard"))

    error = None

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not all([full_name, email, phone, password, confirm_password]):
            error = "Please fill in all fields."
        elif len(full_name) > 100 or len(phone) > 20:
            error = "Please check the name or phone number length."
        elif not re.match(
            r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$",
            email
        ):
            error = "Please enter a valid email address."
        elif len(password) < 8:
            error = "Password must contain at least 8 characters."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            conn = get_db_connection()
            try:
                existing = conn.execute("""
                    SELECT id FROM citizens
                    WHERE email = ? OR phone = ?
                """, (email, phone)).fetchone()

                if existing:
                    error = "Email or phone number already registered."
                else:
                    conn.execute("""
                        INSERT INTO citizens
                        (full_name, email, phone, password_hash, created_at)
                        VALUES (?, ?, ?, ?, ?)
                    """, (
                        full_name, email, phone,
                        generate_password_hash(password),
                        current_timestamp()
                    ))
                    conn.commit()
                    flash("Registration successful. Please login.", "success")
                    return redirect(url_for("citizen_login"))
            except sqlite3.IntegrityError:
                conn.rollback()
                error = "Email or phone number already exists."
            finally:
                conn.close()

    return render_template("citizen_register.html", error=error)


# =========================================================
# CITIZEN LOGIN / LOGOUT
# =========================================================

@app.route("/citizen/login", methods=["GET", "POST"])
def citizen_login():
    if "citizen_id" in session:
        return redirect(url_for("citizen_dashboard"))

    error = None
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        conn = get_db_connection()
        try:
            citizen = conn.execute(
                "SELECT * FROM citizens WHERE email = ?", (email,)
            ).fetchone()
        finally:
            conn.close()

        if citizen and check_password_hash(citizen["password_hash"], password):
            session.clear()
            session["citizen_id"] = citizen["id"]
            session["citizen_name"] = citizen["full_name"]
            return redirect(url_for("citizen_dashboard"))

        error = "Invalid email or password."

    return render_template("citizen_login.html", error=error)


@app.route("/citizen/logout")
@citizen_required
def citizen_logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("citizen_login"))


# =========================================================
# CITIZEN DASHBOARD & COMPLAINT HISTORY
# =========================================================

@app.route("/citizen/dashboard")
@citizen_required
def citizen_dashboard():
    citizen_id = session["citizen_id"]
    conn = get_db_connection()
    try:
        total = conn.execute(
            "SELECT COUNT(*) FROM complaints WHERE citizen_id = ?",
            (citizen_id,)
        ).fetchone()[0]

        pending = conn.execute("""
            SELECT COUNT(*) FROM complaints
            WHERE citizen_id = ? AND status != 'Resolved'
        """, (citizen_id,)).fetchone()[0]

        resolved = conn.execute("""
            SELECT COUNT(*) FROM complaints
            WHERE citizen_id = ? AND status = 'Resolved'
        """, (citizen_id,)).fetchone()[0]

        complaints = conn.execute("""
            SELECT id, complaint_id, category, ai_category, priority,
                   location, status, created_at, duplicate_of, duplicate_score
            FROM complaints
            WHERE citizen_id = ?
            ORDER BY id DESC
            LIMIT 10
        """, (citizen_id,)).fetchall()
    finally:
        conn.close()

    return render_template(
        "citizen_dashboard.html",
        citizen_name=session.get("citizen_name", "Citizen"),
        total=total,
        pending=pending,
        resolved=resolved,
        complaints=complaints
    )


@app.route("/citizen/my-complaints")
@citizen_required
def my_complaints():
    conn = get_db_connection()
    try:
        complaints = conn.execute("""
            SELECT id, complaint_id, category, ai_category, priority,
                   location, status, created_at, duplicate_of, duplicate_score
            FROM complaints
            WHERE citizen_id = ?
            ORDER BY id DESC
        """, (session["citizen_id"],)).fetchall()
    finally:
        conn.close()

    return render_template("my_complaints.html", complaints=complaints)


# =========================================================
# ADMIN LOGIN / LOGOUT
# =========================================================

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if "admin_id" in session:
        return redirect(url_for("admin_dashboard"))

    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        conn = get_db_connection()
        try:
            admin = conn.execute(
                "SELECT * FROM admins WHERE username = ?", (username,)
            ).fetchone()
        finally:
            conn.close()

        if admin and check_password_hash(admin["password_hash"], password):
            session.clear()
            session["admin_id"] = admin["id"]
            session["admin_username"] = admin["username"]
            return redirect(url_for("admin_dashboard"))

        error = "Invalid username or password!"

    return render_template("login.html", error=error)


@app.route("/admin/logout")
@login_required
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


# =========================================================
# COMPLAINT SUBMISSION
# =========================================================

@app.route("/submit", methods=["GET", "POST"])
def submit_complaint():
    if request.method == "GET":
        return render_template("submit_complaint.html")

    name = request.form.get("name", "").strip()
    category = request.form.get("category", "").strip()
    location = request.form.get("location", "").strip()
    description = request.form.get("description", "").strip()

    if not all([name, category, location, description]):
        return "Please fill in all required fields.", 400

    if (
        len(name) > 100 or len(category) > 50
        or len(location) > 150 or len(description) > 5000
    ):
        return "One or more fields exceed the allowed length.", 400

    if category not in ALLOWED_CATEGORIES:
        return "Invalid complaint category.", 400

    try:
        evidence = save_evidence(request.files.get("evidence"))
    except ValueError as exc:
        return str(exc), 400

    ai_category = classify_complaint(description)
    priority = assess_priority(description)

    duplicate_of, duplicate_score = detect_duplicate(
        category, ai_category, location, description
    )

    complaint_id = "CL-" + uuid.uuid4().hex[:8].upper()
    conn = get_db_connection()
    try:
        conn.execute("""
            INSERT INTO complaints (
                complaint_id, name, category, ai_category, priority,
                location, description, evidence, duplicate_of,
                duplicate_score, created_at, citizen_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            complaint_id, name, category, ai_category, priority,
            location, description, evidence, duplicate_of,
            duplicate_score, current_timestamp(), session.get("citizen_id")
        ))
        conn.commit()
    except Exception:
        conn.rollback()
        if evidence:
            try:
                os.remove(os.path.join(app.config["UPLOAD_FOLDER"], evidence))
            except OSError:
                pass
        logger.exception("Complaint submission failed")
        return "Unable to submit complaint right now. Please try again.", 500
    finally:
        conn.close()

    return render_template(
        "submit_success.html",
        complaint_id=complaint_id,
        category=ai_category or category,
        priority=priority or "Medium",
        duplicate_of=duplicate_of,
        duplicate_score=duplicate_score
    )


# =========================================================
# ADMIN DASHBOARD & ANALYTICS
# =========================================================

@app.route("/admin")
@login_required
def admin_dashboard():
    conn = get_db_connection()
    try:
        total = conn.execute(
            "SELECT COUNT(*) FROM complaints"
        ).fetchone()[0]

        pending = conn.execute("""
            SELECT COUNT(*) FROM complaints WHERE status != 'Resolved'
        """).fetchone()[0]

        resolved = conn.execute("""
            SELECT COUNT(*) FROM complaints WHERE status = 'Resolved'
        """).fetchone()[0]

        category_stats = conn.execute("""
            SELECT COALESCE(ai_category, 'Unknown') AS category,
                   COUNT(*) AS count
            FROM complaints
            GROUP BY ai_category
            ORDER BY count DESC
        """).fetchall()

        priority_stats = conn.execute("""
            SELECT COALESCE(priority, 'Unknown') AS priority,
                   COUNT(*) AS count
            FROM complaints
            GROUP BY priority
            ORDER BY count DESC
        """).fetchall()

        location_stats = conn.execute("""
         SELECT location, COUNT(*) AS count
         FROM complaints
         GROUP BY location
         ORDER BY count DESC
        """).fetchall()

        complaints = conn.execute("""
            SELECT * FROM complaints ORDER BY id DESC
        """).fetchall()
    finally:
        conn.close()

    return render_template(
        "admin_dashboard.html",
        total=total,
        pending=pending,
        resolved=resolved,
        complaints=complaints,
        category_stats=category_stats,
        priority_stats=priority_stats,
        location_stats=location_stats
    )


# =========================================================
# UPDATE STATUS & WRITE AUDIT LOG
# =========================================================

@app.route("/update_status/<int:complaint_id>", methods=["POST"])
@login_required
def update_status(complaint_id):
    new_status = request.form.get("status", "").strip()
    if new_status not in ALLOWED_STATUSES:
        return "Invalid status.", 400

    conn = get_db_connection()
    try:
        complaint = conn.execute("""
            SELECT complaint_id, status
            FROM complaints WHERE id = ?
        """, (complaint_id,)).fetchone()

        if complaint is None:
            return "Complaint not found.", 404

        old_status = complaint["status"]

        if old_status != new_status:
            conn.execute("""
                UPDATE complaints SET status = ? WHERE id = ?
            """, (new_status, complaint_id))

            conn.execute("""
                INSERT INTO audit_logs (
                    complaint_id, admin_id, admin_username,
                    old_status, new_status, changed_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                complaint["complaint_id"],
                session.get("admin_id"),
                session.get("admin_username"),
                old_status,
                new_status,
                current_timestamp()
            ))

        conn.commit()
    except Exception:
        conn.rollback()
        logger.exception("Status update failed")
        return "Unable to update complaint status.", 500
    finally:
        conn.close()

    flash("Complaint status updated successfully.", "success")
    return redirect(url_for("admin_dashboard"))


# =========================================================
# ADMIN AUDIT LOGS
# =========================================================

@app.route("/admin/audit-logs")
@login_required
def audit_logs():
    conn = get_db_connection()
    try:
        logs = conn.execute("""
            SELECT * FROM audit_logs ORDER BY id DESC LIMIT 500
        """).fetchall()
    finally:
        conn.close()

    return render_template("audit_logs.html", logs=logs)


# =========================================================
# PUBLIC COMPLAINT TRACKING (PRIVACY-BY-DESIGN)
# =========================================================

@app.route("/track", methods=["GET", "POST"])
def track_complaint():
    complaint = None
    message = None
    can_view_details = False

    if request.method == "POST":
        complaint_id = request.form.get(
            "complaint_id", ""
        ).strip().upper()

        if not re.fullmatch(r"CL-[A-F0-9]{8}", complaint_id):
            message = "Please enter a valid Complaint ID."
        else:
            conn = get_db_connection()
            try:
                complaint = conn.execute("""
                    SELECT complaint_id, name, category, ai_category,
                           location, description, evidence,
                           priority, status, created_at, citizen_id
                    FROM complaints
                    WHERE complaint_id = ?
                """, (complaint_id,)).fetchone()
            finally:
                conn.close()

            if complaint is None:
                message = (
                    "No complaint found. Please check your Complaint ID."
                )
            else:
                is_admin = "admin_id" in session
                is_owner = (
                    complaint["citizen_id"] is not None
                    and session.get("citizen_id") == complaint["citizen_id"]
                )
                can_view_details = is_admin or is_owner

    return render_template(
        "track_complaint.html",
        complaint=complaint,
        message=message,
        can_view_details=can_view_details
    )


# =========================================================
# ERROR HANDLERS
# =========================================================

@app.errorhandler(413)
def request_too_large(_error):
    return "Upload too large. Maximum allowed request size is 5 MB.", 413


@app.errorhandler(404)
def page_not_found(_error):
    return "Page not found.", 404


# =========================================================
# RUN APPLICATION
# =========================================================

if __name__ == "__main__":
    init_db()
    init_features(app, get_db_connection, login_required)
    app.run(
        debug=os.environ.get("FLASK_DEBUG", "0") == "1"
    )