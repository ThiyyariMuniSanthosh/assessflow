"""Service health route."""

from flask import Blueprint, jsonify

from models.database import ping_database

health = Blueprint("health", __name__)


@health.get("/health")
def status():
    ready = ping_database()
    return jsonify(status="ok" if ready else "unavailable", database="connected" if ready else "unavailable"), 200 if ready else 503

