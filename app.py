"""AssessFlow application factory and local development entry point."""

import os
import re
import secrets

import click
from flask import Flask, g, render_template
from werkzeug.security import generate_password_hash

from config import Config
from models.database import close_db, get_db, initialize_database, ping_database
from routes.auth import auth
from routes.admin import admin as admin_routes
from routes.exams import exams
from routes.health import health
from routes.portals import portals
from routes.web import web
from services.security import csrf_protect, csrf_token, load_user


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)
    if not app.config.get("SECRET_KEY"):
        if app.config.get("TESTING"):
            raise RuntimeError("A SECRET_KEY must be configured for tests.")
        if app.config.get("ENVIRONMENT", "development") == "production":
            raise RuntimeError("ASSESSFLOW_SECRET_KEY must be set in production.")
        app.config["SECRET_KEY"] = secrets.token_hex(32)
    app.teardown_appcontext(close_db)
    app.register_blueprint(web)
    app.register_blueprint(health)
    app.register_blueprint(auth)
    app.register_blueprint(exams)
    app.register_blueprint(admin_routes)
    app.register_blueprint(portals)
    app.before_request(load_user)
    app.before_request(csrf_protect)
    app.context_processor(lambda: {"csrf_token": csrf_token, "current_user": g.get("user")})

    with app.app_context():
        initialize_database()

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("404.html"), 404

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("error.html", code=403, title="Access restricted", message="Your account does not have access to this area."), 403

    @app.cli.command("provision-admin")
    @click.option("--email", prompt="Administrator email")
    @click.option("--name", prompt="Administrator name")
    def provision_admin(email, name):
        """Create an administrator only from a trusted local command line."""
        password = click.prompt("Administrator password", hide_input=True, confirmation_prompt=True)
        email = email.strip().lower()
        name = name.strip()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            raise click.ClickException("Enter a valid administrator email.")
        if not name or len(name) > 120:
            raise click.ClickException("Administrator name must contain 1 to 120 characters.")
        if not 12 <= len(password) <= 256:
            raise click.ClickException("Password must contain 12 to 256 characters.")
        db = get_db()
        try:
            cursor = db.execute("INSERT INTO users (email, password_hash, role) VALUES (?, ?, 'admin')", (email.strip().lower(), generate_password_hash(password)))
            db.execute("INSERT INTO audit_logs (actor_id, action, entity_type, entity_id) VALUES (?, 'admin_provisioned', 'user', ?)", (cursor.lastrowid, cursor.lastrowid))
            db.commit()
        except Exception as error:
            db.rollback()
            raise click.ClickException("Could not provision administrator; check for an existing email.") from error
        click.echo("Administrator account created.")

    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=app.config["DEBUG"])

