"""Database connections, portable schema setup and safe additive migrations."""

import re
import sqlite3
from pathlib import Path
from datetime import datetime

from flask import current_app, g


class HybridRow(dict):
    """A mapping row that also supports the positional access used by sqlite3.Row."""

    def __getitem__(self, key):
        if isinstance(key, int):
            key = tuple(self.keys())[key]
        return super().__getitem__(key)


def _dict_row(cursor):
    """Build mapping rows using psycopg 3's row-factory contract."""
    if cursor.description is None:
        return lambda values: values
    column_names = [column.name for column in cursor.description]

    def make_row(values):
        return HybridRow(
            (name, value.strftime("%Y-%m-%d %H:%M:%S") if isinstance(value, datetime) else value)
            for name, value in zip(column_names, values)
        )

    return make_row


class PostgresConnection:
    """Minimal compatibility wrapper for this project's parameterized SQL."""

    def __init__(self, connection):
        self.connection = connection

    @staticmethod
    def _sql(sql):
        sql = sql.replace(" COLLATE NOCASE", "")
        sql = re.sub(r"INTEGER\s+PRIMARY KEY\s+AUTOINCREMENT", "BIGSERIAL PRIMARY KEY", sql, flags=re.IGNORECASE)
        sql = re.sub(r"\bINTEGER\b", "BIGINT", sql, flags=re.IGNORECASE)
        sql = re.sub(r"\b(created_at|updated_at|started_at|submitted_at|reviewed_at|published_at)\s+TEXT\b", r"\1 TIMESTAMPTZ", sql, flags=re.IGNORECASE)
        return sql.replace("?", "%s")

    def execute(self, sql, parameters=()):
        match = re.match(r"\s*INSERT\s+INTO\s+(users|examinations|questions|examination_attempts|subjects|question_bank_questions)\b", sql, re.IGNORECASE)
        needs_id = bool(match) and " RETURNING " not in sql.upper()
        cursor = self.connection.execute(self._sql(sql + (" RETURNING id" if needs_id else "")), parameters)
        return PostgresCursor(cursor, needs_id)

    def executemany(self, sql, parameters):
        return self.connection.cursor().executemany(self._sql(sql), parameters)

    def executescript(self, script):
        cursor = None
        for statement in script.split(";"):
            if statement.strip():
                cursor = self.execute(statement)
        return cursor

    def commit(self):
        self.connection.commit()

    def rollback(self):
        self.connection.rollback()

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, _exc, _traceback):
        self.rollback() if exc_type else self.commit()


class PostgresCursor:
    def __init__(self, cursor, buffered_id=False):
        self.cursor = cursor
        self._buffer = cursor.fetchone() if buffered_id else None
        self._has_buffer = buffered_id
        self.lastrowid = self._buffer["id"] if self._buffer else None

    @property
    def rowcount(self):
        return self.cursor.rowcount

    def fetchone(self):
        if self._has_buffer:
            self._has_buffer = False
            return self._buffer
        return self.cursor.fetchone()

    def fetchall(self):
        if self._has_buffer:
            self._has_buffer = False
            return [self._buffer, *self.cursor.fetchall()]
        return self.cursor.fetchall()


def get_db():
    if "db" not in g:
        database = current_app.config["DATABASE"]
        if database.startswith(("postgres://", "postgresql://")):
            try:
                import psycopg
                from psycopg import rows
            except ImportError as error:
                raise RuntimeError("PostgreSQL support requires psycopg; install requirements.txt.") from error
            if database.startswith("postgres://"):
                database = "postgresql://" + database[len("postgres://"):]
            g.db = PostgresConnection(psycopg.connect(database, row_factory=_dict_row))
        else:
            path = Path(database)
            path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(path)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            g.db = connection
    return g.db


def table_columns(table_name):
    if not re.fullmatch(r"[a-z_]+", table_name):
        raise ValueError("Invalid table name")
    database = current_app.config["DATABASE"]
    if database.startswith(("postgres://", "postgresql://")):
        return {row[0] for row in get_db().execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=?",
            (table_name,),
        ).fetchall()}
    return {row[1] for row in get_db().execute(f"PRAGMA table_info({table_name})")}


def initialize_database():
    db = get_db()
    if current_app.config["DATABASE"].startswith(("postgres://", "postgresql://")):
        # PostgreSQL requires referenced tables to exist before examinations.
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('student','faculty','admin')),
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS subjects (
            id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL, department TEXT NOT NULL DEFAULT '', is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1))
        );
        """)
    db.execute(
        """CREATE TABLE IF NOT EXISTS examinations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            scheduled_at TEXT,
            status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'scheduled', 'completed')),
            faculty_id INTEGER REFERENCES users(id),
            subject_id INTEGER REFERENCES subjects(id),
            instructions TEXT NOT NULL DEFAULT '',
            duration_minutes INTEGER NOT NULL DEFAULT 60 CHECK (duration_minutes > 0),
            starts_at TEXT,
            ends_at TEXT,
            total_marks REAL NOT NULL DEFAULT 0 CHECK (total_marks >= 0),
            negative_marking INTEGER NOT NULL DEFAULT 0 CHECK (negative_marking IN (0, 1)),
            negative_mark_value REAL NOT NULL DEFAULT 0 CHECK (negative_mark_value >= 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    columns = table_columns("examinations")
    migrations = {
        "faculty_id": "INTEGER REFERENCES users(id)", "subject_id": "INTEGER REFERENCES subjects(id)",
        "instructions": "TEXT NOT NULL DEFAULT ''", "duration_minutes": "INTEGER NOT NULL DEFAULT 60",
        "starts_at": "TEXT", "ends_at": "TEXT", "total_marks": "REAL NOT NULL DEFAULT 0",
        "negative_marking": "INTEGER NOT NULL DEFAULT 0", "negative_mark_value": "REAL NOT NULL DEFAULT 0",
    }
    for name, definition in migrations.items():
        if name not in columns:
            db.execute(f"ALTER TABLE examinations ADD COLUMN {name} {definition}")

    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('student', 'faculty', 'admin')),
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS student_profiles (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            student_number TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            department TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS faculty_profiles (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            faculty_number TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            department TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS subjects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL UNIQUE COLLATE NOCASE,
            name TEXT NOT NULL,
            department TEXT NOT NULL DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            examination_id INTEGER NOT NULL REFERENCES examinations(id) ON DELETE CASCADE,
            question_type TEXT NOT NULL CHECK (question_type IN ('mcq','multiple_select','true_false','descriptive')),
            prompt TEXT NOT NULL,
            marks REAL NOT NULL CHECK (marks > 0),
            sort_order INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS question_bank_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            author_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            subject_id INTEGER REFERENCES subjects(id),
            question_type TEXT NOT NULL CHECK (question_type IN ('mcq','multiple_select','true_false','descriptive')),
            prompt TEXT NOT NULL,
            marks REAL NOT NULL CHECK (marks > 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS question_bank_options (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bank_question_id INTEGER NOT NULL REFERENCES question_bank_questions(id) ON DELETE CASCADE,
            option_text TEXT NOT NULL,
            is_correct INTEGER NOT NULL DEFAULT 0 CHECK (is_correct IN (0,1)),
            sort_order INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS question_bank_rubrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bank_question_id INTEGER NOT NULL REFERENCES question_bank_questions(id) ON DELETE CASCADE,
            criterion TEXT NOT NULL,
            max_marks REAL NOT NULL CHECK (max_marks > 0),
            sort_order INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS question_options (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
            option_text TEXT NOT NULL,
            is_correct INTEGER NOT NULL DEFAULT 0 CHECK (is_correct IN (0,1)),
            sort_order INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS examination_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            examination_id INTEGER NOT NULL REFERENCES examinations(id),
            student_id INTEGER NOT NULL REFERENCES users(id),
            started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            submitted_at TEXT,
            status TEXT NOT NULL DEFAULT 'in_progress' CHECK (status IN ('in_progress','submitted','evaluated')),
            UNIQUE(examination_id, student_id)
        );
        CREATE TABLE IF NOT EXISTS student_answers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            attempt_id INTEGER NOT NULL REFERENCES examination_attempts(id) ON DELETE CASCADE,
            question_id INTEGER NOT NULL REFERENCES questions(id),
            answer_text TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(attempt_id, question_id)
        );
        CREATE TABLE IF NOT EXISTS selected_answers (
            answer_id INTEGER NOT NULL REFERENCES student_answers(id) ON DELETE CASCADE,
            option_id INTEGER NOT NULL REFERENCES question_options(id),
            PRIMARY KEY(answer_id, option_id)
        );
        CREATE TABLE IF NOT EXISTS evaluations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            attempt_id INTEGER NOT NULL REFERENCES examination_attempts(id),
            question_id INTEGER NOT NULL REFERENCES questions(id),
            evaluator_id INTEGER NOT NULL REFERENCES users(id),
            marks_awarded REAL NOT NULL CHECK (marks_awarded >= 0),
            feedback TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS grading_rubrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
            criterion TEXT NOT NULL,
            max_marks REAL NOT NULL CHECK (max_marks > 0),
            sort_order INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS evaluation_criteria_marks (
            evaluation_id INTEGER NOT NULL REFERENCES evaluations(id) ON DELETE CASCADE,
            rubric_id INTEGER NOT NULL REFERENCES grading_rubrics(id),
            marks_awarded REAL NOT NULL CHECK (marks_awarded >= 0),
            PRIMARY KEY (evaluation_id, rubric_id)
        );
        CREATE TABLE IF NOT EXISTS published_results (
            attempt_id INTEGER PRIMARY KEY REFERENCES examination_attempts(id),
            total_marks REAL NOT NULL,
            percentage REAL NOT NULL,
            grade TEXT NOT NULL,
            published_at TEXT
        );
        CREATE TABLE IF NOT EXISTS reevaluation_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            attempt_id INTEGER NOT NULL REFERENCES examination_attempts(id),
            student_id INTEGER NOT NULL REFERENCES users(id),
            reason TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected')),
            explanation TEXT NOT NULL DEFAULT '',
            reviewer_id INTEGER REFERENCES users(id),
            old_marks REAL,
            revised_marks REAL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            reviewed_at TEXT,
            UNIQUE(attempt_id, student_id)
        );
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_id INTEGER REFERENCES users(id),
            action TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id INTEGER,
            changes_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS grade_boundaries (
            grade TEXT PRIMARY KEY,
            minimum_percentage REAL NOT NULL CHECK (minimum_percentage BETWEEN 0 AND 100)
        );
        CREATE TABLE IF NOT EXISTS academic_settings (
            setting_key TEXT PRIMARY KEY,
            setting_value TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_examinations_faculty ON examinations(faculty_id, status);
        CREATE INDEX IF NOT EXISTS idx_attempts_student ON examination_attempts(student_id, status);
        CREATE INDEX IF NOT EXISTS idx_answers_attempt ON student_answers(attempt_id);
        CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_logs(created_at);
        """
    )
    columns = table_columns("reevaluation_requests")
    for column in ("old_marks", "revised_marks"):
        if column not in columns:
            db.execute(f"ALTER TABLE reevaluation_requests ADD COLUMN {column} REAL")
    db.execute("INSERT INTO grade_boundaries (grade, minimum_percentage) VALUES (?, ?) ON CONFLICT(grade) DO NOTHING", ("A", 90))
    for grade, threshold in [("B", 80), ("C", 70), ("D", 60), ("F", 0)]:
        db.execute("INSERT INTO grade_boundaries (grade, minimum_percentage) VALUES (?, ?) ON CONFLICT(grade) DO NOTHING", (grade, threshold))
    db.execute("INSERT INTO academic_settings (setting_key, setting_value) VALUES (?, ?) ON CONFLICT(setting_key) DO NOTHING", ("support_threshold", "60"))
    db.commit()


def ping_database():
    try:
        return get_db().execute("SELECT 1").fetchone()[0] == 1
    except Exception:
        return False


def close_db(_error=None):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()

