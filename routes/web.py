"""Workspace page routes."""

from flask import Blueprint, render_template

from models.database import ping_database

web = Blueprint("web", __name__)


@web.get("/")
def home():
    return render_template("home.html", database_ready=ping_database())

