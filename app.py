"""Vercel's single ASGI entry point for the ONE school portal."""
from backend.app.main import app

__all__ = ["app"]
