import sqlite3


def test_home_page_is_available(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"Examination overview" in response.data
    assert b"No sample records have been added." in response.data


def test_health_checks_database(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok", "database": "connected"}


def test_database_schema_is_initialized(app):
    with app.app_context():
        from models.database import table_columns
        columns = table_columns("examinations")
    assert {"name", "status", "faculty_id", "duration_minutes"}.issubset(columns)


def test_unknown_page_uses_custom_404(client):
    response = client.get("/not-a-real-page")
    assert response.status_code == 404
    assert b"This page isn't in your workspace." in response.data


def test_examination_status_constraint(app):
    with app.app_context():
        from models.database import get_db
        try:
            get_db().execute("INSERT INTO examinations (name, status) VALUES (?, ?)", ("Test", "invalid"))
            get_db().commit()
        except sqlite3.IntegrityError:
            get_db().rollback()
        else:
            raise AssertionError("Invalid examination status was accepted")

