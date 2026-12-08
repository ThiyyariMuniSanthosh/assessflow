from tests.helpers import add_user, login, token
from models.database import get_db


def test_expired_attempt_is_automatically_submitted(app):
    add_user(app, "timed-student@example.edu", "student", name="Taylor Student", identifier="ST-TIME")
    with app.app_context():
        db = get_db()
        exam_id = db.execute("INSERT INTO examinations (name, status, duration_minutes) VALUES ('Short exam', 'scheduled', 1)").lastrowid
        db.execute("INSERT INTO questions (examination_id, question_type, prompt, marks) VALUES (?, 'descriptive', 'Write one sentence.', 1)", (exam_id,))
        attempt_id = db.execute("INSERT INTO examination_attempts (examination_id, student_id, started_at) VALUES (?, (SELECT id FROM users WHERE email='timed-student@example.edu'), datetime('now','-3 minutes'))", (exam_id,)).lastrowid
        db.commit()

    client = app.test_client()
    assert login(client, "timed-student@example.edu").status_code == 302
    response = client.get(f"/exams/attempt/{attempt_id}")
    assert response.status_code == 302
    with app.app_context():
        attempt = get_db().execute("SELECT status FROM examination_attempts WHERE id=?", (attempt_id,)).fetchone()
        audit = get_db().execute("SELECT action FROM audit_logs WHERE entity_id=? ORDER BY id DESC LIMIT 1", (attempt_id,)).fetchone()
    assert attempt["status"] == "submitted"
    assert audit["action"] == "automatic_submission"


def test_student_cannot_edit_submitted_attempt(app):
    user_id = add_user(app, "locked-student@example.edu", "student", name="Morgan Student", identifier="ST-LOCK")
    with app.app_context():
        db = get_db()
        exam_id = db.execute("INSERT INTO examinations (name, status) VALUES ('Closed exam', 'completed')").lastrowid
        attempt_id = db.execute("INSERT INTO examination_attempts (examination_id, student_id, status) VALUES (?, ?, 'submitted')", (exam_id, user_id)).lastrowid
        db.commit()
    client = app.test_client()
    assert login(client, "locked-student@example.edu").status_code == 302
    csrf = token(client, f"/exams/attempt/{attempt_id}")
    response = client.post(f"/exams/attempt/{attempt_id}", data={"csrf_token": csrf, "action": "submit"})
    assert response.status_code == 409

