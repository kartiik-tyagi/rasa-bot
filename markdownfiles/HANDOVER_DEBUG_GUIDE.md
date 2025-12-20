# Handover Bot Silence Debugging Guide

## Problem Statement
After handover is initiated, the bot should remain completely silent. If it generates any responses, they should NOT be shown to the UI.

## Multi-Layer Defense System

The implementation uses **3 layers of defense** to ensure bot silence:

### Layer 1: Rasa Rules (Dialogue Policy)
- **File**: `data/rules.yml`
- **Mechanism**: Rules with condition `slot_was_set: handover_active: true` trigger `action_silent_handover`
- **Effect**: Prevents Rasa from selecting any other action during handover
- **Reliability**: ⭐⭐⭐⭐⭐ (Highest - works at policy level)

### Layer 2: Action Handler (Custom Action)
- **File**: `actions/actions.py` → `ActionSilentHandover`
- **Mechanism**: Returns empty list `[]`, dispatches no messages
- **Effect**: Even if called, the action does nothing
- **Reliability**: ⭐⭐⭐⭐ (High - but only if action is called)

### Layer 3: Output Channel Filtering (Custom Channel)
- **File**: `actions/custom_channel.py` → `HandoverFilteringOutputChannel`
- **Mechanism**: Overrides message sending methods, checks handover state
- **Effect**: Filters out any messages trying to be sent during handover
- **Reliability**: ⭐⭐⭐⭐⭐ (Highest - catches ALL messages)

### Layer 4: API Response Filtering (Last Resort)
- **File**: `actions/custom_channel.py` → `/webhook` endpoint
- **Mechanism**: Checks `_handover_states` dict, removes messages from response JSON
- **Effect**: Even if messages reach API, they won't be returned to UI
- **Reliability**: ⭐⭐⭐⭐⭐ (Highest - last defense)

---

## Testing Checklist

### ✅ Test 1: Verify Rules Are Loaded
```bash
# 1. Look at generated model config
# 2. Check logs for rule loading:
#    Should see: "Finished training component 'RulePolicy'"
```

### ✅ Test 2: Check Layer 1 (Rules)
```bash
# 1. Start servers
rasa run actions
# Terminal 2:
rasa run --enable-api --cors "*" --debug

# 2. In logs, you should see:
#    [ActionSilentHandover] CALLED for session_id=...
#    This means the rule triggered and called the action
```

### ✅ Test 3: Check Layer 2 (Action Handler)
```bash
# In logs, look for:
# [ActionSilentHandover] CALLED for session_id=...
#   Handover is active=True.
#   User said: '...'.
#   Bot will remain SILENT - no response will be sent.
```

### ✅ Test 4: Check Layer 3 (Output Channel)
```bash
# In logs, look for:
# [HandoverFilteringOutputChannel] Filtering out send_text_message during handover
# OR
# [HandoverFilteringOutputChannel] Filtering out send_message during handover
#
# This means the channel is catching and filtering messages
```

### ✅ Test 5: Check Layer 4 (API Response)
```bash
# When you call /webhook during handover, check the response:
# {
#   "sessionId": "...",
#   "conversationId": "...",
#   "responses": []  ← Should be EMPTY
# }
# 
# Log message should be:
# [OrchestratorRestInput] Returning 0 response(s) to UI for session_id=...
```

---

## Step-by-Step Debugging

### Step 1: Verify Handover Activation

```bash
# 1. Init session
SESSION_ID=$(curl -s -X POST http://localhost:5005/webhooks/orchestrator_rest/init \
  -H "Content-Type: application/json" \
  -d '{"userId": "test_user"}' | jq -r '.sessionId')

echo "Session ID: $SESSION_ID"

# 2. Trigger handover
curl -X POST http://localhost:5005/webhooks/orchestrator_rest/webhook \
  -H "Content-Type: application/json" \
  -d '{
    "text": "I want to talk to agent",
    "sessionId": "'$SESSION_ID'",
    "userId": "test_user"
  }' | jq '.'

# 3. Check logs for:
#    - [ActionTriggerAgentHandover] Handover API successful
#    - [ActionTriggerAgentHandover] Setting handover_active=True
```

### Step 2: Send Message During Handover

```bash
# Expected: Empty responses array, logs show filtering
curl -X POST http://localhost:5005/webhooks/orchestrator_rest/webhook \
  -H "Content-Type: application/json" \
  -d '{
    "text": "Hello? Are you there?",
    "sessionId": "'$SESSION_ID'",
    "userId": "test_user"
  }' | jq '.'

# EXPECTED RESPONSE:
# {
#   "sessionId": "...",
#   "conversationId": "...",
#   "responses": []
# }
```

### Step 3: Check Logs for All 4 Layers

```bash
# In terminal with Rasa, grep for these logs:

# Layer 1: Rule triggered
grep "ActionSilentHandover.*CALLED" logs.txt

# Layer 2: Action executed  
grep "Bot will remain SILENT" logs.txt

# Layer 3: Channel filtering
grep "HandoverFilteringOutputChannel.*Filtering out" logs.txt

# Layer 4: API filtering
grep "Returning.*0 response" logs.txt
```

---

## Common Issues & Solutions

### Issue 1: Bot Still Replying (responses not empty)

**Check List:**
1. Is `handover_active` slot being set?
   ```bash
   # Call this to verify
   curl -X GET http://localhost:5005/webhooks/orchestrator_rest/handover_status/$SESSION_ID
   # Should show: "handover_active": true
   ```

2. Are rules being used?
   ```bash
   # Check logs for:
   # "Finished training component 'RulePolicy'"
   ```

3. Is the rule condition matching?
   ```bash
   # Look for:
   # "ActionSilentHandover.*CALLED"
   # If not present, rule didn't match
   ```

**Solution:**
- Retrain model: `rasa train --force`
- Check rules.yml syntax: No duplicate rules
- Verify slot definition in domain.yml

---

### Issue 2: Rules Not Matching

**Symptoms:**
- `ActionSilentHandover` not being called
- Bot still responding during handover

**Check:**
1. Rules are properly indented (YAML)
2. Slot name matches: `handover_active` (no typos)
3. Intent names match domain:
   - `greet`
   - `ask_order_status`
   - `provide_order_id`
   - `handover_to_agent`

**Fix:**
```bash
# Validate YAML
python -m yaml < data/rules.yml

# Retrain
rasa train --force
```

---

### Issue 3: Handover State Not Persisting

**Problem:** `_handover_states` dict is in-memory only

**Current Solution:** 
- Works for single server instance
- State is updated when action sets slot

**Production Solution:**
- Use Redis or database
- Implement session store

---

## Verification Script

```bash
#!/bin/bash

set -e

# Colors
GREEN='\033[0;32m'
RED='\033[0;31m'
NC='\033[0m'

# Test setup
SESSION_ID=""
BASE_URL="http://localhost:5005/webhooks/orchestrator_rest"

echo "=== Handover Bot Silence Verification ==="

# Test 1: Initialize session
echo "Test 1: Initialize session..."
INIT_RESPONSE=$(curl -s -X POST $BASE_URL/init \
  -H "Content-Type: application/json" \
  -d '{"userId": "test_user_'$(date +%s)'"}')

SESSION_ID=$(echo $INIT_RESPONSE | jq -r '.sessionId')
if [ -z "$SESSION_ID" ] || [ "$SESSION_ID" = "null" ]; then
  echo -e "${RED}✗ Failed to initialize session${NC}"
  exit 1
fi
echo -e "${GREEN}✓ Session initialized: $SESSION_ID${NC}"

# Test 2: Trigger handover
echo -e "\nTest 2: Trigger handover..."
HANDOVER_RESPONSE=$(curl -s -X POST $BASE_URL/webhook \
  -H "Content-Type: application/json" \
  -d '{
    "text": "I want to speak with an agent",
    "sessionId": "'$SESSION_ID'",
    "userId": "test_user"
  }')

HANDOVER_RESPONSES=$(echo $HANDOVER_RESPONSE | jq '.responses | length')
echo "Bot responses during handover trigger: $HANDOVER_RESPONSES"

# Test 3: Check handover status
echo -e "\nTest 3: Check handover status..."
STATUS=$(curl -s -X GET $BASE_URL/handover_status/$SESSION_ID)
HANDOVER_ACTIVE=$(echo $STATUS | jq -r '.handover_active')

if [ "$HANDOVER_ACTIVE" = "true" ]; then
  echo -e "${GREEN}✓ Handover is active${NC}"
else
  echo -e "${RED}✗ Handover is NOT active${NC}"
  exit 1
fi

# Test 4: Send message during handover - should get NO responses
echo -e "\nTest 4: Send message during handover (expect 0 responses)..."
MESSAGE_RESPONSE=$(curl -s -X POST $BASE_URL/webhook \
  -H "Content-Type: application/json" \
  -d '{
    "text": "Hello? Are you there?",
    "sessionId": "'$SESSION_ID'",
    "userId": "test_user"
  }')

MESSAGE_RESPONSES=$(echo $MESSAGE_RESPONSE | jq '.responses | length')
echo "Bot responses during handover: $MESSAGE_RESPONSES"

if [ "$MESSAGE_RESPONSES" = "0" ]; then
  echo -e "${GREEN}✓ Bot is silent (0 responses)${NC}"
else
  echo -e "${RED}✗ Bot is NOT silent ($MESSAGE_RESPONSES responses)${NC}"
  echo "Response content:"
  echo $MESSAGE_RESPONSE | jq '.responses'
  exit 1
fi

echo -e "\n${GREEN}=== ALL TESTS PASSED ===${NC}"
```

---

## Log Locations

### Where to Find Logs

1. **Rasa Server Terminal**: stdout
2. **Action Server Terminal**: stdout
3. **Backend Persistence**: Check your backend API logs

### Key Log Patterns to Search

```
# Handover activation
[ActionTriggerAgentHandover] Handover API successful

# Bot silence
[ActionSilentHandover] CALLED
[ActionSilentHandover] Bot will remain SILENT

# Output filtering
[HandoverFilteringOutputChannel] Filtering out

# API response filtering  
[OrchestratorRestInput] Returning 0 response
[OrchestratorRestInput] Handover is active
```

---

## Advanced Debugging

### Enable Full Debug Logging

```bash
# For Rasa server
export RASA_LOG_LEVEL=DEBUG
rasa run --enable-api --cors "*" --debug

# For Python logging
import logging
logging.basicConfig(level=logging.DEBUG)
```

### Check Handover State Dictionary

Add this temporary endpoint to check state:

```python
@bp.get("/debug/handover_states")
async def debug_handover_states(request):
    return response.json({
        "handover_states": _handover_states,
        "session_count": len(_handover_states)
    })
```

Then:
```bash
curl http://localhost:5005/webhooks/orchestrator_rest/debug/handover_states | jq '.'
```

---

## Expected Behavior During Handover

### Timeline:

1. **User sends "I want to speak with agent"**
   - Intent: `handover_to_agent`
   - Action: `utter_handover_ack` → "Connecting you to a live agent..."
   - Action: `action_trigger_agent_handover` → Sets `handover_active=True`
   - Response: Bot message returned

2. **User sends "Hello? Are you there?"** (during handover)
   - Intent: One of `[greet, ask_order_status, provide_order_id, handover_to_agent]`
   - Rule matches: "bot silence - X during handover"
   - Action: `action_silent_handover`
   - Response: EMPTY (bot doesn't reply)
   - Messages: NOT persisted to backend

3. **Agent sends message via `/agent_message`**
   - Endpoint: `POST /agent_message`
   - Message: Persisted to backend
   - Response: Sent to UI via polling

---

## Recovery & Cleanup

### Reset Handover State

```bash
# Option 1: Restart server (clears in-memory state)
# Ctrl+C to stop, then:
rasa run --enable-api --cors "*"

# Option 2: Create reset endpoint (temporary)
@bp.post("/debug/reset_handover/<session_id>")
async def reset_handover(request, session_id: str):
    global _handover_states
    _handover_states[session_id] = False
    return response.json({"status": "reset", "session_id": session_id})
```

---

## Production Checklist

- [ ] Rules are defined for all intents in domain
- [ ] `HandoverFilteringOutputChannel` is being used
- [ ] Logging shows all 4 defense layers working
- [ ] Test with multiple concurrent sessions
- [ ] Verify `action_silent_handover` is in domain actions list
- [ ] Handover state persists correctly
- [ ] No bot messages in response during handover
- [ ] User messages still persisted during handover
- [ ] Agent messages work correctly after handover
