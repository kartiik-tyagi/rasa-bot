from typing import Any, Dict, List, Optional

class PersistingOutputCollector:
    """
    Collects outgoing bot messages in a normalized list while delegating to the
    underlying output channel (or dispatcher). Use this to ensure the exact
    messages sent to the UI are persisted to backend.
    """
    import logging

    def __init__(self, output_channel: Any, session_id: str, backend_client: Any) -> None:
        self._oc = output_channel
        self._session_id = session_id
        self._backend_client = backend_client
        self._buffer: List[Dict[str, Any]] = []
        self.logger = __import__('logging').getLogger(__name__)
        self.logger.info(f"[PersistingOutputCollector] Initialized for session_id={session_id}")

    # Generic message (Rasa often uses this for templated responses)
    async def send_message(self, recipient_id: str, message: Dict[str, Any], **kwargs: Any) -> None:
        # Delegate to underlying channel
        await self._oc.send_message(recipient_id, message, **kwargs)
        # Normalize and buffer
        content: Any = message.get("text") if isinstance(message, dict) else message
        if content is None:
            content = message
            self._buffer.append({"type": "message", "content": content})
            self.logger.info(f"[PersistingOutputCollector] send_message: recipient_id={recipient_id}, content={content}")

    # High-level response helper used by Rasa
    async def send_response(self, recipient_id: str, message: Dict[str, Any]) -> None:
        await self._oc.send_response(recipient_id, message)
        content: Any = message.get("text") if isinstance(message, dict) else message
        if content is None:
            content = message
        self._buffer.append({"type": "response", "content": content})
        self.logger.info(f"[PersistingOutputCollector] send_response: recipient_id={recipient_id}, content={content}")

    # Text
    async def send_text_message(self, recipient_id: str, text: str, **kwargs: Any) -> None:
        await self._oc.send_text_message(recipient_id, text, **kwargs)
        self._buffer.append({"type": "text", "content": text})
        self.logger.info(f"[PersistingOutputCollector] send_text_message: recipient_id={recipient_id}, text={text}")

    # Image
    async def send_image_url(self, recipient_id: str, image: str, **kwargs: Any) -> None:
        await self._oc.send_image_url(recipient_id, image, **kwargs)
        self._buffer.append({"type": "image", "content": image})
        self.logger.info(f"[PersistingOutputCollector] send_image_url: recipient_id={recipient_id}, image={image}")

    # Buttons
    async def send_buttons(self, recipient_id: str, text: str, buttons: List[Dict[str, Any]], **kwargs: Any) -> None:
        await self._oc.send_buttons(recipient_id, text, buttons, **kwargs)
        self._buffer.append({"type": "buttons", "content": {"text": text, "buttons": buttons}})
        self.logger.info(f"[PersistingOutputCollector] send_buttons: recipient_id={recipient_id}, text={text}, buttons={buttons}")

    # Generic payload (fallback)
    async def send_custom_json(self, recipient_id: str, json_message: Dict[str, Any]) -> None:
        await self._oc.send_custom_json(recipient_id, json_message)
        self._buffer.append({"type": "custom", "content": json_message})
        self.logger.info(f"[PersistingOutputCollector] send_custom_json: recipient_id={recipient_id}, json_message={json_message}")

    async def flush_and_persist(self) -> None:
        if not self._buffer:
            return
        for msg in self._buffer:
            content = msg.get("content", "")
            # Fallback to stringified JSON for non-text content
            if not isinstance(content, str):
                import json
                content = json.dumps(content)
                self.logger.info(f"[PersistingOutputCollector] flush_and_persist: session_id={self._session_id}, content={content}")
            self._backend_client.persist_message(
                kind="B",
                sender="Bot",
                target_session_id=self._session_id,
                content=content,
                message_type="Text",
            )
        self._buffer.clear()
        self.logger.info(f"[PersistingOutputCollector] Buffer cleared after persistence for session_id={self._session_id}")
