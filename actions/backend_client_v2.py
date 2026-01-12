"""
Backend Client Module - Enhanced Version

Handles all communication with the external Conversation Server.
All endpoints and settings are fully configurable via config files.

Features:
- Configurable API endpoints
- Retry logic with exponential backoff
- Proper error handling and logging
- Connection pooling
- Async support

Author: Chatbot Server Team
Version: 2.0.0
"""

import logging
import time
import asyncio
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

try:
    import aiohttp
    AIOHTTP_AVAILABLE = True
except ImportError:
    AIOHTTP_AVAILABLE = False

from .core.config_loader import get_config

logger = logging.getLogger(__name__)


class BackendClientError(Exception):
    """Base exception for backend client errors."""
    
    def __init__(self, message: str, status_code: Optional[int] = None, 
                 response_body: Optional[str] = None):
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body


class ConnectionError(BackendClientError):
    """Raised when connection to backend fails."""
    pass


class TimeoutError(BackendClientError):
    """Raised when request times out."""
    pass


class APIError(BackendClientError):
    """Raised when API returns an error response."""
    pass


class BackendClient:
    """
    Client for communicating with the Conversation Server.
    
    All API endpoints are configurable via config/api_config.yaml.
    No hardcoded URLs - everything is dynamic.
    
    Usage:
        client = BackendClient()
        session_id = await client.create_session("user_123")
        await client.persist_message("B", "Bot", session_id, "Hello!")
    """
    
    _instance: Optional['BackendClient'] = None
    
    def __new__(cls, *args, **kwargs):
        """Singleton pattern for connection reuse."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        """Initialize the backend client."""
        if self._initialized:
            return
        
        self._initialized = True
        self._config = get_config()
        self._session: Optional[requests.Session] = None
        self._async_session: Optional[Any] = None  # aiohttp.ClientSession
        
        # Standalone mode tracking
        self._standalone_mode: bool = self._config.get(
            "api.conversation_server.standalone_mode", True
        )
        
        # Connection status tracking
        self._is_connected: bool = False
        self._last_connection_check: Optional[datetime] = None
        self._connection_error_logged: bool = False  # Prevent log spam
        
        # Setup sync session with retry
        self._setup_sync_session()
        
        mode_str = "STANDALONE" if self._standalone_mode else "CONNECTED"
        logger.info(f"BackendClient initialized (mode: {mode_str})")
    
    @property
    def standalone_mode(self) -> bool:
        """Check if running in standalone mode."""
        return self._standalone_mode
    
    @property
    def is_connected(self) -> bool:
        """Check if connected to conversation server."""
        return self._is_connected and not self._standalone_mode
    
    def set_standalone_mode(self, enabled: bool) -> None:
        """Toggle standalone mode at runtime."""
        self._standalone_mode = enabled
        self._connection_error_logged = False  # Reset error logging
        mode_str = "STANDALONE" if enabled else "CONNECTED"
        logger.info(f"BackendClient mode changed to: {mode_str}")
    
    def _setup_sync_session(self) -> None:
        """Setup requests session with retry strategy."""
        self._session = requests.Session()
        
        # Get retry config (reduced defaults for faster failures)
        retry_config = self._config.get("api.conversation_server.retry", {})
        max_attempts = retry_config.get("max_attempts", 2)
        
        # Setup retry strategy
        retry_strategy = Retry(
            total=max_attempts,
            backoff_factor=retry_config.get("delay_seconds", 1),
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["HEAD", "GET", "OPTIONS", "POST", "PUT", "DELETE"]
        )
        
        adapter = HTTPAdapter(max_retries=retry_strategy)
        self._session.mount("http://", adapter)
        self._session.mount("https://", adapter)
    
    def _get_base_url(self) -> str:
        """Get the conversation server base URL."""
        return self._config.get("api.conversation_server.base_url", "").rstrip("/")
    
    def _get_bot_id(self) -> str:
        """Get the bot identifier for API paths."""
        return self._config.get("api.conversation_server.bot_id", "support-chatbot")
    
    def _get_endpoint(self, endpoint_key: str, session_id: str = "") -> str:
        """
        Get full URL for an endpoint with placeholder substitution.
        
        Args:
            endpoint_key: Key from config (e.g., "session_init", "persist_message")
            session_id: Session ID for {session_id} placeholder
            
        Returns:
            Full URL with placeholders replaced
        """
        base_url = self._get_base_url()
        endpoint = self._config.get(
            f"api.conversation_server.endpoints.{endpoint_key}", 
            ""
        )
        
        # Replace placeholders
        bot_id = self._get_bot_id()
        endpoint = endpoint.replace("{bot_id}", bot_id)
        if session_id:
            endpoint = endpoint.replace("{session_id}", session_id)
        
        return f"{base_url}{endpoint}"
    
    def _get_headers(self) -> Dict[str, str]:
        """Get request headers including authentication."""
        headers = {"Content-Type": "application/json"}
        
        token = self._config.get("api.conversation_server.token")
        if token:
            headers["Authorization"] = token
        
        return headers
    
    def _get_timeout(self) -> float:
        """Get request timeout."""
        return self._config.get("api.conversation_server.timeout_seconds", 10)
    
    def _get_error_message(self, error_type: str) -> str:
        """Get user-friendly error message from config."""
        default_messages = {
            "connection": "Unable to connect to server",
            "timeout": "Request timed out",
            "server": "Server error occurred",
            "session": "Session error"
        }
        
        return self._config.get(
            f"api.error_messages.{error_type}_error",
            default_messages.get(error_type, "An error occurred")
        )
    
    def _generate_local_session_id(self, user_id: str) -> str:
        """Generate a local session ID for standalone mode."""
        import uuid
        return f"local_{user_id}_{uuid.uuid4().hex[:8]}"
    
    # ========== Session Management ==========
    
    def create_session(
        self, 
        user_id: str, 
        user_name: str = "", 
        metadata: Optional[Dict[str, Any]] = None
    ) -> Tuple[str, Optional[str], Dict[str, Any]]:
        """
        Initialize a new chat session.
        
        In standalone mode: Creates local session without calling conversation server.
        In connected mode: Calls conversation server to create session.
        
        Args:
            user_id: User identifier
            user_name: Optional user display name
            metadata: Optional metadata (channel, language, etc.)
            
        Returns:
            Tuple of (session_id, conversation_id, full_response_data)
            
        Raises:
            BackendClientError: If session creation fails (connected mode only)
        """
        # STANDALONE MODE: Generate local session
        if self._standalone_mode:
            session_id = self._generate_local_session_id(user_id)
            logger.info(f"[STANDALONE] Local session created: {session_id} for user: {user_id}")
            return session_id, None, {"sessionId": session_id, "mode": "standalone"}
        
        # CONNECTED MODE: Call conversation server
        url = self._get_endpoint("session_init")
        
        # Build payload matching the conversation server API
        payload = {
            "userId": user_id,
            "userName": user_name or user_id,
            "metadata": metadata or {
                "channel": "web",
                "language": "en"
            }
        }
        
        logger.info(f"Creating session for user: {user_id}")
        logger.debug(f"Session init URL: {url}, Payload: {payload}")
        
        try:
            response = self._session.post(
                url,
                json=payload,
                headers=self._get_headers(),
                timeout=self._get_timeout()
            )
            
            response.raise_for_status()
            body = response.json()
            
            # Mark as connected
            self._is_connected = True
            self._connection_error_logged = False
            
            # Extract session info - handle different response formats
            data = body.get("data", body)
            session_id = data.get("sessionId") or data.get("session_id")
            conversation_id = data.get("conversationId") or data.get("conversation_id")
            
            if not session_id:
                logger.error(f"No sessionId in response: {body}")
                raise APIError(
                    "Invalid response: missing sessionId",
                    response.status_code,
                    str(body)
                )
            
            logger.info(f"Session created: {session_id} for user: {user_id}")
            return str(session_id), str(conversation_id) if conversation_id else None, data
            
        except requests.exceptions.ConnectionError as e:
            self._is_connected = False
            if not self._connection_error_logged:
                logger.error(f"Connection error creating session: {e}")
                self._connection_error_logged = True
            raise ConnectionError(
                self._get_error_message("connection"),
                response_body=str(e)
            )
        except requests.exceptions.Timeout as e:
            logger.error(f"Timeout creating session: {e}")
            raise TimeoutError(
                self._get_error_message("timeout"),
                response_body=str(e)
            )
        except requests.exceptions.HTTPError as e:
            logger.error(f"HTTP error creating session: {e}")
            raise APIError(
                self._get_error_message("server"),
                status_code=e.response.status_code if e.response else None,
                response_body=e.response.text if e.response else None
            )
        except Exception as e:
            self._is_connected = False
            logger.error(f"Unexpected error creating session: {e}")
            raise BackendClientError(f"Failed to create session: {e}")
    
    # ========== Message Persistence ==========
    
    def persist_message(
        self,
        session_id: str,
        text: str,
        sender_type: str = "bot",
        sender_name: str = "",
        user_id: str = "",
        message_type: str = "TEXT"
    ) -> bool:
        """
        Persist a message to the conversation server.
        
        In standalone mode: Does nothing (returns True).
        In connected mode: Persists to conversation server.
        
        Args:
            session_id: Target session ID
            text: Message content
            sender_type: "user", "bot", "agent", or "system"
            sender_name: Display name of sender
            user_id: User ID (for user messages)
            message_type: "TEXT", "IMAGE", "FILE"
            
        Returns:
            True if successful
            
        Raises:
            BackendClientError: If persistence fails (connected mode only)
        """
        # STANDALONE MODE: Skip persistence
        if self._standalone_mode:
            logger.debug(f"[STANDALONE] Skipping message persistence for: {session_id}")
            return True
        
        # Check if persistence is enabled
        if not self._config.get("api.message_persistence.enabled", True):
            logger.debug("Message persistence is disabled")
            return True
        
        url = self._get_endpoint("persist_message")
        
        # Build payload matching the new API format
        payload = {
            "sessionId": session_id,
            "senderType": sender_type,
            "text": text,
            "messageType": message_type
        }
        
        # Add optional fields
        if sender_name:
            payload["senderName"] = sender_name
        if user_id:
            payload["userId"] = user_id
        
        logger.debug(f"Persisting {sender_type} message to {session_id}: {text[:50]}...")
        
        try:
            response = self._session.post(
                url,
                json=payload,
                headers=self._get_headers(),
                timeout=self._get_timeout()
            )
            
            response.raise_for_status()
            self._is_connected = True
            logger.debug(f"Message persisted successfully for session: {session_id}")
            return True
            
        except requests.exceptions.ConnectionError as e:
            self._is_connected = False
            if not self._connection_error_logged:
                logger.error(f"Connection error persisting message: {e}")
                self._connection_error_logged = True
            return False
        except requests.exceptions.Timeout as e:
            self._is_connected = False
            logger.warning(f"Timeout persisting message: {e}")
            raise TimeoutError(
                self._get_error_message("timeout"),
                response_body=str(e)
            )
        except requests.exceptions.HTTPError as e:
            logger.error(f"HTTP error persisting message: {e}")
            raise APIError(
                self._get_error_message("server"),
                status_code=e.response.status_code if e.response else None,
                response_body=e.response.text if e.response else None
            )
        except Exception as e:
            logger.error(f"Unexpected error persisting message: {e}")
            raise BackendClientError(f"Failed to persist message: {e}")
    
    def persist_message_with_retry(
        self,
        session_id: str,
        text: str,
        sender_type: str = "user",
        sender_name: str = "",
        user_id: str = "",
        message_type: str = "TEXT",
        max_attempts: int = 3
    ) -> bool:
        """
        Persist message with retry logic.
        
        Args:
            session_id: Session ID
            text: Message text
            sender_type: "user" or "bot"
            sender_name: Name of sender
            user_id: User identifier
            message_type: Type of message (TEXT, IMAGE, etc.)
            max_attempts: Maximum retry attempts
            
        Returns:
            True if successful (eventually)
            
        Raises:
            BackendClientError: If all retries fail
        """
        retry_config = self._config.get("api.conversation_server.retry", {})
        delay = retry_config.get("delay_seconds", 1)
        backoff = retry_config.get("backoff_multiplier", 2)
        
        last_error: Optional[Exception] = None
        
        for attempt in range(max_attempts):
            try:
                result = self.persist_message(
                    session_id=session_id,
                    text=text,
                    sender_type=sender_type,
                    sender_name=sender_name,
                    user_id=user_id,
                    message_type=message_type
                )
                if result:
                    return True
            except BackendClientError as e:
                last_error = e
            
            if attempt < max_attempts - 1:
                sleep_time = delay * (backoff ** attempt)
                logger.warning(
                    f"Persist message failed (attempt {attempt + 1}/{max_attempts}), "
                    f"retrying in {sleep_time}s"
                )
                time.sleep(sleep_time)
        
        if last_error:
            raise BackendClientError(
                f"Failed to persist message after {max_attempts} attempts: {last_error}"
            )
        return False
    
    # ========== Handover ==========
    
    def notify_handover(
        self, 
        session_id: str, 
        reason: str = "",
        priority: int = 5,
        summary: str = "",
        customer_name: str = "",
        customer_contact: str = ""
    ) -> bool:
        """
        Notify the conversation server about handover.
        
        In standalone mode: Does nothing (returns True).
        In connected mode: Notifies conversation server.
        
        Args:
            session_id: Session ID
            reason: Reason for handover
            priority: Priority level (1-10, higher = more urgent)
            summary: Conversation summary
            customer_name: Customer's name
            customer_contact: Customer's contact info (email/phone)
            
        Returns:
            True if notification successful
            
        Raises:
            BackendClientError: If notification fails (connected mode only)
        """
        # STANDALONE MODE: Skip notification
        if self._standalone_mode:
            logger.info(f"[STANDALONE] Handover triggered for session: {session_id} (notification skipped)")
            return True
        
        url = self._get_endpoint("handover_notify", session_id=session_id)
        
        payload = {
            "sessionId": session_id,
            "reason": reason,
            "priority": priority,
            "summary": summary,
            "customerName": customer_name,
            "customerContact": customer_contact
        }
        
        logger.info(f"Notifying handover for session: {session_id}, reason: {reason}, priority: {priority}")
        
        try:
            response = self._session.post(
                url,
                json=payload,
                headers=self._get_headers(),
                timeout=self._get_timeout()
            )
            
            # Accept 2xx responses
            if response.status_code >= 200 and response.status_code < 300:
                self._is_connected = True
                logger.info(f"Handover notification sent for session: {session_id}")
                return True
            
            logger.error(
                f"Handover notification failed: {response.status_code} - {response.text}"
            )
            return False
            
        except requests.exceptions.ConnectionError as e:
            self._is_connected = False
            if not self._connection_error_logged:
                logger.error(f"Connection error notifying handover: {e}")
                self._connection_error_logged = True
            # Don't raise - handover can proceed locally
            return False
        except requests.exceptions.Timeout as e:
            self._is_connected = False
            logger.warning(f"Timeout notifying handover (will proceed locally): {e}")
            return False
        except Exception as e:
            self._is_connected = False
            logger.error(f"Unexpected error notifying handover: {e}")
            return False
    
    # ========== Async Methods ==========
    
    async def _get_async_session(self):
        """Get or create aiohttp session."""
        if not AIOHTTP_AVAILABLE:
            raise ImportError("aiohttp is required for async operations")
        
        if self._async_session is None or self._async_session.closed:
            timeout = aiohttp.ClientTimeout(total=self._get_timeout())
            self._async_session = aiohttp.ClientSession(timeout=timeout)
        
        return self._async_session
    
    async def create_session_async(self, user_id: str) -> Tuple[str, Optional[str], Dict]:
        """Async version of create_session."""
        if not AIOHTTP_AVAILABLE:
            # Fallback to sync
            return self.create_session(user_id)
        
        url = self._get_endpoint("session_init")
        bot_id = self._config.get("bot.bot.id", "chatbot")
        bot_name = self._config.get("bot.bot.name", "Chatbot")
        
        payload = {
            "botId": bot_id,
            "botName": bot_name,
            "userId": user_id
        }
        
        logger.info(f"[Async] Creating session for user: {user_id}")
        
        try:
            session = await self._get_async_session()
            async with session.post(url, json=payload, headers=self._get_headers()) as response:
                if response.status >= 400:
                    text = await response.text()
                    raise APIError(f"API error: {response.status}", response.status, text)
                
                body = await response.json()
                data = body.get("data", body)
                session_id = data.get("sessionId") or data.get("session_id")
                conversation_id = data.get("conversationId") or data.get("conversation_id")
                
                if not session_id:
                    raise APIError("Invalid response: missing sessionId")
                
                logger.info(f"[Async] Session created: {session_id}")
                return str(session_id), str(conversation_id) if conversation_id else None, data
                
        except aiohttp.ClientError as e:
            logger.error(f"[Async] Client error creating session: {e}")
            raise ConnectionError(self._get_error_message("connection"), response_body=str(e))
        except asyncio.TimeoutError:
            logger.error("[Async] Timeout creating session")
            raise TimeoutError(self._get_error_message("timeout"))
    
    async def persist_message_async(
        self,
        kind: Optional[str] = None,
        sender: str = "",
        target_session_id: str = "",
        content: str = "",
        message_type: Optional[str] = None
    ) -> bool:
        """Async version of persist_message."""
        if not AIOHTTP_AVAILABLE:
            return self.persist_message(kind, sender, target_session_id, content, message_type)
        
        if not self._config.get("api.message_persistence.enabled", True):
            return True
        
        url = self._get_endpoint("persist_message")
        
        if kind is None:
            kind = self._config.get("api.message_persistence.kinds.bot_message", "B")
        if message_type is None:
            message_type = self._config.get("api.message_persistence.message_types.text", "Text")
        
        payload = {
            "kind": kind,
            "sender": sender,
            "target": target_session_id,
            "content": content,
            "messageType": message_type
        }
        
        try:
            session = await self._get_async_session()
            async with session.post(url, json=payload, headers=self._get_headers()) as response:
                if response.status >= 400:
                    text = await response.text()
                    logger.error(f"[Async] Persist failed: {response.status} - {text}")
                    return False
                
                logger.debug(f"[Async] Message persisted for session: {target_session_id}")
                return True
                
        except Exception as e:
            logger.error(f"[Async] Error persisting message: {e}")
            return False
    
    async def notify_handover_async(self, session_id: str, reason: str = "") -> bool:
        """Async version of notify_handover."""
        # STANDALONE MODE: Skip notification
        if self._standalone_mode:
            logger.info(f"[STANDALONE] Handover triggered for session: {session_id} (notification skipped)")
            return True
        
        if not AIOHTTP_AVAILABLE:
            return self.notify_handover(session_id, reason)
        
        url = self._get_endpoint("handover_notify")
        payload = {"sessionId": session_id, "reason": reason}
        
        logger.info(f"[Async] Notifying handover for session: {session_id}")
        
        try:
            session = await self._get_async_session()
            async with session.post(url, json=payload, headers=self._get_headers()) as response:
                if response.status >= 200 and response.status < 300:
                    self._is_connected = True
                    logger.info(f"[Async] Handover notified for session: {session_id}")
                    return True
                
                text = await response.text()
                logger.error(f"[Async] Handover notification failed: {response.status} - {text}")
                return False
                
        except Exception as e:
            self._is_connected = False
            logger.error(f"[Async] Error notifying handover: {e}")
            return False
    
    async def close_async(self):
        """Close async session."""
        if self._async_session and not self._async_session.closed:
            await self._async_session.close()
    
    # ========== Utility Methods ==========
    
    def health_check(self, force: bool = False) -> Dict[str, Any]:
        """
        Check backend status.
        
        Args:
            force: If True, always check connection even in standalone mode
            
        Returns:
            Dictionary with status information
        """
        result = {
            "standalone_mode": self._standalone_mode,
            "connected": False,
            "base_url": self._get_base_url() if not self._standalone_mode else None,
            "message": ""
        }
        
        # In standalone mode, we're always "healthy" but not connected
        if self._standalone_mode and not force:
            result["message"] = "Running in standalone mode (no external server)"
            return result
        
        # Try to connect to backend
        try:
            base_url = self._get_base_url()
            response = self._session.get(
                f"{base_url}/health",
                timeout=3,  # Short timeout for health check
                headers=self._get_headers()
            )
            
            if response.status_code < 500:
                self._is_connected = True
                self._connection_error_logged = False
                result["connected"] = True
                result["message"] = "Connected to conversation server"
            else:
                self._is_connected = False
                result["message"] = f"Server returned error: {response.status_code}"
                
        except requests.exceptions.Timeout:
            self._is_connected = False
            result["message"] = "Connection timed out"
        except requests.exceptions.ConnectionError:
            self._is_connected = False
            result["message"] = "Cannot connect to server"
        except Exception as e:
            self._is_connected = False
            result["message"] = f"Error: {str(e)}"
        
        return result
    
    def get_status(self) -> Dict[str, Any]:
        """
        Get full backend client status (for admin dashboard).
        
        Returns:
            Status dictionary
        """
        return {
            "standalone_mode": self._standalone_mode,
            "is_connected": self._is_connected,
            "base_url": self._get_base_url(),
            "timeout_seconds": self._get_timeout(),
            "persistence_enabled": self._config.get("api.message_persistence.enabled", True),
            "last_check": self._last_connection_check.isoformat() if self._last_connection_check else None
        }
    
    def reload_config(self) -> None:
        """Reload configuration (e.g., after config file change)."""
        self._config = get_config()
        # Update standalone mode from config
        new_standalone = self._config.get("api.conversation_server.standalone_mode", True)
        if new_standalone != self._standalone_mode:
            self.set_standalone_mode(new_standalone)
        logger.info("BackendClient configuration reloaded")


# Global instance getter
_backend_client: Optional[BackendClient] = None


def get_backend_client() -> BackendClient:
    """
    Get the global backend client instance.
    
    Returns:
        BackendClient singleton instance
    """
    global _backend_client
    if _backend_client is None:
        _backend_client = BackendClient()
    return _backend_client
