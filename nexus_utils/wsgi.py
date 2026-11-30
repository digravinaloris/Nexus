"""WSGI entry point for an independently hosted Nexus Utils service."""

from nexus_utils.app import create_app

app = create_app()
