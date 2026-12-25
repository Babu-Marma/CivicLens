"""CivicLens add-on: progress timeline, owner-only feedback, overdue list, Banglish matching."""
import re, secrets
from datetime import datetime, timedelta
from flask import abort, redirect, render_template, request, session, url_for

SLA_DAYS = {"High": 2, "Medium": 7, "Low": 14}   # demo targets, not official rules
BANGLISH = {"rasta": "road", "রাস্তা": "road", "pani": "water", "পানি": "water",
            "bidyut": "electricity", "current": "electricity", "বিদ্যুৎ": "electricity",
            "moyla": "garbage", "ময়লা": "garbage", "bhanga": "broken", "vanga": "broken",
            "ভাঙা": "broken", "nai": "no", "নাই": "no", "নেই": "no"}

def translate(text):
    tokens = re.findall(r"[a-z0-9\u0980-\u09FF]+", (text or "").lower())
    return " ".join(BANGLISH.get(t, t) for t in tokens)

def overdue_days(row, now=None):
    if row["status"] == "Resolved":
        return 0
    try:
        made = datetime.strptime(row["created_at"], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return 0
    late = (now or datetime.now()) - made - timedelta(days=SLA_DAYS.get(row["priority"], 7))
    return late.days + 1 if late.total_seconds() > 0 else 0

def init_features(app, get_db, admin_required):
    def run(sql, args=()):
        conn = get_db()
        try:
            with conn:
                return conn.execute(sql, args).fetchall()
        finally:
            conn.close()

    def setup():
        run("CREATE TABLE IF NOT EXISTS public_updates (complaint_id TEXT, note TEXT, at TEXT)")
        run("""CREATE TABLE IF NOT EXISTS feedback
               (complaint_id TEXT PRIMARY KEY, rating INTEGER, comment TEXT)""")
    setup()

    @app.route("/progress/<cid>", methods=["GET", "POST"])
    def progress(cid):
        found = run("""SELECT complaint_id, name, location, description, category,
                              priority, status, created_at, citizen_id
                       FROM complaints WHERE complaint_id = ?""", (cid,))
        if not found:
            abort(404)
        c = found[0]
        admin = "admin_id" in session
        owner = c["citizen_id"] is not None and session.get("citizen_id") == c["citizen_id"]
        can_view_details = admin or owner
        can_rate = owner and c["status"] == "Resolved"
        if request.method == "POST":
            if request.form.get("csrf") != session.get("feature_csrf"):
                abort(400)
            note = request.form.get("note", "").strip()[:300]
            if admin and note:
                run("INSERT INTO public_updates VALUES (?, ?, ?)",
                    (cid, note, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            elif can_rate and request.form.get("rating") in {"1", "2", "3", "4", "5"}:
                run("INSERT OR IGNORE INTO feedback VALUES (?, ?, ?)",
                    (cid, int(request.form["rating"]), request.form.get("comment", "").strip()[:300]))
            else:
                abort(403)
            return redirect(url_for("progress", cid=cid))
        updates = run("""
            SELECT note, at FROM public_updates WHERE complaint_id = ?
            UNION ALL
            SELECT 'Status changed to ' || new_status, changed_at FROM audit_logs WHERE complaint_id = ?
            ORDER BY at DESC""", (cid, cid))
        return render_template(
            "progress.html",
            c=c,
            admin=admin,
            owner=owner,
            can_view_details=can_view_details,
            can_rate=can_rate,
            token=session.setdefault("feature_csrf", secrets.token_hex(16)),
            updates=updates,
            rated=run("SELECT rating FROM feedback WHERE complaint_id = ?", (cid,)) if can_view_details else []
        )

    @app.route("/admin/insights")
    @admin_required
    def insights():
        rows = run("SELECT complaint_id, priority, status, created_at FROM complaints")
        late = sorted(((overdue_days(r), r) for r in rows if overdue_days(r)), key=lambda p: -p[0])
        avg = run("SELECT ROUND(AVG(rating), 1) a, COUNT(*) n FROM feedback")[0]
        feedbacks = run("""
            SELECT f.complaint_id, f.rating, f.comment,
                   c.category, c.priority, c.location, c.created_at
            FROM feedback f
            LEFT JOIN complaints c ON c.complaint_id = f.complaint_id
            ORDER BY f.rowid DESC
        """)
        return render_template("insights.html", late=late, avg=avg, feedbacks=feedbacks)