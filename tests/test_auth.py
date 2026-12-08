from models.database import get_db
from tests.helpers import add_user, login, token
from werkzeug.security import check_password_hash


def test_student_registration_hashes_password_and_creates_profile(client, app):
    csrf = token(client, "/auth/register")
    response = client.post("/auth/register", data={
        "csrf_token": csrf, "full_name": "Alex Student", "email": "alex@example.edu",
        "student_number": "ST-100", "department": "Science", "password": "correct-horse-battery-7!",
    })
    assert response.status_code == 302
    with app.app_context():
        user = get_db().execute("SELECT * FROM users WHERE email='alex@example.edu'").fetchone()
        profile = get_db().execute("SELECT * FROM student_profiles WHERE user_id=?", (user["id"],)).fetchone()
    assert user["role"] == "student"
    assert user["password_hash"] != "correct-horse-battery-7!"
    assert profile["student_number"] == "ST-100"


def test_csrf_is_required_for_post(client):
    response = client.post("/auth/login", data={"email": "nobody@example.edu", "password": "whatever"})
    assert response.status_code == 400


def test_role_authorization_prevents_portal_access(client, app):
    add_user(app, "student@example.edu", "student", name="Sam Student", identifier="ST-101")
    assert login(client, "student@example.edu").status_code == 302
    assert client.get("/student").status_code == 200
    assert client.get("/faculty").status_code == 403
    assert client.get("/admin").status_code == 403


def test_faculty_and_admin_accounts_have_no_public_registration(client):
    response = client.get("/auth/register")
    assert response.status_code == 200
    assert b"Create faculty account" not in response.data
    assert b'name="role"' not in response.data


def test_password_change_verifies_current_and_hashes_new_password(client, app):
    add_user(app, "password-change@example.edu", "student", name="Riley Student", identifier="ST-PASS")
    assert login(client, "password-change@example.edu").status_code == 302
    csrf = token(client, "/auth/password")
    response = client.post("/auth/password", data={
        "csrf_token": csrf, "current_password": "correct-horse-battery-7!",
        "new_password": "a-new-unique-password-55!", "confirm_password": "a-new-unique-password-55!",
    })
    assert response.status_code == 302
    with app.app_context():
        row = get_db().execute("SELECT password_hash FROM users WHERE email='password-change@example.edu'").fetchone()
    assert check_password_hash(row["password_hash"], "a-new-unique-password-55!")


def test_administrator_can_only_be_provisioned_from_cli(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=["provision-admin", "--email", "admin@example.edu", "--name", "Campus Administrator"], input="safe-admin-password-874!\nsafe-admin-password-874!\n")
    assert result.exit_code == 0
    assert "Administrator account created." in result.output
    with app.app_context():
        row = get_db().execute("SELECT role, password_hash FROM users WHERE email='admin@example.edu'").fetchone()
    assert row["role"] == "admin"
    assert check_password_hash(row["password_hash"], "safe-admin-password-874!")

