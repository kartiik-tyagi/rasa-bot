"""
Admin API Routes Module

Provides REST API endpoints for:
- Rule management (CRUD)
- Session management
- Configuration management
- System health and statistics

Author: Chatbot Server Team
Version: 1.0.0
"""

import logging
from typing import Any, Dict, Optional
from datetime import datetime
from functools import wraps

from sanic import Blueprint, response
from sanic.request import Request

from ..core.config_loader import get_config
from ..core.state_manager import get_state_manager, SessionStatus
from ..core.rules_engine import get_rules_engine

logger = logging.getLogger(__name__)


def create_admin_blueprint() -> Blueprint:
    """
    Create the admin API blueprint.
    
    Returns:
        Sanic Blueprint with admin routes
    """
    bp = Blueprint("admin_api", url_prefix="/admin")
    
    # ========== Authentication Middleware ==========
    
    def require_auth(f):
        """Decorator for admin authentication (if enabled)."""
        @wraps(f)
        async def wrapper(request: Request, *args, **kwargs):
            config = get_config()
            
            # Check if auth is required
            if not config.get("bot.features.admin_api_auth", False):
                return await f(request, *args, **kwargs)
            
            # Validate token
            auth_header = request.headers.get("Authorization", "")
            expected_key = config.get("bot.admin.secret_key", "")
            
            if not auth_header or not expected_key:
                return response.json(
                    {"error": "Authentication required", "code": "AUTH_REQUIRED"},
                    status=401
                )
            
            # Support both "Bearer <token>" and raw token
            token = auth_header.replace("Bearer ", "").strip()
            
            if token != expected_key:
                logger.warning(f"Invalid admin auth attempt from {request.ip}")
                return response.json(
                    {"error": "Invalid credentials", "code": "INVALID_AUTH"},
                    status=403
                )
            
            return await f(request, *args, **kwargs)
        
        return wrapper
    
    # ========== Health & Status Endpoints ==========
    
    @bp.get("/health")
    async def health_check(request: Request):
        """
        Health check endpoint.
        
        Returns:
            System health status
        """
        config = get_config()
        state_manager = get_state_manager()
        
        try:
            stats = state_manager.get_session_stats()
            
            return response.json({
                "status": "healthy",
                "timestamp": datetime.now().isoformat(),
                "version": config.get("bot.bot.version", "1.0.0"),
                "bot_name": config.get("bot.bot.name", "Chatbot"),
                "sessions": {
                    "active": stats.get("total_sessions", 0),
                    "in_handover": stats.get("active_handovers", 0)
                }
            })
        except Exception as e:
            logger.error(f"Health check failed: {e}")
            return response.json({
                "status": "unhealthy",
                "error": str(e),
                "timestamp": datetime.now().isoformat()
            }, status=500)
    
    @bp.get("/stats")
    @require_auth
    async def get_stats(request: Request):
        """
        Get detailed system statistics.
        
        Returns:
            Comprehensive statistics
        """
        state_manager = get_state_manager()
        rules_engine = get_rules_engine()
        config = get_config()
        
        try:
            session_stats = state_manager.get_session_stats()
            rules = rules_engine.get_all_rules()
            
            return response.json({
                "timestamp": datetime.now().isoformat(),
                "sessions": session_stats,
                "rules": {
                    "total": len(rules),
                    "enabled": len([r for r in rules if r.get("enabled", True)]),
                    "disabled": len([r for r in rules if not r.get("enabled", True)])
                },
                "config": {
                    "bot_name": config.get("bot.bot.name"),
                    "hot_reload": config.get("bot.features.hot_reload"),
                    "debug_mode": config.get("bot.features.debug_mode")
                }
            })
        except Exception as e:
            logger.error(f"Stats fetch failed: {e}")
            return response.json({"error": str(e)}, status=500)
    
    # ========== Rules Management Endpoints ==========
    
    @bp.get("/rules")
    @require_auth
    async def list_rules(request: Request):
        """
        List all handover rules.
        
        Query params:
            enabled: Filter by enabled status (true/false)
            type: Filter by rule type
        
        Returns:
            List of rules
        """
        rules_engine = get_rules_engine()
        
        try:
            rules = rules_engine.get_all_rules()
            
            # Apply filters
            enabled_filter = request.args.get("enabled")
            type_filter = request.args.get("type")
            
            if enabled_filter is not None:
                enabled_val = enabled_filter.lower() == "true"
                rules = [r for r in rules if r.get("enabled", True) == enabled_val]
            
            if type_filter:
                rules = [r for r in rules if r.get("type") == type_filter]
            
            return response.json({
                "rules": rules,
                "total": len(rules)
            })
        except Exception as e:
            logger.error(f"List rules failed: {e}")
            return response.json({"error": str(e)}, status=500)
    
    @bp.get("/rules/<rule_id:str>")
    @require_auth
    async def get_rule(request: Request, rule_id: str):
        """
        Get a specific rule by ID.
        
        Args:
            rule_id: Rule identifier
            
        Returns:
            Rule details
        """
        rules_engine = get_rules_engine()
        
        rule = rules_engine.get_rule(rule_id)
        if rule:
            return response.json({"rule": rule})
        
        return response.json(
            {"error": "Rule not found", "rule_id": rule_id},
            status=404
        )
    
    @bp.post("/rules")
    @require_auth
    async def create_rule(request: Request):
        """
        Create a new handover rule.
        
        Request body:
            {
                "id": "rule_id",
                "name": "Rule Name",
                "type": "keyword|intent|confidence|fallback_count|message_count",
                "conditions": {...},
                "action": "immediate_handover|suggest_handover|log_only",
                "message": "Message to show user",
                "enabled": true,
                "priority": 50
            }
        
        Returns:
            Created rule
        """
        rules_engine = get_rules_engine()
        
        try:
            data = request.json
            
            # Validate required fields
            if not data.get("id"):
                return response.json(
                    {"error": "Missing required field: id"},
                    status=400
                )
            
            if not data.get("name"):
                return response.json(
                    {"error": "Missing required field: name"},
                    status=400
                )
            
            if not data.get("type"):
                return response.json(
                    {"error": "Missing required field: type"},
                    status=400
                )
            
            # Set defaults
            rule = {
                "id": data["id"],
                "name": data["name"],
                "description": data.get("description", ""),
                "type": data["type"],
                "conditions": data.get("conditions", {}),
                "action": data.get("action", "immediate_handover"),
                "message": data.get("message", ""),
                "enabled": data.get("enabled", True),
                "priority": data.get("priority", 50)
            }
            
            if rules_engine.add_rule(rule):
                logger.info(f"Created rule: {rule['id']}")
                return response.json({
                    "success": True,
                    "rule": rule
                }, status=201)
            
            return response.json(
                {"error": "Failed to create rule. ID may already exist."},
                status=400
            )
            
        except Exception as e:
            logger.error(f"Create rule failed: {e}")
            return response.json({"error": str(e)}, status=500)
    
    @bp.put("/rules/<rule_id:str>")
    @require_auth
    async def update_rule(request: Request, rule_id: str):
        """
        Update an existing rule.
        
        Args:
            rule_id: Rule identifier
            
        Request body:
            Fields to update
            
        Returns:
            Updated rule
        """
        rules_engine = get_rules_engine()
        
        try:
            data = request.json
            
            # Don't allow changing ID
            if "id" in data:
                del data["id"]
            
            if rules_engine.update_rule(rule_id, data):
                updated_rule = rules_engine.get_rule(rule_id)
                logger.info(f"Updated rule: {rule_id}")
                return response.json({
                    "success": True,
                    "rule": updated_rule
                })
            
            return response.json(
                {"error": "Rule not found", "rule_id": rule_id},
                status=404
            )
            
        except Exception as e:
            logger.error(f"Update rule failed: {e}")
            return response.json({"error": str(e)}, status=500)
    
    @bp.delete("/rules/<rule_id:str>")
    @require_auth
    async def delete_rule(request: Request, rule_id: str):
        """
        Delete a rule.
        
        Args:
            rule_id: Rule identifier
            
        Returns:
            Success status
        """
        rules_engine = get_rules_engine()
        
        try:
            if rules_engine.delete_rule(rule_id):
                logger.info(f"Deleted rule: {rule_id}")
                return response.json({
                    "success": True,
                    "message": f"Rule {rule_id} deleted"
                })
            
            return response.json(
                {"error": "Rule not found", "rule_id": rule_id},
                status=404
            )
            
        except Exception as e:
            logger.error(f"Delete rule failed: {e}")
            return response.json({"error": str(e)}, status=500)
    
    @bp.patch("/rules/<rule_id:str>/toggle")
    @require_auth
    async def toggle_rule(request: Request, rule_id: str):
        """
        Toggle rule enabled state.
        
        Args:
            rule_id: Rule identifier
            
        Returns:
            New enabled state
        """
        rules_engine = get_rules_engine()
        
        try:
            new_state = rules_engine.toggle_rule(rule_id)
            
            if new_state is not None:
                logger.info(f"Toggled rule {rule_id}: enabled={new_state}")
                return response.json({
                    "success": True,
                    "rule_id": rule_id,
                    "enabled": new_state
                })
            
            return response.json(
                {"error": "Rule not found", "rule_id": rule_id},
                status=404
            )
            
        except Exception as e:
            logger.error(f"Toggle rule failed: {e}")
            return response.json({"error": str(e)}, status=500)
    
    @bp.post("/rules/reload")
    @require_auth
    async def reload_rules(request: Request):
        """
        Reload rules from configuration file.
        
        Returns:
            Reload status
        """
        rules_engine = get_rules_engine()
        
        try:
            if rules_engine.reload_rules():
                rules = rules_engine.get_all_rules()
                logger.info(f"Reloaded {len(rules)} rules")
                return response.json({
                    "success": True,
                    "message": "Rules reloaded",
                    "rule_count": len(rules)
                })
            
            return response.json(
                {"error": "Failed to reload rules"},
                status=500
            )
            
        except Exception as e:
            logger.error(f"Reload rules failed: {e}")
            return response.json({"error": str(e)}, status=500)
    
    # ========== Session Management Endpoints ==========
    
    @bp.get("/sessions")
    @require_auth
    async def list_sessions(request: Request):
        """
        List all active sessions.
        
        Query params:
            status: Filter by status (AI_MODE, HANDOVER_PENDING, AGENT_MODE)
            include_closed: Include closed sessions (true/false)
        
        Returns:
            List of sessions
        """
        state_manager = get_state_manager()
        
        try:
            status_filter = request.args.get("status")
            include_closed = request.args.get("include_closed", "false").lower() == "true"
            
            sessions = state_manager.get_all_sessions(
                status=status_filter,
                include_closed=include_closed
            )
            
            # Convert to dicts
            sessions_data = [s.to_dict() for s in sessions]
            
            return response.json({
                "sessions": sessions_data,
                "total": len(sessions_data),
                "stats": state_manager.get_session_stats()
            })
            
        except Exception as e:
            logger.error(f"List sessions failed: {e}")
            return response.json({"error": str(e)}, status=500)
    
    @bp.get("/sessions/<session_id:str>")
    @require_auth
    async def get_session(request: Request, session_id: str):
        """
        Get session details.
        
        Args:
            session_id: Session identifier
            
        Returns:
            Session details
        """
        state_manager = get_state_manager()
        
        session = state_manager.get_session(session_id)
        if session:
            return response.json({
                "session": session.to_dict(),
                "pending_messages": len(state_manager._pending_messages.get(session_id, []))
            })
        
        return response.json(
            {"error": "Session not found", "session_id": session_id},
            status=404
        )
    
    @bp.post("/sessions/<session_id:str>/force-handover")
    @require_auth
    async def force_handover(request: Request, session_id: str):
        """
        Force handover for a session.
        
        Args:
            session_id: Session identifier
            
        Request body:
            reason: Optional reason for handover
            
        Returns:
            Updated session
        """
        state_manager = get_state_manager()
        
        try:
            data = request.json or {}
            reason = data.get("reason", "Admin forced handover")
            
            session = state_manager.trigger_handover(session_id, reason)
            
            if session:
                logger.info(f"Admin forced handover for session: {session_id}")
                return response.json({
                    "success": True,
                    "session": session.to_dict()
                })
            
            return response.json(
                {"error": "Session not found", "session_id": session_id},
                status=404
            )
            
        except Exception as e:
            logger.error(f"Force handover failed: {e}")
            return response.json({"error": str(e)}, status=500)
    
    @bp.post("/sessions/<session_id:str>/force-release")
    @require_auth
    async def force_release(request: Request, session_id: str):
        """
        Force release session back to AI mode.
        
        Args:
            session_id: Session identifier
            
        Returns:
            Updated session
        """
        state_manager = get_state_manager()
        
        try:
            session = state_manager.release_handover(session_id)
            
            if session:
                # Add system message
                state_manager.add_pending_message(
                    session_id,
                    "An administrator has transferred you back to the bot. How can I help?",
                    "system"
                )
                
                logger.info(f"Admin released session: {session_id}")
                return response.json({
                    "success": True,
                    "session": session.to_dict()
                })
            
            return response.json(
                {"error": "Session not found", "session_id": session_id},
                status=404
            )
            
        except Exception as e:
            logger.error(f"Force release failed: {e}")
            return response.json({"error": str(e)}, status=500)
    
    @bp.delete("/sessions/<session_id:str>")
    @require_auth
    async def close_session(request: Request, session_id: str):
        """
        Close/delete a session.
        
        Args:
            session_id: Session identifier
            
        Returns:
            Success status
        """
        state_manager = get_state_manager()
        
        try:
            if state_manager.close_session(session_id):
                logger.info(f"Admin closed session: {session_id}")
                return response.json({
                    "success": True,
                    "message": f"Session {session_id} closed"
                })
            
            return response.json(
                {"error": "Session not found", "session_id": session_id},
                status=404
            )
            
        except Exception as e:
            logger.error(f"Close session failed: {e}")
            return response.json({"error": str(e)}, status=500)
    
    # ========== Configuration Endpoints ==========
    
    @bp.get("/config")
    @require_auth
    async def get_config_api(request: Request):
        """
        Get current configuration.
        
        Query params:
            section: Specific section (bot, api, rules)
        
        Returns:
            Configuration data
        """
        config = get_config()
        
        try:
            section = request.args.get("section")
            
            if section:
                data = config.get_section(section)
                if data:
                    return response.json({
                        "section": section,
                        "config": data
                    })
                return response.json(
                    {"error": f"Section not found: {section}"},
                    status=404
                )
            
            # Return all configs (excluding sensitive data)
            return response.json({
                "bot": config.get_section("bot"),
                "api": {
                    "conversation_server": {
                        "base_url": config.get("api.conversation_server.base_url"),
                        "endpoints": config.get("api.conversation_server.endpoints"),
                        "timeout_seconds": config.get("api.conversation_server.timeout_seconds")
                    }
                },
                "rules_count": len(config.get("rules.rules", []))
            })
            
        except Exception as e:
            logger.error(f"Get config failed: {e}")
            return response.json({"error": str(e)}, status=500)
    
    @bp.put("/config/<section:str>")
    @require_auth
    async def update_config(request: Request, section: str):
        """
        Update configuration section.
        
        Args:
            section: Configuration section (bot, api)
            
        Request body:
            Configuration updates
            
        Returns:
            Updated configuration
        """
        config = get_config()
        
        try:
            data = request.json
            
            if section not in ["bot", "api"]:
                return response.json(
                    {"error": "Can only update 'bot' or 'api' sections"},
                    status=400
                )
            
            # Update config values
            for key, value in data.items():
                config.set(f"{section}.{key}", value)
            
            # Save to file
            if config.save_section(section):
                logger.info(f"Admin updated config section: {section}")
                return response.json({
                    "success": True,
                    "section": section,
                    "config": config.get_section(section)
                })
            
            return response.json(
                {"error": "Failed to save configuration"},
                status=500
            )
            
        except Exception as e:
            logger.error(f"Update config failed: {e}")
            return response.json({"error": str(e)}, status=500)
    
    @bp.post("/config/reload")
    @require_auth
    async def reload_config(request: Request):
        """
        Reload all configuration from files.
        
        Returns:
            Reload status
        """
        config = get_config()
        
        try:
            if config.reload():
                logger.info("Admin reloaded all configurations")
                return response.json({
                    "success": True,
                    "message": "Configuration reloaded"
                })
            
            return response.json(
                {"error": "Failed to reload configuration"},
                status=500
            )
            
        except Exception as e:
            logger.error(f"Reload config failed: {e}")
            return response.json({"error": str(e)}, status=500)
    
    # ========== Utility Endpoints ==========
    
    @bp.post("/state/save")
    @require_auth
    async def save_state(request: Request):
        """
        Force save current state to file.
        
        Returns:
            Save status
        """
        state_manager = get_state_manager()
        
        try:
            if state_manager.force_save():
                logger.info("Admin forced state save")
                return response.json({
                    "success": True,
                    "message": "State saved successfully"
                })
            
            return response.json(
                {"error": "Failed to save state"},
                status=500
            )
            
        except Exception as e:
            logger.error(f"Save state failed: {e}")
            return response.json({"error": str(e)}, status=500)
    
    @bp.get("/test")
    async def test_endpoint(request: Request):
        """Test endpoint to verify admin API is working."""
        return response.json({
            "status": "ok",
            "message": "Admin API is working",
            "timestamp": datetime.now().isoformat()
        })
    
    return bp
