"""GITM Student Information Management -- application factory.

Run locally:      python app.py
Run (production): waitress-serve --host=127.0.0.1 --port=8000 --call app:create_app
"""
import logging
from datetime import date

from flask import Flask, render_template, request, session
from flask_wtf.csrf import CSRFError
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from config import BLOOD_GROUP_CHOICES, BRANCH_CHOICES, CLASS_CHOICES, Config
from db import close_db, get_db, init_db
from extensions import csrf, limiter
from services.git_number_service import GitNumberFormat, format_git_number
()
ERROR_MESSAGES = {
    400: ("Request could not be processed", "Your form may have expired. Please go back, reload the page and try again."),
    401: ("Sign-in required", "Please sign in to continue."),
    403: ("Access denied", "You do not have permission to do this."),
    404: ("Page not found", "The page you asked for does not exist."),
    405: ("Method not allowed", "That action is not allowed here."),
    413: ("Request too large", "The data you sent was too large."),
    429: ("Too many attempts", "Too many requests. Please wait a few minutes and try again."),
}


def _validate_config(app: Flask) -> None:
    key = app.config.get("SECRET_KEY") or ""
    if not key:
        raise RuntimeError(
            "SECRET_KEY is not set. Copy .env.example to .env and set SECRET_KEY to a long random value "
            "(python -c \"import secrets; print(secrets.token_hex(32))\")."
        )
    if not app.config.get("TESTING") and app.config.get("APP_ENV") == "production" and len(key) < 32:
        raise RuntimeError("SECRET_KEY is too short for production: use at least 32 random characters.")
    if app.config.get("APP_ENV") == "production" and not app.config.get("SESSION_COOKIE_SECURE") \
            and not app.config.get("TESTING"):
        raise RuntimeError("Production requires SESSION_COOKIE_SECURE=true (serve the app over HTTPS).")


def create_app(test_config=None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    _validate_config(app)

    if app.config["TRUSTED_PROXY_COUNT"] > 0:
        n = app.config["TRUSTED_PROXY_COUNT"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=n, x_proto=n, x_host=n)

    logging.basicConfig(level=logging.INFO)
    csrf.init_app(app)
    limiter.init_app(app)
    init_db(app)
    app.teardown_appcontext(close_db)

    from routes.auth import bp as auth_bp
    from routes.students import bp as students_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(students_bp)

    @app.template_filter("dmy")
    def dmy(value):
        try:
            return date.fromisoformat(value).strftime("%d-%m-%Y")
        except (TypeError, ValueError):
            return value or ""

    @app.template_filter("ts")
    def ts(value):
        return (value or "").replace("T", " ").replace("Z", " UTC")

    @app.context_processor
    def inject_globals():
        fmt = GitNumberFormat.from_config(app.config)
        return {
            "college_name": app.config["COLLEGE_NAME"],
            "CLASS_CHOICES": CLASS_CHOICES,
            "BRANCH_CHOICES": BRANCH_CHOICES,
            "BLOOD_GROUP_CHOICES": BLOOD_GROUP_CHOICES,
            "current_year": date.today().year,
            "git_example": format_git_number(date.today().year, fmt.serial_start, fmt),
        }

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Content-Security-Policy",
           "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'self';"
        )
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        if app.config.get("SESSION_COOKIE_SECURE") and request.is_secure:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    def render_error(code, title, message):
        return render_template("error.html", code=code, title=title, message=message), code

    @app.errorhandler(CSRFError)
    def handle_csrf(_exc):
        return render_error(400, *ERROR_MESSAGES[400])

    @app.errorhandler(HTTPException)
    def handle_http(exc):
        code = exc.code or 500
        title, message = ERROR_MESSAGES.get(code, ("Something went wrong", "The request could not be completed."))
        return render_error(code, title, message)

    @app.errorhandler(Exception)
    def handle_unexpected(exc):
        # Log the traceback on the server only; never show details (or student data) to the browser.
        app.logger.error("Unhandled error on %s %s", request.method, request.endpoint, exc_info=exc)
        return render_error(500, "Something went wrong", "An unexpected error occurred. Please try again later.")

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(host="127.0.0.1", port=5000, debug=False)
