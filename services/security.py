"""Session authentication, authorization and CSRF helpers."""

import secrets
from functools import wraps

from flask import abort, g, redirect, request, session, url_for

from models.database import get_db


def load_user():
    user_id = session.get("user_id")
    g.user = get_db().execute(
        "SELECT id, email, role, is_active FROM users WHERE id = ?", (user_id,)
    ).fetchone() if user_id else None
    if g.user is not None and not g.user["is_active"]:
        session.clear()
        g.user = None


def csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def csrf_protect():
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        supplied = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
        expected = session.get("csrf_token")
        if not expected or not supplied or not secrets.compare_digest(supplied, expected):
            abort(400, description="The form expired or could not be verified. Reload and try again.")


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def roles_required(*roles):
    def decorate(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if g.user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorate

