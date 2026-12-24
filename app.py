
from flask import Flask, render_template, request, redirect, url_for
from werkzeug.utils import secure_filename
from ai.classifier import classify_complaint, assess_priority

import os
import sqlite3
import uuid
import re
from difflib import SequenceMatcher
from datetime import datetime

app = Flask(__name__)

UPLOAD_FOLDER = "static/uploads"
DATABASE = "database/civiclens.db"

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs("database", exist_ok=True)

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER


# Database Connection
def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


# Initialize Database
def init_db():
    conn = get_db_connection()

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

    conn.commit()
    conn.close()


# Text Normalization
def normalize_text(text):
    text = text.lower().strip()
    text = re.sub(r"\s+", " ", text)
    return text


# Calculate Text Similarity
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
        jaccard_score = len(words1 & words2) / len(words1 | words2)

    similarity = (
        sequence_score * 0.65 +
        jaccard_score * 0.35
    )

    return similarity


# Duplicate Complaint Detection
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


# Home Page
@app.route("/")
def home():
    return render_template("index.html")


# Submit Complaint
@app.route("/submit", methods=["GET", "POST"])
def submit_complaint():

    if request.method == "POST":

        name = request.form.get("name")
        category = request.form.get("category")
        location = request.form.get("location")
        description = request.form.get("description")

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
                os.path.join(app.config["UPLOAD_FOLDER"], filename)
            )

        # Generate Complaint ID
        complaint_id = "CL-" + uuid.uuid4().hex[:8].upper()

        conn = get_db_connection()

        conn.execute("""
            INSERT INTO complaints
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
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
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


# Admin Dashboard with Analytics
@app.route("/admin")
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


# Update Complaint Status
@app.route("/update_status/<int:complaint_id>", methods=["POST"])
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

    conn.execute(
        "UPDATE complaints SET status = ? WHERE id = ?",
        (new_status, complaint_id)
    )

    conn.commit()
    conn.close()

    return redirect(url_for("admin_dashboard"))


# Track Complaint
@app.route("/track", methods=["GET", "POST"])
def track_complaint():

    complaint = None
    message = None

    if request.method == "POST":

        complaint_id = request.form.get(
            "complaint_id", ""
        ).strip().upper()

        conn = get_db_connection()

        complaint = conn.execute(
            """
            SELECT * FROM complaints
            WHERE complaint_id = ?
            """,
            (complaint_id,)
        ).fetchone()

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


# Run Application
if __name__ == "__main__":
    init_db()
    app.run(debug=True)
