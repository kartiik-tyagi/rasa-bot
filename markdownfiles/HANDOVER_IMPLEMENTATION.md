# Agent Handover Implementation

## Overview

This document describes the complete agent handover workflow implemented in your Rasa chatbot. The implementation ensures:

1. **Handover API Call**: Initiates agent handover with a dedicated backend API
2. **Message Persistence Control**: Stops persisting bot messages after handover
3. **User Message Persistence**: Continues to persist user messages even after handover
4. **Bot Silence**: Bot stops responding once handover is initiated
5. **Error Handling**: Graceful fallback and comprehensive logging

---

## Architecture

### Components

#### 1. **ActionTriggerAgentHandover** (`actions.py`)
- **Purpose**: Handles the agent handover logic
- **Key Functions**:
  - `_call_handover_api()`: Makes HTTP POST request to the handover endpoint
  - `run()`: Orchestrates handover with proper error handling

#### 2. **ActionSilentHandover** (`actions.py`)
- **Purpose**: Keeps the bot silent when a user sends messages during handover
- **Behavior**: Returns empty response, preventing bot from replying

#### 3. **Custom Channel** (`custom_channel.py`)
- **Purpose**: Manages message persistence and handover state
- **Features**:
  - Tracks handover state in-memory (`_handover_states`)
  - Skips bot message persistence when handover is active
  - Continues user message persistence during handover
  - New endpoints for handover status management

#### 4. **Domain Configuration** (`domain.yml`)
- **Slots**:
  - `handover_active` (bool): Flag indicating if handover is active
  - `handover_reason` (text): Reason for handover
  - `handover_timestamp` (text): When handover was initiated
  - `handover_api_failed` (bool): Whether the handover API failed
  - `handover_error` (text): Error message if handover failed

#### 5. **Conversation Rules** (`data/rules.yml`)
- **Rule 1**: Handover trigger → Show acknowledgment → Call handover action
- **Rule 2**: Greet user (normal flow)
- **Rule 3**: Remain silent when handover is active (prevents bot responses)

---

## Handover API Details

### Endpoint
```
POST http://192.168.100.150:8998/api/v2/channel/bot/session/request-handover
```

### Headers
```
Authorization: Opaque abcd
Content-Type: application/json
```

### Payload
```json
{
  "sessionId": "d80f47a9db254b57b526bc5f2313a3ac",
  "reason": "User requested to speak with human agent"
}
```

### Expected Response
- Status Code: 200, 201, or 202
- Success: API call is considered successful if any of these status codes are returned
- Failure: Any other status code or timeout is logged as a warning, but handover_active is still set

### Configuration via Environment Variables
```bash
export HANDOVER_API_URL=http://192.168.100.150:8998/api/v2/channel/bot/session/request-handover
export HANDOVER_API_TOKEN=Opaque abcd
```

---

## Message Flow During Handover

### Before Handover
```
User Message → Persist to Backend → Rasa Processing → Bot Response → Persist Bot Message → Return to UI
```

### During Handover
```
User Message → Persist to Backend → Rasa Processing (Silent) → Bot Response NOT Persisted → Return empty/silent response
```

### After Agent Takes Over
- Agent messages come via `/agent_message` endpoint
- Agent messages are persisted directly
- Bot is completely silent and does not generate any messages

---

## Message Persistence Logic

### User Messages (Always Persisted)
- User messages are persisted **before** Rasa processing
- This happens whether or not handover is active
- Ensures all user interactions are logged

### Bot Messages (Conditional)
- **Before Handover**: Persisted normally
- **During/After Handover**: NOT persisted
- **Check Location**: `custom_channel.py` in `/webhook` endpoint
- **Condition**: `if not _handover_states.get(session_id, False):`

### Example
```python
if not _handover_states.get(session_id, False):
    # Persist bot messages (normal flow)
    self._persist_with_retry(...)
else:
    # Skip persistence - handover is active
    logger.warning("Skipping bot message persistence for session_id=... because handover is active.")
```

---

## API Endpoints

### 1. Standard Chat Endpoint
```
POST /webhook
Content-Type: application/json

{
  "text": "User message",
  "sessionId": "session_id",
  "userId": "user_id",
  "conversationId": "conv_id"
}

Response:
{
  "sessionId": "session_id",
  "conversationId": "conv_id",
  "responses": [bot_messages...]
}
```

### 2. Handover Status Update
```
POST /handover_status
Content-Type: application/json

{
  "sessionId": "session_id",
  "handover_active": true
}

Response:
{
  "sessionId": "session_id",
  "handover_active": true,
  "status": "updated"
}
```

### 3. Get Handover Status
```
GET /handover_status/{session_id}

Response:
{
  "sessionId": "session_id",
  "handover_active": true/false
}
```

### 4. Agent Message Endpoint
```
POST /agent_message
Content-Type: application/json

{
  "sessionId": "session_id",
  "text": "Agent response",
  "agentId": "agent_123"
}

Response:
{
  "sessionId": "session_id",
  "responses": [agent_message...]
}
```

---

## Error Handling & Fallback

### Handover API Failures

1. **API Timeout (> 10 seconds)**
   - Logged as error
   - Handover still activated (graceful degradation)
   - User message: "We encountered an issue contacting our agents. However, your request has been logged."

2. **Connection Error**
   - Logged as error
   - Handover still activated
   - Same user message as timeout

3. **Non-2xx Status Code**
   - Logged as error with response details
   - `handover_api_failed` slot set to true
   - Handover still activated

4. **Unexpected Exception**
   - Logged with full traceback
   - `handover_error` slot contains error message
   - User message: "An error occurred during the handover process. A human agent will contact you shortly."

### Message Persistence Failures

- If user message persistence fails: Request returns 503 error
- If bot message persistence fails: Request returns 503 error with details
- Retry logic: 3 attempts with exponential backoff

---

## Logging

### Log Patterns

All logs follow the format: `[ClassName] Message content`

Examples:
```
[ActionTriggerAgentHandover] Calling handover API: http://... with sessionId=abc123, reason=...
[ActionTriggerAgentHandover] Handover API call successful. Status: 200, Response: {...}
[OrchestratorRestInput] Skipping bot message persistence for session_id=abc123 because handover is active.
[ActionSilentHandover] Called for session_id=abc123. Handover is active=True. Bot remains silent.
```

### Log Levels

- **INFO**: Normal operations, API calls, successful handovers
- **WARNING**: API failures, handover state changes
- **ERROR**: Exceptions, persistence failures, unexpected errors

### Enabling Verbose Logging

```bash
# Set Python logging level
export RASA_LOG_LEVEL=DEBUG
```

---

## Testing the Implementation

### Test Case 1: Basic Handover
```bash
# 1. Initialize session
curl -X POST http://localhost:5005/webhooks/orchestrator_rest/init \
  -H "Content-Type: application/json" \
  -d '{"userId": "test_user_1"}'

# 2. Send user message (should persist)
curl -X POST http://localhost:5005/webhooks/orchestrator_rest/webhook \
  -H "Content-Type: application/json" \
  -d '{"text": "talk to agent", "sessionId": "SESSION_ID", "userId": "test_user_1"}'

# 3. Check bot is silent and handover is active
# Expected: Bot does not reply, user message is persisted
```

### Test Case 2: Messages During Handover
```bash
# 1. Initiate handover (as above)
# 2. Send another message while handover is active
curl -X POST http://localhost:5005/webhooks/orchestrator_rest/webhook \
  -H "Content-Type: application/json" \
  -d '{"text": "hello?", "sessionId": "SESSION_ID", "userId": "test_user_1"}'

# Expected: User message persisted, bot does not reply
```

### Test Case 3: Agent Message
```bash
curl -X POST http://localhost:5005/webhooks/orchestrator_rest/agent_message \
  -H "Content-Type: application/json" \
  -d '{"text": "Hi, I am an agent", "sessionId": "SESSION_ID", "agentId": "agent_123"}'

# Expected: Agent message persisted and queued for UI
```

### Test Case 4: Check Handover Status
```bash
curl -X GET http://localhost:5005/webhooks/orchestrator_rest/handover_status/SESSION_ID
# Expected: {"sessionId": "SESSION_ID", "handover_active": true}
```

---

## Production Checklist

- [ ] Set `HANDOVER_API_URL` environment variable
- [ ] Set `HANDOVER_API_TOKEN` environment variable (or use default)
- [ ] Set `BACKEND_BASE_URL` environment variable for message persistence
- [ ] Set `BACKEND_TOKEN` environment variable for authentication
- [ ] Test handover API connectivity from production environment
- [ ] Configure logging to file or centralized log aggregation
- [ ] Set up monitoring for handover failures
- [ ] Test bot silence after handover
- [ ] Verify user messages are persisted during handover
- [ ] Verify bot messages are NOT persisted after handover

---

## Troubleshooting

### Handover API Not Called
- Check if `handover_to_agent` intent is recognized
- Verify `action_trigger_agent_handover` is defined in domain
- Check logs for `[ActionTriggerAgentHandover]` messages
- Verify `HANDOVER_API_URL` is correct

### Bot Still Responding After Handover
- Check if `handover_active` slot is set to true
- Verify rule "remain silent when handover is active" is in `rules.yml`
- Check that `action_silent_handover` is returning empty list

### Bot Messages Being Persisted During Handover
- Verify `_handover_states` is being updated correctly
- Check the condition: `if not _handover_states.get(session_id, False):`
- Look for warning log: "Skipping bot message persistence..."

### Handover API Timeouts
- Increase timeout in `_call_handover_api()` (currently 10 seconds)
- Check network connectivity to handover server
- Verify handover server is responding

---

## Future Enhancements

1. **Persistent Storage**: Replace in-memory `_handover_states` with database
2. **Session Recovery**: Handle bot restarts without losing handover state
3. **Handover Timeout**: Auto-close handover after X minutes
4. **Handover Rollback**: Allow resuming bot conversation if agent disconnects
5. **Analytics**: Track handover success rate and reasons
6. **Multi-agent Queue**: Route to specific agents based on skill/availability

---

## Code References

- **Actions**: [actions.py](actions/actions.py)
- **Custom Channel**: [custom_channel.py](actions/custom_channel.py)
- **Domain**: [domain.yml](domain.yml)
- **Rules**: [data/rules.yml](data/rules.yml)
- **Backend Client**: [backend_client.py](actions/backend_client.py)
