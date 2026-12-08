"""Examination authoring, candidate attempts and faculty evaluation."""

from datetime import datetime, timezone, timedelta
import json

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from models.database import get_db
from services.security import roles_required

exams = Blueprint("exams", __name__, url_prefix="/exams")
QUESTION_TYPES = {"mcq", "multiple_select", "true_false", "descriptive"}


def _authorized_exam(examination_id):
    exam = get_db().execute("SELECT * FROM examinations WHERE id=?", (examination_id,)).fetchone()
    if not exam:
        abort(404)
    if g.user["role"] == "faculty" and exam["faculty_id"] != g.user["id"]:
        abort(403)
    return exam


def _audit(action, entity, entity_id, changes=None):
    get_db().execute("INSERT INTO audit_logs (actor_id, action, entity_type, entity_id, changes_json) VALUES (?, ?, ?, ?, ?)", (g.user["id"], action, entity, entity_id, json.dumps(changes or {}, separators=(",", ":"))))


@exams.route("/new", methods=["GET", "POST"])
@roles_required("faculty", "admin")
def create_exam():
    db = get_db()
    subjects = db.execute("SELECT * FROM subjects WHERE is_active=1 ORDER BY name").fetchall()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        subject_id = request.form.get("subject_id", type=int)
        duration = request.form.get("duration_minutes", type=int)
        starts_at = request.form.get("starts_at", "").strip() or None
        ends_at = request.form.get("ends_at", "").strip() or None
        instructions = request.form.get("instructions", "").strip()
        penalty = request.form.get("negative_mark_value", type=float)
        if not name or len(name) > 160 or duration is None or not 1 <= duration <= 600 or (penalty is not None and not 0 <= penalty <= 1000):
            flash("Enter a name and a duration from 1 to 600 minutes.", "error")
        elif subject_id and not db.execute("SELECT 1 FROM subjects WHERE id=? AND is_active=1", (subject_id,)).fetchone():
            flash("Choose an active subject.", "error")
        elif starts_at and ends_at and starts_at >= ends_at:
            flash("The availability end must be after the start.", "error")
        else:
            cursor = db.execute("""INSERT INTO examinations
                (name, faculty_id, subject_id, instructions, duration_minutes, starts_at, ends_at,
                 scheduled_at, negative_marking, negative_mark_value)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (name, g.user["id"], subject_id, instructions, duration, starts_at, ends_at, starts_at,
                 int(request.form.get("negative_marking") == "on"), penalty or 0))
            _audit("examination_created", "examination", cursor.lastrowid)
            db.commit()
            return redirect(url_for("exams.manage_exam", exam_id=cursor.lastrowid))
    return render_template("exams/create.html", subjects=subjects)


@exams.route("/<int:exam_id>", methods=["GET", "POST"])
@roles_required("faculty", "admin")
def manage_exam(exam_id):
    exam = _authorized_exam(exam_id)
    db = get_db()
    if request.method == "POST":
        if request.form.get("action") == "add_question":
            if exam["status"] != "draft":
                abort(409)
            kind = request.form.get("question_type", "")
            prompt = request.form.get("prompt", "").strip()
            marks = request.form.get("marks", type=float)
            if kind not in QUESTION_TYPES or not prompt or len(prompt) > 5000 or marks is None or not 0 < marks <= 1000:
                flash("Provide a valid question, type and positive mark value.", "error")
            else:
                cur = db.execute("INSERT INTO questions (examination_id, question_type, prompt, marks, sort_order) VALUES (?, ?, ?, ?, (SELECT COALESCE(MAX(sort_order), -1)+1 FROM questions WHERE examination_id=?))", (exam_id, kind, prompt, marks, exam_id))
                qid = cur.lastrowid
                if kind in {"mcq", "multiple_select"}:
                    texts = [request.form.get(f"option_{i}", "").strip() for i in range(1, 7)]
                    options = [(index + 1, text) for index, text in enumerate(texts) if text]
                elif kind == "true_false":
                    options = [(1, "True"), (2, "False")]
                else:
                    options = []
                correct = set(request.form.getlist("correct_options"))
                if kind in {"mcq", "multiple_select"} and (len(options) < 2 or not correct or not correct.issubset({str(index) for index, _ in options})):
                    db.execute("DELETE FROM questions WHERE id=?", (qid,))
                    flash("Add at least two options and mark the correct answer.", "error")
                elif kind == "mcq" and len(correct) != 1:
                    db.execute("DELETE FROM questions WHERE id=?", (qid,))
                    flash("A multiple choice question must have exactly one correct option.", "error")
                else:
                    rubric = []
                    rubric_error = False
                    if kind == "descriptive":
                        for i in range(1, 5):
                            criterion = request.form.get(f"criterion_{i}", "").strip()
                            criterion_marks = request.form.get(f"criterion_marks_{i}", type=float)
                            if criterion or criterion_marks:
                                if not criterion or criterion_marks is None or criterion_marks <= 0:
                                    rubric_error = True
                                else:
                                    rubric.append((criterion, criterion_marks))
                        if sum(item[1] for item in rubric) > marks:
                            rubric_error = True
                    if rubric_error:
                        db.execute("DELETE FROM questions WHERE id=?", (qid,))
                        flash("Rubric rows need a criterion and positive marks; their total cannot exceed question marks.", "error")
                    else:
                        for index, text in options:
                            db.execute("INSERT INTO question_options (question_id, option_text, is_correct, sort_order) VALUES (?, ?, ?, ?)", (qid, text, int(str(index) in correct), index))
                        if kind == "true_false" and len(correct) != 1:
                            db.execute("DELETE FROM questions WHERE id=?", (qid,))
                            flash("Choose exactly one correct answer.", "error")
                        else:
                            for index, (criterion, criterion_marks) in enumerate(rubric):
                                db.execute("INSERT INTO grading_rubrics (question_id, criterion, max_marks, sort_order) VALUES (?, ?, ?, ?)", (qid, criterion, criterion_marks, index))
                            _audit("question_added", "question", qid, {"type": kind, "marks": marks})
                            db.commit()
                            flash("Question added.", "success")
        elif request.form.get("action") == "add_bank_question":
            if exam["status"] != "draft":
                abort(409)
            bank_id = request.form.get("bank_question_id", type=int)
            if g.user["role"] == "admin":
                bank_item = db.execute("SELECT * FROM question_bank_questions WHERE id=?", (bank_id,)).fetchone()
            else:
                bank_item = db.execute("SELECT * FROM question_bank_questions WHERE id=? AND author_id=?", (bank_id, g.user["id"])).fetchone()
            if not bank_item:
                abort(404)
            cur = db.execute("INSERT INTO questions (examination_id, question_type, prompt, marks, sort_order) VALUES (?, ?, ?, ?, (SELECT COALESCE(MAX(sort_order), -1)+1 FROM questions WHERE examination_id=?))", (exam_id, bank_item["question_type"], bank_item["prompt"], bank_item["marks"], exam_id))
            question_id = cur.lastrowid
            bank_options = db.execute("SELECT * FROM question_bank_options WHERE bank_question_id=? ORDER BY sort_order", (bank_id,)).fetchall()
            for option in bank_options:
                db.execute("INSERT INTO question_options (question_id, option_text, is_correct, sort_order) VALUES (?, ?, ?, ?)", (question_id, option["option_text"], option["is_correct"], option["sort_order"]))
            bank_rubrics = db.execute("SELECT * FROM question_bank_rubrics WHERE bank_question_id=? ORDER BY sort_order", (bank_id,)).fetchall()
            for rubric in bank_rubrics:
                db.execute("INSERT INTO grading_rubrics (question_id, criterion, max_marks, sort_order) VALUES (?, ?, ?, ?)", (question_id, rubric["criterion"], rubric["max_marks"], rubric["sort_order"]))
            _audit("bank_question_added_to_exam", "question", question_id, {"bank_question_id": bank_id})
            db.commit()
            flash("Question copied from your bank.", "success")
        elif request.form.get("action") == "publish_exam":
            questions = db.execute("SELECT id, question_type FROM questions WHERE examination_id=?", (exam_id,)).fetchall()
            invalid = False
            for question in questions:
                correct_count = db.execute("SELECT COUNT(*) FROM question_options WHERE question_id=? AND is_correct=1", (question["id"],)).fetchone()[0]
                if question["question_type"] != "descriptive" and correct_count == 0:
                    invalid = True
            if exam["status"] != "draft" or not questions or invalid:
                flash("Add complete questions before publishing this draft.", "error")
            else:
                total = db.execute("SELECT COALESCE(SUM(marks),0) FROM questions WHERE examination_id=?", (exam_id,)).fetchone()[0]
                db.execute("UPDATE examinations SET status='scheduled', total_marks=? WHERE id=?", (total, exam_id))
                _audit("examination_published", "examination", exam_id, {"total_marks": total})
                db.commit()
                flash("Examination published.", "success")
                return redirect(url_for("exams.manage_exam", exam_id=exam_id))
        elif request.form.get("action") == "publish_results":
            if exam["status"] != "completed":
                flash("Close the examination before publishing results.", "error")
            else:
                published, pending = _publish_results(exam)
                db.commit()
                flash(f"Published {published} result(s); {pending} attempt(s) still need descriptive evaluation.", "success" if published else "error")
        elif request.form.get("action") == "close_exam":
            db.execute("UPDATE examinations SET status='completed' WHERE id=? AND status='scheduled'", (exam_id,))
            active_attempts = db.execute("SELECT id FROM examination_attempts WHERE examination_id=? AND status='in_progress'", (exam_id,)).fetchall()
            db.execute("UPDATE examination_attempts SET status='submitted', submitted_at=CURRENT_TIMESTAMP WHERE examination_id=? AND status='in_progress'", (exam_id,))
            for active_attempt in active_attempts:
                _audit("automatic_submission", "attempt", active_attempt["id"], {"reason": "examination_closed"})
            _audit("examination_closed", "examination", exam_id)
            db.commit()
            flash("Examination closed.", "success")
    exam = db.execute("SELECT * FROM examinations WHERE id=?", (exam_id,)).fetchone()
    questions = db.execute("SELECT * FROM questions WHERE examination_id=? ORDER BY sort_order, id", (exam_id,)).fetchall()
    q_options = {q["id"]: db.execute("SELECT id, option_text, is_correct FROM question_options WHERE question_id=? ORDER BY sort_order", (q["id"],)).fetchall() for q in questions}
    q_rubrics = {q["id"]: db.execute("SELECT * FROM grading_rubrics WHERE question_id=? ORDER BY sort_order", (q["id"],)).fetchall() for q in questions}
    attempts = db.execute("SELECT a.*, p.student_number, p.full_name FROM examination_attempts a JOIN student_profiles p ON p.user_id=a.student_id WHERE a.examination_id=? ORDER BY a.started_at DESC", (exam_id,)).fetchall()
    bank_items = db.execute("SELECT id, prompt, question_type, marks FROM question_bank_questions WHERE author_id=? ORDER BY created_at DESC", (g.user["id"],)).fetchall() if g.user["role"] != "admin" else db.execute("SELECT id, prompt, question_type, marks FROM question_bank_questions ORDER BY created_at DESC").fetchall()
    return render_template("exams/manage.html", examination=exam, questions=questions, options=q_options, rubrics=q_rubrics, attempts=attempts, bank_items=bank_items)


@exams.post("/<int:exam_id>/questions/<int:question_id>/delete")
@roles_required("faculty", "admin")
def delete_exam_question(exam_id, question_id):
    exam = _authorized_exam(exam_id)
    if exam["status"] != "draft":
        abort(409)
    db = get_db()
    question = db.execute("SELECT id FROM questions WHERE id=? AND examination_id=?", (question_id, exam_id)).fetchone()
    if not question:
        abort(404)
    db.execute("DELETE FROM questions WHERE id=?", (question_id,))
    _audit("question_removed", "question", question_id)
    db.commit()
    flash("Question removed from the draft.", "success")
    return redirect(url_for("exams.manage_exam", exam_id=exam_id))


@exams.route("/bank", methods=["GET", "POST"])
@roles_required("faculty", "admin")
def question_bank():
    db = get_db()
    if request.method == "POST":
        kind = request.form.get("question_type", "")
        prompt = request.form.get("prompt", "").strip()
        marks = request.form.get("marks", type=float)
        if kind not in QUESTION_TYPES or not prompt or marks is None or not 0 < marks <= 1000:
            flash("Enter a valid question, type and positive mark value.", "error")
        else:
            if kind in {"mcq", "multiple_select"}:
                texts = [request.form.get(f"option_{i}", "").strip() for i in range(1, 7)]
                options = [(index + 1, text) for index, text in enumerate(texts) if text]
            elif kind == "true_false":
                options = [(1, "True"), (2, "False")]
            else:
                options = []
            correct = set(request.form.getlist("correct_options"))
            if kind in {"mcq", "multiple_select"} and (len(options) < 2 or not correct or not correct.issubset({str(index) for index, _ in options})):
                flash("Add at least two options and choose the correct answer(s).", "error")
            elif kind == "mcq" and len(correct) != 1:
                flash("A multiple choice question must have one correct option.", "error")
            elif kind == "true_false" and len(correct) != 1:
                flash("Choose exactly one correct answer.", "error")
            else:
                cursor = db.execute("INSERT INTO question_bank_questions (author_id, question_type, prompt, marks) VALUES (?, ?, ?, ?)", (g.user["id"], kind, prompt, marks))
                bank_id = cursor.lastrowid
                db.executemany("INSERT INTO question_bank_options (bank_question_id, option_text, is_correct, sort_order) VALUES (?, ?, ?, ?)", [(bank_id, text, int(str(index) in correct), index) for index, text in options])
                if kind == "descriptive":
                    for i in range(1, 5):
                        criterion = request.form.get(f"criterion_{i}", "").strip()
                        criterion_marks = request.form.get(f"criterion_marks_{i}", type=float)
                        if criterion and criterion_marks and criterion_marks > 0:
                            db.execute("INSERT INTO question_bank_rubrics (bank_question_id, criterion, max_marks, sort_order) VALUES (?, ?, ?, ?)", (bank_id, criterion, criterion_marks, i))
                db.execute("INSERT INTO audit_logs (actor_id, action, entity_type, entity_id) VALUES (?, 'bank_question_created', 'question_bank_question', ?)", (g.user["id"], bank_id))
                db.commit()
                flash("Question added to your bank.", "success")
        return redirect(url_for("exams.question_bank"))
    if g.user["role"] == "admin":
        questions = db.execute("SELECT b.*, u.email AS author_email FROM question_bank_questions b JOIN users u ON u.id=b.author_id ORDER BY b.created_at DESC").fetchall()
    else:
        questions = db.execute("SELECT * FROM question_bank_questions WHERE author_id=? ORDER BY created_at DESC", (g.user["id"],)).fetchall()
    details = {item["id"]: {"options": db.execute("SELECT * FROM question_bank_options WHERE bank_question_id=? ORDER BY sort_order", (item["id"],)).fetchall(), "rubrics": db.execute("SELECT * FROM question_bank_rubrics WHERE bank_question_id=? ORDER BY sort_order", (item["id"],)).fetchall()} for item in questions}
    return render_template("exams/bank.html", questions=questions, details=details)


@exams.post("/bank/<int:bank_id>/delete")
@roles_required("faculty", "admin")
def delete_bank_question(bank_id):
    db = get_db()
    if g.user["role"] == "admin":
        question = db.execute("SELECT id FROM question_bank_questions WHERE id=?", (bank_id,)).fetchone()
    else:
        question = db.execute("SELECT id FROM question_bank_questions WHERE id=? AND author_id=?", (bank_id, g.user["id"])).fetchone()
    if not question:
        abort(404)
    db.execute("DELETE FROM question_bank_questions WHERE id=?", (bank_id,))
    db.execute("INSERT INTO audit_logs (actor_id, action, entity_type, entity_id) VALUES (?, 'bank_question_deleted', 'question_bank_question', ?)", (g.user["id"], bank_id))
    db.commit()
    flash("Question removed from bank.", "success")
    return redirect(url_for("exams.question_bank"))


def _publish_results(exam):
    db = get_db()
    attempts = db.execute("SELECT * FROM examination_attempts WHERE examination_id=? AND status IN ('submitted','evaluated')", (exam["id"],)).fetchall()
    published = pending = 0
    questions = db.execute("SELECT * FROM questions WHERE examination_id=? ORDER BY id", (exam["id"],)).fetchall()
    for attempt in attempts:
        total = 0.0
        complete = True
        for question in questions:
            answer = db.execute("SELECT * FROM student_answers WHERE attempt_id=? AND question_id=?", (attempt["id"], question["id"])).fetchone()
            if question["question_type"] == "descriptive":
                evaluation = db.execute("SELECT marks_awarded FROM evaluations WHERE attempt_id=? AND question_id=? ORDER BY id DESC LIMIT 1", (attempt["id"], question["id"])).fetchone()
                if evaluation is None:
                    complete = False
                else:
                    total += evaluation["marks_awarded"]
            else:
                selected = {row[0] for row in db.execute("SELECT option_id FROM selected_answers WHERE answer_id=?", (answer["id"],)).fetchall()} if answer else set()
                correct = {row[0] for row in db.execute("SELECT id FROM question_options WHERE question_id=? AND is_correct=1", (question["id"],)).fetchall()}
                if selected and selected == correct:
                    total += question["marks"]
                elif selected and exam["negative_marking"]:
                    total -= exam["negative_mark_value"]
        if not complete:
            pending += 1
            continue
        total = max(0.0, min(float(exam["total_marks"]), total))
        percentage = 100 * total / exam["total_marks"] if exam["total_marks"] else 0
        grade_row = db.execute("SELECT grade FROM grade_boundaries WHERE minimum_percentage<=? ORDER BY minimum_percentage DESC LIMIT 1", (percentage,)).fetchone()
        grade = grade_row["grade"] if grade_row else "F"
        db.execute("INSERT INTO published_results (attempt_id, total_marks, percentage, grade, published_at) VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP) ON CONFLICT(attempt_id) DO UPDATE SET total_marks=excluded.total_marks, percentage=excluded.percentage, grade=excluded.grade, published_at=CURRENT_TIMESTAMP", (attempt["id"], total, percentage, grade))
        db.execute("UPDATE examination_attempts SET status='evaluated' WHERE id=?", (attempt["id"],))
        _audit("result_published", "attempt", attempt["id"], {"total_marks": total, "grade": grade})
        published += 1
    return published, pending


@exams.get("/<int:exam_id>/submissions")
@roles_required("faculty", "admin")
def submissions(exam_id):
    exam = _authorized_exam(exam_id)
    rows = get_db().execute("""SELECT a.*, p.student_number, p.full_name, r.total_marks, r.grade, r.published_at
        FROM examination_attempts a JOIN student_profiles p ON p.user_id=a.student_id
        LEFT JOIN published_results r ON r.attempt_id=a.id WHERE a.examination_id=? ORDER BY a.started_at""", (exam_id,)).fetchall()
    reevaluations = get_db().execute("""SELECT rr.*, p.full_name FROM reevaluation_requests rr
        JOIN examination_attempts a ON a.id=rr.attempt_id JOIN student_profiles p ON p.user_id=rr.student_id
        WHERE a.examination_id=? ORDER BY CASE rr.status WHEN 'pending' THEN 0 ELSE 1 END, rr.created_at DESC""", (exam_id,)).fetchall()
    return render_template("exams/submissions.html", examination=exam, attempts=rows, reevaluations=reevaluations)


@exams.route("/attempt/<int:attempt_id>", methods=["GET", "POST"])
@roles_required("student")
def take_exam(attempt_id):
    db = get_db()
    attempt = db.execute("SELECT * FROM examination_attempts WHERE id=? AND student_id=?", (attempt_id, g.user["id"])).fetchone()
    if not attempt:
        abort(404)
    exam = db.execute("SELECT * FROM examinations WHERE id=?", (attempt["examination_id"],)).fetchone()
    deadline = datetime.strptime(attempt["started_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    deadline += timedelta(minutes=exam["duration_minutes"])
    now = datetime.now(timezone.utc)
    if attempt["status"] == "in_progress" and now >= deadline and request.method == "GET":
        db.execute("UPDATE examination_attempts SET status='submitted', submitted_at=CURRENT_TIMESTAMP WHERE id=?", (attempt_id,))
        _audit("automatic_submission", "attempt", attempt_id, {"reason": "attempt_deadline"})
        db.commit()
        attempt = db.execute("SELECT * FROM examination_attempts WHERE id=?", (attempt_id,)).fetchone()
    if request.method == "POST":
        if attempt["status"] != "in_progress":
            abort(409)
        timed_out = datetime.now(timezone.utc) >= deadline
        questions = db.execute("SELECT * FROM questions WHERE examination_id=? ORDER BY sort_order, id", (exam["id"],)).fetchall()
        with db:
            for question in questions:
                key = f"q_{question['id']}"
                raw_values = request.form.getlist(key)
                answer_text = raw_values[0][:20000] if question["question_type"] == "descriptive" and raw_values else ""
                answer = db.execute("INSERT INTO student_answers (attempt_id, question_id, answer_text) VALUES (?, ?, ?) ON CONFLICT(attempt_id, question_id) DO UPDATE SET answer_text=excluded.answer_text, updated_at=CURRENT_TIMESTAMP RETURNING id", (attempt_id, question["id"], answer_text)).fetchone()
                db.execute("DELETE FROM selected_answers WHERE answer_id=?", (answer[0],))
                if question["question_type"] != "descriptive":
                    allowed = {str(row[0]) for row in db.execute("SELECT id FROM question_options WHERE question_id=?", (question["id"],)).fetchall()}
                    if not set(raw_values).issubset(allowed):
                        abort(400)
                    db.executemany("INSERT INTO selected_answers (answer_id, option_id) VALUES (?, ?)", [(answer[0], int(value)) for value in set(raw_values)])
            if request.form.get("action") == "submit" or timed_out:
                db.execute("UPDATE examination_attempts SET status='submitted', submitted_at=CURRENT_TIMESTAMP WHERE id=? AND status='in_progress'", (attempt_id,))
                _audit("automatic_submission" if timed_out else "answer_submission", "attempt", attempt_id, {"reason": "attempt_deadline"} if timed_out else None)
        if request.form.get("action") == "submit" or timed_out:
            flash("Your answers were submitted.", "success")
            return redirect(url_for("exams.attempt_result", attempt_id=attempt_id))
        flash("Your answers were saved.", "success")
        return redirect(url_for("exams.take_exam", attempt_id=attempt_id))
    if attempt["status"] != "in_progress":
        return redirect(url_for("exams.attempt_result", attempt_id=attempt_id))
    questions = db.execute("SELECT * FROM questions WHERE examination_id=? ORDER BY sort_order, id", (exam["id"],)).fetchall()
    payload = []
    for question in questions:
        answer = db.execute("SELECT * FROM student_answers WHERE attempt_id=? AND question_id=?", (attempt_id, question["id"])).fetchone()
        selected = {row[0] for row in db.execute("SELECT option_id FROM selected_answers WHERE answer_id=?", (answer["id"],)).fetchall()} if answer else set()
        options = db.execute("SELECT id, option_text FROM question_options WHERE question_id=? ORDER BY sort_order", (question["id"],)).fetchall()
        payload.append({"question": question, "answer": answer, "selected": selected, "options": options})
    seconds = max(0, int((deadline - now).total_seconds()))
    return render_template("exams/attempt.html", examination=exam, attempt=attempt, questions=payload, seconds_left=seconds)


@exams.post("/<int:exam_id>/start")
@roles_required("student")
def start_exam(exam_id):
    db = get_db()
    exam = db.execute("SELECT * FROM examinations WHERE id=? AND status='scheduled'", (exam_id,)).fetchone()
    if not exam:
        abort(404)
    now_text = datetime.now().strftime("%Y-%m-%dT%H:%M")
    if (exam["starts_at"] and now_text < exam["starts_at"]) or (exam["ends_at"] and now_text > exam["ends_at"]):
        abort(403)
    try:
        cursor = db.execute("INSERT INTO examination_attempts (examination_id, student_id) VALUES (?, ?)", (exam_id, g.user["id"]))
        _audit("attempt_started", "attempt", cursor.lastrowid, {"examination_id": exam_id})
        db.commit()
    except Exception:
        db.rollback()
        existing = db.execute("SELECT id FROM examination_attempts WHERE examination_id=? AND student_id=?", (exam_id, g.user["id"])).fetchone()
        if existing:
            return redirect(url_for("exams.take_exam", attempt_id=existing["id"]))
        raise
    return redirect(url_for("exams.take_exam", attempt_id=cursor.lastrowid))


@exams.get("/attempt/<int:attempt_id>/result")
@roles_required("student")
def attempt_result(attempt_id):
    db = get_db()
    attempt = db.execute("SELECT * FROM examination_attempts WHERE id=? AND student_id=?", (attempt_id, g.user["id"])).fetchone()
    if not attempt:
        abort(404)
    result = db.execute("SELECT * FROM published_results WHERE attempt_id=? AND published_at IS NOT NULL", (attempt_id,)).fetchone()
    exam = db.execute("SELECT name, total_marks FROM examinations WHERE id=?", (attempt["examination_id"],)).fetchone()
    reevaluation = db.execute("SELECT status, old_marks, revised_marks, explanation FROM reevaluation_requests WHERE attempt_id=?", (attempt_id,)).fetchone()
    return render_template("exams/attempt_result.html", attempt=attempt, result=result, exam=exam, reevaluation=reevaluation)


@exams.route("/attempt/<int:attempt_id>/evaluate", methods=["GET", "POST"])
@roles_required("faculty", "admin")
def evaluate_attempt(attempt_id):
    db = get_db()
    attempt = db.execute("SELECT * FROM examination_attempts WHERE id=? AND status IN ('submitted','evaluated')", (attempt_id,)).fetchone()
    if not attempt:
        abort(404)
    exam = _authorized_exam(attempt["examination_id"])
    if request.method == "POST":
        question_id = request.form.get("question_id", type=int)
        marks = request.form.get("marks", type=float)
        feedback = request.form.get("feedback", "").strip()[:4000]
        question = db.execute("SELECT * FROM questions WHERE id=? AND examination_id=? AND question_type='descriptive'", (question_id, exam["id"])).fetchone()
        if not question:
            abort(404)
        rubric = db.execute("SELECT * FROM grading_rubrics WHERE question_id=? ORDER BY sort_order", (question_id,)).fetchall()
        criterion_marks = []
        validation_error = None
        if rubric:
            for criterion in rubric:
                awarded = request.form.get(f"criterion_{criterion['id']}", type=float)
                if awarded is None or not 0 <= awarded <= criterion["max_marks"]:
                    validation_error = "Enter a valid score for every rubric criterion."
                    break
                criterion_marks.append((criterion["id"], awarded))
            marks = sum(item[1] for item in criterion_marks)
            if not validation_error and marks > question["marks"]:
                validation_error = "Rubric marks exceed this question's maximum."
        elif marks is None or not 0 <= marks <= question["marks"]:
            validation_error = "Marks must be between zero and the question maximum."
        if validation_error:
            flash(validation_error, "error")
        else:
            cursor = db.execute("INSERT INTO evaluations (attempt_id, question_id, evaluator_id, marks_awarded, feedback) VALUES (?, ?, ?, ?, ?)", (attempt_id, question_id, g.user["id"], marks, feedback))
            if criterion_marks:
                db.executemany("INSERT INTO evaluation_criteria_marks (evaluation_id, rubric_id, marks_awarded) VALUES (?, ?, ?)", [(cursor.lastrowid, rubric_id, awarded) for rubric_id, awarded in criterion_marks])
            pending = db.execute("""SELECT COUNT(*) FROM questions q WHERE q.examination_id=? AND q.question_type='descriptive'
                AND NOT EXISTS (SELECT 1 FROM evaluations ev WHERE ev.attempt_id=? AND ev.question_id=q.id)""", (exam["id"], attempt_id)).fetchone()[0]
            if pending == 0:
                db.execute("UPDATE examination_attempts SET status='evaluated' WHERE id=?", (attempt_id,))
            _audit("evaluation_recorded", "attempt", attempt_id, {"question_id": question_id, "marks": marks})
            db.commit()
            flash("Evaluation saved with history.", "success")
            return redirect(url_for("exams.evaluate_attempt", attempt_id=attempt_id))
    questions = db.execute("""SELECT q.*, a.answer_text, ev.marks_awarded AS latest_marks, ev.feedback AS latest_feedback
        FROM questions q LEFT JOIN student_answers a ON a.question_id=q.id AND a.attempt_id=?
        LEFT JOIN evaluations ev ON ev.id=(SELECT MAX(id) FROM evaluations WHERE attempt_id=? AND question_id=q.id)
        WHERE q.examination_id=? AND q.question_type='descriptive' ORDER BY q.sort_order""", (attempt_id, attempt_id, exam["id"])).fetchall()
    rubric_map = {q["id"]: db.execute("SELECT * FROM grading_rubrics WHERE question_id=? ORDER BY sort_order", (q["id"],)).fetchall() for q in questions}
    history = {q["id"]: db.execute("SELECT created_at, marks_awarded, feedback FROM evaluations WHERE attempt_id=? AND question_id=? ORDER BY id", (attempt_id, q["id"])).fetchall() for q in questions}
    return render_template("exams/evaluate.html", examination=exam, attempt=attempt, questions=questions, rubrics=rubric_map, history=history)


@exams.post("/attempt/<int:attempt_id>/reevaluation")
@roles_required("student")
def request_reevaluation(attempt_id):
    db = get_db()
    attempt = db.execute("SELECT * FROM examination_attempts WHERE id=? AND student_id=?", (attempt_id, g.user["id"])).fetchone()
    result = db.execute("SELECT 1 FROM published_results WHERE attempt_id=? AND published_at IS NOT NULL", (attempt_id,)).fetchone()
    reason = request.form.get("reason", "").strip()
    if not attempt or not result:
        abort(404)
    if not reason or len(reason) > 2000:
        flash("Add a reason for the re-evaluation request.", "error")
    else:
        try:
            old_score = db.execute("SELECT total_marks FROM published_results WHERE attempt_id=?", (attempt_id,)).fetchone()[0]
            db.execute("INSERT INTO reevaluation_requests (attempt_id, student_id, reason, old_marks) VALUES (?, ?, ?, ?)", (attempt_id, g.user["id"], reason, old_score))
            _audit("reevaluation_requested", "attempt", attempt_id)
            db.commit()
            flash("Re-evaluation request submitted.", "success")
        except Exception:
            db.rollback()
            flash("A re-evaluation request already exists for this result.", "error")
    return redirect(url_for("exams.attempt_result", attempt_id=attempt_id))


@exams.post("/reevaluation/<int:request_id>/review")
@roles_required("faculty", "admin")
def review_reevaluation(request_id):
    db = get_db()
    item = db.execute("""SELECT rr.*, a.examination_id FROM reevaluation_requests rr
        JOIN examination_attempts a ON a.id=rr.attempt_id WHERE rr.id=?""", (request_id,)).fetchone()
    if not item:
        abort(404)
    exam = _authorized_exam(item["examination_id"])
    decision = request.form.get("decision")
    explanation = request.form.get("explanation", "").strip()[:2000]
    revised = request.form.get("revised_marks", type=float)
    if item["status"] != "pending" or decision not in {"approved", "rejected"} or not explanation:
        abort(400)
    result = db.execute("SELECT r.total_marks, e.total_marks AS maximum FROM published_results r JOIN examination_attempts a ON a.id=r.attempt_id JOIN examinations e ON e.id=a.examination_id WHERE a.id=?", (item["attempt_id"],)).fetchone()
    if decision == "approved" and (revised is None or revised < 0 or revised > result["maximum"]):
        abort(400, description="Approved revised marks must be within the examination's total marks.")
    revised_to_store = revised if decision == "approved" else result["total_marks"]
    db.execute("UPDATE reevaluation_requests SET status=?, explanation=?, reviewer_id=?, old_marks=?, revised_marks=?, reviewed_at=CURRENT_TIMESTAMP WHERE id=?", (decision, explanation, g.user["id"], result["total_marks"], revised_to_store, request_id))
    if decision == "approved":
        percentage = 100 * revised / result["maximum"] if result["maximum"] else 0
        grade_row = db.execute("SELECT grade FROM grade_boundaries WHERE minimum_percentage<=? ORDER BY minimum_percentage DESC LIMIT 1", (percentage,)).fetchone()
        db.execute("UPDATE published_results SET total_marks=?, percentage=?, grade=? WHERE attempt_id=?", (revised, percentage, grade_row["grade"] if grade_row else "F", item["attempt_id"]))
    _audit("reevaluation_decided", "reevaluation_request", request_id, {"decision": decision, "old_marks": result["total_marks"], "revised_marks": revised_to_store})
    db.commit()
    flash("Re-evaluation decision recorded.", "success")
    return redirect(url_for("exams.submissions", exam_id=exam["id"]))

