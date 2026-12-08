import sqlite3

from app import create_app
from models.database import PostgresConnection, get_db


def test_legacy_examination_data_survives_additive_upgrade(tmp_path):
    database = tmp_path / "legacy.sqlite3"
    connection = sqlite3.connect(database)
    connection.execute("""CREATE TABLE examinations (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, scheduled_at TEXT,
        status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'scheduled', 'completed')),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    connection.execute("INSERT INTO examinations (id, name, status) VALUES (7, 'Legacy exam', 'draft')")
    connection.commit()
    connection.close()

    class MigrationConfig:
        TESTING = True
        SECRET_KEY = "migration-test-key"
        DATABASE = str(database)

    upgraded = create_app(MigrationConfig)
    with upgraded.app_context():
        row = get_db().execute("SELECT id, name, faculty_id, duration_minutes FROM examinations WHERE id=7").fetchone()
    assert row["name"] == "Legacy exam"
    assert row["faculty_id"] is None
    assert row["duration_minutes"] == 60


def test_postgres_sql_adapter_converts_sqlite_schema_and_placeholders():
    converted = PostgresConnection._sql("CREATE TABLE x (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP); SELECT ?")
    assert "BIGSERIAL PRIMARY KEY" in converted
    assert "created_at TIMESTAMPTZ" in converted
    assert "SELECT %s" in converted

