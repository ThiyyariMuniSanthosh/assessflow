from werkzeug.security import generate_password_hash

from models.database import get_db


def token(client, path):
    client.get(path, follow_redirects=True)
    with client.session_transaction() as session:
        return session["csrf_token"]


def add_user(app, email, role, *, name, identifier):
    with app.app_context():
        db = get_db()
        cursor = db.execute("INSERT INTO users (email, password_hash, role) VALUES (?, ?, ?)", (email, generate_password_hash("correct-horse-battery-7!"), role))
        user_id = cursor.lastrowid
        table, id_column = ("student_profiles", "student_number") if role == "student" else ("faculty_profiles", "faculty_number")
        db.execute(f"INSERT INTO {table} (user_id, {id_column}, full_name, department) VALUES (?, ?, ?, 'Science')", (user_id, identifier, name))
        db.commit()
        return user_id


def login(client, email):
    csrf = token(client, "/auth/login")
    return client.post("/auth/login", data={"csrf_token": csrf, "email": email, "password": "correct-horse-battery-7!"}, follow_redirects=False)

