
from flask import Flask, render_template, request, redirect, url_for
from werkzeug.utils import secure_filename
import os
import sqlite3
import uuid
from datetime import datetime

app = Flask(__name__)

UPLOAD_FOLDER = "static/uploads"
DATABASE = "database/civiclens.db"

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs("database", exist_ok=True)

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER


def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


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
            created_at TEXT
        )
    """)

    conn.commit()
    conn.close()


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/submit", methods=["GET", "POST"])
def submit_complaint():

    if request.method == "POST":
        name = request.form.get("name")
        category = request.form.get("category")
        location = request.form.get("location")
        description = request.form.get("description")

        evidence = request.files.get("evidence")
        filename = None

        if evidence and evidence.filename:
            original_name = secure_filename(evidence.filename)
            extension = os.path.splitext(original_name)[1].lower()

            if extension not in [".jpg", ".jpeg", ".png", ".webp"]:
                return "Invalid image format!"

            filename = str(uuid.uuid4()) + extension

            evidence.save(
                os.path.join(app.config["UPLOAD_FOLDER"], filename)
            )

        complaint_id = "CL-" + uuid.uuid4().hex[:8].upper()

        conn = get_db_connection()

        conn.execute("""
            INSERT INTO complaints
            (complaint_id, name, category, location,
             description, evidence, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            complaint_id,
            name,
            category,
            location,
            description,
            filename,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ))

        conn.commit()
        conn.close()

        return f"Complaint submitted successfully! Your ID: {complaint_id}"

    return render_template("submit_complaint.html")


@app.route("/admin")
def admin_dashboard():

    conn = get_db_connection()

    total = conn.execute(
        "SELECT COUNT(*) FROM complaints"
    ).fetchone()[0]

    pending = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE status != 'Resolved'"
    ).fetchone()[0]

    resolved = conn.execute(
        "SELECT COUNT(*) FROM complaints WHERE status = 'Resolved'"
    ).fetchone()[0]

    complaints = conn.execute(
        "SELECT * FROM complaints ORDER BY id DESC"
    ).fetchall()

    conn.close()

    return render_template(
        "admin_dashboard.html",
        total=total,
        pending=pending,
        resolved=resolved,
        complaints=complaints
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
            "SELECT * FROM complaints WHERE complaint_id = ?",
            (complaint_id,)
        ).fetchone()

        conn.close()

        if complaint is None:
            message = "No complaint found. Please check your Complaint ID."

    return render_template(
        "track_complaint.html",
        complaint=complaint,
        message=message
    )


if __name__ == "__main__":
    init_db()
    app.run(debug=True)
