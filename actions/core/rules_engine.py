"""
Handover Rules Engine Module

Evaluates dynamic handover rules against user messages and session context.
Rules are loaded from configuration and can be modified at runtime.

Author: Chatbot Server Team
Version: 1.0.0
"""

import re
import logging
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from .config_loader import get_config
from .state_manager import get_state_manager, SessionData

logger = logging.getLogger(__name__)


class RuleType(Enum):
    """Types of handover rules."""
    INTENT = "intent"                   # Based on detected intent
    KEYWORD = "keyword"                 # Based on keywords in message
    CONFIDENCE = "confidence"           # Based on NLU confidence score
    FALLBACK_COUNT = "fallback_count"   # Based on consecutive fallbacks
    SENTIMENT = "sentiment"             # Based on sentiment score
    MESSAGE_COUNT = "message_count"     # Based on total messages
    TOPIC = "topic"                     # Based on detected topics
    CUSTOM = "custom"                   # Custom evaluation function


class RuleAction(Enum):
    """Actions to take when rule matches."""
    IMMEDIATE_HANDOVER = "immediate_handover"   # Trigger handover immediately
    SUGGEST_HANDOVER = "suggest_handover"       # Suggest but don't force
    LOG_ONLY = "log_only"                       # Just log, no action


@dataclass
class RuleResult:
    """
    Result of rule evaluation.
    
    Attributes:
        triggered: Whether any rule was triggered
        rule_id: ID of the triggered rule (if any)
        rule_name: Name of the triggered rule
        action: Action to take
        reason: Human-readable reason
        message: Message to show user
        confidence: Confidence of the match (0-1)
        metadata: Additional rule-specific data
    """
    triggered: bool = False
    rule_id: Optional[str] = None
    rule_name: Optional[str] = None
    action: str = RuleAction.LOG_ONLY.value
    reason: Optional[str] = None
    message: Optional[str] = None
    confidence: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    @property
    def should_handover(self) -> bool:
        """Check if handover should be triggered."""
        return self.triggered and self.action == RuleAction.IMMEDIATE_HANDOVER.value
    
    @property
    def should_suggest(self) -> bool:
        """Check if handover should be suggested."""
        return self.triggered and self.action == RuleAction.SUGGEST_HANDOVER.value


@dataclass
class MessageContext:
    """
    Context for rule evaluation.
    
    Attributes:
        text: Raw message text
        intent: Detected intent name
        intent_confidence: NLU confidence score
        entities: Detected entities
        is_fallback: Whether this triggered fallback
        session: Session data
    """
    text: str
    intent: Optional[str] = None
    intent_confidence: float = 1.0
    entities: List[Dict[str, Any]] = field(default_factory=list)
    is_fallback: bool = False
    session: Optional[SessionData] = None


class RulesEngine:
    """
    Dynamic handover rules evaluation engine.
    
    Features:
    - Multiple rule types (intent, keyword, confidence, etc.)
    - Priority-based evaluation
    - Configurable via JSON
    - Runtime rule updates
    - Business hours support
    
    Usage:
        engine = RulesEngine()
        context = MessageContext(text="I want to speak to a manager", intent="handover_to_agent")
        result = engine.evaluate(context)
        
        if result.should_handover:
            trigger_handover(result.reason)
    """
    
    _instance: Optional['RulesEngine'] = None
    
    def __new__(cls):
        """Singleton pattern."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        """Initialize the rules engine."""
        if self._initialized:
            return
        
        self._initialized = True
        self._config = get_config()
        self._state_manager = get_state_manager()
        
        # Cache compiled patterns
        self._keyword_patterns: Dict[str, re.Pattern] = {}
        
        logger.info("RulesEngine initialized")
    
    def _get_rules(self) -> List[Dict[str, Any]]:
        """Get all rules from configuration."""
        return self._config.get("rules.rules", [])
    
    def _get_enabled_rules(self) -> List[Dict[str, Any]]:
        """Get enabled rules sorted by priority (highest first)."""
        rules = [r for r in self._get_rules() if r.get("enabled", True)]
        return sorted(rules, key=lambda r: r.get("priority", 50), reverse=True)
    
    def _get_global_settings(self) -> Dict[str, Any]:
        """Get global rule settings."""
        return self._config.get("rules.global_settings", {})
    
    def _check_business_hours(self) -> Tuple[bool, str]:
        """
        Check if currently within business hours.
        
        Returns:
            (is_within_hours, message_if_outside)
        """
        settings = self._get_global_settings()
        bh = settings.get("business_hours", {})
        
        if not bh.get("enabled", False):
            return True, ""
        
        now = datetime.now()
        current_day = now.strftime("%A").lower()
        current_time = now.strftime("%H:%M")
        
        # Check day
        allowed_days = [d.lower() for d in bh.get("days", [])]
        if allowed_days and current_day not in allowed_days:
            return False, bh.get("outside_hours_message", "Agents unavailable")
        
        # Check time
        start_time = bh.get("hours", {}).get("start", "00:00")
        end_time = bh.get("hours", {}).get("end", "23:59")
        
        if not (start_time <= current_time <= end_time):
            return False, bh.get("outside_hours_message", "Agents unavailable")
        
        return True, ""
    
    def _compile_keyword_pattern(self, keywords: List[str]) -> re.Pattern:
        """Compile keywords into regex pattern."""
        cache_key = "|".join(sorted(keywords))
        
        if cache_key not in self._keyword_patterns:
            # Escape special chars and create pattern
            escaped = [re.escape(k) for k in keywords]
            pattern = r'\b(' + '|'.join(escaped) + r')\b'
            self._keyword_patterns[cache_key] = re.compile(pattern, re.IGNORECASE)
        
        return self._keyword_patterns[cache_key]
    
    def _evaluate_intent_rule(
        self,
        rule: Dict[str, Any],
        context: MessageContext
    ) -> Optional[RuleResult]:
        """
        Evaluate intent-based rule.
        
        Matches if detected intent equals configured intent.
        """
        conditions = rule.get("conditions", {})
        target_intent = conditions.get("intent")
        
        if not target_intent:
            return None
        
        if context.intent == target_intent:
            return RuleResult(
                triggered=True,
                rule_id=rule.get("id"),
                rule_name=rule.get("name"),
                action=rule.get("action", RuleAction.IMMEDIATE_HANDOVER.value),
                reason=f"Intent matched: {target_intent}",
                message=rule.get("message"),
                confidence=context.intent_confidence,
                metadata={"matched_intent": target_intent}
            )
        
        return None
    
    def _evaluate_keyword_rule(
        self,
        rule: Dict[str, Any],
        context: MessageContext
    ) -> Optional[RuleResult]:
        """
        Evaluate keyword-based rule.
        
        Matches if any/all keywords found in message.
        """
        conditions = rule.get("conditions", {})
        keywords = conditions.get("keywords", [])
        match_any = conditions.get("match_any", True)
        
        if not keywords:
            return None
        
        text_lower = context.text.lower()
        pattern = self._compile_keyword_pattern(keywords)
        matches = pattern.findall(text_lower)
        
        if match_any and matches:
            return RuleResult(
                triggered=True,
                rule_id=rule.get("id"),
                rule_name=rule.get("name"),
                action=rule.get("action", RuleAction.IMMEDIATE_HANDOVER.value),
                reason=f"Keywords matched: {', '.join(matches)}",
                message=rule.get("message"),
                confidence=min(1.0, len(matches) / len(keywords)),
                metadata={"matched_keywords": matches}
            )
        
        if not match_any and len(matches) >= len(keywords):
            return RuleResult(
                triggered=True,
                rule_id=rule.get("id"),
                rule_name=rule.get("name"),
                action=rule.get("action", RuleAction.IMMEDIATE_HANDOVER.value),
                reason=f"All keywords matched: {', '.join(keywords)}",
                message=rule.get("message"),
                confidence=1.0,
                metadata={"matched_keywords": keywords}
            )
        
        return None
    
    def _evaluate_confidence_rule(
        self,
        rule: Dict[str, Any],
        context: MessageContext
    ) -> Optional[RuleResult]:
        """
        Evaluate NLU confidence-based rule.
        
        Matches if confidence below threshold for N consecutive messages.
        """
        conditions = rule.get("conditions", {})
        threshold = conditions.get("below", 0.4)
        consecutive = conditions.get("consecutive_count", 1)
        
        if context.intent_confidence >= threshold:
            # Reset counter if confidence is OK
            if context.session:
                self._state_manager.update_session(
                    context.session.session_id,
                    reset_low_confidence=True
                )
            return None
        
        # Check consecutive count
        if context.session:
            current_count = context.session.low_confidence_count + 1
            self._state_manager.update_session(
                context.session.session_id,
                increment_low_confidence=True
            )
            
            if current_count >= consecutive:
                return RuleResult(
                    triggered=True,
                    rule_id=rule.get("id"),
                    rule_name=rule.get("name"),
                    action=rule.get("action", RuleAction.SUGGEST_HANDOVER.value),
                    reason=f"Low confidence ({context.intent_confidence:.2f}) for {current_count} messages",
                    message=rule.get("message"),
                    confidence=1.0 - context.intent_confidence,
                    metadata={
                        "confidence": context.intent_confidence,
                        "threshold": threshold,
                        "consecutive": current_count
                    }
                )
        
        return None
    
    def _evaluate_fallback_rule(
        self,
        rule: Dict[str, Any],
        context: MessageContext
    ) -> Optional[RuleResult]:
        """
        Evaluate fallback count rule.
        
        Matches if N consecutive fallbacks occurred.
        """
        conditions = rule.get("conditions", {})
        threshold = conditions.get("count", 3)
        
        if not context.is_fallback:
            # Reset counter
            if context.session:
                self._state_manager.update_session(
                    context.session.session_id,
                    reset_fallback=True
                )
            return None
        
        if context.session:
            current_count = context.session.fallback_count + 1
            self._state_manager.update_session(
                context.session.session_id,
                increment_fallback=True
            )
            
            if current_count >= threshold:
                return RuleResult(
                    triggered=True,
                    rule_id=rule.get("id"),
                    rule_name=rule.get("name"),
                    action=rule.get("action", RuleAction.IMMEDIATE_HANDOVER.value),
                    reason=f"Fallback triggered {current_count} times",
                    message=rule.get("message"),
                    confidence=1.0,
                    metadata={"fallback_count": current_count}
                )
        
        return None
    
    def _evaluate_message_count_rule(
        self,
        rule: Dict[str, Any],
        context: MessageContext
    ) -> Optional[RuleResult]:
        """
        Evaluate message count rule.
        
        Matches if total message count exceeds threshold.
        """
        conditions = rule.get("conditions", {})
        threshold = conditions.get("above", 20)
        
        if context.session and context.session.message_count >= threshold:
            return RuleResult(
                triggered=True,
                rule_id=rule.get("id"),
                rule_name=rule.get("name"),
                action=rule.get("action", RuleAction.SUGGEST_HANDOVER.value),
                reason=f"Long conversation ({context.session.message_count} messages)",
                message=rule.get("message"),
                confidence=0.7,
                metadata={"message_count": context.session.message_count}
            )
        
        return None
    
    def _evaluate_single_rule(
        self,
        rule: Dict[str, Any],
        context: MessageContext
    ) -> Optional[RuleResult]:
        """
        Evaluate a single rule against context.
        
        Args:
            rule: Rule definition
            context: Message context
            
        Returns:
            RuleResult if triggered, None otherwise
        """
        rule_type = rule.get("type", "").lower()
        
        evaluators = {
            RuleType.INTENT.value: self._evaluate_intent_rule,
            RuleType.KEYWORD.value: self._evaluate_keyword_rule,
            RuleType.CONFIDENCE.value: self._evaluate_confidence_rule,
            RuleType.FALLBACK_COUNT.value: self._evaluate_fallback_rule,
            RuleType.MESSAGE_COUNT.value: self._evaluate_message_count_rule,
        }
        
        evaluator = evaluators.get(rule_type)
        if evaluator:
            try:
                return evaluator(rule, context)
            except Exception as e:
                logger.error(f"Error evaluating rule {rule.get('id')}: {e}")
        else:
            logger.warning(f"Unknown rule type: {rule_type}")
        
        return None
    
    def evaluate(self, context: MessageContext) -> RuleResult:
        """
        Evaluate all rules against message context.
        
        Rules are evaluated in priority order. First matching rule wins.
        
        Args:
            context: Message context with text, intent, confidence, etc.
            
        Returns:
            RuleResult (triggered=False if no rules matched)
        """
        logger.debug(f"Evaluating rules for message: {context.text[:50]}...")
        
        # Check business hours first
        is_available, unavailable_msg = self._check_business_hours()
        if not is_available:
            logger.info("Outside business hours - handover rules suppressed")
            return RuleResult(
                triggered=False,
                reason=unavailable_msg,
                message=unavailable_msg
            )
        
        # Get session if not provided
        if not context.session and hasattr(context, 'session_id'):
            context.session = self._state_manager.get_session(context.session_id)
        
        # Evaluate rules in priority order
        for rule in self._get_enabled_rules():
            try:
                result = self._evaluate_single_rule(rule, context)
                
                if result and result.triggered:
                    logger.info(
                        f"Rule triggered: {result.rule_name} (ID: {result.rule_id}), "
                        f"Action: {result.action}, Reason: {result.reason}"
                    )
                    return result
                    
            except Exception as e:
                logger.error(f"Error in rule evaluation: {e}")
                continue
        
        # No rules triggered
        logger.debug("No handover rules triggered")
        return RuleResult(triggered=False)
    
    def evaluate_simple(
        self,
        text: str,
        intent: Optional[str] = None,
        intent_confidence: float = 1.0,
        session_id: Optional[str] = None,
        is_fallback: bool = False
    ) -> RuleResult:
        """
        Simplified evaluate method.
        
        Args:
            text: Message text
            intent: Detected intent
            intent_confidence: NLU confidence
            session_id: Session ID
            is_fallback: Whether fallback was triggered
            
        Returns:
            RuleResult
        """
        session = None
        if session_id:
            session = self._state_manager.get_session(session_id)
        
        context = MessageContext(
            text=text,
            intent=intent,
            intent_confidence=intent_confidence,
            is_fallback=is_fallback,
            session=session
        )
        
        return self.evaluate(context)
    
    def get_rule(self, rule_id: str) -> Optional[Dict[str, Any]]:
        """Get a specific rule by ID."""
        for rule in self._get_rules():
            if rule.get("id") == rule_id:
                return rule
        return None
    
    def add_rule(self, rule: Dict[str, Any]) -> bool:
        """
        Add a new rule.
        
        Args:
            rule: Rule definition with id, name, type, conditions
            
        Returns:
            True if added successfully
        """
        if not rule.get("id"):
            logger.error("Rule must have an 'id'")
            return False
        
        rules = self._get_rules()
        
        # Check for duplicate
        if any(r.get("id") == rule["id"] for r in rules):
            logger.error(f"Rule with ID {rule['id']} already exists")
            return False
        
        rules.append(rule)
        self._config.set("rules.rules", rules)
        
        # Save to file
        if self._config.save_section("rules"):
            logger.info(f"Added rule: {rule['id']}")
            return True
        return False
    
    def update_rule(self, rule_id: str, updates: Dict[str, Any]) -> bool:
        """
        Update an existing rule.
        
        Args:
            rule_id: Rule ID to update
            updates: Fields to update
            
        Returns:
            True if updated successfully
        """
        rules = self._get_rules()
        
        for i, rule in enumerate(rules):
            if rule.get("id") == rule_id:
                rules[i].update(updates)
                self._config.set("rules.rules", rules)
                
                if self._config.save_section("rules"):
                    logger.info(f"Updated rule: {rule_id}")
                    return True
                return False
        
        logger.error(f"Rule not found: {rule_id}")
        return False
    
    def delete_rule(self, rule_id: str) -> bool:
        """
        Delete a rule.
        
        Args:
            rule_id: Rule ID to delete
            
        Returns:
            True if deleted successfully
        """
        rules = self._get_rules()
        original_len = len(rules)
        
        rules = [r for r in rules if r.get("id") != rule_id]
        
        if len(rules) < original_len:
            self._config.set("rules.rules", rules)
            
            if self._config.save_section("rules"):
                logger.info(f"Deleted rule: {rule_id}")
                return True
        
        return False
    
    def toggle_rule(self, rule_id: str) -> Optional[bool]:
        """
        Toggle rule enabled state.
        
        Args:
            rule_id: Rule ID to toggle
            
        Returns:
            New enabled state, or None if not found
        """
        rule = self.get_rule(rule_id)
        if rule:
            new_state = not rule.get("enabled", True)
            if self.update_rule(rule_id, {"enabled": new_state}):
                return new_state
        return None
    
    def get_all_rules(self) -> List[Dict[str, Any]]:
        """Get all rules."""
        return self._get_rules()
    
    def reload_rules(self) -> bool:
        """Reload rules from configuration file."""
        self._keyword_patterns.clear()
        return self._config.reload("rules")


# Global instance
_rules_engine_instance: Optional[RulesEngine] = None


def get_rules_engine() -> RulesEngine:
    """
    Get the global rules engine instance.
    
    Returns:
        RulesEngine singleton instance
    """
    global _rules_engine_instance
    if _rules_engine_instance is None:
        _rules_engine_instance = RulesEngine()
    return _rules_engine_instance
