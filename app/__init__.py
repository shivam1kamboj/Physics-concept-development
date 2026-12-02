import os

from flask import Flask, request
from werkzeug.middleware.proxy_fix import ProxyFix


def create_app():
    app = Flask(__name__)

    # Hard cap on request bodies, enforced by Werkzeug while the stream is read.
    # routes.py also checks request.content_length, but that header can be absent
    # (chunked uploads) or understated, so the framework-level cap is the real
    # guard. Keep this in step with _MAX_REQUEST_BYTES in routes.py.
    app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024

    @app.after_request
    def set_secure_headers(response):
        # Strict CSP — prevents inline script execution & loading untrusted sources
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "object-src 'none'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self';"
        )

        # Prevent MIME-type sniffing
        response.headers["X-Content-Type-Options"] = "nosniff"
        # Prevent clickjacking
        response.headers["X-Frame-Options"] = "DENY"
        # Minimal referrer data exposure
        response.headers["Referrer-Policy"] = "no-referrer"
        # Opt-in to XSS protection in older browsers
        response.headers["X-XSS-Protection"] = "1; mode=block"

        # Force HTTPS on subsequent visits. App Engine terminates TLS, so this
        # completes finding 4 (Lack of SSL) rather than relying on the user
        # arriving over https by chance. Only sent on secure requests so local
        # http development is unaffected.
        if request.is_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"

        return response

    # Respect original headers when behind a proxy (App Engine front end / NGINX).
    # Explicit counts: one proxy hop for client IP and scheme.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    # CORS is intentionally NOT enabled. index.html, script.js and every fetch()
    # target are served from this same origin, so no cross-origin access is
    # required. The previous configuration allowed "*" on /extract_ai, which let
    # any page on the internet drive the Gemini-backed endpoint. If an external
    # client is ever needed, set CORS_ORIGINS to an explicit comma-separated list
    # of origins rather than reinstating the wildcard.
    _cors_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
    if _cors_origins:
        from flask_cors import CORS
        CORS(app, resources={r"/extract_ai": {"origins": _cors_origins}})

    from app.routes import main
    app.register_blueprint(main)

    return app