from typing import Any, Dict, List, Optional, Tuple
import os
import requests
import logging

class BackendClientError(Exception):
    pass

class BackendClient:
    """
    Thin client for backend chat APIs. Rasa is not the system of record; this
    client enforces persistence ordering and treats backend as authoritative.

    Expected backend endpoints (do not redesign, names illustrative):
    - POST {BASE_URL}/chat/getId -> returns {"conversationId": str}
    - POST {BASE_URL}/chat/message -> persists a user message
    - POST {BASE_URL}/chat/bot -> persists bot messages (array)
    """

    def __init__(self,
                 base_url: Optional[str] = None,
                 token: Optional[str] = None,
                 timeout_sec: float = 10.0) -> None:
        self.logger = logging.getLogger(__name__)
        self.base_url = (base_url or os.getenv("BACKEND_BASE_URL", "")).rstrip("/")
        self.token = token or os.getenv("BACKEND_TOKEN")
        self.timeout = timeout_sec
        if not self.base_url:
            raise BackendClientError("BACKEND_BASE_URL is required")

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"{self.token}"
        return headers

    def create_session(self, user_id: str) -> Tuple[str, Optional[str], Dict[str, Any]]:
        """
        Initialize a bot session. Payload is fixed per backend contract.
        Returns (session_id, conversation_id, raw_data).
        """
        url = f"{self.base_url}/channel/bot/session/init"
        payload = {
            "botId": "customer-support-bot",
            "botName": "Customer Support Bot",
            "userId": user_id,
        }
        self.logger.info(f"[BackendClient] Creating session for user_id: {user_id} at {url} with payload: {payload}")
        try:
            resp = requests.post(url, json=payload, headers=self._headers(), timeout=self.timeout)
            resp.raise_for_status()
            body = resp.json()
            data = body.get("data") or {}
            session_id = data.get("sessionId")
            conversation_id = data.get("conversationId")
            if not session_id or not isinstance(session_id, str):
                raise BackendClientError("Invalid sessionId in backend response")
                self.logger.info(f"[BackendClient] Session created: session_id={session_id}, conversation_id={conversation_id}, data={data}")
            return session_id, str(conversation_id) if conversation_id is not None else None, data
        except requests.RequestException as e:
            self.logger.error(f"[BackendClient] Failed to create session: {e}")
            raise BackendClientError(f"Failed to create session: {e}")

    def persist_message(self,
                        kind: str,
                        sender: str,
                        target_session_id: str,
                        content: str,
                        message_type: str = "Text") -> None:
        url = f"{self.base_url}/chat/bot/message"
        payload: Dict[str, Any] = {
            "kind": kind,
            "sender": sender,
            "target": target_session_id,
            "content": content,
            "messageType": message_type,
        }
        self.logger.info(f"[BackendClient] Persisting message: kind={kind}, sender={sender}, target={target_session_id}, content={content}, message_type={message_type}")
        try:
            resp = requests.post(url, json=payload, headers=self._headers(), timeout=self.timeout)
            resp.raise_for_status()
            self.logger.info(f"[BackendClient] Message persisted successfully for session_id={target_session_id}")
        except requests.RequestException as e:
            self.logger.error(f"[BackendClient] Failed to persist message: {e}")
            raise BackendClientError(f"Failed to persist message: {e}")
