"""Middleware package — all middleware are registered in main.py via setup_middleware()."""

from src.middleware.setup import setup_middleware

__all__ = ["setup_middleware"]
