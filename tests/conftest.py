import pytest

from app import create_app


class TestConfig:
    TESTING = True
    SECRET_KEY = "test-only-key"
    DEBUG = False


@pytest.fixture
def app(tmp_path):
    class IsolatedTestConfig(TestConfig):
        DATABASE = str(tmp_path / "test.sqlite3")

    return create_app(IsolatedTestConfig)


@pytest.fixture
def client(app):
    return app.test_client()

