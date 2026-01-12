# Rasa Chatbot Server - API Reference

This document provides complete API reference for the Rasa Chatbot Server including all endpoints, request/response formats, and curl examples.

## Base URL

All endpoints are prefixed with:
```
http://localhost:5005/webhooks/enhanced_orchestrator
```

---

## 1. Session Management

### Initialize Session
Creates a new chat session for a user.

**Endpoint:** `POST /init`

**Request:**
```json
{
    "userId": "user_123",
    "userName": "John Doe",
    "metadata": {
        "contact": "john@example.com",
        "source": "web",
        "language": "en"
    }
}
```

**Response:**
```json
{
    "sessionId": "abc123-session-id",
    "responses": [
        {"text": "Hello! How can I help you today?"}
    ]
}
```

**Curl Example:**
```bash
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/init \
  -H "Content-Type: application/json" \
  -d '{
    "userId": "user_123",
    "userName": "John Doe",
    "metadata": {"contact": "john@example.com"}
  }'
```

---

### Send User Message
Send a message from the user to the chatbot.

**Endpoint:** `POST /message`

**Request:**
```json
{
    "sessionId": "abc123-session-id",
    "text": "I need help with my order"
}
```

**Response:**
```json
{
    "responses": [
        {"text": "Sure! I can help you with your order. Can you provide the order number?"}
    ],
    "handover": false
}
```

**Response with Handover:**
```json
{
    "responses": [
        {"text": "I'm connecting you to a human agent..."}
    ],
    "handover": true,
    "handover_reason": "User requested human agent"
}
```

**Curl Example:**
```bash
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/message \
  -H "Content-Type: application/json" \
  -d '{
    "sessionId": "abc123-session-id",
    "text": "I need help with my order"
  }'
```

---

### Health Check
Check server health and connection status.

**Endpoint:** `GET /health`

**Response:**
```json
{
    "status": "healthy",
    "sessions": 5,
    "backend": {
        "standalone_mode": false,
        "connected": true,
        "message": "Connected"
    }
}
```

**Curl Example:**
```bash
curl http://localhost:5005/webhooks/enhanced_orchestrator/health
```

---

## 2. Agent Messaging (Handover Mode)

### Send Agent Message to User
**This is the API used by human agents to send messages to users during handover.**

**Endpoint:** `POST /send-agent-msg`

**Request:**
```json
{
    "sessionId": "abc123-session-id",
    "text": "Hello! I'm Agent Smith, how can I assist you?",
    "agentName": "Agent Smith"
}
```

**Response:**
```json
{
    "status": "sent",
    "sessionId": "abc123-session-id",
    "agentName": "Agent Smith",
    "timestamp": "2024-01-15T10:30:00.000Z"
}
```

**Curl Example:**
```bash
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/send-agent-msg \
  -H "Content-Type: application/json" \
  -d '{
    "sessionId": "abc123-session-id",
    "text": "Hello! I am Agent Smith and I will be assisting you today.",
    "agentName": "Agent Smith"
  }'
```

---

## 3. Admin Endpoints

All admin endpoints are prefixed with:
```
http://localhost:5005/webhooks/enhanced_orchestrator/admin
```

### Get Statistics
**Endpoint:** `GET /admin/stats`

**Response:**
```json
{
    "total_sessions": 15,
    "ai_mode": 12,
    "active_handovers": 3,
    "total_rules": 5,
    "enabled_rules": 4
}
```

**Curl Example:**
```bash
curl http://localhost:5005/webhooks/enhanced_orchestrator/admin/stats
```

---

### Get Backend Status
**Endpoint:** `GET /admin/backend/status`

**Response:**
```json
{
    "connected": true,
    "standalone_mode": false,
    "message": "Connected to conversation server"
}
```

**Curl Example:**
```bash
curl http://localhost:5005/webhooks/enhanced_orchestrator/admin/backend/status
```

---

### Toggle Server Mode (Standalone/Connected)
**Endpoint:** `POST /admin/backend/toggle-mode`

**Response:**
```json
{
    "standalone_mode": true,
    "message": "Switched to standalone mode"
}
```

**Curl Example:**
```bash
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/admin/backend/toggle-mode
```

---

### Test Backend Connection
**Endpoint:** `POST /admin/backend/test-connection`

**Response:**
```json
{
    "connected": true,
    "message": "Successfully connected to conversation server"
}
```

**Curl Example:**
```bash
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/admin/backend/test-connection
```

---

## 4. Session Admin

### List All Sessions
**Endpoint:** `GET /admin/sessions`

**Query Parameters:**
- `status` (optional): Filter by status (`ai_mode`, `handover_pending`, `agent_mode`, `closed`)

**Response:**
```json
{
    "sessions": [
        {
            "session_id": "abc123",
            "user_id": "user_123",
            "status": "ai_mode",
            "handover_active": false,
            "message_count": 5,
            "created_at": "2024-01-15T10:00:00.000Z",
            "last_activity": "2024-01-15T10:15:00.000Z"
        }
    ]
}
```

**Curl Examples:**
```bash
# Get all sessions
curl http://localhost:5005/webhooks/enhanced_orchestrator/admin/sessions

# Filter by status
curl "http://localhost:5005/webhooks/enhanced_orchestrator/admin/sessions?status=handover_pending"
```

---

### Force Handover
**Endpoint:** `POST /admin/sessions/{session_id}/force-handover`

**Request:**
```json
{
    "reason": "Admin initiated handover"
}
```

**Response:**
```json
{
    "status": "handover_initiated",
    "session_id": "abc123"
}
```

**Curl Example:**
```bash
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/admin/sessions/abc123/force-handover \
  -H "Content-Type: application/json" \
  -d '{"reason": "Admin initiated handover"}'
```

---

### Force Release (End Handover)
**Endpoint:** `POST /admin/sessions/{session_id}/force-release`

**Response:**
```json
{
    "status": "released",
    "session_id": "abc123"
}
```

**Curl Example:**
```bash
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/admin/sessions/abc123/force-release
```

---

## 5. Rules Management

### Get All Rules
**Endpoint:** `GET /admin/rules`

**Response:**
```json
{
    "rules": [
        {
            "id": "rule_001",
            "name": "Talk to Human",
            "type": "intent",
            "intents": ["request_human", "transfer_agent"],
            "priority": 100,
            "enabled": true,
            "message": "Connecting you to a human agent..."
        }
    ]
}
```

**Curl Example:**
```bash
curl http://localhost:5005/webhooks/enhanced_orchestrator/admin/rules
```

---

### Create Rule
**Endpoint:** `POST /admin/rules`

**Request (Intent-based rule):**
```json
{
    "name": "Request Human Agent",
    "type": "intent",
    "intents": ["request_human", "transfer_agent"],
    "priority": 100,
    "enabled": true,
    "message": "Connecting you to a human agent..."
}
```

**Request (Keyword-based rule):**
```json
{
    "name": "Complaint Detection",
    "type": "keyword",
    "keywords": ["complaint", "frustrated", "angry", "terrible"],
    "priority": 80,
    "enabled": true,
    "message": "I understand you're frustrated. Let me connect you with a specialist."
}
```

**Request (Low Confidence rule):**
```json
{
    "name": "Low Confidence Fallback",
    "type": "confidence",
    "threshold": 0.3,
    "priority": 50,
    "enabled": true,
    "message": "I'm not quite sure I understood. Let me get someone who can help better."
}
```

**Response:**
```json
{
    "id": "rule_abc123",
    "message": "Rule created"
}
```

**Curl Examples:**
```bash
# Create intent-based rule
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/admin/rules \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Talk to Human",
    "type": "intent",
    "intents": ["request_human"],
    "priority": 100,
    "enabled": true,
    "message": "Connecting you to an agent..."
  }'

# Create keyword-based rule
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/admin/rules \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Complaint Detection",
    "type": "keyword",
    "keywords": ["complaint", "angry", "upset"],
    "priority": 80,
    "enabled": true
  }'
```

---

### Update Rule
**Endpoint:** `PUT /admin/rules/{rule_id}`

**Request:**
```json
{
    "name": "Updated Rule Name",
    "enabled": false,
    "priority": 90
}
```

**Response:**
```json
{
    "message": "Rule updated"
}
```

**Curl Example:**
```bash
curl -X PUT http://localhost:5005/webhooks/enhanced_orchestrator/admin/rules/rule_001 \
  -H "Content-Type: application/json" \
  -d '{"enabled": false, "priority": 90}'
```

---

### Delete Rule
**Endpoint:** `DELETE /admin/rules/{rule_id}`

**Response:**
```json
{
    "message": "Rule deleted"
}
```

**Curl Example:**
```bash
curl -X DELETE http://localhost:5005/webhooks/enhanced_orchestrator/admin/rules/rule_001
```

---

## 6. Configuration Management

### Get All Configuration
**Endpoint:** `GET /admin/config`

**Response:**
```json
{
    "bot": {
        "greetings": ["Hello!", "Hi there!"],
        "session": {"timeout_seconds": 1800}
    },
    "api": {
        "conversation_server": {
            "base_url": "http://192.168.1.5:8998/api/v2",
            "bot_id": "support-chatbot"
        }
    },
    "rules": {
        "rules": [...]
    }
}
```

**Curl Example:**
```bash
curl http://localhost:5005/webhooks/enhanced_orchestrator/admin/config
```

---

### Get API Configuration
**Endpoint:** `GET /admin/config/api`

**Curl Example:**
```bash
curl http://localhost:5005/webhooks/enhanced_orchestrator/admin/config/api
```

---

### Update API Configuration
**Endpoint:** `POST /admin/config/api`

**Request:**
```json
{
    "conversation_server": {
        "base_url": "http://192.168.1.5:8998/api/v2",
        "bot_id": "support-chatbot",
        "auth_token": "your-auth-token",
        "timeout_seconds": 15,
        "standalone_mode": false,
        "endpoints": {
            "session_init": "/chatbot/{bot_id}/session",
            "message_persist": "/chatbot/{bot_id}/message",
            "handover_notify": "/chatbot/{bot_id}/handover",
            "session_status": "/chatbot/{bot_id}/session/{session_id}/status"
        }
    }
}
```

**Response:**
```json
{
    "status": "updated",
    "config": {...}
}
```

**Curl Example:**
```bash
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/admin/config/api \
  -H "Content-Type: application/json" \
  -d '{
    "conversation_server": {
      "base_url": "http://192.168.1.5:8998/api/v2",
      "bot_id": "support-chatbot",
      "standalone_mode": false
    }
  }'
```

---

### Get Bot Configuration
**Endpoint:** `GET /admin/config/bot`

**Curl Example:**
```bash
curl http://localhost:5005/webhooks/enhanced_orchestrator/admin/config/bot
```

---

### Update Bot Configuration
**Endpoint:** `POST /admin/config/bot`

**Request:**
```json
{
    "greetings": [
        "Hello! How can I help you today?",
        "Hi there! What can I do for you?"
    ],
    "handover_message": "I'm connecting you to a human agent...",
    "bot_sender_name": "Assistant",
    "session": {
        "timeout_seconds": 1800,
        "handover_timeout_seconds": 300,
        "max_history": 100
    }
}
```

**Response:**
```json
{
    "status": "updated",
    "config": {...}
}
```

**Curl Example:**
```bash
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/admin/config/bot \
  -H "Content-Type: application/json" \
  -d '{
    "greetings": ["Welcome!", "Hello! How may I assist?"],
    "handover_message": "Please wait while I connect you to an agent..."
  }'
```

---

### Reload Configuration
Hot-reload configuration from files without restarting the server.

**Endpoint:** `POST /admin/config/reload`

**Response:**
```json
{
    "status": "reloaded"
}
```

**Curl Example:**
```bash
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/admin/config/reload
```

---

## 7. Conversation Server Integration

When NOT in standalone mode, the Rasa server communicates with the conversation server using these endpoints:

### Session Initialization (Rasa → Conversation Server)
```
POST http://192.168.1.5:8998/api/v2/chatbot/support-chatbot/session

Request:
{
    "userId": "user_123",
    "userName": "John Doe",
    "metadata": {"contact": "john@example.com"}
}

Response:
{
    "sessionId": "conversation-server-session-id"
}
```

### Message Persistence (Rasa → Conversation Server)
```
POST http://192.168.1.5:8998/api/v2/chatbot/support-chatbot/message

Request:
{
    "sessionId": "session_id",
    "senderType": "user",    // or "bot"
    "text": "Message text",
    "senderName": "John Doe",
    "userId": "user_123",
    "messageType": "TEXT"
}
```

### Handover Notification (Rasa → Conversation Server)
```
POST http://192.168.1.5:8998/api/v2/chatbot/support-chatbot/handover

Request:
{
    "sessionId": "session_id",
    "reason": "User requested human agent",
    "priority": 5,
    "summary": "Handover triggered by rule: Talk to Human",
    "customerName": "John Doe",
    "customerContact": "john@example.com"
}
```

### Session Status Check (Rasa → Conversation Server)
```
GET http://192.168.1.5:8998/api/v2/chatbot/support-chatbot/session/{session_id}/status
```

---

## Complete Test Flow with Curl

Here's a complete flow you can test:

```bash
# 1. Check server health
curl http://localhost:5005/webhooks/enhanced_orchestrator/health

# 2. Initialize a session
SESSION_RESPONSE=$(curl -s -X POST http://localhost:5005/webhooks/enhanced_orchestrator/init \
  -H "Content-Type: application/json" \
  -d '{"userId": "test_user", "userName": "Test User"}')
echo "Session Response: $SESSION_RESPONSE"
SESSION_ID=$(echo $SESSION_RESPONSE | jq -r '.sessionId')
echo "Session ID: $SESSION_ID"

# 3. Send a user message
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/message \
  -H "Content-Type: application/json" \
  -d "{\"sessionId\": \"$SESSION_ID\", \"text\": \"Hello, I need help\"}"

# 4. Send message that triggers handover (if rule exists)
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/message \
  -H "Content-Type: application/json" \
  -d "{\"sessionId\": \"$SESSION_ID\", \"text\": \"I want to talk to a human\"}"

# 5. Send agent message (during handover)
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/send-agent-msg \
  -H "Content-Type: application/json" \
  -d "{\"sessionId\": \"$SESSION_ID\", \"text\": \"Hello! I am Agent Smith, how can I help?\", \"agentName\": \"Agent Smith\"}"

# 6. Release session from handover
curl -X POST "http://localhost:5005/webhooks/enhanced_orchestrator/admin/sessions/$SESSION_ID/force-release"

# 7. Check sessions list
curl http://localhost:5005/webhooks/enhanced_orchestrator/admin/sessions
```

---

## Error Responses

All endpoints return errors in this format:

```json
{
    "error": "Error message describing what went wrong"
}
```

**Common HTTP Status Codes:**
- `200` - Success
- `400` - Bad Request (missing required fields)
- `404` - Not Found (session/rule not found)
- `500` - Internal Server Error

---

## Admin Dashboard

Access the admin dashboard at:
```
http://localhost:5005/webhooks/enhanced_orchestrator/admin/dashboard
```

Features:
- Real-time session monitoring
- Rule management (create, edit, delete)
- Configuration editing (API settings, Bot settings)
- Chat testing
- Server mode toggle (Standalone/Connected)
