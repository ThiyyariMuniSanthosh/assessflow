"""Role-specific portal entry points."""

from flask import Blueprint, g, redirect, render_template, url_for

from models.database import get_db
from services.security import roles_required
from services.analytics import faculty_analytics, student_analytics

portals = Blueprint("portals", __name__)


@portals.get("/dashboard")
def dashboard():
    if not g.user:
        return redirect(url_for("auth.login"))
    return redirect(url_for(f"portals.{g.user['role']}_dashboard"))


@portals.get("/student")
@roles_required("student")
def student_dashboard():
    db = get_db()
    profile = db.execute("SELECT * FROM student_profiles WHERE user_id = ?", (g.user["id"],)).fetchone()
    exams = db.execute("""SELECT e.*, s.name AS subject_name,
        (SELECT a.id FROM examination_attempts a WHERE a.examination_id=e.id AND a.student_id=? LIMIT 1) AS attempt_id
        FROM examinations e LEFT JOIN subjects s ON s.id=e.subject_id WHERE e.status='scheduled' ORDER BY e.starts_at, e.name""", (g.user["id"],)).fetchall()
    results = db.execute("""SELECT e.name, r.total_marks, r.percentage, r.grade, r.published_at,
        e.total_marks AS max_marks, a.id AS attempt_id, rr.status AS reevaluation_status
        FROM published_results r JOIN examination_attempts a ON a.id=r.attempt_id
        JOIN examinations e ON e.id=a.examination_id
        LEFT JOIN reevaluation_requests rr ON rr.attempt_id=a.id
        WHERE a.student_id=? AND r.published_at IS NOT NULL ORDER BY r.published_at DESC""", (g.user["id"],)).fetchall()
    history = db.execute("""SELECT e.name, e.total_marks AS max_marks, a.id AS attempt_id, a.status, a.started_at,
        r.total_marks, r.percentage, r.grade, r.published_at, rr.status AS reevaluation_status
        FROM examination_attempts a JOIN examinations e ON e.id=a.examination_id
        LEFT JOIN published_results r ON r.attempt_id=a.id AND r.published_at IS NOT NULL
        LEFT JOIN reevaluation_requests rr ON rr.attempt_id=a.id
        WHERE a.student_id=? ORDER BY a.started_at DESC""", (g.user["id"],)).fetchall()
    analytics = db.execute("SELECT COUNT(*) AS result_count, COALESCE(AVG(percentage), 0) AS average FROM published_results r JOIN examination_attempts a ON a.id=r.attempt_id WHERE a.student_id=? AND r.published_at IS NOT NULL", (g.user["id"],)).fetchone()
    academic_analytics = student_analytics(g.user["id"])
    return render_template("portals/student.html", profile=profile, examinations=exams, results=results, history=history, analytics=analytics, academic_analytics=academic_analytics)


@portals.get("/faculty")
@roles_required("faculty", "admin")
def faculty_dashboard():
    exams, question_stats = faculty_analytics(g.user["id"])
    return render_template("portals/faculty.html", examinations=exams, question_stats=question_stats)


@portals.get("/admin")
@roles_required("admin")
def admin_dashboard():
    db = get_db()
    counts = {"students": db.execute("SELECT COUNT(*) FROM users WHERE role='student' AND is_active=1").fetchone()[0],
              "faculty": db.execute("SELECT COUNT(*) FROM users WHERE role='faculty'").fetchone()[0],
              "examinations": db.execute("SELECT COUNT(*) FROM examinations").fetchone()[0],
              "completed": db.execute("SELECT COUNT(*) FROM examinations WHERE status='completed'").fetchone()[0],
              "pending": db.execute("""SELECT COUNT(*) FROM examination_attempts a JOIN examinations e ON e.id=a.examination_id
                  WHERE a.status='submitted' AND EXISTS (SELECT 1 FROM questions q WHERE q.examination_id=e.id AND q.question_type='descriptive'
                  AND NOT EXISTS (SELECT 1 FROM evaluations ev WHERE ev.attempt_id=a.id AND ev.question_id=q.id))""").fetchone()[0],
              "results": db.execute("SELECT COUNT(*) FROM published_results WHERE published_at IS NOT NULL").fetchone()[0]}
    return render_template("portals/admin.html", counts=counts)

