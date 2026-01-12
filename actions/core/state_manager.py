"""
State Manager Module

Manages session states with in-memory storage and JSON file persistence.
Thread-safe, supports periodic backup and recovery on startup.

Author: Chatbot Server Team
Version: 1.0.0
"""

import os
import json
import logging
import threading
import time
import atexit
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
from datetime import datetime
from enum import Enum
from dataclasses import dataclass, field, asdict
from collections import defaultdict
from copy import deepcopy

logger = logging.getLogger(__name__)


class SessionStatus(Enum):
    """Session status enumeration."""
    AI_MODE = "AI_MODE"                     # Bot is responding
    HANDOVER_PENDING = "HANDOVER_PENDING"   # Waiting for agent assignment
    AGENT_MODE = "AGENT_MODE"               # Agent is handling, bot silent
    CLOSED = "CLOSED"                       # Session ended


@dataclass
class SessionData:
    """
    Session data structure.
    
    Attributes:
        session_id: Unique session identifier from conversation server
        user_id: User identifier
        status: Current session status
        handover_active: Whether handover is active (bot should be silent)
        handover_reason: Reason for handover if applicable
        assigned_agent_id: ID of assigned agent
        assigned_agent_name: Name of assigned agent
        message_count: Total messages in session
        user_message_count: User messages count
        bot_message_count: Bot messages count
        fallback_count: Consecutive fallback count (for rules)
        low_confidence_count: Consecutive low confidence count
        created_at: Session creation timestamp
        updated_at: Last update timestamp
        last_message_at: Last message timestamp
        metadata: Additional metadata
    """
    session_id: str
    user_id: str
    status: str = SessionStatus.AI_MODE.value
    handover_active: bool = False
    handover_reason: Optional[str] = None
    assigned_agent_id: Optional[str] = None
    assigned_agent_name: Optional[str] = None
    message_count: int = 0
    user_message_count: int = 0
    bot_message_count: int = 0
    fallback_count: int = 0
    low_confidence_count: int = 0
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat())
    last_message_at: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'SessionData':
        """Create from dictionary."""
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
    
    def touch(self) -> None:
        """Update the updated_at timestamp."""
        self.updated_at = datetime.now().isoformat()


@dataclass
class PendingMessage:
    """
    Pending message for delivery to user (from agent/system).
    
    Attributes:
        id: Unique message ID
        session_id: Target session
        text: Message content
        source: Message source (agent, system)
        agent_id: Agent ID if from agent
        agent_name: Agent name if from agent
        timestamp: When message was queued
        delivered: Whether message has been delivered
    """
    id: str
    session_id: str
    text: str
    source: str  # 'agent', 'system'
    agent_id: Optional[str] = None
    agent_name: Optional[str] = None
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    delivered: bool = False
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON response."""
        result = {
            "text": self.text,
            "source": self.source,
            "timestamp": self.timestamp
        }
        if self.agent_id:
            result["agentId"] = self.agent_id
        if self.agent_name:
            result["agentName"] = self.agent_name
        return result


class StateManager:
    """
    Session state manager with in-memory storage and JSON persistence.
    
    Features:
    - Thread-safe operations
    - Periodic auto-save to JSON file
    - Recovery from JSON on startup
    - Pending message queue for agent messages
    - Session statistics and analytics
    
    Usage:
        state_manager = StateManager()
        state_manager.create_session("sess_123", "user_456")
        session = state_manager.get_session("sess_123")
        state_manager.update_session("sess_123", status=SessionStatus.AGENT_MODE)
    """
    
    _instance: Optional['StateManager'] = None
    _lock = threading.Lock()
    
    def __new__(cls, *args, **kwargs):
        """Singleton pattern."""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance
    
    def __init__(self, state_file: Optional[str] = None, backup_interval: int = 30):
        """
        Initialize state manager.
        
        Args:
            state_file: Path to state backup file
            backup_interval: Auto-save interval in seconds (0 to disable)
        """
        if self._initialized:
            return
        
        self._initialized = True
        
        # State storage
        self._sessions: Dict[str, SessionData] = {}
        self._pending_messages: Dict[str, List[PendingMessage]] = defaultdict(list)
        self._message_counter: int = 0
        
        # Thread safety
        self._state_lock = threading.RLock()
        self._backup_lock = threading.Lock()
        
        # Persistence
        if state_file:
            self._state_file = Path(state_file)
        else:
            self._state_file = Path(__file__).parent.parent.parent / "data" / "state" / "sessions.json"
        
        # Ensure directory exists
        self._state_file.parent.mkdir(parents=True, exist_ok=True)
        
        # Auto-backup
        self._backup_interval = backup_interval
        self._backup_thread: Optional[threading.Thread] = None
        self._stop_backup = threading.Event()
        
        # Load existing state
        self._load_state()
        
        # Start auto-backup if enabled
        if backup_interval > 0:
            self._start_backup_thread()
        
        # Register cleanup on exit
        atexit.register(self._cleanup)
        
        logger.info(f"StateManager initialized. State file: {self._state_file}")
    
    def _load_state(self) -> None:
        """Load state from JSON file on startup."""
        if not self._state_file.exists():
            logger.info("No existing state file found. Starting fresh.")
            return
        
        try:
            with open(self._state_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            # Load sessions
            sessions_data = data.get("sessions", {})
            for session_id, session_dict in sessions_data.items():
                # Only load non-closed sessions
                if session_dict.get("status") != SessionStatus.CLOSED.value:
                    self._sessions[session_id] = SessionData.from_dict(session_dict)
            
            # Load message counter
            self._message_counter = data.get("message_counter", 0)
            
            logger.info(f"Loaded {len(self._sessions)} active sessions from state file")
            
        except json.JSONDecodeError as e:
            logger.error(f"Corrupted state file: {e}. Starting fresh.")
        except Exception as e:
            logger.error(f"Error loading state: {e}. Starting fresh.")
    
    def _save_state(self) -> bool:
        """Save current state to JSON file."""
        with self._backup_lock:
            try:
                # Prepare data
                data = {
                    "saved_at": datetime.now().isoformat(),
                    "version": "1.0",
                    "message_counter": self._message_counter,
                    "sessions": {}
                }
                
                with self._state_lock:
                    for session_id, session in self._sessions.items():
                        data["sessions"][session_id] = session.to_dict()
                
                # Write to temp file first (atomic write)
                temp_file = self._state_file.with_suffix('.tmp')
                with open(temp_file, 'w', encoding='utf-8') as f:
                    json.dump(data, f, indent=2, ensure_ascii=False)
                
                # Rename to actual file
                temp_file.replace(self._state_file)
                
                logger.debug(f"State saved: {len(self._sessions)} sessions")
                return True
                
            except Exception as e:
                logger.error(f"Failed to save state: {e}")
                return False
    
    def _start_backup_thread(self) -> None:
        """Start the auto-backup background thread."""
        self._stop_backup.clear()
        self._backup_thread = threading.Thread(
            target=self._backup_loop,
            daemon=True,
            name="StateManager-Backup"
        )
        self._backup_thread.start()
        logger.info(f"Auto-backup started (interval: {self._backup_interval}s)")
    
    def _backup_loop(self) -> None:
        """Background thread for periodic state backup."""
        while not self._stop_backup.is_set():
            self._stop_backup.wait(self._backup_interval)
            if not self._stop_backup.is_set():
                self._save_state()
    
    def _cleanup(self) -> None:
        """Cleanup on shutdown."""
        logger.info("StateManager shutting down...")
        self._stop_backup.set()
        if self._backup_thread:
            self._backup_thread.join(timeout=2)
        self._save_state()
        logger.info("StateManager shutdown complete")
    
    def _generate_message_id(self) -> str:
        """Generate unique message ID."""
        with self._state_lock:
            self._message_counter += 1
            return f"msg_{self._message_counter}_{int(time.time() * 1000)}"
    
    # ========== Session Operations ==========
    
    def create_session(
        self,
        session_id: str,
        user_id: str,
        metadata: Optional[Dict[str, Any]] = None
    ) -> SessionData:
        """
        Create a new session.
        
        Args:
            session_id: Session ID from conversation server
            user_id: User identifier
            metadata: Additional metadata
            
        Returns:
            Created SessionData
        """
        with self._state_lock:
            if session_id in self._sessions:
                logger.warning(f"Session {session_id} already exists. Returning existing.")
                return self._sessions[session_id]
            
            session = SessionData(
                session_id=session_id,
                user_id=user_id,
                status=SessionStatus.AI_MODE.value,
                metadata=metadata or {}
            )
            
            self._sessions[session_id] = session
            logger.info(f"Created session: {session_id} for user: {user_id}")
            
            return session
    
    def get_session(self, session_id: str) -> Optional[SessionData]:
        """
        Get session by ID.
        
        Args:
            session_id: Session identifier
            
        Returns:
            SessionData or None if not found
        """
        with self._state_lock:
            return self._sessions.get(session_id)
    
    def session_exists(self, session_id: str) -> bool:
        """Check if session exists."""
        with self._state_lock:
            return session_id in self._sessions
    
    def update_session(
        self,
        session_id: str,
        status: Optional[Union[str, SessionStatus]] = None,
        handover_active: Optional[bool] = None,
        handover_reason: Optional[str] = None,
        assigned_agent_id: Optional[str] = None,
        assigned_agent_name: Optional[str] = None,
        increment_message_count: bool = False,
        increment_user_message: bool = False,
        increment_bot_message: bool = False,
        increment_fallback: bool = False,
        reset_fallback: bool = False,
        increment_low_confidence: bool = False,
        reset_low_confidence: bool = False,
        metadata_update: Optional[Dict[str, Any]] = None
    ) -> Optional[SessionData]:
        """
        Update session fields.
        
        Args:
            session_id: Session to update
            status: New status
            handover_active: New handover state
            handover_reason: Reason for handover
            assigned_agent_id: Agent ID
            assigned_agent_name: Agent name
            increment_message_count: Increment total message count
            increment_user_message: Increment user message count
            increment_bot_message: Increment bot message count
            increment_fallback: Increment fallback count
            reset_fallback: Reset fallback count to 0
            increment_low_confidence: Increment low confidence count
            reset_low_confidence: Reset low confidence count
            metadata_update: Metadata to merge
            
        Returns:
            Updated SessionData or None if not found
        """
        with self._state_lock:
            session = self._sessions.get(session_id)
            if not session:
                logger.warning(f"Session not found for update: {session_id}")
                return None
            
            # Update fields
            if status is not None:
                session.status = status.value if isinstance(status, SessionStatus) else status
            
            if handover_active is not None:
                session.handover_active = handover_active
            
            if handover_reason is not None:
                session.handover_reason = handover_reason
            
            if assigned_agent_id is not None:
                session.assigned_agent_id = assigned_agent_id
            
            if assigned_agent_name is not None:
                session.assigned_agent_name = assigned_agent_name
            
            # Counters
            if increment_message_count:
                session.message_count += 1
                session.last_message_at = datetime.now().isoformat()
            
            if increment_user_message:
                session.user_message_count += 1
            
            if increment_bot_message:
                session.bot_message_count += 1
            
            if increment_fallback:
                session.fallback_count += 1
            
            if reset_fallback:
                session.fallback_count = 0
            
            if increment_low_confidence:
                session.low_confidence_count += 1
            
            if reset_low_confidence:
                session.low_confidence_count = 0
            
            # Metadata
            if metadata_update:
                session.metadata.update(metadata_update)
            
            session.touch()
            
            logger.debug(f"Updated session {session_id}: status={session.status}, handover_active={session.handover_active}")
            return session
    
    def close_session(self, session_id: str) -> bool:
        """
        Close a session.
        
        Args:
            session_id: Session to close
            
        Returns:
            True if closed successfully
        """
        with self._state_lock:
            session = self._sessions.get(session_id)
            if session:
                session.status = SessionStatus.CLOSED.value
                session.handover_active = False
                session.touch()
                
                # Remove from pending messages
                if session_id in self._pending_messages:
                    del self._pending_messages[session_id]
                
                logger.info(f"Closed session: {session_id}")
                return True
            return False
    
    def delete_session(self, session_id: str) -> bool:
        """
        Delete a session completely.
        
        Args:
            session_id: Session to delete
            
        Returns:
            True if deleted
        """
        with self._state_lock:
            if session_id in self._sessions:
                del self._sessions[session_id]
                if session_id in self._pending_messages:
                    del self._pending_messages[session_id]
                logger.info(f"Deleted session: {session_id}")
                return True
            return False
    
    def get_all_sessions(
        self,
        status: Optional[Union[str, SessionStatus]] = None,
        include_closed: bool = False
    ) -> List[SessionData]:
        """
        Get all sessions, optionally filtered by status.
        
        Args:
            status: Filter by status
            include_closed: Include closed sessions
            
        Returns:
            List of SessionData
        """
        with self._state_lock:
            sessions = list(self._sessions.values())
            
            if not include_closed:
                sessions = [s for s in sessions if s.status != SessionStatus.CLOSED.value]
            
            if status:
                status_val = status.value if isinstance(status, SessionStatus) else status
                sessions = [s for s in sessions if s.status == status_val]
            
            return sessions
    
    def get_session_stats(self) -> Dict[str, Any]:
        """
        Get session statistics.
        
        Returns:
            Statistics dictionary
        """
        with self._state_lock:
            stats = {
                "total_sessions": len(self._sessions),
                "by_status": {},
                "active_handovers": 0,
                "total_messages": 0
            }
            
            for session in self._sessions.values():
                status = session.status
                stats["by_status"][status] = stats["by_status"].get(status, 0) + 1
                
                if session.handover_active:
                    stats["active_handovers"] += 1
                
                stats["total_messages"] += session.message_count
            
            return stats
    
    # ========== Pending Messages Operations ==========
    
    def add_pending_message(
        self,
        session_id: str,
        text: str,
        source: str,
        agent_id: Optional[str] = None,
        agent_name: Optional[str] = None
    ) -> PendingMessage:
        """
        Add a pending message for delivery to user.
        
        Args:
            session_id: Target session
            text: Message text
            source: Source ('agent', 'system')
            agent_id: Agent ID if from agent
            agent_name: Agent name if from agent
            
        Returns:
            Created PendingMessage
        """
        with self._state_lock:
            message = PendingMessage(
                id=self._generate_message_id(),
                session_id=session_id,
                text=text,
                source=source,
                agent_id=agent_id,
                agent_name=agent_name
            )
            
            self._pending_messages[session_id].append(message)
            logger.debug(f"Added pending message for {session_id}: {text[:50]}...")
            
            return message
    
    def get_pending_messages(
        self,
        session_id: str,
        mark_delivered: bool = True
    ) -> List[Dict[str, Any]]:
        """
        Get pending messages for a session.
        
        Args:
            session_id: Session ID
            mark_delivered: Whether to mark as delivered and remove
            
        Returns:
            List of message dictionaries
        """
        with self._state_lock:
            messages = self._pending_messages.get(session_id, [])
            
            if not messages:
                return []
            
            # Convert to dicts
            result = [msg.to_dict() for msg in messages if not msg.delivered]
            
            if mark_delivered:
                # Clear delivered messages
                self._pending_messages[session_id] = []
            
            return result
    
    def clear_pending_messages(self, session_id: str) -> int:
        """
        Clear all pending messages for a session.
        
        Args:
            session_id: Session ID
            
        Returns:
            Number of cleared messages
        """
        with self._state_lock:
            count = len(self._pending_messages.get(session_id, []))
            self._pending_messages[session_id] = []
            return count
    
    # ========== Handover Helpers ==========
    
    def is_handover_active(self, session_id: str) -> bool:
        """
        Check if handover is active for session.
        
        Args:
            session_id: Session ID
            
        Returns:
            True if handover is active
        """
        session = self.get_session(session_id)
        return session.handover_active if session else False
    
    def trigger_handover(
        self,
        session_id: str,
        reason: str
    ) -> Optional[SessionData]:
        """
        Trigger handover for a session.
        
        Args:
            session_id: Session ID
            reason: Handover reason
            
        Returns:
            Updated session or None
        """
        return self.update_session(
            session_id,
            status=SessionStatus.HANDOVER_PENDING,
            handover_active=True,
            handover_reason=reason
        )
    
    def assign_agent(
        self,
        session_id: str,
        agent_id: str,
        agent_name: Optional[str] = None
    ) -> Optional[SessionData]:
        """
        Assign agent to session.
        
        Args:
            session_id: Session ID
            agent_id: Agent ID
            agent_name: Agent name
            
        Returns:
            Updated session or None
        """
        return self.update_session(
            session_id,
            status=SessionStatus.AGENT_MODE,
            assigned_agent_id=agent_id,
            assigned_agent_name=agent_name
        )
    
    def release_handover(self, session_id: str) -> Optional[SessionData]:
        """
        Release handover, return to AI mode.
        
        Args:
            session_id: Session ID
            
        Returns:
            Updated session or None
        """
        return self.update_session(
            session_id,
            status=SessionStatus.AI_MODE,
            handover_active=False,
            handover_reason=None,
            assigned_agent_id=None,
            assigned_agent_name=None,
            reset_fallback=True,
            reset_low_confidence=True
        )
    
    def force_save(self) -> bool:
        """Force immediate state save."""
        return self._save_state()


# Global instance
_state_manager_instance: Optional[StateManager] = None


def get_state_manager() -> StateManager:
    """
    Get the global state manager instance.
    
    Returns:
        StateManager singleton instance
    """
    global _state_manager_instance
    if _state_manager_instance is None:
        _state_manager_instance = StateManager()
    return _state_manager_instance


def init_state_manager(
    state_file: Optional[str] = None,
    backup_interval: int = 30
) -> StateManager:
    """
    Initialize the state manager.
    
    Args:
        state_file: Custom state file path
        backup_interval: Backup interval in seconds
        
    Returns:
        StateManager instance
    """
    global _state_manager_instance
    _state_manager_instance = StateManager(state_file, backup_interval)
    return _state_manager_instance
