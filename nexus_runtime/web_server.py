"""HTTP server runner for the Nexus Flask application."""

import os


def run_web_server(app, environ=None):
    """Serve the Flask app with Waitress and fail closed if it cannot start."""
    environ = os.environ if environ is None else environ
    port = int(environ.get("PORT", 8080))
    try:
        from waitress import serve
    except ImportError:
        raise RuntimeError("Waitress is required to serve the Nexus web app") from None

    try:
        serve(
            app,
            host="0.0.0.0",
            port=port,
            threads=16,
            max_request_body_size=2 * 1024 * 1024,
        )
    except Exception:
        raise RuntimeError("Waitress failed to start the Nexus web server") from None


def start_web_server_thread(target, thread_factory):
    """Start the web server target in a daemon thread and return the thread."""
    thread = thread_factory(target=target)
    thread.daemon = True
    thread.start()
    return thread
