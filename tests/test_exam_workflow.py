from tests.helpers import add_user, login, token
from models.database import get_db


def test_exam_creation_submission_grading_and_result_publication(app):
    faculty_id = add_user(app, "faculty@example.edu", "faculty", name="Casey Faculty", identifier="FAC-1")
    student_id = add_user(app, "student@example.edu", "student", name="Jamie Student", identifier="ST-1")
    with app.app_context():
        db = get_db()
        subject_id = db.execute("INSERT INTO subjects (code, name) VALUES ('BIO-1', 'Biology')").lastrowid
        db.commit()

    faculty = app.test_client()
    assert login(faculty, "faculty@example.edu").status_code == 302
    csrf = token(faculty, "/exams/new")
    created = faculty.post("/exams/new", data={
        "csrf_token": csrf, "name": "Biology assessment", "subject_id": subject_id,
        "duration_minutes": "30", "instructions": "Answer both questions.",
    })
    exam_id = int(created.location.rsplit("/", 1)[1])

    csrf = token(faculty, f"/exams/{exam_id}")
    faculty.post(f"/exams/{exam_id}", data={
        "csrf_token": csrf, "action": "add_question", "question_type": "mcq",
        "prompt": "Which is a mammal?", "marks": "2", "option_1": "Whale", "option_2": "Trout",
        "correct_options": "1",
    })
    csrf = token(faculty, f"/exams/{exam_id}")
    faculty.post(f"/exams/{exam_id}", data={
        "csrf_token": csrf, "action": "add_question", "question_type": "descriptive",
        "prompt": "Explain one adaptation.", "marks": "3", "criterion_1": "Scientific accuracy",
        "criterion_marks_1": "1.5", "criterion_2": "Reasoning", "criterion_marks_2": "1.5",
    })
    csrf = token(faculty, f"/exams/{exam_id}")
    published = faculty.post(f"/exams/{exam_id}", data={"csrf_token": csrf, "action": "publish_exam"})
    assert published.status_code == 302

    student = app.test_client()
    assert login(student, "student@example.edu").status_code == 302
    csrf = token(student, "/student")
    started = student.post(f"/exams/{exam_id}/start", data={"csrf_token": csrf})
    attempt_id = int(started.location.split("/")[3])
    with app.app_context():
        db = get_db()
        question_rows = db.execute("SELECT id, question_type FROM questions WHERE examination_id=? ORDER BY id", (exam_id,)).fetchall()
        correct_option = db.execute("SELECT id FROM question_options WHERE question_id=? AND is_correct=1", (question_rows[0]["id"],)).fetchone()[0]
    assert b"Answer key" not in student.get(started.location).data

    csrf = token(student, started.location)
    submitted = student.post(started.location, data={
        "csrf_token": csrf, "action": "submit", f"q_{question_rows[0]['id']}": str(correct_option),
        f"q_{question_rows[1]['id']}": "Adaptations help organisms survive in their environment.",
    })
    assert submitted.status_code == 302
    csrf = token(student, started.location)
    duplicate = student.post(started.location, data={"csrf_token": csrf, "action": "submit"})
    assert duplicate.status_code == 409

    csrf = token(faculty, f"/exams/{exam_id}")
    faculty.post(f"/exams/{exam_id}", data={"csrf_token": csrf, "action": "close_exam"})
    csrf = token(faculty, f"/exams/attempt/{attempt_id}/evaluate")
    evaluation = faculty.post(f"/exams/attempt/{attempt_id}/evaluate", data={
        "csrf_token": csrf, "question_id": question_rows[1]["id"], "criterion_1": "1.5",
        "criterion_2": "1", "feedback": "Clear explanation.",
    })
    assert evaluation.status_code == 302
    csrf = token(faculty, f"/exams/{exam_id}")
    result_publish = faculty.post(f"/exams/{exam_id}", data={"csrf_token": csrf, "action": "publish_results"})
    assert result_publish.status_code == 200

    with app.app_context():
        result = get_db().execute("SELECT * FROM published_results WHERE attempt_id=?", (attempt_id,)).fetchone()
        assert result["total_marks"] == 4.5
        assert result["percentage"] == 90
        assert result["grade"] == "A"
    assert b"4.5 / 5.0" in student.get(f"/exams/attempt/{attempt_id}/result").data

    csrf = token(student, f"/exams/attempt/{attempt_id}/result")
    requested = student.post(f"/exams/attempt/{attempt_id}/reevaluation", data={
        "csrf_token": csrf, "reason": "Please review the reasoning criterion.",
    })
    assert requested.status_code == 302
    with app.app_context():
        request_id = get_db().execute("SELECT id FROM reevaluation_requests WHERE attempt_id=?", (attempt_id,)).fetchone()[0]
    csrf = token(faculty, f"/exams/{exam_id}/submissions")
    revised = faculty.post(f"/exams/reevaluation/{request_id}/review", data={
        "csrf_token": csrf, "decision": "approved", "explanation": "Reviewed against the rubric.", "revised_marks": "4",
    })
    assert revised.status_code == 302
    with app.app_context():
        result = get_db().execute("SELECT total_marks, percentage, grade FROM published_results WHERE attempt_id=?", (attempt_id,)).fetchone()
        reevaluation = get_db().execute("SELECT old_marks, revised_marks, status FROM reevaluation_requests WHERE id=?", (request_id,)).fetchone()
    assert tuple(result) == (4.0, 80.0, "B")
    assert tuple(reevaluation) == (4.5, 4.0, "approved")

