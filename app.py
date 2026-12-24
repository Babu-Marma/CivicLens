
from flask import (
    Flask, render_template, request, redirect,
    url_for, session, flash
)
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from ai.classifier import classify_complaint, assess_priority

import os
import sqlite3
import uuid
import re
from difflib import SequenceMatcher
from datetime import datetime


app = Flask(__name__)

# Secret Key
app.secret_key = os.environ.get(
    "SECRET_KEY",
    "civiclens-demo-secret-change-before-deployment"
)

UPLOAD_FOLDER = "static/uploads"
DATABASE = "database/civiclens.db"

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs("database", exist_ok=True)

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER


# ==========================================
# DATABASE CONNECTION
# ==========================================

def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


# ==========================================
# LOGIN REQUIRED DECORATORS
# ==========================================

def login_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if "admin_id" not in session:
            return redirect(url_for("admin_login"))

        return function(*args, **kwargs)

    return wrapper


def citizen_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if "citizen_id" not in session:
            return redirect(url_for("citizen_login"))

        return function(*args, **kwargs)

    return wrapper


# ==========================================
# INITIALIZE DATABASE
# ==========================================

def init_db():

    conn = get_db_connection()

    # Complaints Table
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
            duplicate_score REAL DEFAULT 0
        )
    """)

    # Existing Complaint Table Migration
    columns = [
        row["name"]
        for row in conn.execute(
            "PRAGMA table_info(complaints)"
        ).fetchall()
    ]

    if "ai_category" not in columns:
        conn.execute(
            "ALTER TABLE complaints ADD COLUMN ai_category TEXT"
        )

    if "priority" not in columns:
        conn.execute(
            "ALTER TABLE complaints ADD COLUMN priority TEXT"
        )

    if "duplicate_of" not in columns:
        conn.execute(
            "ALTER TABLE complaints ADD COLUMN duplicate_of TEXT"
        )

    if "duplicate_score" not in columns:
        conn.execute(
            "ALTER TABLE complaints ADD COLUMN duplicate_score REAL DEFAULT 0"
        )

    if "citizen_id" not in columns:
        conn.execute(
            "ALTER TABLE complaints ADD COLUMN citizen_id INTEGER"
        )

    # Citizens Table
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

    # Admin Accounts Table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT
        )
    """)

    # Admin Audit Trail Table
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

    # Create Default Admin Only If No Admin Exists
    admin_count = conn.execute(
        "SELECT COUNT(*) FROM admins"
    ).fetchone()[0]

    if admin_count == 0:

        default_username = os.environ.get(
            "ADMIN_USERNAME", "admin"
        )

        default_password = os.environ.get(
            "ADMIN_PASSWORD", "CivicLens@2026"
        )

        password_hash = generate_password_hash(default_password)

        conn.execute("""
            INSERT INTO admins (
                username, password_hash, created_at
            )
            VALUES (?, ?, ?)
        """, (
            default_username,
            password_hash,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ))

    conn.commit()
    conn.close()


# ==========================================
# TEXT NORMALIZATION
# ==========================================

def normalize_text(text):

    text = text.lower().strip()
    text = re.sub(r"\s+", " ", text)

    return text


# ==========================================
# CALCULATE TEXT SIMILARITY
# ==========================================

def calculate_similarity(text1, text2):

    text1 = normalize_text(text1)
    text2 = normalize_text(text2)

    sequence_score = SequenceMatcher(
        None, text1, text2
    ).ratio()

    words1 = set(text1.split())
    words2 = set(text2.split())

    if not words1 or not words2:
        jaccard_score = 0
    else:
        jaccard_score = (
            len(words1 & words2) / len(words1 | words2)
        )

    similarity = (
        sequence_score * 0.65 +
        jaccard_score * 0.35
    )

    return similarity


# ==========================================
# DUPLICATE COMPLAINT DETECTION
# ==========================================

def detect_duplicate(category, ai_category, location, description):

    conn = get_db_connection()

    existing_complaints = conn.execute("""
        SELECT complaint_id, category, ai_category,
               location, description
        FROM complaints
        ORDER BY id DESC
    """).fetchall()

    conn.close()

    best_match = None
    highest_score = 0

    for complaint in existing_complaints:

        text_similarity = calculate_similarity(
            description,
            complaint["description"]
        )

        category_match = (
            ai_category == complaint["ai_category"]
            or category == complaint["category"]
        )

        location_match = (
            normalize_text(location)
            == normalize_text(complaint["location"])
        )

        score = text_similarity * 80

        if category_match:
            score += 10

        if location_match:
            score += 10

        score = min(score, 100)

        if score > highest_score:
            highest_score = score
            best_match = complaint["complaint_id"]

    if highest_score >= 65:
        return best_match, round(highest_score, 2)

    return None, round(highest_score, 2)


# ==========================================
# HOME PAGE
# ==========================================

@app.route("/")
def home():
    return render_template("index.html")


# ==========================================
# CITIZEN REGISTRATION
# ==========================================

@app.route("/citizen/register", methods=["GET", "POST"])
def citizen_register():

    if "citizen_id" in session:
        return redirect(url_for("citizen_dashboard"))

    error = None

    if request.method == "POST":

        full_name = request.form.get(
            "full_name", ""
        ).strip()

        email = request.form.get(
            "email", ""
        ).strip().lower()

        phone = request.form.get(
            "phone", ""
        ).strip()

        password = request.form.get("password", "")
        confirm_password = request.form.get(
            "confirm_password", ""
        )

        if not all([
            full_name, email, phone,
            password, confirm_password
        ]):
            error = "Please fill in all fields."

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

            existing = conn.execute("""
                SELECT id FROM citizens
                WHERE email = ? OR phone = ?
            """, (email, phone)).fetchone()

            if existing:
                error = "Email or phone number already registered."

            else:

                password_hash = generate_password_hash(password)

                try:
                    conn.execute("""
                        INSERT INTO citizens (
                            full_name, email, phone,
                            password_hash, created_at
                        )
                        VALUES (?, ?, ?, ?, ?)
                    """, (
                        full_name,
                        email,
                        phone,
                        password_hash,
                        datetime.now().strftime(
                            "%Y-%m-%d %H:%M:%S"
                        )
                    ))

                    conn.commit()
                    conn.close()

                    flash(
                        "Registration successful. Please login.",
                        "success"
                    )

                    return redirect(url_for("citizen_login"))

                except sqlite3.IntegrityError:
                    error = "Email or phone number already exists."

            conn.close()

    return render_template(
        "citizen_register.html",
        error=error
    )


# ==========================================
# CITIZEN LOGIN
# ==========================================

@app.route("/citizen/login", methods=["GET", "POST"])
def citizen_login():

    if "citizen_id" in session:
        return redirect(url_for("citizen_dashboard"))

    error = None

    if request.method == "POST":

        email = request.form.get(
            "email", ""
        ).strip().lower()

        password = request.form.get("password", "")

        conn = get_db_connection()

        citizen = conn.execute("""
            SELECT * FROM citizens
            WHERE email = ?
        """, (email,)).fetchone()

        conn.close()

        if citizen and check_password_hash(
            citizen["password_hash"], password
        ):

            session.clear()

            session["citizen_id"] = citizen["id"]
            session["citizen_name"] = citizen["full_name"]

            return redirect(url_for("citizen_dashboard"))

        error = "Invalid email or password."

    return render_template(
        "citizen_login.html",
        error=error
    )


# ==========================================
# CITIZEN LOGOUT
# ==========================================

@app.route("/citizen/logout")
@citizen_required
def citizen_logout():

    session.clear()

    flash("You have been logged out.", "success")

    return redirect(url_for("citizen_login"))


# ==========================================
# CITIZEN DASHBOARD
# ==========================================

@app.route("/citizen/dashboard")
@citizen_required
def citizen_dashboard():

    conn = get_db_connection()

    citizen_id = session["citizen_id"]

    total = conn.execute("""
        SELECT COUNT(*) FROM complaints
        WHERE citizen_id = ?
    """, (citizen_id,)).fetchone()[0]

    pending = conn.execute("""
        SELECT COUNT(*) FROM complaints
        WHERE citizen_id = ?
        AND status != 'Resolved'
    """, (citizen_id,)).fetchone()[0]

    resolved = conn.execute("""
        SELECT COUNT(*) FROM complaints
        WHERE citizen_id = ?
        AND status = 'Resolved'
    """, (citizen_id,)).fetchone()[0]

    complaints = conn.execute("""
        SELECT * FROM complaints
        WHERE citizen_id = ?
        ORDER BY id DESC
    """, (citizen_id,)).fetchall()

    conn.close()

    return render_template(
        "citizen_dashboard.html",
        total=total,
        pending=pending,
        resolved=resolved,
        complaints=complaints
    )


# ==========================================
# ADMIN LOGIN
# ==========================================

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():

    if "admin_id" in session:
        return redirect(url_for("admin_dashboard"))

    error = None

    if request.method == "POST":

        username = request.form.get(
            "username", ""
        ).strip()

        password = request.form.get("password", "")

        conn = get_db_connection()

        admin = conn.execute("""
            SELECT * FROM admins
            WHERE username = ?
        """, (username,)).fetchone()

        conn.close()

        if admin and check_password_hash(
            admin["password_hash"], password
        ):

            session.clear()

            session["admin_id"] = admin["id"]
            session["admin_username"] = admin["username"]

            return redirect(url_for("admin_dashboard"))

        error = "Invalid username or password!"

    return render_template(
        "login.html",
        error=error
    )


# ==========================================
# ADMIN LOGOUT
# ==========================================

@app.route("/admin/logout")
@login_required
def admin_logout():

    session.clear()

    return redirect(url_for("admin_login"))


# ==========================================
# SUBMIT COMPLAINT
# ==========================================

@app.route("/submit", methods=["GET", "POST"])
def submit_complaint():

    if request.method == "POST":

        name = request.form.get(
            "name", ""
        ).strip()

        category = request.form.get(
            "category", ""
        ).strip()

        location = request.form.get(
            "location", ""
        ).strip()

        description = request.form.get(
            "description", ""
        ).strip()

        if not all([name, category, location, description]):
            return "Please fill in all required fields!", 400

        # AI Complaint Classification
        ai_category = classify_complaint(description)

        # AI Priority Assessment
        priority = assess_priority(description)

        # Duplicate Detection
        duplicate_of, duplicate_score = detect_duplicate(
            category,
            ai_category,
            location,
            description
        )

        # Evidence Upload
        evidence = request.files.get("evidence")
        filename = None

        if evidence and evidence.filename:

            original_name = secure_filename(evidence.filename)
            extension = os.path.splitext(original_name)[1].lower()

            allowed_extensions = [
                ".jpg", ".jpeg", ".png", ".webp"
            ]

            if extension not in allowed_extensions:
                return "Invalid image format!", 400

            filename = str(uuid.uuid4()) + extension

            evidence.save(
                os.path.join(
                    app.config["UPLOAD_FOLDER"],
                    filename
                )
            )

        # Generate Complaint ID
        complaint_id = "CL-" + uuid.uuid4().hex[:8].upper()

        # Attach complaint to logged-in citizen, if any
        citizen_id = session.get("citizen_id")

        conn = get_db_connection()

        conn.execute("""
            INSERT INTO complaints (
                complaint_id,
                name,
                category,
                ai_category,
                priority,
                location,
                description,
                evidence,
                duplicate_of,
                duplicate_score,
                created_at,
                citizen_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            complaint_id,
            name,
            category,
            ai_category,
            priority,
            location,
            description,
            filename,
            duplicate_of,
            duplicate_score,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            citizen_id
        ))

        conn.commit()
        conn.close()

        result = (
            f"Complaint submitted successfully! "
            f"Your ID: {complaint_id} | "
            f"AI Category: {ai_category} | "
            f"Priority: {priority}"
        )

        if duplicate_of:
            result += (
                f" | Potential Duplicate: {duplicate_of}"
                f" | Similarity: {duplicate_score}%"
            )

        return result

    return render_template("submit_complaint.html")


# ==========================================
# MY COMPLAINTS
# ==========================================

@app.route("/citizen/my-complaints")
@citizen_required
def my_complaints():

    conn = get_db_connection()

    complaints = conn.execute("""
        SELECT * FROM complaints
        WHERE citizen_id = ?
        ORDER BY id DESC
    """, (session["citizen_id"],)).fetchall()

    conn.close()

    return render_template(
        "my_complaints.html",
        complaints=complaints
    )


# ==========================================
# ADMIN DASHBOARD WITH ANALYTICS
# ==========================================

@app.route("/admin")
@login_required
def admin_dashboard():

    conn = get_db_connection()

    # Basic Statistics
    total = conn.execute(
        "SELECT COUNT(*) FROM complaints"
    ).fetchone()[0]

    pending = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE status != 'Resolved'"
    ).fetchone()[0]

    resolved = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE status = 'Resolved'"
    ).fetchone()[0]

    # Category-wise Analytics
    category_stats = conn.execute("""
        SELECT
            COALESCE(ai_category, 'Unknown') AS category,
            COUNT(*) AS count
        FROM complaints
        GROUP BY ai_category
        ORDER BY count DESC
    """).fetchall()

    # Priority-wise Analytics
    priority_stats = conn.execute("""
        SELECT
            COALESCE(priority, 'Unknown') AS priority,
            COUNT(*) AS count
        FROM complaints
        GROUP BY priority
        ORDER BY count DESC
    """).fetchall()

    # Location-wise Analytics
    location_stats = conn.execute("""
        SELECT
            location,
            COUNT(*) AS count
        FROM complaints
        GROUP BY location
        ORDER BY count DESC
        LIMIT 7
    """).fetchall()

    # Recent Complaints
    complaints = conn.execute(
        "SELECT * FROM complaints ORDER BY id DESC"
    ).fetchall()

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


# ==========================================
# UPDATE COMPLAINT STATUS + AUDIT LOG
# ==========================================

@app.route(
    "/update_status/<int:complaint_id>",
    methods=["POST"]
)
@login_required
def update_status(complaint_id):

    new_status = request.form.get("status")

    allowed_statuses = [
        "Submitted",
        "In Progress",
        "Resolved"
    ]

    if new_status not in allowed_statuses:
        return "Invalid status!", 400

    conn = get_db_connection()

    # Find Existing Complaint
    complaint = conn.execute("""
        SELECT complaint_id, status
        FROM complaints
        WHERE id = ?
    """, (complaint_id,)).fetchone()

    if complaint is None:
        conn.close()
        return "Complaint not found!", 404

    old_status = complaint["status"]

    # Update Complaint Status
    conn.execute("""
        UPDATE complaints
        SET status = ?
        WHERE id = ?
    """, (new_status, complaint_id))

    # Record Status Change in Audit Trail
    if old_status != new_status:

        conn.execute("""
            INSERT INTO audit_logs (
                complaint_id,
                admin_id,
                admin_username,
                old_status,
                new_status,
                changed_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            complaint["complaint_id"],
            session.get("admin_id"),
            session.get("admin_username"),
            old_status,
            new_status,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ))

    conn.commit()
    conn.close()

    flash(
        "Complaint status updated successfully.",
        "success"
    )

    return redirect(url_for("admin_dashboard"))


# ==========================================
# ADMIN AUDIT TRAIL
# ==========================================

@app.route("/admin/audit-logs")
@login_required
def audit_logs():

    conn = get_db_connection()

    logs = conn.execute("""
        SELECT *
        FROM audit_logs
        ORDER BY id DESC
    """).fetchall()

    conn.close()

    return render_template(
        "audit_logs.html",
        logs=logs
    )


# ==========================================
# TRACK COMPLAINT
# ==========================================

@app.route("/track", methods=["GET", "POST"])
def track_complaint():

    complaint = None
    message = None

    if request.method == "POST":

        complaint_id = request.form.get(
            "complaint_id", ""
        ).strip().upper()

        conn = get_db_connection()

        complaint = conn.execute("""
            SELECT * FROM complaints
            WHERE complaint_id = ?
        """, (complaint_id,)).fetchone()

        conn.close()

        if complaint is None:
            message = (
                "No complaint found. "
                "Please check your Complaint ID."
            )

    return render_template(
        "track_complaint.html",
        complaint=complaint,
        message=message
    )


# ==========================================
# RUN APPLICATION
# ==========================================

if __name__ == "__main__":

    init_db()

    app.run(debug=True)
