"""
Enhanced Custom Channel Module - Production Ready

This is the main integration point that handles:
- Session initialization
- User message processing
- Handover rule evaluation
- Agent message delivery
- Bot silence during handover

All endpoints are production-ready with proper error handling,
logging, and configurable behavior.

Author: Chatbot Server Team  
Version: 2.0.0
"""

from typing import Any, Dict, List, Optional, Text
import json
import logging
import random
import asyncio
from datetime import datetime

from sanic import Blueprint, response
from sanic.request import Request
from rasa.core.channels.channel import (
    InputChannel, 
    OutputChannel, 
    UserMessage, 
    CollectingOutputChannel
)

# Import core modules
from .core.config_loader import get_config, init_config
from .core.state_manager import (
    get_state_manager, 
    init_state_manager,
    SessionStatus,
    SessionData
)
from .core.rules_engine import (
    get_rules_engine, 
    MessageContext,
    RuleResult
)
from .backend_client_v2 import (
    get_backend_client,
    BackendClientError,
    ConnectionError as ClientConnectionError,
    TimeoutError as ClientTimeoutError,
    APIError
)
from .api.admin_routes import create_admin_blueprint

# Setup logging
logger = logging.getLogger(__name__)


class HandoverAwareOutputChannel(CollectingOutputChannel):
    """
    Output channel that respects handover state.
    Filters out bot messages when handover is active.
    """
    
    def __init__(self, session_id: str):
        super().__init__()
        self.session_id = session_id
        self.filtered_count = 0
    
    def _is_handover_active(self) -> bool:
        """Check if handover is active for this session."""
        state_manager = get_state_manager()
        return state_manager.is_handover_active(self.session_id)
    
    async def send_response(self, recipient_id: str, message: Dict[str, Any]) -> None:
        """Override to filter during handover."""
        if self._is_handover_active():
            self.filtered_count += 1
            logger.debug(f"Filtered message during handover: {message}")
            return
        await super().send_response(recipient_id, message)
    
    async def send_text_message(self, recipient_id: str, text: str, **kwargs) -> None:
        """Override to filter text during handover."""
        if self._is_handover_active():
            self.filtered_count += 1
            logger.debug(f"Filtered text during handover: {text}")
            return
        await super().send_text_message(recipient_id, text, **kwargs)


class EnhancedOrchestratorChannel(InputChannel):
    """
    Production-ready input channel for the chatbot server.
    
    Features:
    - Configurable via YAML/JSON files
    - Session state management with persistence
    - Dynamic handover rules evaluation
    - Agent message handling
    - Comprehensive error handling
    - Full logging
    
    Endpoints:
    - POST /init - Initialize session
    - POST /webhook - Handle user messages  
    - GET /poll/<session_id> - Poll for agent messages
    - POST /agent-msg - Receive agent messages
    - POST /agent-release - Agent releases session
    - GET /health - Health check
    """
    
    @classmethod
    def name(cls) -> Text:
        return "enhanced_orchestrator"
    
    def __init__(self) -> None:
        """Initialize the channel with all dependencies."""
        # Initialize core systems
        self._config = init_config(watch=True)  # Enable hot-reload
        self._state_manager = init_state_manager()
        self._rules_engine = get_rules_engine()
        self._backend = get_backend_client()
        
        logger.info("EnhancedOrchestratorChannel initialized")
    
    @classmethod
    def from_credentials(cls, credentials: Optional[Dict[Text, Any]]) -> "EnhancedOrchestratorChannel":
        """Create channel from credentials (called by Rasa)."""
        return cls()
    
    def _get_greeting(self) -> str:
        """Get a random greeting message from config."""
        greetings = self._config.get("bot.greetings", ["Hello! How can I help you?"])
        return random.choice(greetings)
    
    def _get_handover_message(self, key: str, **kwargs) -> str:
        """Get handover-related message from config."""
        message = self._config.get(f"bot.handover_messages.{key}", "")
        if kwargs:
            try:
                message = message.format(**kwargs)
            except KeyError:
                pass
        return message
    
    def _get_error_message(self, error_type: str) -> str:
        """Get user-friendly error message."""
        return self._config.get(
            f"api.error_messages.{error_type}_error",
            "An error occurred. Please try again."
        )
    
    async def _persist_message(
        self, 
        sender: str, 
        session_id: str, 
        content: str,
        is_bot: bool = False,
        user_id: str = ""
    ) -> bool:
        """
        Persist message to conversation server.
        
        Args:
            sender: Sender name/identifier
            session_id: Session ID
            content: Message content
            is_bot: Whether this is a bot message
            user_id: User identifier (for user messages)
            
        Returns:
            True if successful
        """
        try:
            sender_type = "bot" if is_bot else "user"
            await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: self._backend.persist_message_with_retry(
                    session_id=session_id,
                    text=content,
                    sender_type=sender_type,
                    sender_name=sender,
                    user_id=user_id,
                    message_type="TEXT"
                )
            )
            return True
        except BackendClientError as e:
            logger.error(f"Failed to persist message: {e}")
            return False
    
    async def _evaluate_and_handle_handover(
        self,
        text: str,
        intent: Optional[str],
        confidence: float,
        session_id: str,
        is_fallback: bool
    ) -> Optional[RuleResult]:
        """
        Evaluate handover rules and handle if triggered.
        
        Returns:
            RuleResult if handover triggered, None otherwise
        """
        session = self._state_manager.get_session(session_id)
        
        # Skip if already in handover
        if session and session.handover_active:
            logger.debug(f"Session {session_id} already in handover, skipping rule evaluation")
            return None
        
        # Evaluate rules
        context = MessageContext(
            text=text,
            intent=intent,
            intent_confidence=confidence,
            is_fallback=is_fallback,
            session=session
        )
        
        result = self._rules_engine.evaluate(context)
        
        if result.should_handover:
            logger.info(
                f"Handover triggered for session {session_id}: "
                f"Rule={result.rule_name}, Reason={result.reason}"
            )
            
            # Update state
            self._state_manager.trigger_handover(session_id, result.reason or "Rule triggered")
            
            # Get session info for handover notification
            customer_name = session.metadata.get("userName", "") if session and session.metadata else ""
            customer_contact = session.metadata.get("contact", "") if session and session.metadata else ""
            
            # Notify conversation server with enhanced data
            try:
                await asyncio.get_event_loop().run_in_executor(
                    None,
                    lambda: self._backend.notify_handover(
                        session_id=session_id, 
                        reason=result.reason or "",
                        priority=5,  # Default priority
                        summary=f"Handover triggered by rule: {result.rule_name}",
                        customer_name=customer_name,
                        customer_contact=customer_contact
                    )
                )
            except BackendClientError as e:
                logger.error(f"Failed to notify handover: {e}")
                # Continue anyway - state is already updated locally
            
            return result
        
        return None
    
    def blueprint(self, on_new_message):
        """
        Create Sanic blueprint with all routes.
        
        Args:
            on_new_message: Rasa's message handler callback
        """
        bp = Blueprint(self.name(), __name__)
        
        # ========== Session Initialization ==========
        
        @bp.post("/init")
        async def init_session(request: Request):
            """
            Initialize a new chat session.
            
            Request:
                {"userId": "user_123"}
            
            Response:
                {"sessionId": "...", "responses": [...]}
            """
            logger.info(f"[/init] Request received: {request.json}")
            
            try:
                payload = request.json or {}
                user_id = payload.get("userId")
                
                if not user_id:
                    logger.warning("[/init] Missing userId")
                    return response.json(
                        {"error": "Missing 'userId'", "code": "MISSING_USER_ID"},
                        status=400
                    )
                
                # Create session (works in both standalone and connected mode)
                try:
                    session_id, conversation_id, session_data = await asyncio.get_event_loop().run_in_executor(
                        None,
                        lambda: self._backend.create_session(user_id)
                    )
                    is_standalone = session_data.get("mode") == "standalone"
                except BackendClientError as e:
                    # If backend fails, fall back to standalone mode
                    logger.warning(f"[/init] Backend unavailable, creating local session: {e}")
                    import uuid
                    session_id = f"local_{user_id}_{uuid.uuid4().hex[:8]}"
                    conversation_id = None
                    is_standalone = True
                
                # Create local session state
                self._state_manager.create_session(session_id, user_id)
                
                # Get greeting
                greeting = self._get_greeting()
                
                # Persist greeting (will be skipped in standalone mode)
                bot_sender = self._config.get("api.message_persistence.senders.bot", "Bot")
                await self._persist_message(bot_sender, session_id, greeting, is_bot=True)
                
                logger.info(f"[/init] Session created: {session_id} for user: {user_id} (standalone={is_standalone})")
                
                return response.json({
                    "sessionId": session_id,
                    "conversationId": conversation_id,
                    "responses": [{"text": greeting, "recipient_id": session_id}],
                    "mode": "standalone" if is_standalone else "connected"
                })
                
            except Exception as e:
                logger.exception(f"[/init] Unexpected error: {e}")
                return response.json(
                    {"error": self._get_error_message("server"), "code": "INTERNAL_ERROR"},
                    status=500
                )
        
        # ========== User Message Handling ==========
        
        @bp.post("/webhook")
        async def handle_message(request: Request):
            """
            Handle user messages.
            
            Request:
                {"sessionId": "...", "text": "Hello"}
            
            Response:
                {"sessionId": "...", "responses": [...]}
            """
            logger.info(f"[/webhook] Request received")
            
            try:
                payload = request.json or {}
                session_id = payload.get("sessionId")
                text = payload.get("text", "").strip()
                user_id = payload.get("userId")
                
                if not session_id:
                    return response.json(
                        {"error": "Missing 'sessionId'", "code": "MISSING_SESSION"},
                        status=400
                    )
                
                if not text:
                    return response.json(
                        {"error": "Missing 'text'", "code": "MISSING_TEXT"},
                        status=400
                    )
                
                # Get or create session
                session = self._state_manager.get_session(session_id)
                if not session:
                    # Session might exist on conversation server but not locally
                    # Create it locally
                    self._state_manager.create_session(
                        session_id, 
                        user_id or "unknown"
                    )
                    session = self._state_manager.get_session(session_id)
                
                # Update message count
                self._state_manager.update_session(
                    session_id,
                    increment_message_count=True,
                    increment_user_message=True
                )
                
                # ALWAYS persist user message (even during handover)
                sender = user_id or session.user_id if session else "user"
                await self._persist_message(sender, session_id, text)
                
                # Check if in handover mode - if yes, stay silent
                if session and session.handover_active:
                    logger.info(
                        f"[/webhook] Session {session_id} in handover mode - bot silent"
                    )
                    return response.json({
                        "sessionId": session_id,
                        "responses": [],
                        "handover_active": True
                    })
                
                # Create output channel
                output_channel = HandoverAwareOutputChannel(session_id)
                
                # Process through Rasa
                user_message = UserMessage(
                    text=text,
                    output_channel=output_channel,
                    sender_id=session_id,
                    input_channel=self.name(),
                    metadata=payload.get("metadata")
                )
                
                await on_new_message(user_message)
                
                # Get Rasa's response
                bot_responses = output_channel.messages
                
                # Extract intent info for rule evaluation
                # (This would normally come from Rasa's tracker)
                intent = None
                confidence = 1.0
                is_fallback = False
                
                # Try to get tracker info
                try:
                    import aiohttp
                    rasa_url = self._config.get("api.rasa_api.url", "http://localhost:5005")
                    async with aiohttp.ClientSession() as http_session:
                        async with http_session.get(
                            f"{rasa_url}/conversations/{session_id}/tracker",
                            timeout=aiohttp.ClientTimeout(total=2)
                        ) as resp:
                            if resp.status == 200:
                                tracker_data = await resp.json()
                                latest_message = tracker_data.get("latest_message", {})
                                intent_data = latest_message.get("intent", {})
                                intent = intent_data.get("name")
                                confidence = intent_data.get("confidence", 1.0)
                                
                                # Check if fallback
                                if intent in ["nlu_fallback", "out_of_scope"]:
                                    is_fallback = True
                                
                                # Check slots for handover
                                slots = tracker_data.get("slots", {})
                                if slots.get("handover_active"):
                                    self._state_manager.update_session(
                                        session_id,
                                        status=SessionStatus.HANDOVER_PENDING,
                                        handover_active=True
                                    )
                except Exception as e:
                    logger.debug(f"[/webhook] Could not get tracker: {e}")
                
                # Evaluate handover rules (if not already triggered by Rasa action)
                session = self._state_manager.get_session(session_id)
                if session and not session.handover_active:
                    rule_result = await self._evaluate_and_handle_handover(
                        text=text,
                        intent=intent,
                        confidence=confidence,
                        session_id=session_id,
                        is_fallback=is_fallback
                    )
                    
                    if rule_result and rule_result.should_handover:
                        # Add handover message
                        handover_msg = rule_result.message or self._get_handover_message("connecting")
                        bot_responses = [{"text": handover_msg, "recipient_id": session_id}]
                        
                        # Persist handover message
                        bot_sender = self._config.get("api.message_persistence.senders.bot", "Bot")
                        await self._persist_message(bot_sender, session_id, handover_msg, is_bot=True)
                        
                        return response.json({
                            "sessionId": session_id,
                            "responses": bot_responses,
                            "handover": True,
                            "handover_reason": rule_result.reason
                        })
                
                # Persist bot responses
                if bot_responses:
                    bot_sender = self._config.get("api.message_persistence.senders.bot", "Bot")
                    for msg in bot_responses:
                        content = msg.get("text") if isinstance(msg, dict) else str(msg)
                        if content:
                            await self._persist_message(bot_sender, session_id, content, is_bot=True)
                    
                    # Update bot message count
                    self._state_manager.update_session(
                        session_id,
                        increment_bot_message=True,
                        reset_fallback=not is_fallback,
                        increment_fallback=is_fallback
                    )
                
                logger.info(f"[/webhook] Returning {len(bot_responses)} response(s)")
                
                return response.json({
                    "sessionId": session_id,
                    "responses": bot_responses
                })
                
            except Exception as e:
                logger.exception(f"[/webhook] Unexpected error: {e}")
                return response.json(
                    {"error": self._get_error_message("server"), "code": "INTERNAL_ERROR"},
                    status=500
                )
        
        # ========== Agent Message Handling ==========
        
        @bp.post("/agent-msg")
        async def receive_agent_message(request: Request):
            """
            Receive message from agent (via conversation server).
            
            Request:
                {"sessionId": "...", "agentId": "...", "agentName": "...", "text": "..."}
            
            Response:
                {"status": "queued"}
            """
            logger.info(f"[/agent-msg] Request received: {request.json}")
            
            try:
                payload = request.json or {}
                session_id = payload.get("sessionId")
                agent_id = payload.get("agentId")
                agent_name = payload.get("agentName", agent_id)
                text = payload.get("text", "").strip()
                
                if not session_id:
                    return response.json(
                        {"error": "Missing 'sessionId'"},
                        status=400
                    )
                
                if not text:
                    return response.json(
                        {"error": "Missing 'text'"},
                        status=400
                    )
                
                # Check session exists
                session = self._state_manager.get_session(session_id)
                if not session:
                    logger.warning(f"[/agent-msg] Session not found: {session_id}")
                    # Create session in agent mode
                    self._state_manager.create_session(session_id, "unknown")
                    session = self._state_manager.get_session(session_id)
                
                # Update to agent mode if not already
                if session.status != SessionStatus.AGENT_MODE.value:
                    self._state_manager.assign_agent(session_id, agent_id, agent_name)
                    
                    # Send "agent joined" notification
                    join_msg = self._get_handover_message("agent_joined", agent_name=agent_name)
                    if join_msg:
                        self._state_manager.add_pending_message(
                            session_id,
                            join_msg,
                            "system"
                        )
                
                # Add message to pending queue
                # DO NOT persist - conversation server already did
                self._state_manager.add_pending_message(
                    session_id,
                    text,
                    "agent",
                    agent_id=agent_id,
                    agent_name=agent_name
                )
                
                logger.info(f"[/agent-msg] Queued message for session: {session_id}")
                
                return response.json({
                    "status": "queued",
                    "sessionId": session_id
                })
                
            except Exception as e:
                logger.exception(f"[/agent-msg] Unexpected error: {e}")
                return response.json({"error": str(e)}, status=500)
        
        # ========== Polling for Agent Messages ==========
        
        @bp.get("/poll/<session_id:str>")
        async def poll_messages(request: Request, session_id: str):
            """
            Poll for pending agent messages.
            
            Response:
                {"sessionId": "...", "responses": [...]}
            """
            logger.debug(f"[/poll] Request for session: {session_id}")
            
            try:
                # Get and clear pending messages
                messages = self._state_manager.get_pending_messages(session_id)
                
                return response.json({
                    "sessionId": session_id,
                    "responses": messages
                })
                
            except Exception as e:
                logger.exception(f"[/poll] Error: {e}")
                return response.json({
                    "sessionId": session_id,
                    "responses": [],
                    "error": str(e)
                })
        
        # ========== Agent Release ==========
        
        @bp.post("/agent-release")
        async def agent_release(request: Request):
            """
            Handle agent releasing session.
            
            Request:
                {"sessionId": "..."}
            
            Response:
                {"status": "released"}
            """
            logger.info(f"[/agent-release] Request received: {request.json}")
            
            try:
                payload = request.json or {}
                session_id = payload.get("sessionId")
                
                if not session_id:
                    return response.json(
                        {"error": "Missing 'sessionId'"},
                        status=400
                    )
                
                # Release handover
                session = self._state_manager.release_handover(session_id)
                
                if not session:
                    return response.json(
                        {"error": "Session not found"},
                        status=404
                    )
                
                # Add "agent left" message
                leave_msg = self._get_handover_message("agent_left")
                if leave_msg:
                    self._state_manager.add_pending_message(
                        session_id,
                        leave_msg,
                        "system"
                    )
                
                # Reset Rasa tracker slot
                try:
                    import aiohttp
                    rasa_url = self._config.get("api.rasa_api.url", "http://localhost:5005")
                    async with aiohttp.ClientSession() as http_session:
                        await http_session.post(
                            f"{rasa_url}/conversations/{session_id}/tracker/events",
                            json={"event": "slot", "name": "handover_active", "value": False},
                            timeout=aiohttp.ClientTimeout(total=2)
                        )
                except Exception as e:
                    logger.debug(f"[/agent-release] Could not reset Rasa slot: {e}")
                
                logger.info(f"[/agent-release] Session released: {session_id}")
                
                return response.json({
                    "status": "released",
                    "sessionId": session_id
                })
                
            except Exception as e:
                logger.exception(f"[/agent-release] Error: {e}")
                return response.json({"error": str(e)}, status=500)
        
        # ========== Handover Status ==========
        
        @bp.get("/handover-status/<session_id:str>")
        async def get_handover_status(request: Request, session_id: str):
            """Get handover status for a session."""
            session = self._state_manager.get_session(session_id)
            
            if not session:
                return response.json(
                    {"error": "Session not found"},
                    status=404
                )
            
            return response.json({
                "sessionId": session_id,
                "status": session.status,
                "handover_active": session.handover_active,
                "assigned_agent": session.assigned_agent_id
            })
        
        @bp.post("/handover-status")
        async def update_handover_status(request: Request):
            """
            Update handover status (for external systems).
            
            Request:
                {"sessionId": "...", "handover_active": true/false}
            """
            payload = request.json or {}
            session_id = payload.get("sessionId")
            handover_active = payload.get("handover_active")
            
            if not session_id:
                return response.json({"error": "Missing 'sessionId'"}, status=400)
            
            if handover_active is None:
                return response.json({"error": "Missing 'handover_active'"}, status=400)
            
            if handover_active:
                reason = payload.get("reason", "External trigger")
                self._state_manager.trigger_handover(session_id, reason)
            else:
                self._state_manager.release_handover(session_id)
            
            return response.json({
                "sessionId": session_id,
                "handover_active": handover_active,
                "status": "updated"
            })
        
        # ========== Health Check ==========
        
        @bp.get("/health")
        async def health_check(request: Request):
            """Health check endpoint."""
            stats = self._state_manager.get_session_stats()
            backend_status = self._backend.health_check()
            
            # Determine overall status
            if self._backend.standalone_mode:
                status = "healthy"
                status_message = "Running in standalone mode"
            elif backend_status.get("connected"):
                status = "healthy"
                status_message = "Fully connected"
            else:
                status = "degraded"
                status_message = backend_status.get("message", "Backend unavailable")
            
            return response.json({
                "status": status,
                "status_message": status_message,
                "timestamp": datetime.now().isoformat(),
                "sessions": stats.get("total_sessions", 0),
                "active_handovers": stats.get("active_handovers", 0),
                "backend": backend_status
            })
        
        # ========== Admin Routes ==========
        # Inline admin routes instead of nested blueprint (Sanic limitation)
        
        @bp.get("/admin/health")
        async def admin_health(request: Request):
            """Admin health check."""
            stats = self._state_manager.get_session_stats()
            backend_status = self._backend.get_status()
            return response.json({
                "status": "healthy",
                "timestamp": datetime.now().isoformat(),
                "backend": backend_status,
                **stats
            })
        
        @bp.get("/admin/stats")
        async def admin_stats(request: Request):
            """Get system statistics."""
            stats = self._state_manager.get_session_stats()
            rules = self._rules_engine.get_all_rules()
            enabled_rules = sum(1 for r in rules if r.get("enabled", True))
            backend_status = self._backend.get_status()
            
            return response.json({
                **stats,
                "total_rules": len(rules),
                "enabled_rules": enabled_rules,
                "standalone_mode": backend_status.get("standalone_mode", True),
                "backend_connected": backend_status.get("is_connected", False)
            })
        
        @bp.get("/admin/backend/status")
        async def backend_status(request: Request):
            """Get detailed backend connection status."""
            status = self._backend.get_status()
            health = self._backend.health_check(force=True)  # Force check
            return response.json({
                **status,
                "health_check": health
            })
        
        @bp.post("/admin/backend/toggle-mode")
        async def toggle_backend_mode(request: Request):
            """Toggle between standalone and connected mode."""
            payload = request.json or {}
            standalone = payload.get("standalone_mode")
            
            if standalone is None:
                # Toggle
                standalone = not self._backend.standalone_mode
            
            self._backend.set_standalone_mode(standalone)
            
            return response.json({
                "standalone_mode": standalone,
                "message": "Switched to standalone mode" if standalone else "Switched to connected mode"
            })
        
        @bp.post("/admin/backend/test-connection")
        async def test_backend_connection(request: Request):
            """Test connection to conversation server."""
            health = self._backend.health_check(force=True)
            return response.json(health)
        
        @bp.get("/admin/rules")
        async def list_rules(request: Request):
            """List all handover rules."""
            rules = self._rules_engine.get_all_rules()
            return response.json({"rules": rules})
        
        @bp.post("/admin/rules")
        async def create_rule(request: Request):
            """Create a new handover rule."""
            payload = request.json or {}
            
            if not payload.get("name"):
                return response.json({"error": "Missing 'name'"}, status=400)
            if not payload.get("type"):
                return response.json({"error": "Missing 'type'"}, status=400)
            
            rule = self._rules_engine.add_rule(payload)
            logger.info(f"Created rule: {rule.get('id')}")
            
            return response.json(rule, status=201)
        
        @bp.put("/admin/rules/<rule_id:str>")
        async def update_rule(request: Request, rule_id: str):
            """Update an existing rule."""
            payload = request.json or {}
            rule = self._rules_engine.update_rule(rule_id, payload)
            
            if not rule:
                return response.json({"error": "Rule not found"}, status=404)
            
            logger.info(f"Updated rule: {rule_id}")
            return response.json(rule)
        
        @bp.delete("/admin/rules/<rule_id:str>")
        async def delete_rule(request: Request, rule_id: str):
            """Delete a rule."""
            success = self._rules_engine.delete_rule(rule_id)
            
            if not success:
                return response.json({"error": "Rule not found"}, status=404)
            
            logger.info(f"Deleted rule: {rule_id}")
            return response.json({"status": "deleted", "id": rule_id})
        
        @bp.get("/admin/sessions")
        async def list_sessions(request: Request):
            """List all sessions."""
            status_filter = request.args.get("status")
            sessions = self._state_manager.get_all_sessions()
            
            # Convert to list of dicts (sessions is already a List[SessionData])
            session_list = []
            for session in sessions:
                # Skip if filtering by status and doesn't match
                if status_filter and session.status != status_filter:
                    continue
                
                session_dict = {
                    "session_id": session.session_id,
                    "user_id": session.user_id,
                    "status": session.status,
                    "handover_active": session.handover_active,
                    "assigned_agent_id": session.assigned_agent_id,
                    "assigned_agent_name": session.assigned_agent_name,
                    "message_count": session.message_count,
                    "created_at": session.created_at,
                    "last_activity": session.last_message_at or session.updated_at
                }
                session_list.append(session_dict)
            
            return response.json({"sessions": session_list})
        
        @bp.post("/admin/sessions/<session_id:str>/force-handover")
        async def force_handover(request: Request, session_id: str):
            """Force a session into handover mode."""
            payload = request.json or {}
            reason = payload.get("reason", "Admin forced handover")
            
            session = self._state_manager.trigger_handover(session_id, reason)
            if not session:
                return response.json({"error": "Session not found"}, status=404)
            
            logger.info(f"Admin forced handover for: {session_id}")
            return response.json({"status": "handover_triggered", "session_id": session_id})
        
        @bp.post("/admin/sessions/<session_id:str>/force-release")
        async def force_release(request: Request, session_id: str):
            """Force release a session from handover."""
            session = self._state_manager.release_handover(session_id)
            if not session:
                return response.json({"error": "Session not found"}, status=404)
            
            logger.info(f"Admin forced release for: {session_id}")
            return response.json({"status": "released", "session_id": session_id})
        
        @bp.get("/admin/config")
        async def get_config(request: Request):
            """Get all configuration."""
            return response.json({
                "bot": self._config.get_section("bot"),
                "api": self._config.get_section("api"),
                "rules": self._config.get_section("rules")
            })
        
        @bp.post("/admin/config/reload")
        async def reload_config(request: Request):
            """Hot-reload configuration files."""
            try:
                self._config.reload()
                self._rules_engine.reload_rules()
                logger.info("Configuration reloaded via admin API")
                return response.json({"status": "reloaded"})
            except Exception as e:
                logger.error(f"Config reload failed: {e}")
                return response.json({"error": str(e)}, status=500)
        
        # ========== Config Editing Endpoints ==========
        
        @bp.get("/admin/config/api")
        async def get_api_config(request: Request):
            """Get API configuration."""
            return response.json(self._config.get_section("api"))
        
        @bp.post("/admin/config/api")
        async def update_api_config(request: Request):
            """
            Update API configuration.
            
            Request body: Full or partial API config
            Example:
            {
                "conversation_server": {
                    "base_url": "http://192.168.1.5:8998/api/v2",
                    "bot_id": "support-chatbot"
                }
            }
            """
            try:
                data = request.json
                if not data:
                    return response.json({"error": "No configuration provided"}, status=400)
                
                # Get current config
                current = self._config.get_section("api")
                
                # Deep merge the updates
                def deep_merge(base, updates):
                    for key, value in updates.items():
                        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                            deep_merge(base[key], value)
                        else:
                            base[key] = value
                    return base
                
                merged = deep_merge(current, data)
                
                # Update in-memory config
                self._config.set("api", merged)
                
                # Save to file
                if self._config.save_section("api"):
                    logger.info("API configuration updated and saved")
                    return response.json({
                        "status": "updated",
                        "config": merged
                    })
                else:
                    return response.json({"error": "Failed to save configuration"}, status=500)
                    
            except Exception as e:
                logger.error(f"Failed to update API config: {e}")
                return response.json({"error": str(e)}, status=500)
        
        @bp.get("/admin/config/bot")
        async def get_bot_config(request: Request):
            """Get bot configuration."""
            return response.json(self._config.get_section("bot"))
        
        @bp.post("/admin/config/bot")
        async def update_bot_config(request: Request):
            """
            Update bot configuration.
            
            Request body: Full or partial bot config
            Example:
            {
                "greetings": ["Hello! How can I help?", "Hi there!"],
                "session": {
                    "timeout_seconds": 1800
                }
            }
            """
            try:
                data = request.json
                if not data:
                    return response.json({"error": "No configuration provided"}, status=400)
                
                # Get current config
                current = self._config.get_section("bot")
                
                # Deep merge
                def deep_merge(base, updates):
                    for key, value in updates.items():
                        if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                            deep_merge(base[key], value)
                        else:
                            base[key] = value
                    return base
                
                merged = deep_merge(current, data)
                
                # Update in-memory config
                self._config.set("bot", merged)
                
                # Save to file
                if self._config.save_section("bot"):
                    logger.info("Bot configuration updated and saved")
                    return response.json({
                        "status": "updated",
                        "config": merged
                    })
                else:
                    return response.json({"error": "Failed to save configuration"}, status=500)
                    
            except Exception as e:
                logger.error(f"Failed to update bot config: {e}")
                return response.json({"error": str(e)}, status=500)
        
        @bp.get("/admin/config/rules")
        async def get_rules_config(request: Request):
            """Get handover rules configuration."""
            return response.json(self._config.get_section("rules"))
        
        @bp.post("/admin/config/rules")
        async def update_rules_config(request: Request):
            """
            Update handover rules configuration.
            
            Request body: Full rules config with all rules
            Example:
            {
                "rules": [
                    {
                        "id": "rule_001",
                        "name": "Talk to Human",
                        "enabled": true,
                        "trigger_type": "intent",
                        "trigger_value": "request_human"
                    }
                ]
            }
            """
            try:
                data = request.json
                if not data:
                    return response.json({"error": "No configuration provided"}, status=400)
                
                # Update in-memory config
                self._config.set("rules", data)
                
                # Save to file
                if self._config.save_section("rules"):
                    # Reload rules engine
                    self._rules_engine.reload_rules()
                    logger.info("Rules configuration updated and saved")
                    return response.json({
                        "status": "updated",
                        "config": data
                    })
                else:
                    return response.json({"error": "Failed to save configuration"}, status=500)
                    
            except Exception as e:
                logger.error(f"Failed to update rules config: {e}")
                return response.json({"error": str(e)}, status=500)
        
        # ========== Agent Messaging Endpoint ==========
        
        @bp.post("/send-agent-msg")
        async def agent_message(request: Request):
            """
            Endpoint for agents to send messages to users.
            
            This allows human agents to send messages to users during handover.
            
            Request:
            {
                "sessionId": "session_123",
                "text": "Hello, I'm here to help!",
                "agentName": "Agent Smith"
            }
            
            Response:
            {
                "status": "sent",
                "sessionId": "...",
                "timestamp": "..."
            }
            """
            try:
                data = request.json
                session_id = data.get("sessionId")
                text = data.get("text", "")
                agent_name = data.get("agentName", "Agent")
                
                if not session_id:
                    return response.json({"error": "sessionId is required"}, status=400)
                
                if not text:
                    return response.json({"error": "text is required"}, status=400)
                
                # Check if session exists and is in handover
                session = self._state_manager.get_session(session_id)
                if not session:
                    return response.json({"error": "Session not found"}, status=404)
                
                if not session.handover_active:
                    logger.warning(f"Agent message to non-handover session: {session_id}")
                    # Still allow but log warning
                
                # NOTE: DO NOT persist agent messages here!
                # Agent messages come from the conversation server and are already
                # persisted there. We only persist bot/user messages, not agent messages.
                
                # Queue the message for polling by the client
                self._state_manager.add_pending_message(
                    session_id,
                    text,
                    "agent",
                    agent_id="admin",
                    agent_name=agent_name
                )
                
                logger.info(f"Agent message queued (not persisted): session={session_id}, agent={agent_name}")
                
                return response.json({
                    "status": "sent",
                    "sessionId": session_id,
                    "agentName": agent_name,
                    "timestamp": datetime.now().isoformat()
                })
                
            except Exception as e:
                logger.error(f"Agent message failed: {e}")
                return response.json({"error": str(e)}, status=500)
        
        return bp


# Keep backward compatibility with existing credentials.yml
OrchestratorRestInput = EnhancedOrchestratorChannel
