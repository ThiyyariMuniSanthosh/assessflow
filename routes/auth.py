"""Registration and login routes. Public self-registration is student-only."""

import re
from urllib.parse import urljoin, urlparse

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from models.database import get_db
from services.security import login_required

auth = Blueprint("auth", __name__, url_prefix="/auth")


def _valid_local_next(target):
    if not target:
        return None
    base = urlparse(request.host_url)
    candidate = urlparse(urljoin(request.host_url, target))
    return target if candidate.scheme in {"http", "https"} and candidate.netloc == base.netloc else None


@auth.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("portals.dashboard"))
    if request.method == "POST":
        name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        student_number = request.form.get("student_number", "").strip()
        department = request.form.get("department", "").strip()
        password = request.form.get("password", "")
        error = None
        if not name or len(name) > 120:
            error = "Enter your name (up to 120 characters)."
        elif not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or len(email) > 254:
            error = "Enter a valid email address."
        elif not student_number or len(student_number) > 40:
            error = "Enter your student identifier."
        elif not 12 <= len(password) <= 256:
            error = "Choose a password between 12 and 256 characters."
        if not error:
            db = get_db()
            try:
                with db:
                    cursor = db.execute("INSERT INTO users (email, password_hash, role) VALUES (?, ?, 'student')", (email, generate_password_hash(password)))
                    user_id = cursor.lastrowid
                    db.execute("INSERT INTO student_profiles (user_id, student_number, full_name, department) VALUES (?, ?, ?, ?)", (user_id, student_number, name, department[:120]))
                    db.execute("INSERT INTO audit_logs (actor_id, action, entity_type, entity_id) VALUES (?, 'student_registered', 'user', ?)", (user_id, user_id))
            except Exception:
                error = "That email or student identifier is already registered."
        if error:
            flash(error, "error")
        else:
            session.clear()
            session["user_id"] = user_id
            session.permanent = True
            flash("Your student account is ready.", "success")
            return redirect(url_for("portals.dashboard"))
    return render_template("auth/register.html")


@auth.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("portals.dashboard"))
    target = _valid_local_next(request.args.get("next") or request.form.get("next"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        valid = user is not None and check_password_hash(user["password_hash"], password)
        if not valid or not user["is_active"]:
            get_db().execute("INSERT INTO audit_logs (actor_id, action, entity_type, changes_json) VALUES (?, 'login_failed', 'session', '{}')", (user["id"] if user else None,))
            get_db().commit()
            flash("Email or password was not recognized.", "error")
        else:
            get_db().execute("INSERT INTO audit_logs (actor_id, action, entity_type, entity_id) VALUES (?, 'login', 'user', ?)", (user["id"], user["id"]))
            get_db().commit()
            session.clear()
            session["user_id"] = user["id"]
            session.permanent = True
            return redirect(target or url_for("portals.dashboard"))
    return render_template("auth/login.html", next_url=target or "")


@auth.post("/logout")
def logout():
    if g.user:
        get_db().execute("INSERT INTO audit_logs (actor_id, action, entity_type, entity_id) VALUES (?, 'logout', 'user', ?)", (g.user["id"], g.user["id"]))
        get_db().commit()
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("web.home"))


@auth.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if g.user["role"] == "admin":
        return redirect(url_for("portals.admin_dashboard"))
    table = "student_profiles" if g.user["role"] == "student" else "faculty_profiles"
    profile = get_db().execute(f"SELECT * FROM {table} WHERE user_id=?", (g.user["id"],)).fetchone()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        department = request.form.get("department", "").strip()
        if not full_name or len(full_name) > 120 or len(department) > 120:
            flash("Enter a name of up to 120 characters and a department up to 120 characters.", "error")
        else:
            get_db().execute(f"UPDATE {table} SET full_name=?, department=? WHERE user_id=?", (full_name, department, g.user["id"]))
            get_db().execute("INSERT INTO audit_logs (actor_id, action, entity_type, entity_id) VALUES (?, 'profile_updated', 'user', ?)", (g.user["id"], g.user["id"]))
            get_db().commit()
            flash("Profile updated.", "success")
            return redirect(url_for("auth.profile"))
    return render_template("auth/profile.html", profile=profile)


@auth.route("/password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirmation = request.form.get("confirm_password", "")
        row = get_db().execute("SELECT password_hash FROM users WHERE id=?", (g.user["id"],)).fetchone()
        if not check_password_hash(row["password_hash"], current_password):
            flash("Current password was not recognized.", "error")
        elif not 12 <= len(new_password) <= 256:
            flash("Choose a new password between 12 and 256 characters.", "error")
        elif new_password != confirmation:
            flash("The new password confirmation does not match.", "error")
        else:
            db = get_db()
            db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(new_password), g.user["id"]))
            db.execute("INSERT INTO audit_logs (actor_id, action, entity_type, entity_id) VALUES (?, 'password_changed', 'user', ?)", (g.user["id"], g.user["id"]))
            db.commit()
            role_user_id = g.user["id"]
            session.clear()
            session["user_id"] = role_user_id
            session.permanent = True
            flash("Password updated.", "success")
            return redirect(url_for("portals.dashboard"))
    return render_template("auth/password.html")

