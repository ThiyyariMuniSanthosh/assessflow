"""Institution account, subject, grading and audit administration."""

import re

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from models.database import get_db
from services.security import roles_required

admin = Blueprint("admin", __name__, url_prefix="/admin")


@admin.route("/manage", methods=["GET", "POST"])
@roles_required("admin")
def manage():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "create_faculty":
            name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip().lower()
            number = request.form.get("faculty_number", "").strip()
            department = request.form.get("department", "").strip()
            password = request.form.get("password", "")
            if not name or len(name) > 120 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or not number or len(password) < 12:
                flash("Enter valid faculty details and a password with at least 12 characters.", "error")
            else:
                try:
                    with db:
                        cursor = db.execute("INSERT INTO users (email, password_hash, role) VALUES (?, ?, 'faculty')", (email, generate_password_hash(password)))
                        db.execute("INSERT INTO faculty_profiles (user_id, faculty_number, full_name, department) VALUES (?, ?, ?, ?)", (cursor.lastrowid, number, name, department[:120]))
                        db.execute("INSERT INTO audit_logs (actor_id, action, entity_type, entity_id) VALUES (?, 'faculty_created', 'user', ?)", (g.user["id"], cursor.lastrowid))
                except Exception:
                    db.rollback()
                    flash("Faculty email or identifier already exists.", "error")
                else:
                    flash("Faculty account created.", "success")
        elif action == "create_subject":
            code = request.form.get("code", "").strip().upper()
            name = request.form.get("name", "").strip()
            department = request.form.get("department", "").strip()
            if not code or len(code) > 30 or not name or len(name) > 120:
                flash("Enter a subject code and name.", "error")
            else:
                try:
                    db.execute("INSERT INTO subjects (code, name, department) VALUES (?, ?, ?)", (code, name, department[:120]))
                    db.execute("INSERT INTO audit_logs (actor_id, action, entity_type) VALUES (?, 'subject_created', 'subject')", (g.user["id"],))
                    db.commit()
                    flash("Subject created.", "success")
                except Exception:
                    db.rollback()
                    flash("That subject code is already in use.", "error")
        elif action == "grade_boundary":
            grade = request.form.get("grade", "").strip().upper()
            minimum = request.form.get("minimum_percentage", type=float)
            if not re.fullmatch(r"[A-Z][A-Z0-9+-]{0,5}", grade) or minimum is None or not 0 <= minimum <= 100:
                flash("Enter a valid grade and threshold from 0 to 100.", "error")
            else:
                duplicate = db.execute("SELECT grade FROM grade_boundaries WHERE grade<>? AND minimum_percentage=?", (grade, minimum)).fetchone()
                if duplicate:
                    flash("Each grade threshold must be unique.", "error")
                else:
                    db.execute("INSERT INTO grade_boundaries (grade, minimum_percentage) VALUES (?, ?) ON CONFLICT(grade) DO UPDATE SET minimum_percentage=excluded.minimum_percentage", (grade, minimum))
                    db.execute("INSERT INTO audit_logs (actor_id, action, entity_type, changes_json) VALUES (?, 'grade_boundary_changed', 'grade_boundary', ?)", (g.user["id"], f'{{"grade":"{grade}","minimum_percentage":{minimum}}}'))
                    db.commit()
                    flash("Grade threshold saved.", "success")
        elif action == "support_threshold":
            threshold = request.form.get("threshold", type=float)
            if threshold is None or not 0 <= threshold <= 100:
                flash("Academic support threshold must be between 0 and 100.", "error")
            else:
                db.execute("UPDATE academic_settings SET setting_value=? WHERE setting_key='support_threshold'", (str(threshold),))
                db.execute("INSERT INTO audit_logs (actor_id, action, entity_type, changes_json) VALUES (?, 'support_threshold_changed', 'academic_setting', ?)", (g.user["id"], f'{{"threshold":{threshold}}}'))
                db.commit()
                flash("Academic support threshold updated.", "success")
        return redirect(url_for("admin.manage"))
    staff = db.execute("SELECT u.id, u.email, u.role, u.is_active, COALESCE(fp.full_name, sp.full_name, '') AS full_name, COALESCE(fp.faculty_number, sp.student_number, '') AS identifier FROM users u LEFT JOIN faculty_profiles fp ON fp.user_id=u.id LEFT JOIN student_profiles sp ON sp.user_id=u.id ORDER BY u.role, full_name").fetchall()
    subjects = db.execute("SELECT * FROM subjects ORDER BY name").fetchall()
    grades = db.execute("SELECT * FROM grade_boundaries ORDER BY minimum_percentage DESC").fetchall()
    examinations = db.execute("SELECT id, name, status, created_at FROM examinations ORDER BY created_at DESC").fetchall()
    threshold = db.execute("SELECT setting_value FROM academic_settings WHERE setting_key='support_threshold'").fetchone()[0]
    return render_template("admin/manage.html", staff=staff, subjects=subjects, grades=grades, examinations=examinations, threshold=threshold)


@admin.post("/users/<int:user_id>/toggle")
@roles_required("admin")
def toggle_user(user_id):
    db = get_db()
    user = db.execute("SELECT role, is_active FROM users WHERE id=?", (user_id,)).fetchone()
    if not user:
        abort(404)
    if user_id == g.user["id"]:
        abort(400, description="You cannot disable your own administrator account.")
    updated = 0 if user["is_active"] else 1
    db.execute("UPDATE users SET is_active=? WHERE id=?", (updated, user_id))
    db.execute("INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, changes_json) VALUES (?, 'account_status_changed', 'user', ?, ?)", (g.user["id"], user_id, f'{{"is_active":{updated}}}'))
    db.commit()
    flash("Account status updated.", "success")
    return redirect(url_for("admin.manage"))


@admin.get("/audit")
@roles_required("admin")
def audit_log():
    rows = get_db().execute("SELECT a.*, u.email AS actor_email FROM audit_logs a LEFT JOIN users u ON u.id=a.actor_id ORDER BY a.id DESC LIMIT 500").fetchall()
    return render_template("admin/audit.html", rows=rows)

