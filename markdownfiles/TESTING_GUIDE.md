# Testing and Usage Guide for Agent Handover

## Quick Start

### 1. Start the Servers

**Terminal 1 - Start Action Server:**
```bash
cd d:\Rasa-demo-server\rasa-project
# Activate venv if not already active
.\venv\Scripts\Activate.ps1
rasa run actions
```

Expected output:
```
2025-12-19 18:21:14 INFO     rasa_sdk.endpoint  - Starting action endpoint server...
2025-12-19 18:21:14 INFO     rasa_sdk.endpoint  - Action endpoint is up and running on http://0.0.0.0:5055
```

**Terminal 2 - Start Rasa Server:**
```bash
cd d:\Rasa-demo-server\rasa-project
# Activate venv if not already active
.\venv\Scripts\Activate.ps1
rasa run --enable-api --cors "*"
```

Expected output:
```
2025-12-19 18:21:30 INFO     rasa.core.agent  - Loading model ...
2025-12-19 18:21:35 INFO     rasa.core.run  - Starting Rasa server on ...
```

### 2. Test Basic Handover Flow

#### Step 1: Initialize Session
```bash
curl -X POST http://localhost:5005/webhooks/orchestrator_rest/init \
  -H "Content-Type: application/json" \
  -d '{
    "userId": "user123"
  }'
```

Expected Response:
```json
{
  "sessionId": "unique_session_id_here",
  "conversationId": "conv_id_here",
  "responses": [
    {"recipient_id": "...", "text": "Hi how are you?"},
    {"recipient_id": "...", "text": "How may I assist you today ?"}
  ]
}
```

**Save the `sessionId` for the next steps.**

#### Step 2: Send Normal Message (Before Handover)
```bash
curl -X POST http://localhost:5005/webhooks/orchestrator_rest/webhook \
  -H "Content-Type: application/json" \
  -d '{
    "text": "I want to speak with an agent",
    "sessionId": "SAVE_SESSION_ID_HERE",
    "userId": "user123"
  }'
```

Expected Response:
```json
{
  "sessionId": "SAVE_SESSION_ID_HERE",
  "conversationId": "conv_id",
  "responses": [
    {
      "recipient_id": "SAVE_SESSION_ID_HERE",
      "text": "Connecting you to a live agent. Please hold..."
    }
  ]
}
```

#### Step 3: Check Handover Status
```bash
curl -X GET http://localhost:5005/webhooks/orchestrator_rest/handover_status/SAVE_SESSION_ID_HERE
```

Expected Response:
```json
{
  "sessionId": "SAVE_SESSION_ID_HERE",
  "handover_active": true
}
```

#### Step 4: Send Message During Handover (Bot Should Be Silent)
```bash
curl -X POST http://localhost:5005/webhooks/orchestrator_rest/webhook \
  -H "Content-Type: application/json" \
  -d '{
    "text": "Hello? Are you there?",
    "sessionId": "SAVE_SESSION_ID_HERE",
    "userId": "user123"
  }'
```

Expected Response:
```json
{
  "sessionId": "SAVE_SESSION_ID_HERE",
  "conversationId": "conv_id",
  "responses": []
}
```

**Notice: `responses` array is empty! Bot is silent.**

#### Step 5: Agent Sends Message
```bash
curl -X POST http://localhost:5005/webhooks/orchestrator_rest/agent_message \
  -H "Content-Type: application/json" \
  -d '{
    "text": "Hi! This is John from support. How can I help you?",
    "sessionId": "SAVE_SESSION_ID_HERE",
    "agentId": "agent_john_001"
  }'
```

Expected Response:
```json
{
  "sessionId": "SAVE_SESSION_ID_HERE",
  "responses": [
    {
      "recipient_id": "SAVE_SESSION_ID_HERE",
      "text": "Hi! This is John from support. How can I help you?",
      "source": "agent",
      "from": "agent_john_001"
    }
  ]
}
```

---

## Verify Message Persistence

All messages should be persisted to your backend API (`http://192.168.100.150:8998/api/v2/chat/message`).

### Expected Persistence Pattern:

1. **User Initial Message** ✅ Persisted
   - Content: "I want to speak with an agent"
   - Sender: "user123"

2. **Bot Acknowledgment** ✅ Persisted
   - Content: "Connecting you to a live agent. Please hold..."
   - Sender: "Bot"

3. **User Message During Handover** ✅ Persisted
   - Content: "Hello? Are you there?"
   - Sender: "user123"

4. **Bot Response During Handover** ❌ NOT Persisted
   - The bot does not generate a response (action_silent_handover returns empty)

5. **Agent Message** ✅ Persisted
   - Content: "Hi! This is John from support. How can I help you?"
   - Sender: "agent_john_001"

---

## Logging Output Expectations

### Normal Message Processing
```
[OrchestratorRestInput] /webhook called. Payload: {...}
[OrchestratorRestInput] Persisting user message: text=..., user_id=user123, session_id=...
[OrchestratorRestInput] Processing message through Rasa Core for session_id=...
[OrchestratorRestInput] Persisting bot message: Connecting you to a live agent...
```

### Handover Initiation
```
[ActionTriggerAgentHandover] Calling handover API: http://192.168.100.150:8998/... with sessionId=..., reason=...
[ActionTriggerAgentHandover] Handover API call successful. Status: 200, Response: {...}
[ActionTriggerAgentHandover] Setting handover_active=True and handover_timestamp
```

### Bot Silence During Handover
```
[ActionSilentHandover] Called for session_id=.... Handover is active=True. Bot remains silent.
[OrchestratorRestInput] Skipping bot message persistence for session_id=... because handover is active.
```

---

## Test Case Scenarios

### Scenario 1: Successful Handover
```bash
# Setup
echo "SessionId: $SESSION_ID"

# 1. Init
curl -X POST http://localhost:5005/webhooks/orchestrator_rest/init \
  -H "Content-Type: application/json" \
  -d '{"userId": "user1"}'

# 2. Request handover
curl -X POST http://localhost:5005/webhooks/orchestrator_rest/webhook \
  -H "Content-Type: application/json" \
  -d '{"text": "talk to agent", "sessionId": "'$SESSION_ID'", "userId": "user1"}'

# 3. Verify handover is active
curl -X GET http://localhost:5005/webhooks/orchestrator_rest/handover_status/$SESSION_ID

# 4. Bot should be silent on next message
curl -X POST http://localhost:5005/webhooks/orchestrator_rest/webhook \
  -H "Content-Type: application/json" \
  -d '{"text": "hello", "sessionId": "'$SESSION_ID'", "userId": "user1"}'

# Expected: responses = []
```

### Scenario 2: Handover API Failure
The bot will:
1. Log the API failure
2. Still activate handover (graceful degradation)
3. Send user message explaining the issue
4. Become silent for subsequent messages

Example log:
```
[ActionTriggerAgentHandover] Handover API call timed out for sessionId=...
[ActionTriggerAgentHandover] Still setting handover_active=True as fallback
```

### Scenario 3: Message Persistence
Verify that:
- User messages are ALWAYS persisted (before Rasa processing)
- Bot messages are persisted ONLY before handover
- Bot messages are NOT persisted after handover
- Agent messages are always persisted

---

## Advanced Testing

### Test with Custom Handover Reason
```python
# Modify the slot before triggering handover
# This requires a custom intent that sets the reason slot
```

### Test Handover Timeout Handling
```bash
# To test timeout, temporarily make the handover URL unreachable:
# 1. Stop the backend service
# 2. Trigger handover
# 3. Observe timeout in logs
# 4. Verify bot still becomes silent (graceful degradation)
```

### Test with Multiple Concurrent Sessions
```bash
# Create multiple sessions and trigger handover in each
# Verify that handover state is maintained per session
# Verify bot is silent in handover session but responds in other sessions
```

---

## Troubleshooting Checklist

| Issue | Check | Solution |
|-------|-------|----------|
| Handover API not called | Check logs for `[ActionTriggerAgentHandover]` | Verify intent `handover_to_agent` is recognized |
| Bot still replies after handover | Check `handover_active` slot value | Verify rule "remain silent during handover" exists |
| Bot messages persisted after handover | Check `_handover_states` dictionary | Verify `custom_channel.py` condition logic |
| Handover API timeout | Check network connectivity | Increase timeout in `_call_handover_api()` |
| Incorrect persistence | Check backend API logs | Verify `BACKEND_BASE_URL` and `BACKEND_TOKEN` |
| Session initialization fails | Check userId provided | Ensure userId is passed in init payload |

---

## Performance Considerations

### Message Persistence Overhead
- **User messages**: ~50-100ms (persisted before Rasa processing)
- **Bot messages**: ~50-100ms (persisted after generation)
- **Handover API**: ~1-5s (network dependent)

### Scaling Recommendations

1. **In-Memory Handover State**
   - Current: In-memory dictionary
   - Limitation: Lost on server restart
   - Solution: Use Redis or database for persistent state

2. **Message Persistence**
   - Current: Synchronous calls to backend
   - Issue: Can block if backend is slow
   - Solution: Use message queue (RabbitMQ, Kafka)

3. **Session Management**
   - Consider implementing session timeouts
   - Auto-close handover after X minutes of inactivity

---

## Integration with UI

### UI should:
1. Call `/init` endpoint on startup
2. Display greeting messages
3. Send user messages to `/webhook` endpoint
4. Check handover status periodically with `/handover_status` endpoint
5. When `handover_active=true`:
   - Show "Connected to agent" indicator
   - Disable bot suggestions
   - Allow agent message polling via `/poll` endpoint
6. Agent sends messages via `/agent_message` endpoint (backend handles this)

### Example UI Flow:
```javascript
// 1. Initialize
const initResp = await fetch('/webhooks/orchestrator_rest/init', {
  method: 'POST',
  body: JSON.stringify({userId: 'user123'})
});
const {sessionId} = await initResp.json();

// 2. Send message
const msgResp = await fetch('/webhooks/orchestrator_rest/webhook', {
  method: 'POST',
  body: JSON.stringify({
    text: userInput,
    sessionId,
    userId: 'user123'
  })
});
const {responses} = await msgResp.json();

// 3. Check handover status
const statusResp = await fetch(`/webhooks/orchestrator_rest/handover_status/${sessionId}`);
const {handover_active} = await statusResp.json();

if (handover_active) {
  // Poll for agent messages
  const pollResp = await fetch(`/webhooks/orchestrator_rest/poll/${sessionId}`);
  const {responses: agentMessages} = await pollResp.json();
}
```

---

## Production Deployment Checklist

- [ ] Set environment variables:
  - `BACKEND_BASE_URL`
  - `BACKEND_TOKEN`
  - `HANDOVER_API_URL`
  - `HANDOVER_API_TOKEN`
  
- [ ] Test handover in staging environment
- [ ] Monitor logs for handover API failures
- [ ] Set up alerts for high handover failure rate
- [ ] Document handover workflow in runbook
- [ ] Train support team on new handover system
- [ ] Plan database migration for persistent handover state
- [ ] Implement UI changes for handover status display
- [ ] Load test with expected concurrent sessions
- [ ] Plan rollback procedure if issues arise

---

## Support & Questions

For issues with this implementation, check:
1. [HANDOVER_IMPLEMENTATION.md](HANDOVER_IMPLEMENTATION.md) - Architecture details
2. [actions.py](actions/actions.py) - Action code
3. [custom_channel.py](actions/custom_channel.py) - Channel implementation
4. Logs with prefix `[ActionTriggerAgentHandover]` or `[OrchestratorRestInput]`
