from datetime import datetime, timedelta
from difflib import SequenceMatcher
from functools import wraps
import logging
import os
import re
import sqlite3
import uuid

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from ai.classifier import assess_priority, classify_complaint, detect_emergency
from features import init_features, translate

# APPLICATION & SECURITY CONFIGURATION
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
    "LOCAL-DEMO-ONLY-change-this-before-deployment",
)
app.config.update(
    UPLOAD_FOLDER=UPLOAD_FOLDER,
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
)

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_CATEGORIES = {
    "Water Supply",
    "Electricity",
    "Road & Transport",
    "Sanitation",
    "Public Safety",
    "Healthcare",
    "General",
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


# AUTHORIZATION DECORATORS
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


def officer_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if "officer_id" not in session:
            flash("Please login as an assigned officer.", "warning")
            return redirect(url_for("officer_login"))
        return function(*args, **kwargs)
    return wrapper


# DATABASE INITIALIZATION & SAFE MIGRATIONS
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
                citizen_id INTEGER,
                is_emergency INTEGER DEFAULT 0,
                deadline_at TEXT,
                escalation_required INTEGER DEFAULT 0,
                escalated_at TEXT,
                escalated_to TEXT,
                common_issue_id INTEGER
            )
        """)

        complaint_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(complaints)").fetchall()
        }
        migrations = {
            "ai_category": "ALTER TABLE complaints ADD COLUMN ai_category TEXT",
            "priority": "ALTER TABLE complaints ADD COLUMN priority TEXT",
            "duplicate_of": "ALTER TABLE complaints ADD COLUMN duplicate_of TEXT",
            "duplicate_score": "ALTER TABLE complaints ADD COLUMN duplicate_score REAL DEFAULT 0",
            "citizen_id": "ALTER TABLE complaints ADD COLUMN citizen_id INTEGER",
            "is_emergency": "ALTER TABLE complaints ADD COLUMN is_emergency INTEGER DEFAULT 0",
            "deadline_at": "ALTER TABLE complaints ADD COLUMN deadline_at TEXT",
            "escalation_required": "ALTER TABLE complaints ADD COLUMN escalation_required INTEGER DEFAULT 0",
            "escalated_at": "ALTER TABLE complaints ADD COLUMN escalated_at TEXT",
            "escalated_to": "ALTER TABLE complaints ADD COLUMN escalated_to TEXT",
            "common_issue_id": "ALTER TABLE complaints ADD COLUMN common_issue_id INTEGER",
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
        conn.execute("""
            CREATE TABLE IF NOT EXISTS common_issues (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                category TEXT,
                location TEXT,
                description TEXT,
                status TEXT DEFAULT 'Under Review',
                confirmed INTEGER DEFAULT 0,
                member_count INTEGER DEFAULT 0,
                created_at TEXT,
                updated_at TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS complaint_group_members (
                complaint_id TEXT NOT NULL,
                common_issue_id INTEGER NOT NULL,
                added_at TEXT,
                PRIMARY KEY (complaint_id, common_issue_id),
                FOREIGN KEY (common_issue_id) REFERENCES common_issues(id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS complaint_actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                complaint_id TEXT NOT NULL,
                action_type TEXT NOT NULL,
                details TEXT,
                actor_id INTEGER,
                actor_name TEXT,
                created_at TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS deadline_rules (
                priority TEXT PRIMARY KEY,
                deadline_hours INTEGER NOT NULL,
                escalation_hours INTEGER NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS officers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                full_name TEXT NOT NULL,
                department TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                active INTEGER DEFAULT 1,
                created_at TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS complaint_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                complaint_id TEXT UNIQUE NOT NULL,
                officer_id INTEGER NOT NULL,
                officer_name TEXT NOT NULL,
                department TEXT NOT NULL,
                task_description TEXT NOT NULL,
                task_deadline TEXT NOT NULL,
                status TEXT DEFAULT 'Assigned',
                assigned_at TEXT,
                updated_at TEXT,
                completed_at TEXT,
                FOREIGN KEY (officer_id) REFERENCES officers(id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS task_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                complaint_id TEXT NOT NULL,
                task_id INTEGER,
                action_type TEXT NOT NULL,
                details TEXT,
                actor_id INTEGER,
                actor_name TEXT,
                created_at TEXT
            )
        """)
        conn.execute("""
            INSERT OR IGNORE INTO deadline_rules
            (priority, deadline_hours, escalation_hours)
            VALUES
            ('High', 24, 48),
            ('Medium', 72, 168),
            ('Low', 168, 336)
        """)

        admin_count = conn.execute("SELECT COUNT(*) FROM admins").fetchone()[0]
        if admin_count == 0:
            default_username = os.environ.get("ADMIN_USERNAME", "admin")
            default_password = os.environ.get("ADMIN_PASSWORD", "CivicLens@2026")
            conn.execute(
                """
                INSERT INTO admins (username, password_hash, created_at)
                VALUES (?, ?, ?)
                """,
                (
                    default_username,
                    generate_password_hash(default_password),
                    current_timestamp(),
                ),
            )
            logger.warning("Created default demo admin. Change its password before deployment.")

        demo_password = os.environ.get("DEMO_OFFICER_PASSWORD", "Officer@2026")
        demo_officers = [
            ("officer1", "Demo Roads Officer", "Road & Transport"),
            ("officer2", "Demo Utilities Officer", "Water Supply"),
        ]
        for username, full_name, department in demo_officers:
            existing = conn.execute(
                "SELECT id FROM officers WHERE username = ?",
                (username,),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO officers
                    (username, full_name, department, password_hash, active, created_at)
                    VALUES (?, ?, ?, ?, 1, ?)
                    """,
                    (
                        username,
                        full_name,
                        department,
                        generate_password_hash(demo_password),
                        current_timestamp(),
                    ),
                )
                logger.warning("Created demo officer account: %s", username)

        conn.commit()
    except Exception:
        conn.rollback()
        logger.exception("Database initialization failed")
        raise
    finally:
        conn.close()


init_db()


def log_complaint_action(complaint_id, action_type, details="", conn=None):
    own_connection = conn is None
    if own_connection:
        conn = get_db_connection()
    try:
        conn.execute(
            """
            INSERT INTO complaint_actions
            (complaint_id, action_type, details, actor_id, actor_name, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                complaint_id,
                action_type,
                details,
                session.get("admin_id"),
                session.get("admin_username"),
                current_timestamp(),
            ),
        )
        if own_connection:
            conn.commit()
    finally:
        if own_connection:
            conn.close()


def get_deadline_rule(priority):
    conn = get_db_connection()
    try:
        rule = conn.execute(
            "SELECT * FROM deadline_rules WHERE priority = ?",
            (priority,),
        ).fetchone()
        if rule is None:
            rule = conn.execute(
                "SELECT * FROM deadline_rules WHERE priority = 'Medium'"
            ).fetchone()
        return dict(rule) if rule else {"deadline_hours": 72, "escalation_hours": 168}
    finally:
        conn.close()


def calculate_deadline(priority, created_at=None):
    rule = get_deadline_rule(priority)
    start = (
        datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S")
        if created_at
        else datetime.now()
    )
    return (start + timedelta(hours=rule["deadline_hours"])).strftime("%Y-%m-%d %H:%M:%S")


def is_long_pending(complaint):
    if complaint["status"] not in ("Submitted", "In Progress"):
        return False
    deadline = complaint["deadline_at"]
    if deadline:
        try:
            return datetime.now() >= datetime.strptime(deadline, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return False
    created_at = complaint["created_at"]
    if not created_at:
        return False
    try:
        created = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return False
    rule = get_deadline_rule(complaint["priority"] or "Medium")
    return datetime.now() >= created + timedelta(hours=rule["deadline_hours"])


def update_accountability(complaints, conn):
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    task_rows = conn.execute("""
        SELECT c.*,
               c.status AS complaint_status,
               ct.id AS task_id,
               ct.task_deadline AS task_deadline,
               ct.status AS task_status
        FROM complaint_tasks ct
        JOIN complaints c ON c.complaint_id = ct.complaint_id
        WHERE ct.status != 'Completed'
    """).fetchall()

    for task in task_rows:
        raw_deadline = task["task_deadline"]
        if not raw_deadline:
            continue

        task_deadline = None
        for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
            try:
                task_deadline = datetime.strptime(str(raw_deadline).strip(), fmt)
                break
            except (TypeError, ValueError):
                continue
        if task_deadline is None:
            continue

        if now >= task_deadline:
            existing = conn.execute(
                """
                SELECT id FROM complaint_actions
                WHERE complaint_id = ? AND action_type = 'Task Deadline Warning'
                AND substr(created_at, 1, 10) = ?
                """,
                (task["complaint_id"], today),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO complaint_actions
                    (complaint_id, action_type, details, actor_id, actor_name, created_at)
                    VALUES (?, 'Task Deadline Warning', ?, NULL, 'System', ?)
                    """,
                    (
                        task["complaint_id"],
                        f"Assigned task deadline exceeded: {raw_deadline}",
                        current_timestamp(),
                    ),
                )
                conn.execute(
                    "UPDATE complaints SET escalation_required = 1 WHERE complaint_id = ?",
                    (task["complaint_id"],),
                )
                conn.execute(
                    """
                    INSERT INTO task_history
                    (complaint_id, task_id, action_type, details, actor_id, actor_name, created_at)
                    VALUES (?, ?, 'Deadline Warning', ?, NULL, 'System', ?)
                    """,
                    (
                        task["complaint_id"],
                        task["task_id"],
                        "Task deadline exceeded",
                        current_timestamp(),
                    ),
                )

    for complaint in complaints:
        if complaint["status"] in ("Submitted", "In Progress"):
            if is_long_pending(complaint):
                existing_reminder = conn.execute(
                    """
                    SELECT id FROM complaint_actions
                    WHERE complaint_id = ? AND action_type = 'Reminder'
                    AND substr(created_at, 1, 10) = ?
                    """,
                    (complaint["complaint_id"], today),
                ).fetchone()
                if existing_reminder is None:
                    conn.execute(
                        """
                        INSERT INTO complaint_actions
                        (complaint_id, action_type, details, actor_id, actor_name, created_at)
                        VALUES (?, 'Reminder', ?, NULL, 'System', ?)
                        """,
                        (
                            complaint["complaint_id"],
                            "Response deadline exceeded",
                            current_timestamp(),
                        ),
                    )

            rule = get_deadline_rule(complaint["priority"] or "Medium")
            escalation_started = complaint["created_at"]
            try:
                start = datetime.strptime(escalation_started, "%Y-%m-%d %H:%M:%S")
            except (TypeError, ValueError):
                continue
            if now >= start + timedelta(hours=rule["escalation_hours"]):
                if not complaint["escalation_required"]:
                    conn.execute(
                        "UPDATE complaints SET escalation_required = 1 WHERE id = ?",
                        (complaint["id"],),
                    )
                    conn.execute(
                        """
                        INSERT INTO complaint_actions
                        (complaint_id, action_type, details, actor_id, actor_name, created_at)
                        VALUES (?, 'Escalation Required', ?, NULL, 'System', ?)
                        """,
                        (
                            complaint["complaint_id"],
                            "Escalation threshold exceeded",
                            current_timestamp(),
                        ),
                    )


def find_or_create_common_issue(category, ai_category, location, description, complaint_id):
    conn = get_db_connection()
    try:
        candidates = conn.execute(
            """
            SELECT id, complaint_id, category, ai_category, location,
                   description, common_issue_id
            FROM complaints
            WHERE complaint_id != ?
            ORDER BY id DESC
            LIMIT 500
            """,
            (complaint_id,),
        ).fetchall()

        best_issue_id = None
        best_score = 0.0
        best_candidate = None

        for candidate in candidates:
            category_match = (
                ai_category == candidate["ai_category"]
                or category == candidate["category"]
            )
            location_match = normalize_text(location) == normalize_text(candidate["location"])
            text_score = calculate_similarity(description, candidate["description"])
            if category_match and location_match:
                score = text_score * 100
                if score > best_score:
                    best_score = score
                    best_candidate = candidate
                    if candidate["common_issue_id"]:
                        best_issue_id = candidate["common_issue_id"]

        if best_issue_id and best_score >= 75:
            issue = conn.execute(
                "SELECT id FROM common_issues WHERE id = ?",
                (best_issue_id,),
            ).fetchone()
            if issue:
                conn.execute(
                    "UPDATE complaints SET common_issue_id = ? WHERE complaint_id = ?",
                    (best_issue_id, complaint_id),
                )
                conn.execute(
                    """
                    INSERT OR IGNORE INTO complaint_group_members
                    (complaint_id, common_issue_id, added_at)
                    VALUES (?, ?, ?)
                    """,
                    (complaint_id, best_issue_id, current_timestamp()),
                )
                conn.execute(
                    """
                    UPDATE common_issues
                    SET member_count = (
                        SELECT COUNT(*) FROM complaint_group_members
                        WHERE common_issue_id = ?
                    ), updated_at = ?
                    WHERE id = ?
                    """,
                    (best_issue_id, current_timestamp(), best_issue_id),
                )
                conn.commit()
                return best_issue_id

        if best_score >= 85:
            cursor = conn.execute(
                """
                INSERT INTO common_issues
                (title, category, location, description, status,
                 confirmed, member_count, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'Under Review', 0, 1, ?, ?)
                """,
                (
                    f"{ai_category or category} issue at {location}",
                    ai_category or category,
                    location,
                    description,
                    current_timestamp(),
                    current_timestamp(),
                ),
            )
            issue_id = cursor.lastrowid
            conn.execute(
                "UPDATE complaints SET common_issue_id = ? WHERE complaint_id = ?",
                (issue_id, complaint_id),
            )
            if best_candidate:
                conn.execute(
                    "UPDATE complaints SET common_issue_id = ? WHERE complaint_id = ?",
                    (issue_id, best_candidate["complaint_id"]),
                )
            conn.execute(
                """
                INSERT OR IGNORE INTO complaint_group_members
                (complaint_id, common_issue_id, added_at)
                VALUES (?, ?, ?)
                """,
                (complaint_id, issue_id, current_timestamp()),
            )
            if best_candidate:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO complaint_group_members
                    (complaint_id, common_issue_id, added_at)
                    VALUES (?, ?, ?)
                    """,
                    (best_candidate["complaint_id"], issue_id, current_timestamp()),
                )
            conn.execute(
                """
                UPDATE common_issues
                SET member_count = (
                    SELECT COUNT(*) FROM complaint_group_members
                    WHERE common_issue_id = ?
                ), updated_at = ?
                WHERE id = ?
                """,
                (issue_id, current_timestamp(), issue_id),
            )
            conn.commit()
            return issue_id

        return None
    finally:
        conn.close()


# TEXT PROCESSING & DUPLICATE DETECTION
def normalize_text(text):
    text = (text or "").lower().strip()
    return re.sub(r"\s+", " ", text)


def calculate_similarity(text1, text2):
    text1 = normalize_text(translate(text1))
    text2 = normalize_text(translate(text2))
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
        text_score = calculate_similarity(description, complaint["description"])
        category_match = (
            ai_category == complaint["ai_category"]
            or category == complaint["category"]
        )
        location_match = normalize_text(location) == normalize_text(complaint["location"])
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


# UPLOAD VALIDATION
def has_valid_image_signature(file_storage, extension):
    header = file_storage.stream.read(12)
    file_storage.stream.seek(0)
    if extension in {".jpg", ".jpeg"}:
        return header.startswith(b"\xff\xd8\xff")
    if extension == ".png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    if extension == ".webp":
        return len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP"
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


# HOME
@app.route("/")
def home():
    return render_template("index.html")


# CITIZEN REGISTRATION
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
        elif not re.match(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$", email):
            error = "Please enter a valid email address."
        elif len(password) < 8:
            error = "Password must contain at least 8 characters."
        elif password != confirm_password:
            error = "Passwords do not match."
        else:
            conn = get_db_connection()
            try:
                existing = conn.execute(
                    "SELECT id FROM citizens WHERE email = ? OR phone = ?",
                    (email, phone),
                ).fetchone()
                if existing:
                    error = "Email or phone number already registered."
                else:
                    conn.execute(
                        """
                        INSERT INTO citizens
                        (full_name, email, phone, password_hash, created_at)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            full_name,
                            email,
                            phone,
                            generate_password_hash(password),
                            current_timestamp(),
                        ),
                    )
                    conn.commit()
                    flash("Registration successful. Please login.", "success")
                    return redirect(url_for("citizen_login"))
            except sqlite3.IntegrityError:
                conn.rollback()
                error = "Email or phone number already exists."
            finally:
                conn.close()
    return render_template("citizen_register.html", error=error)


# CITIZEN LOGIN / LOGOUT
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
                "SELECT * FROM citizens WHERE email = ?",
                (email,),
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


# CITIZEN DASHBOARD & COMPLAINT HISTORY
@app.route("/citizen/dashboard")
@citizen_required
def citizen_dashboard():
    citizen_id = session["citizen_id"]
    conn = get_db_connection()
    try:
        total = conn.execute(
            "SELECT COUNT(*) FROM complaints WHERE citizen_id = ?",
            (citizen_id,),
        ).fetchone()[0]
        pending = conn.execute(
            """
            SELECT COUNT(*) FROM complaints
            WHERE citizen_id = ? AND status != 'Resolved'
            """,
            (citizen_id,),
        ).fetchone()[0]
        resolved = conn.execute(
            """
            SELECT COUNT(*) FROM complaints
            WHERE citizen_id = ? AND status = 'Resolved'
            """,
            (citizen_id,),
        ).fetchone()[0]
        complaints = conn.execute(
            """
            SELECT id, complaint_id, category, ai_category, priority,
                   location, status, created_at, duplicate_of, duplicate_score,
                   is_emergency, deadline_at, escalation_required
            FROM complaints
            WHERE citizen_id = ?
            ORDER BY id DESC
            LIMIT 10
            """,
            (citizen_id,),
        ).fetchall()
    finally:
        conn.close()

    return render_template(
        "citizen_dashboard.html",
        citizen_name=session.get("citizen_name", "Citizen"),
        total=total,
        pending=pending,
        resolved=resolved,
        complaints=complaints,
    )


@app.route("/citizen/my-complaints")
@citizen_required
def my_complaints():
    conn = get_db_connection()
    try:
        complaints = conn.execute(
            """
            SELECT c.id, c.complaint_id, c.category, c.ai_category, c.priority,
                   c.location, c.status, c.created_at, c.duplicate_of, c.duplicate_score,
                   c.is_emergency, c.deadline_at, c.escalation_required, c.common_issue_id,
                   ct.officer_name, ct.department, ct.status AS task_status,
                   ct.task_deadline
            FROM complaints c
            LEFT JOIN complaint_tasks ct ON ct.complaint_id = c.complaint_id
            WHERE c.citizen_id = ?
            ORDER BY c.id DESC
            """,
            (session["citizen_id"],),
        ).fetchall()
    finally:
        conn.close()
    return render_template("my_complaints.html", complaints=complaints)


# ADMIN LOGIN / LOGOUT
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
                "SELECT * FROM admins WHERE username = ?",
                (username,),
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


# OFFICER AUTHORIZATION & TASK MANAGEMENT
@app.route("/officer/login", methods=["GET", "POST"])
def officer_login():
    if "officer_id" in session:
        return redirect(url_for("officer_dashboard"))
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        conn = get_db_connection()
        try:
            officer = conn.execute(
                "SELECT * FROM officers WHERE username = ? AND active = 1",
                (username,),
            ).fetchone()
        finally:
            conn.close()

        if officer and check_password_hash(officer["password_hash"], password):
            session.clear()
            session["officer_id"] = officer["id"]
            session["officer_name"] = officer["full_name"]
            session["officer_department"] = officer["department"]
            return redirect(url_for("officer_dashboard"))
        error = "Invalid officer username or password."
    return render_template("officer_login.html", error=error)


@app.route("/officer/logout")
@officer_required
def officer_logout():
    session.clear()
    return redirect(url_for("officer_login"))


@app.route("/officer/dashboard")
@officer_required
def officer_dashboard():
    conn = get_db_connection()
    try:
        tasks = conn.execute(
            """
            SELECT ct.id AS id,
                   ct.complaint_id,
                   ct.task_description,
                   ct.task_deadline,
                   ct.status AS status,
                   ct.assigned_at,
                   ct.updated_at,
                   ct.completed_at,
                   c.category,
                   c.ai_category,
                   c.location,
                   c.priority,
                   c.description AS complaint_description,
                   c.is_emergency,
                   c.status AS complaint_status,
                   c.created_at AS complaint_created_at
            FROM complaint_tasks ct
            JOIN complaints c ON c.complaint_id = ct.complaint_id
            WHERE ct.officer_id = ?
            ORDER BY ct.task_deadline ASC
            """,
            (session["officer_id"],),
        ).fetchall()
    finally:
        conn.close()

    total_tasks = len(tasks)
    assigned_count = sum(1 for t in tasks if t["status"] == "Assigned")
    in_progress_count = sum(1 for t in tasks if t["status"] == "In Progress")
    completed_count = sum(1 for t in tasks if t["status"] == "Completed")

    return render_template(
        "officer_dashboard.html",
        tasks=tasks,
        total_tasks=total_tasks,
        assigned_count=assigned_count,
        in_progress_count=in_progress_count,
        completed_count=completed_count,
    )

@app.route("/officer/tasks/<int:task_id>/status", methods=["POST"])
@officer_required
def update_officer_task(task_id):
    new_status = request.form.get("status", "").strip()
    if new_status not in {"Assigned", "In Progress", "Completed"}:
        return "Invalid task status.", 400

    conn = get_db_connection()
    try:
        task = conn.execute(
            "SELECT * FROM complaint_tasks WHERE id = ? AND officer_id = ?",
            (task_id, session["officer_id"]),
        ).fetchone()
        if task is None:
            return "Task not found or not assigned to this officer.", 404

        old_status = task["status"]
        timestamp = current_timestamp()

        if new_status == "Completed":
            conn.execute(
                """
                UPDATE complaint_tasks
                SET status = ?, updated_at = ?, completed_at = ?
                WHERE id = ?
                """,
                (new_status, timestamp, timestamp, task_id),
            )
        else:
            conn.execute(
                """
                UPDATE complaint_tasks
                SET status = ?, updated_at = ?, completed_at = NULL
                WHERE id = ?
                """,
                (new_status, timestamp, task_id),
            )

        conn.execute(
            """
            INSERT INTO task_history
            (complaint_id, task_id, action_type, details, actor_id, actor_name, created_at)
            VALUES (?, ?, 'Status Updated', ?, ?, ?, ?)
            """,
            (
                task["complaint_id"],
                task_id,
                f"{old_status} -> {new_status}",
                session["officer_id"],
                session["officer_name"],
                timestamp,
            ),
        )
        conn.execute(
            """
            INSERT INTO complaint_actions
            (complaint_id, action_type, details, actor_id, actor_name, created_at)
            VALUES (?, 'Officer Task Status', ?, ?, ?, ?)
            """,
            (
                task["complaint_id"],
                f"Officer task status changed: {old_status} -> {new_status}",
                session["officer_id"],
                session["officer_name"],
                timestamp,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return render_template(
        "task_status_updated.html",
        complaint_id=task["complaint_id"],
        old_status=old_status,
        new_status=new_status,
        updated_at=timestamp,
    )


@app.route("/admin/complaints/<int:complaint_id>/assign", methods=["POST"])
@login_required
def assign_complaint(complaint_id):
    officer_id = request.form.get("officer_id", "").strip()
    task_description = request.form.get("task_description", "").strip()
    task_deadline = request.form.get("task_deadline", "").strip()
    if not officer_id or not task_description or not task_deadline:
        return "Officer, task description and deadline are required.", 400
    if len(task_description) > 2000:
        return "Task description is too long.", 400
    try:
        deadline = datetime.strptime(
            task_deadline.replace("T", " "),
            "%Y-%m-%d %H:%M",
        )
        normalized_deadline = deadline.strftime("%Y-%m-%dT%H:%M")
        officer_id_value = int(officer_id)
    except ValueError:
        return "Invalid task deadline.", 400

    conn = get_db_connection()
    try:
        complaint = conn.execute(
            "SELECT complaint_id FROM complaints WHERE id = ?",
            (complaint_id,),
        ).fetchone()
        officer = conn.execute(
            "SELECT * FROM officers WHERE id = ? AND active = 1",
            (officer_id_value,),
        ).fetchone()
        if complaint is None:
            return "Complaint not found.", 404
        if officer is None:
            return "Officer not found.", 404
        existing = conn.execute(
            "SELECT * FROM complaint_tasks WHERE complaint_id = ?",
            (complaint["complaint_id"],),
        ).fetchone()
        timestamp = current_timestamp()
        if existing:
            conn.execute(
                """
                UPDATE complaint_tasks
                SET officer_id = ?, officer_name = ?, department = ?,
                    task_description = ?, task_deadline = ?, status = 'Assigned',
                    assigned_at = ?, updated_at = ?, completed_at = NULL
                WHERE id = ?
                """,
                (
                    officer["id"],
                    officer["full_name"],
                    officer["department"],
                    task_description,
                    normalized_deadline,
                    timestamp,
                    timestamp,
                    existing["id"],
                ),
            )
            task_id = existing["id"]
            action_type = "Task Reassigned"
            details = (
                f"Reassigned from {existing['officer_name']} "
                f"to {officer['full_name']}; deadline {normalized_deadline}"
            )
        else:
            cursor = conn.execute(
                """
                INSERT INTO complaint_tasks
                (complaint_id, officer_id, officer_name, department,
                 task_description, task_deadline, status, assigned_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'Assigned', ?, ?)
                """,
                (
                    complaint["complaint_id"],
                    officer["id"],
                    officer["full_name"],
                    officer["department"],
                    task_description,
                    normalized_deadline,
                    timestamp,
                    timestamp,
                ),
            )
            task_id = cursor.lastrowid
            action_type = "Task Assigned"
            details = (
                f"Assigned to {officer['full_name']} "
                f"({officer['department']}); deadline {normalized_deadline}"
            )

        conn.execute(
            """
            INSERT INTO task_history
            (complaint_id, task_id, action_type, details, actor_id, actor_name, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                complaint["complaint_id"],
                task_id,
                action_type,
                details,
                session.get("admin_id"),
                session.get("admin_username"),
                timestamp,
            ),
        )
        conn.execute(
            """
            INSERT INTO complaint_actions
            (complaint_id, action_type, details, actor_id, actor_name, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                complaint["complaint_id"],
                action_type,
                details,
                session.get("admin_id"),
                session.get("admin_username"),
                timestamp,
            ),
        )
        conn.commit()
    except (TypeError, ValueError):
        conn.rollback()
        return "Invalid officer selection.", 400
    finally:
        conn.close()
    flash("Complaint assignment saved.", "success")
    return redirect(url_for("admin_dashboard"))


# COMPLAINT SUBMISSION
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
    if len(name) > 100 or len(category) > 50 or len(location) > 150 or len(description) > 5000:
        return "One or more fields exceed the allowed length.", 400
    if category not in ALLOWED_CATEGORIES:
        return "Invalid complaint category.", 400

    try:
        evidence = save_evidence(request.files.get("evidence"))
    except ValueError as exc:
        return str(exc), 400

    ai_category = classify_complaint(description)
    priority = assess_priority(description)
    is_emergency = 1 if detect_emergency(description) else 0
    if is_emergency:
        priority = "High"
    deadline_at = calculate_deadline(priority)
    duplicate_of, duplicate_score = detect_duplicate(
        category, ai_category, location, description
    )
    complaint_id = "CL-" + uuid.uuid4().hex[:8].upper()

    conn = get_db_connection()
    try:
        conn.execute(
            """
            INSERT INTO complaints (
                complaint_id, name, category, ai_category, priority,
                location, description, evidence, duplicate_of, duplicate_score,
                created_at, citizen_id, is_emergency, deadline_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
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
                current_timestamp(),
                session.get("citizen_id"),
                is_emergency,
                deadline_at,
            ),
        )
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

    action_conn = get_db_connection()
    try:
        action_conn.execute(
            """
            INSERT INTO complaint_actions
            (complaint_id, action_type, details, actor_id, actor_name, created_at)
            VALUES (?, 'Submitted', ?, ?, ?, ?)
            """,
            (
                complaint_id,
                "Complaint submitted",
                session.get("citizen_id"),
                session.get("citizen_name"),
                current_timestamp(),
            ),
        )
        action_conn.commit()
    finally:
        action_conn.close()

    common_issue_id = find_or_create_common_issue(
        category, ai_category, location, description, complaint_id
    )
    return render_template(
        "submit_success.html",
        complaint_id=complaint_id,
        category=ai_category or category,
        priority=priority or "Medium",
        duplicate_of=duplicate_of,
        duplicate_score=duplicate_score,
        common_issue_id=common_issue_id,
    )


# ADMIN DASHBOARD & ANALYTICS
@app.route("/admin")
@login_required
def admin_dashboard():
    conn = get_db_connection()
    try:
        complaints_all = conn.execute(
            "SELECT * FROM complaints ORDER BY id DESC"
        ).fetchall()
        update_accountability(complaints_all, conn)
        conn.commit()

        total = conn.execute("SELECT COUNT(*) FROM complaints").fetchone()[0]
        pending = conn.execute(
            "SELECT COUNT(*) FROM complaints WHERE status != 'Resolved'"
        ).fetchone()[0]
        resolved = conn.execute(
            "SELECT COUNT(*) FROM complaints WHERE status = 'Resolved'"
        ).fetchone()[0]
        category_stats = conn.execute("""
            SELECT COALESCE(ai_category, 'Unknown') AS category, COUNT(*) AS count
            FROM complaints
            GROUP BY ai_category
            ORDER BY count DESC
        """).fetchall()
        priority_stats = conn.execute("""
            SELECT COALESCE(priority, 'Unknown') AS priority, COUNT(*) AS count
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
        emergency_count = conn.execute(
            "SELECT COUNT(*) FROM complaints WHERE is_emergency = 1"
        ).fetchone()[0]
        escalated_count = conn.execute(
            "SELECT COUNT(*) FROM complaints WHERE escalation_required = 1"
        ).fetchone()[0]
        complaints = conn.execute(
            "SELECT * FROM complaints ORDER BY id DESC"
        ).fetchall()
        common_issues = conn.execute("""
            SELECT ci.*, COUNT(cgm.complaint_id) AS member_count_live
            FROM common_issues ci
            LEFT JOIN complaint_group_members cgm
                ON cgm.common_issue_id = ci.id
            GROUP BY ci.id
            ORDER BY ci.updated_at DESC
        """).fetchall()
        tasks = conn.execute(
            "SELECT * FROM complaint_tasks ORDER BY task_deadline ASC"
        ).fetchall()
        tasks_by_complaint = {task["complaint_id"]: task for task in tasks}

        overdue_task_ids = set()
        for task in tasks:
            if task["status"] == "Completed":
                continue
            raw_deadline = (task["task_deadline"] or "").replace("T", " ")
            deadline = None
            for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
                try:
                    deadline = datetime.strptime(raw_deadline, fmt)
                    break
                except ValueError:
                    continue
            if deadline and datetime.now() >= deadline:
                overdue_task_ids.add(task["complaint_id"])
        overdue_task_count = len(overdue_task_ids)

        filter_name = request.args.get("filter", "").strip()
        sort_name = request.args.get("sort", "").strip()
        filtered = []
        for complaint in complaints:
            if filter_name == "emergency" and not complaint["is_emergency"]:
                continue
            if filter_name == "escalated" and not complaint["escalation_required"]:
                continue
            if filter_name == "long-pending" and not is_long_pending(complaint):
                continue
            if filter_name == "overdue-task" and complaint["complaint_id"] not in overdue_task_ids:
                continue
            filtered.append(complaint)

        filtered.sort(
            key=lambda row: row["created_at"] or "",
            reverse=(sort_name != "oldest"),
        )
        complaints = filtered

        long_pending_count = sum(
            1 for complaint in complaints_all if is_long_pending(complaint)
        )
        long_pending_ids = {
            complaint["id"] for complaint in complaints_all if is_long_pending(complaint)
        }
        deadline_rules = conn.execute(
            "SELECT * FROM deadline_rules ORDER BY priority"
        ).fetchall()
        officers = conn.execute("""
            SELECT * FROM officers
            WHERE active = 1
            ORDER BY department, full_name
        """).fetchall()
        officers = conn.execute("""
            SELECT * FROM officers
            WHERE active = 1
            ORDER BY department, full_name
        """).fetchall()
        officer_notifications = conn.execute(
            """
            SELECT complaint_id, details, actor_name, created_at
            FROM complaint_actions
            WHERE action_type = 'Officer Task Status'
            ORDER BY id DESC
            LIMIT 10
            """
            ).fetchall()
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
        location_stats=location_stats,
        emergency_count=emergency_count,
        long_pending_count=long_pending_count,
        escalated_count=escalated_count,
        common_issues=common_issues,
        deadline_rules=deadline_rules,
        long_pending_ids=long_pending_ids,
        officers=officers,
        tasks_by_complaint=tasks_by_complaint,
        overdue_task_ids=overdue_task_ids,
        overdue_task_count=overdue_task_count,
        active_filter=request.args.get("filter", ""),
        active_sort=request.args.get("sort", ""),
        officer_notifications=officer_notifications,
    )


# UPDATE STATUS & WRITE AUDIT LOG
@app.route("/update_status/<int:complaint_id>", methods=["POST"])
@login_required
def update_status(complaint_id):
    new_status = request.form.get("status", "").strip()
    if new_status not in ALLOWED_STATUSES:
        return "Invalid status.", 400
    conn = get_db_connection()
    try:
        complaint = conn.execute(
            "SELECT complaint_id, status FROM complaints WHERE id = ?",
            (complaint_id,),
        ).fetchone()
        if complaint is None:
            return "Complaint not found.", 404
        old_status = complaint["status"]
        if old_status != new_status:
            conn.execute(
                "UPDATE complaints SET status = ? WHERE id = ?",
                (new_status, complaint_id),
            )
            conn.execute(
                """
                INSERT INTO audit_logs (
                    complaint_id, admin_id, admin_username,
                    old_status, new_status, changed_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    complaint["complaint_id"],
                    session.get("admin_id"),
                    session.get("admin_username"),
                    old_status,
                    new_status,
                    current_timestamp(),
                ),
            )
            conn.execute(
                """
                INSERT INTO complaint_actions
                (complaint_id, action_type, details, actor_id, actor_name, created_at)
                VALUES (?, 'Status Changed', ?, ?, ?, ?)
                """,
                (
                    complaint["complaint_id"],
                    f"{old_status} -> {new_status}",
                    session.get("admin_id"),
                    session.get("admin_username"),
                    current_timestamp(),
                ),
            )
            conn.commit()
    except Exception:
        conn.rollback()
        logger.exception("Status update failed")
        return "Unable to update complaint status.", 500
    finally:
        conn.close()
    flash("Complaint status updated successfully.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/complaints/<int:complaint_id>/escalate", methods=["POST"])
@login_required
def escalate_complaint(complaint_id):
    authority = request.form.get("authority", "").strip()[:150]
    if not authority:
        return "Please specify the higher authority.", 400
    conn = get_db_connection()
    try:
        complaint = conn.execute(
            "SELECT complaint_id FROM complaints WHERE id = ?",
            (complaint_id,),
        ).fetchone()
        if complaint is None:
            return "Complaint not found.", 404
        conn.execute(
            """
            UPDATE complaints
            SET escalation_required = 1, escalated_at = ?, escalated_to = ?
            WHERE id = ?
            """,
            (current_timestamp(), authority, complaint_id),
        )
        conn.execute(
            """
            INSERT INTO complaint_actions
            (complaint_id, action_type, details, actor_id, actor_name, created_at)
            VALUES (?, 'Escalated', ?, ?, ?, ?)
            """,
            (
                complaint["complaint_id"],
                f"Escalated to {authority}",
                session.get("admin_id"),
                session.get("admin_username"),
                current_timestamp(),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    flash("Complaint escalated and recorded.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/deadlines", methods=["POST"])
@login_required
def update_deadline_rules():
    for priority in ("High", "Medium", "Low"):
        deadline_hours = request.form.get(f"{priority.lower()}_deadline", "").strip()
        escalation_hours = request.form.get(f"{priority.lower()}_escalation", "").strip()
        try:
            deadline_value = int(deadline_hours)
            escalation_value = int(escalation_hours)
            if deadline_value < 1 or escalation_value < deadline_value:
                continue
        except (TypeError, ValueError):
            continue
        conn = get_db_connection()
        try:
            conn.execute(
                """
                UPDATE deadline_rules
                SET deadline_hours = ?, escalation_hours = ?
                WHERE priority = ?
                """,
                (deadline_value, escalation_value, priority),
            )
            conn.commit()
        finally:
            conn.close()

    conn = get_db_connection()
    try:
        complaints = conn.execute(
            "SELECT * FROM complaints WHERE deadline_at IS NOT NULL"
        ).fetchall()
        for complaint in complaints:
            deadline_at = calculate_deadline(
                complaint["priority"] or "Medium",
                complaint["created_at"],
            )
            conn.execute(
                "UPDATE complaints SET deadline_at = ? WHERE id = ?",
                (deadline_at, complaint["id"]),
            )
        conn.commit()
    finally:
        conn.close()

    flash("Deadline rules updated.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/common-issues/<int:issue_id>/confirm", methods=["POST"])
@login_required
def confirm_common_issue(issue_id):
    conn = get_db_connection()
    try:
        issue = conn.execute(
            "SELECT id FROM common_issues WHERE id = ?",
            (issue_id,),
        ).fetchone()
        if issue is None:
            return "Common issue not found.", 404
        conn.execute(
            """
            UPDATE common_issues
            SET confirmed = 1, status = 'Confirmed', updated_at = ?
            WHERE id = ?
            """,
            (current_timestamp(), issue_id),
        )
        conn.commit()
    finally:
        conn.close()
    flash("Common issue confirmed.", "success")
    return redirect(url_for("admin_dashboard"))


# ADMIN AUDIT LOGS
@app.route("/admin/audit-logs")
@login_required
def audit_logs():
    conn = get_db_connection()
    try:
        logs = conn.execute(
            "SELECT * FROM audit_logs ORDER BY id DESC LIMIT 500"
        ).fetchall()
        actions = conn.execute(
            "SELECT * FROM complaint_actions ORDER BY id DESC LIMIT 500"
        ).fetchall()
        task_history = conn.execute(
            "SELECT * FROM task_history ORDER BY id DESC LIMIT 500"
        ).fetchall()
    finally:
        conn.close()
    return render_template(
        "audit_logs.html",
        logs=logs,
        actions=actions,
        task_history=task_history,
    )


# PUBLIC COMPLAINT TRACKING (PRIVACY-BY-DESIGN)
@app.route("/track", methods=["GET", "POST"])
def track_complaint():
    complaint = None
    assigned_task = None
    message = None
    can_view_details = False
    if request.method == "POST":
        complaint_id = request.form.get("complaint_id", "").strip().upper()
        if not re.fullmatch(r"CL-[A-F0-9]{8}", complaint_id):
            message = "Please enter a valid Complaint ID."
        else:
            conn = get_db_connection()
            try:
                complaint = conn.execute(
                    """
                    SELECT complaint_id, name, category, ai_category,
                           location, description, evidence, priority, status,
                           created_at, citizen_id, is_emergency, deadline_at,
                           escalation_required
                    FROM complaints
                    WHERE complaint_id = ?
                    """,
                    (complaint_id,),
                ).fetchone()
                if complaint:
                    assigned_task = conn.execute(
                        """
                        SELECT officer_name, department, task_deadline,
                               status, assigned_at, completed_at
                        FROM complaint_tasks
                        WHERE complaint_id = ?
                        """,
                        (complaint_id,),
                    ).fetchone()
            finally:
                conn.close()

            if complaint is None:
                message = "No complaint found. Please check your Complaint ID."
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
        assigned_task=assigned_task,
        message=message,
        can_view_details=can_view_details,
    )


# ERROR HANDLERS
@app.errorhandler(413)
def request_too_large(_error):
    return "Upload too large. Maximum allowed request size is 5 MB.", 413


@app.errorhandler(404)
def page_not_found(_error):
    return "Page not found.", 404


# RUN APPLICATION
if __name__ == "__main__":
    init_db()
    init_features(app, get_db_connection, login_required)
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")


