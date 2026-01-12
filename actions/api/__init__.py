"""
Admin API Module

Provides REST API endpoints for administrative operations.
"""

from .admin_routes import create_admin_blueprint

__all__ = ['create_admin_blueprint']
