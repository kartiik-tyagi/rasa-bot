from typing import Any, Dict, List, Optional, Text
import json
import os
from collections import defaultdict
from sanic import Blueprint, response
from rasa.core.channels.channel import InputChannel, OutputChannel, UserMessage, CollectingOutputChannel
from .backend_client import BackendClient, BackendClientError
from .response_interceptor import PersistingOutputCollector
import logging
import asyncio

# In-memory queue for pending agent messages
_pending_messages: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

# In-memory handover state tracking (session_id -> handover_active)
_handover_states: Dict[str, bool] = {}

# Global tracker storage for accessing slot values (session_id -> tracker)
_session_trackers: Dict[str, Any] = {}


class HandoverFilteringOutputChannel(CollectingOutputChannel):
    """
    Custom output channel that filters out bot messages during active handover.
    This ensures messages are dropped at the Rasa level, not just at the API response level.
    """
    
    def __init__(self, session_id: str):
        super().__init__()
        self.session_id = session_id
        self.logger = logging.getLogger(__name__)
        self.filtered_count = 0  # Track how many messages were filtered
    
    def _is_handover_active(self) -> bool:
        """Check if handover is active for this session."""
        # First check the in-memory dictionary
        if _handover_states.get(self.session_id, False):
            return True
        
        # Also check the tracker if available
        tracker = _session_trackers.get(self.session_id)
        if tracker:
            handover_active = tracker.get_slot("handover_active")
            if handover_active:
                # Update in-memory state for future checks
                _handover_states[self.session_id] = True
                self.logger.info(
                    f"[HandoverFilteringOutputChannel] Handover active detected from tracker "
                    f"for session_id={self.session_id}, updating _handover_states"
                )
                return True
        
        return False
    
    async def send_message(self, recipient_id: str, message: Dict[str, Any], **kwargs: Any) -> None:
        """Override to filter messages during handover."""
        if self._is_handover_active():
            self.filtered_count += 1
            self.logger.warning(
                f"[HandoverFilteringOutputChannel] Filtering out send_message during handover "
                f"for session_id={self.session_id}: {message}"
            )
            return  # Don't send message during handover
        await super().send_message(recipient_id, message, **kwargs)
    
    async def send_response(self, recipient_id: str, message: Dict[str, Any]) -> None:
        """Override to filter responses during handover."""
        if self._is_handover_active():
            self.filtered_count += 1
            self.logger.warning(
                f"[HandoverFilteringOutputChannel] Filtering out send_response during handover "
                f"for session_id={self.session_id}: {message}"
            )
            return  # Don't send response during handover
        await super().send_response(recipient_id, message)
    
    async def send_text_message(self, recipient_id: str, text: str, **kwargs: Any) -> None:
        """Override to filter text messages during handover."""
        if self._is_handover_active():
            self.filtered_count += 1
            self.logger.warning(
                f"[HandoverFilteringOutputChannel] Filtering out text message during handover "
                f"for session_id={self.session_id}: {text}"
            )
            return  # Don't send text during handover
        await super().send_text_message(recipient_id, text, **kwargs)

class OrchestratorRestInput(InputChannel):
    """
    InputChannel similar to REST, but enforces persistence:
    - Conversation init: ask backend for conversationId and return to UI
    - User message: persist to backend BEFORE processing
    - Bot messages: intercepted and persisted AFTER send
    """

    @classmethod
    def name(cls) -> Text:
        return "orchestrator_rest"

    def __init__(self, backend_base_url: Optional[str] = None, backend_token: Optional[str] = None) -> None:
        self.backend = BackendClient(base_url=backend_base_url, token=backend_token)
        self.logger = logging.getLogger(__name__)

    @classmethod
    def from_credentials(cls, credentials: Optional[Dict[Text, Any]]) -> "OrchestratorRestInput":
        creds = credentials or {}
        base_url = creds.get("backend_base_url") or os.getenv("BACKEND_BASE_URL")
        token = creds.get("backend_token") or os.getenv("BACKEND_TOKEN")
        return cls(backend_base_url=base_url, backend_token=token)

    def _persist_with_retry(self, kind: str, sender: str, target_session_id: str, content: str, attempts: int = 3) -> None:
        last_error: Optional[Exception] = None
        for _ in range(attempts):
            try:
                self.backend.persist_message(kind=kind, sender=sender, target_session_id=target_session_id, content=content)
                return
            except Exception as e:  # BackendClientError or request issues
                last_error = e
        if last_error:
            raise BackendClientError(f"Failed to persist message after {attempts} attempts: {last_error}")

    def blueprint(self, on_new_message):
        bp = Blueprint(self.name(), __name__)

        @bp.post("/webhook")
        async def receive(request):
            logger = self.logger
            logger.info(f"[OrchestratorRestInput] /webhook called. Payload: {request.json}")
            try:
                payload = request.json or {}
                text: Text = payload.get("text")
                session_id: Optional[Text] = payload.get("sessionId")
                user_id: Optional[Text] = payload.get("userId")
                metadata: Optional[Dict[str, Any]] = payload.get("metadata")

                if not text:
                    logger.warning("[OrchestratorRestInput] Missing 'text' in payload.")
                    return response.json({"error": "Missing 'text'"}, status=400)

                # Initialize session if not provided
                if not session_id:
                    if not user_id:
                        logger.warning("[OrchestratorRestInput] Missing 'userId' for session init.")
                        return response.json({"error": "Missing 'userId' for session init"}, status=400)
                    session_id, conversation_id, _ = self.backend.create_session(user_id)
                    logger.info(f"[OrchestratorRestInput] New session initialized: session_id={session_id}, conversation_id={conversation_id}")
                else:
                    conversation_id = payload.get("conversationId")

                # Persist user message BEFORE any NLU/dialogue (retry to avoid drops)
                # Always persist user messages
                logger.info(f"[OrchestratorRestInput] Persisting user message: text={text}, user_id={user_id}, session_id={session_id}")
                self._persist_with_retry(kind="B", sender=user_id or "user", target_session_id=session_id, content=text)

                # Prepare output channel that collects bot messages AND filters during handover
                oc = HandoverFilteringOutputChannel(session_id=session_id)

                # Process message through Rasa Core
                logger.info(f"[OrchestratorRestInput] Processing message through Rasa Core for session_id={session_id}")
                user_msg = UserMessage(text=text,
                                       output_channel=oc,
                                       sender_id=session_id,
                                       input_channel=self.name(),
                                       metadata=metadata)
                await on_new_message(user_msg)
                
                # After processing, sync the handover state from tracker to _handover_states
                # Query Rasa's REST API to get the current tracker state
                try:
                    import aiohttp
                    
                    # Query Rasa's conversations API to get the latest tracker
                    rasa_api_url = "http://localhost:5005"
                    tracker_url = f"{rasa_api_url}/conversations/{session_id}/tracker"
                    
                    async with aiohttp.ClientSession() as session:
                        async with session.get(tracker_url, timeout=aiohttp.ClientTimeout(total=2)) as resp:
                            if resp.status == 200:
                                tracker_data = await resp.json()
                                slots = tracker_data.get("slots", {})
                                handover_active = slots.get("handover_active", False)
                                
                                if handover_active is True:
                                    _handover_states[session_id] = True
                                    logger.info(
                                        f"[OrchestratorRestInput] Synced handover state from Rasa API: "
                                        f"session_id={session_id}, handover_active=True"
                                    )
                                elif handover_active is False and session_id in _handover_states:
                                    _handover_states[session_id] = False
                                    logger.info(
                                        f"[OrchestratorRestInput] Synced handover state from Rasa API: "
                                        f"session_id={session_id}, handover_active=False"
                                    )
                            else:
                                logger.debug(f"[OrchestratorRestInput] Failed to get tracker from Rasa API: status={resp.status}")
                    
                    logger.info(f"[OrchestratorRestInput] Generated {len(oc.messages)} bot message(s)")
                except Exception as e:
                    logger.debug(f"[OrchestratorRestInput] Could not sync handover state from Rasa API: {e}")

                # Persist bot messages AFTER generation (if any)
                # Check handover state from both in-memory dict and the output channel
                is_handover_active = _handover_states.get(session_id, False)

                if not is_handover_active and len(oc.messages) > 0:
                    # Before handover: persist bot messages
                    for m in oc.messages:
                        try:
                            content = m.get("text") if isinstance(m, dict) else str(m)
                            if content is None:
                                content = json.dumps(m)
                            logger.info(f"[OrchestratorRestInput] Persisting bot message: {content}")
                            self._persist_with_retry(kind="B", sender="Bot", target_session_id=session_id, content=content)
                            logger.info(f"[OrchestratorRestInput] Bot message persisted for session_id={session_id}")
                        except Exception as e:
                            logger.error(f"[OrchestratorRestInput] Failed to persist bot message: {e}")
                            raise BackendClientError(f"Failed to persist bot message: {e}")
                    bot_messages = oc.messages
                elif is_handover_active:
                    # After handover: do NOT persist bot messages
                    logger.warning(
                        f"[OrchestratorRestInput] Handover is active for session_id={session_id}. "
                        f"Filtering out {len(oc.messages)} bot message(s) before returning to UI. Bot should remain silent."
                    )
                    bot_messages = []
                else:
                    logger.info(f"[OrchestratorRestInput] No bot messages generated for session_id={session_id}")
                    bot_messages = []

                # Return responses to UI (filtered if handover is active)
                logger.info(f"[OrchestratorRestInput] Returning {len(bot_messages)} response(s) to UI for session_id={session_id}")
                return response.json({
                    "sessionId": session_id,
                    "conversationId": conversation_id,
                    "responses": bot_messages
                })
            except BackendClientError as be:
                logger.error(f"[OrchestratorRestInput] BackendClientError: {be}")
                return response.json({"error": str(be)}, status=503)
            except Exception as e:
                logger.error(f"[OrchestratorRestInput] Unhandled error: {e}")
                return response.json({"error": f"Unhandled error: {e}"}, status=500)

        @bp.post("/init")
        async def init_conv(request):
            logger = self.logger
            logger.info(f"[OrchestratorRestInput] /init called. Payload: {request.json}")
            try:
                payload = request.json or {}
                user_id: Optional[Text] = payload.get("userId")
                if not user_id:
                    logger.warning("[OrchestratorRestInput] Missing 'userId' in /init payload.")
                    return response.json({"error": "Missing 'userId'"}, status=400)

                session_id, conversation_id, _ = self.backend.create_session(user_id)
                logger.info(f"[OrchestratorRestInput] Session initialized in /init: session_id={session_id}, conversation_id={conversation_id}")

                # Auto-greeting bot messages, persisted before returning
                greetings = [
                    "Hi how are you?",
                    "How may I assist you today ?",
                ]
                for msg in greetings:
                    logger.info(f"[OrchestratorRestInput] Persisting greeting: {msg}")
                    self._persist_with_retry(kind="B", sender="Bot", target_session_id=session_id, content=msg)

                # Return greetings so UI can render immediately if desired
                responses = [{"recipient_id": session_id, "text": g} for g in greetings]
                logger.info(f"[OrchestratorRestInput] Returning greetings to UI: {responses}")
                return response.json({"sessionId": session_id, "conversationId": conversation_id, "responses": responses})
            except BackendClientError as be:
                logger.error(f"[OrchestratorRestInput] BackendClientError in /init: {be}")
                return response.json({"error": str(be)}, status=503)
            except Exception as e:
                logger.error(f"[OrchestratorRestInput] Unhandled error in /init: {e}")
                return response.json({"error": f"Unhandled error: {e}"}, status=500)

        @bp.post("/agent_message")
        async def agent_message(request):
            logger = self.logger
            logger.info(f"[OrchestratorRestInput] /agent_message called. Payload: {request.json}")
            try:
                payload = request.json or {}
                session_id: Optional[Text] = payload.get("sessionId")
                text: Optional[Text] = payload.get("text")
                agent_id: Text = payload.get("agentId") or "agent"

                if not session_id:
                    logger.warning("[OrchestratorRestInput] Missing 'sessionId' in /agent_message payload.")
                    return response.json({"error": "Missing 'sessionId'"}, status=400)
                if not text:
                    logger.warning("[OrchestratorRestInput] Missing 'text' in /agent_message payload.")
                    return response.json({"error": "Missing 'text'"}, status=400)

                # Never persist agent messages to backend
                logger.info(f"[OrchestratorRestInput] Agent message will NOT be persisted for session_id={session_id}")

                # Queue message for UI polling
                msg = {"recipient_id": session_id, "text": text, "source": "agent", "from": agent_id}
                _pending_messages[session_id].append(msg)
                logger.info(f"[OrchestratorRestInput] Queued agent message for polling: {msg}")

                # Echo back in the same shape UI expects
                resp_payload = {
                    "sessionId": session_id,
                    "responses": [msg]
                }
                logger.info(f"[OrchestratorRestInput] Returning agent message response: {resp_payload}")
                return response.json(resp_payload)
            except BackendClientError as be:
                logger.error(f"[OrchestratorRestInput] BackendClientError in /agent_message: {be}")
                return response.json({"error": str(be)}, status=503)
            except Exception as e:
                logger.error(f"[OrchestratorRestInput] Unhandled error in /agent_message: {e}")
                return response.json({"error": f"Unhandled error: {e}"}, status=500)

        @bp.get("/poll/<session_id>")
        async def poll_messages(request, session_id: str):
            logger = self.logger
            logger.info(f"[OrchestratorRestInput] /poll called for session_id={session_id}")
            try:
                # Return and clear pending messages for this session
                messages = _pending_messages.get(session_id, [])
                if messages:
                    _pending_messages[session_id] = []
                    logger.info(f"[OrchestratorRestInput] Returning polled messages: {messages}")
                return response.json({
                    "sessionId": session_id,
                    "responses": messages
                })
            except Exception as e:
                logger.error(f"[OrchestratorRestInput] Unhandled error in /poll: {e}")
                return response.json({"error": f"Unhandled error: {e}"}, status=500)

        @bp.post("/handover_status")
        async def handover_status(request):
            """
            Update handover status for a session.
            This endpoint is called after the action_trigger_agent_handover action completes.
            
            Payload:
            {
              "sessionId": "...",
              "handover_active": true/false
            }
            """
            logger = self.logger
            logger.info(f"[OrchestratorRestInput] /handover_status called. Payload: {request.json}")
            try:
                payload = request.json or {}
                session_id: Optional[Text] = payload.get("sessionId")
                handover_active: Optional[bool] = payload.get("handover_active")
                
                if not session_id:
                    logger.warning("[OrchestratorRestInput] Missing 'sessionId' in /handover_status payload.")
                    return response.json({"error": "Missing 'sessionId'"}, status=400)
                
                if handover_active is None:
                    logger.warning("[OrchestratorRestInput] Missing 'handover_active' in /handover_status payload.")
                    return response.json({"error": "Missing 'handover_active'"}, status=400)
                
                # Update the in-memory handover state
                _handover_states[session_id] = handover_active
                logger.info(
                    f"[OrchestratorRestInput] Handover status updated for session_id={session_id}: "
                    f"handover_active={handover_active}"
                )
                
                return response.json({
                    "sessionId": session_id,
                    "handover_active": handover_active,
                    "status": "updated"
                })
            except Exception as e:
                logger.error(f"[OrchestratorRestInput] Unhandled error in /handover_status: {e}")
                return response.json({"error": f"Unhandled error: {e}"}, status=500)

        @bp.get("/handover_status/<session_id>")
        async def get_handover_status(request, session_id: str):
            """Get current handover status for a session."""
            logger = self.logger
            logger.info(f"[OrchestratorRestInput] /handover_status GET called for session_id={session_id}")
            try:
                handover_active = _handover_states.get(session_id, False)
                logger.info(
                    f"[OrchestratorRestInput] Current handover status for session_id={session_id}: {handover_active}"
                )
                return response.json({
                    "sessionId": session_id,
                    "handover_active": handover_active
                })
            except Exception as e:
                logger.error(f"[OrchestratorRestInput] Unhandled error in GET /handover_status: {e}")
                return response.json({"error": f"Unhandled error: {e}"}, status=500)

        return bp
