from tests.helpers import add_user, login, token
from models.database import get_db


def test_faculty_can_reuse_question_bank_items_in_drafts(app):
    add_user(app, "bank-faculty@example.edu", "faculty", name="Robin Faculty", identifier="FAC-BANK")
    client = app.test_client()
    assert login(client, "bank-faculty@example.edu").status_code == 302
    csrf = token(client, "/exams/bank")
    created = client.post("/exams/bank", data={
        "csrf_token": csrf, "question_type": "mcq", "prompt": "Which is a planet?", "marks": "2",
        "option_1": "Mars", "option_2": "Moon", "correct_options": "1",
    })
    assert created.status_code == 302
    with app.app_context():
        db = get_db()
        bank_id = db.execute("SELECT id FROM question_bank_questions WHERE prompt='Which is a planet?'").fetchone()[0]
        bank_option_count = db.execute("SELECT COUNT(*) FROM question_bank_options WHERE bank_question_id=?", (bank_id,)).fetchone()[0]
    assert bank_option_count == 2

    csrf = token(client, "/exams/new")
    created_exam = client.post("/exams/new", data={"csrf_token": csrf, "name": "Bank exam", "duration_minutes": "45"})
    exam_id = int(created_exam.location.rsplit("/", 1)[1])
    csrf = token(client, f"/exams/{exam_id}")
    client.post(f"/exams/{exam_id}", data={"csrf_token": csrf, "action": "add_bank_question", "bank_question_id": str(bank_id)})
    with app.app_context():
        db = get_db()
        question = db.execute("SELECT id FROM questions WHERE examination_id=?", (exam_id,)).fetchone()
        option_count = db.execute("SELECT COUNT(*) FROM question_options WHERE question_id=?", (question["id"],)).fetchone()[0]
        correct_count = db.execute("SELECT COUNT(*) FROM question_options WHERE question_id=? AND is_correct=1", (question["id"],)).fetchone()[0]
    assert option_count == 2
    assert correct_count == 1

