"""Analytics derived exclusively from stored AssessFlow records."""

from models.database import get_db


def student_analytics(user_id):
    db = get_db()
    threshold_row = db.execute("SELECT setting_value FROM academic_settings WHERE setting_key='support_threshold'").fetchone()
    threshold = float(threshold_row[0]) if threshold_row else 60.0
    subject_rows = db.execute("""SELECT COALESCE(s.name, 'Unassigned subject') AS subject_name,
        AVG(r.percentage) AS average_percentage, COUNT(*) AS result_count
        FROM published_results r JOIN examination_attempts a ON a.id=r.attempt_id
        JOIN examinations e ON e.id=a.examination_id LEFT JOIN subjects s ON s.id=e.subject_id
        WHERE a.student_id=? AND r.published_at IS NOT NULL GROUP BY COALESCE(s.name, 'Unassigned subject')
        ORDER BY average_percentage""", (user_id,)).fetchall()
    alerts = [{"subject": row["subject_name"], "average": row["average_percentage"],
               "count": row["result_count"], "reason": f"Average score is below the configured {threshold:g}% support threshold.",
               "follow_up": "Consider meeting with the subject instructor or an academic adviser."}
              for row in subject_rows if row["average_percentage"] < threshold]
    return {"threshold": threshold, "subjects": subject_rows, "alerts": alerts}


def faculty_analytics(faculty_id):
    db = get_db()
    examinations = db.execute("""SELECT e.id, e.name, e.status, s.name AS subject_name,
        COUNT(DISTINCT a.id) AS submission_count, COUNT(DISTINCT r.attempt_id) AS result_count,
        AVG(r.percentage) AS class_average,
        CASE WHEN COUNT(r.attempt_id)=0 THEN 0.0 ELSE
          100.0 * SUM(CASE WHEN r.percentage>=60 THEN 1 ELSE 0 END) / COUNT(r.attempt_id) END AS pass_percentage
        FROM examinations e LEFT JOIN subjects s ON s.id=e.subject_id
        LEFT JOIN examination_attempts a ON a.examination_id=e.id AND a.status IN ('submitted','evaluated')
        LEFT JOIN published_results r ON r.attempt_id=a.id AND r.published_at IS NOT NULL
        WHERE e.faculty_id=? GROUP BY e.id, s.name ORDER BY e.created_at DESC""", (faculty_id,)).fetchall()
    question_stats = []
    for exam in examinations:
        questions = db.execute("SELECT * FROM questions WHERE examination_id=? ORDER BY sort_order", (exam["id"],)).fetchall()
        attempts = db.execute("SELECT id FROM examination_attempts WHERE examination_id=? AND status IN ('submitted','evaluated')", (exam["id"],)).fetchall()
        for question in questions:
            scores = []
            if question["question_type"] == "descriptive":
                for attempt in attempts:
                    row = db.execute("SELECT marks_awarded FROM evaluations WHERE attempt_id=? AND question_id=? ORDER BY id DESC LIMIT 1", (attempt["id"], question["id"])).fetchone()
                    if row:
                        scores.append(row["marks_awarded"])
            else:
                correct = {row[0] for row in db.execute("SELECT id FROM question_options WHERE question_id=? AND is_correct=1", (question["id"],)).fetchall()}
                for attempt in attempts:
                    answer = db.execute("SELECT id FROM student_answers WHERE attempt_id=? AND question_id=?", (attempt["id"], question["id"])).fetchone()
                    selected = {row[0] for row in db.execute("SELECT option_id FROM selected_answers WHERE answer_id=?", (answer[0],)).fetchall()} if answer else set()
                    scores.append(question["marks"] if selected and selected == correct else 0.0)
            question_stats.append({"exam": exam["name"], "question": question["prompt"], "earned": sum(scores),
                                   "possible": question["marks"] * len(scores), "count": len(scores),
                                   "average": sum(scores) / len(scores) if scores else None})
    return examinations, question_stats

