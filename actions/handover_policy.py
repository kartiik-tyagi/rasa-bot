"""
Agent Handover Enforcement Policy

This policy ensures bot silence when handover_active slot is true.
It predicts action_silent_handover with maximum confidence to prevent
any other policy from generating bot responses during agent mode.
"""
from typing import Any, Dict, List, Optional, Text
from rasa.engine.recipes.default_recipe import DefaultV1Recipe
from rasa.engine.graph import ExecutionContext
from rasa.engine.storage.resource import Resource
from rasa.engine.storage.storage import ModelStorage
from rasa.core.policies.policy import Policy, PolicyPrediction
from rasa.shared.core.domain import Domain
from rasa.shared.core.trackers import DialogueStateTracker


@DefaultV1Recipe.register(
    [DefaultV1Recipe.ComponentType.POLICY_WITHOUT_END_TO_END_SUPPORT], is_trainable=False
)
class HandoverSilencePolicy(Policy):
    """
    Enforces bot silence during agent handover by predicting a silent action
    with maximum confidence when handover_active slot is true.
    
    Priority: 2000 (higher than all standard policies)
    """

    @staticmethod
    def get_default_config() -> Dict[Text, Any]:
        return {"priority": 2000}

    def __init__(
        self,
        config: Dict[Text, Any],
        model_storage: ModelStorage,
        resource: Resource,
        execution_context: ExecutionContext,
        featurizer: Optional[Any] = None,
    ) -> None:
        super().__init__(config, model_storage, resource, execution_context, featurizer=featurizer)
        self._priority = config.get("priority", 2000)

    @classmethod
    def create(
        cls,
        config: Dict[Text, Any],
        model_storage: ModelStorage,
        resource: Resource,
        execution_context: ExecutionContext,
        featurizer: Optional[Any] = None,
    ) -> "HandoverSilencePolicy":
        return cls(config, model_storage, resource, execution_context, featurizer=featurizer)

    def train(
        self,
        training_trackers: List[DialogueStateTracker],
        domain: Domain,
        **kwargs: Any,
    ) -> Resource:
        """No training needed - this is a rule-based policy."""
        return self._resource

    def predict_action_probabilities(
        self,
        tracker: DialogueStateTracker,
        domain: Domain,
        **kwargs: Any,
    ) -> Optional[PolicyPrediction]:
        """
        If handover_active slot is true, predict action_silent_handover
        with 100% confidence to silence the bot.
        """
        handover_active = bool(tracker.get_slot("handover_active"))
        
        if handover_active:
            # Bot must stay silent - force silent action
            probabilities = [0.0] * domain.num_actions
            silent_action_idx = domain.index_for_action("action_silent_handover")
            
            if silent_action_idx is not None:
                probabilities[silent_action_idx] = 1.0
                return self._prediction(probabilities)
        
        # Not in handover mode - opt out completely (return None, not zeros)
        return None
