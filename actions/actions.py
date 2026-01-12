import requests
from rasa_sdk import Action, Tracker
from rasa_sdk.executor import CollectingDispatcher
from rasa_sdk.events import SlotSet
import logging
import json
import os
from typing import Optional, Dict, Any, List

class ActionFetchOrderStatus(Action):
    def name(self):
        return "action_fetch_order_status"

    def run(self, dispatcher: CollectingDispatcher,
            tracker: Tracker,
            domain: dict):
        logger = logging.getLogger(__name__)
        logger.info(f"[ActionFetchOrderStatus] Called with tracker: {tracker.current_state()}")

        # Extract order ID
        order_id = next(tracker.get_latest_entity_values("order_id"), None)
        logger.info(f"[ActionFetchOrderStatus] Extracted order_id from entity: {order_id}")
        if order_id is None:
            # Try capturing any number manually
            import re
            message = tracker.latest_message.get("text", "")
            match = re.search(r"\d+", message)
            if match:
                order_id = match.group(0)
        logger.info(f"[ActionFetchOrderStatus] Fallback order_id from text: {order_id}")

        if order_id is None:
            dispatcher.utter_message(text="I could not find the order ID. Please type it again.")
            logger.warning("[ActionFetchOrderStatus] No order_id found, asking user again.")
            return []

        # API URL
        url = "https://wastemgmt.coraltele.com:3023/dustbins"
        logger.info(f"[ActionFetchOrderStatus] Fetching order status for order_id: {order_id}")

        try:
            response = requests.get(url, timeout=10)
            data = response.json()
            logger.info(f"[ActionFetchOrderStatus] API response: {data}")

            # Format JSON as pretty text
            import json
            pretty_json = json.dumps(data, indent=2)

            dispatcher.utter_message(
                text=f"Order ID received: {order_id}\nFetching details..."
            )
            logger.info(f"[ActionFetchOrderStatus] Sent order received message for order_id: {order_id}")

            dispatcher.utter_message(
                text=f"Here is your order information:\n```json\n{pretty_json}\n```"
            )
            logger.info(f"[ActionFetchOrderStatus] Sent order info message for order_id: {order_id}")

        except Exception as e:
            dispatcher.utter_message(text=f"Error fetching order: {str(e)}")
            logger.error(f"[ActionFetchOrderStatus] Exception: {e}")

        return []

class ActionTriggerAgentHandover(Action):
    """Initiates agent handover by calling backend API and setting handover state."""
    
    def name(self):
        return "action_trigger_agent_handover"
    
    def _call_handover_api(self, session_id: str, reason: str = "User requested to speak with human agent") -> bool:
        """
        Call the backend handover API.
        
        Args:
            session_id: The Rasa session/conversation ID
            reason: Reason for handover
            
        Returns:
            True if successful, False otherwise
        """
        logger = logging.getLogger(__name__)
        
        # Get configuration from environment or use defaults
        # URL format: {base_url}/app/v2/chatbot/{bot_id}/handover
        base_url = os.getenv("CONVERSATION_SERVER_URL", "http://192.168.1.5:8998")
        bot_id = os.getenv("BOT_ID", "support-chatbot")
        handover_url = f"{base_url}/app/v2/chatbot/{bot_id}/handover"
        
        handover_token = os.getenv("HANDOVER_API_TOKEN", "Opaque abcd")
        
        headers = {
            "Authorization": handover_token,
            "Content-Type": "application/json"
        }
        
        # Build payload matching the conversation server API format
        payload = {
            "sessionId": session_id,
            "reason": reason,
            "priority": 5,
            "summary": f"Handover requested: {reason}",
            "customerName": "",
            "customerContact": ""
        }
        
        try:
            logger.info(
                f"[ActionTriggerAgentHandover] Calling handover API: {handover_url} "
                f"with sessionId={session_id}, reason={reason}"
            )
            
            response = requests.post(
                handover_url,
                headers=headers,
                json=payload,
                timeout=10
            )
            
            if response.status_code in [200, 201, 202]:
                logger.info(
                    f"[ActionTriggerAgentHandover] Handover API call successful. "
                    f"Status: {response.status_code}, Response: {response.text}"
                )
                return True
            else:
                logger.error(
                    f"[ActionTriggerAgentHandover] Handover API returned error status {response.status_code}. "
                    f"Response: {response.text}"
                )
                return False
                
        except requests.exceptions.Timeout:
            logger.error(
                f"[ActionTriggerAgentHandover] Handover API call timed out for sessionId={session_id}"
            )
            return False
        except requests.exceptions.ConnectionError as e:
            logger.error(
                f"[ActionTriggerAgentHandover] Connection error calling handover API: {e}"
            )
            return False
        except Exception as e:
            logger.error(
                f"[ActionTriggerAgentHandover] Unexpected error calling handover API: {e}"
            )
            return False

    def run(self, dispatcher: CollectingDispatcher,
            tracker: Tracker,
            domain: dict):
        logger = logging.getLogger(__name__)
        session_id = tracker.sender_id
        
        try:
            # Call handover API
            handover_reason = tracker.get_slot("handover_reason") or "User requested to speak with human agent"
            api_success = self._call_handover_api(session_id, handover_reason)
            
            if api_success:
                logger.info(
                    f"[ActionTriggerAgentHandover] Handover API successful for session_id={session_id}. "
                    f"Setting handover_active=True and handover_timestamp."
                )
                # Set handover state
                return [
                    SlotSet("handover_active", True),
                    SlotSet("handover_timestamp", str(__import__('datetime').datetime.now()))
                ]
            else:
                logger.warning(
                    f"[ActionTriggerAgentHandover] Handover API failed for session_id={session_id}. "
                    f"Still setting handover_active=True as fallback."
                )
                # Set handover state even if API fails (graceful degradation)
                dispatcher.utter_message(
                    text="We encountered an issue contacting our agents. "
                         "However, your request has been logged. Please hold..."
                )
                return [
                    SlotSet("handover_active", True),
                    SlotSet("handover_timestamp", str(__import__('datetime').datetime.now())),
                    SlotSet("handover_api_failed", True)
                ]
                
        except Exception as e:
            logger.error(
                f"[ActionTriggerAgentHandover] Unexpected error during handover for session_id={session_id}: {e}"
            )
            # Still set handover state to prevent further bot responses
            dispatcher.utter_message(
                text="An error occurred during the handover process. "
                     "A human agent will contact you shortly."
            )
            return [
                SlotSet("handover_active", True),
                SlotSet("handover_timestamp", str(__import__('datetime').datetime.now())),
                SlotSet("handover_error", str(e))
            ]

class ActionSilentHandover(Action):
    """Keeps bot silent during active handover. Called when user sends message after handover."""
    
    def name(self):
        return "action_silent_handover"

    def run(self, dispatcher: CollectingDispatcher,
            tracker: Tracker,
            domain: dict):
        logger = logging.getLogger(__name__)
        handover_active = tracker.get_slot("handover_active")
        session_id = tracker.sender_id
        user_text = tracker.latest_message.get("text", "")
        
        logger.info(
            f"[ActionSilentHandover] CALLED for session_id={session_id}. "
            f"Handover is active={handover_active}. "
            f"User said: '{user_text}'. "
            f"Bot will remain SILENT - no response will be sent."
        )
        
        # CRITICAL: Return empty list - do NOT dispatch any messages
        # The dispatcher and output channel will ignore any attempts to send messages
        # This keeps bot completely silent during handover
        return []

