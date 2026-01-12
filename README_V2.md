# Rasa Chatbot Server - Enhanced Implementation

## Overview

This is a production-ready Rasa chatbot server with:
- **Dynamic session management** with local state persistence
- **Configurable handover rules** - admin can modify without code changes
- **Full API configurability** - all endpoints and settings in config files
- **Conversation Server integration** - message persistence handled externally
- **Admin API** - manage rules, sessions, and view stats

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                        Rasa Chatbot Server                          │
│  ┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐ │
│  │  ConfigLoader   │◄──►│   StateManager  │◄──►│  RulesEngine    │ │
│  │  (YAML/JSON)    │    │  (In-Memory +   │    │  (Dynamic       │ │
│  │                 │    │   JSON Backup)  │    │   Evaluation)   │ │
│  └────────┬────────┘    └────────┬────────┘    └────────┬────────┘ │
│           │                      │                      │          │
│  ┌────────▼──────────────────────▼──────────────────────▼────────┐ │
│  │                    EnhancedOrchestratorChannel                │ │
│  │  /init  /webhook  /poll  /agent-msg  /agent-release  /admin   │ │
│  └─────────────────────────────────────────────────────────────┬─┘ │
│                                                                 │   │
│  ┌─────────────────────────────────────────────────────────────┐│   │
│  │                       BackendClient                         ││   │
│  │  (Conversation Server API - configurable endpoints)         ││   │
│  └─────────────────────────────────────────────────────────────┘│   │
└──────────────────────────────────────────────────────────────────┘
                                  │
                                  ▼
                    ┌──────────────────────────┐
                    │   Conversation Server    │
                    │   (External - handles    │
                    │    message persistence)  │
                    └──────────────────────────┘
```

---

## Directory Structure

```
rasa-project/
├── actions/
│   ├── core/                   # Core modules
│   │   ├── __init__.py
│   │   ├── config_loader.py    # Dynamic config management
│   │   ├── state_manager.py    # Session state with persistence
│   │   └── rules_engine.py     # Handover rule evaluation
│   │
│   ├── api/                    # Admin API
│   │   ├── __init__.py
│   │   └── admin_routes.py     # REST API for admin
│   │
│   ├── actions.py              # Rasa custom actions
│   ├── backend_client_v2.py    # Conversation server client
│   └── custom_channel_v2.py    # Main channel (entry point)
│
├── config/                     # Configuration files
│   ├── bot_config.yaml         # Bot settings & messages
│   ├── api_config.yaml         # API endpoints
│   └── handover_rules.json     # Handover rules
│
├── data/
│   └── state/                  # Runtime state (auto-created)
│       └── sessions.json       # Session backup
│
├── scripts/
│   ├── start_dev.ps1           # Windows dev startup
│   └── start_prod.sh           # Linux/Docker production
│
└── logs/                       # Log files (auto-created)
```

---

## Configuration Files

### 1. `config/api_config.yaml` - API Endpoints

All external API endpoints are configurable here:

```yaml
api:
  conversation_server:
    base_url: "${CONVERSATION_SERVER_URL:http://localhost:8998/api/v2}"
    token: "${CONVERSATION_SERVER_TOKEN:your-token}"
    timeout_seconds: 30
    
    endpoints:
      create_session: "/sessions"
      persist_message: "/messages/persist"
      handover_notify: "/sessions/{session_id}/handover"
```

### 2. `config/bot_config.yaml` - Bot Settings

```yaml
bot:
  name: "Assistant"
  
  greetings:
    - "Hello! How can I help you today?"
    - "Hi there! What can I do for you?"
    
  handover_messages:
    connecting: "Connecting you to a support agent..."
    agent_joined: "Agent {agent_name} has joined the chat."
```

### 3. `config/handover_rules.json` - Handover Rules

Admins can modify this file (or use Admin API):

```json
{
  "rules": [
    {
      "id": "frustrated_keywords",
      "name": "Frustrated Keywords",
      "type": "keyword",
      "enabled": true,
      "priority": 90,
      "keywords": ["frustrated", "angry", "terrible"],
      "message": "I understand you're frustrated. Let me connect you with a specialist."
    }
  ]
}
```

---

## API Endpoints

### Session Management

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/init` | POST | Initialize new session |
| `/webhook` | POST | Handle user messages |
| `/poll/<session_id>` | GET | Poll for agent messages |

### Handover

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/agent-msg` | POST | Receive agent message |
| `/agent-release` | POST | Agent releases session |
| `/handover-status/<id>` | GET | Get handover status |
| `/handover-status` | POST | Update handover status |

### Admin API

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/admin/rules` | GET | List all rules |
| `/admin/rules` | POST | Create new rule |
| `/admin/rules/<id>` | PUT | Update rule |
| `/admin/rules/<id>` | DELETE | Delete rule |
| `/admin/sessions` | GET | List sessions |
| `/admin/sessions/<id>/force-handover` | POST | Force handover |
| `/admin/sessions/<id>/force-release` | POST | Force release |
| `/admin/config` | GET | Get config |
| `/admin/config/reload` | POST | Hot-reload config |
| `/admin/stats` | GET | System stats |
| `/health` | GET | Health check |

---

## Handover Flow

### 1. Normal AI Mode
```
User → /webhook → Persist message → Rasa processes → Bot response → Persist response → Return
```

### 2. Handover Triggered (by rule or intent)
```
User message triggers rule → 
  Bot sends "Connecting you..." →
  Notify Conversation Server →
  Session marked AGENT_MODE →
  Bot goes silent
```

### 3. Agent Mode
```
User → /webhook → Persist message → Bot silent (no response)
Agent → /agent-msg → Queue in StateManager → (No persist - Conv Server did it)
User polls /poll/<id> → Returns queued messages
```

### 4. Agent Release
```
Agent releases → /agent-release → 
  Clear handover flag → 
  Bot resumes AI_MODE →
  Send "Agent left" message
```

---

## Rule Types

| Type | Description | Config |
|------|-------------|--------|
| `intent` | Match Rasa intent | `intents: ["transfer_agent"]` |
| `keyword` | Match keywords in text | `keywords: ["human", "agent"]` |
| `confidence` | Low confidence threshold | `threshold: 0.3` |
| `fallback_count` | Consecutive fallbacks | `threshold: 3` |
| `message_count` | Long conversation | `threshold: 10` |
| `business_hours` | Outside hours | `start: "09:00", end: "17:00"` |

---

## Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `CONVERSATION_SERVER_URL` | Backend API URL | `http://localhost:8998/api/v2` |
| `CONVERSATION_SERVER_TOKEN` | API auth token | (none) |
| `RASA_API_URL` | Rasa server URL | `http://localhost:5005` |
| `RASA_ENV` | Environment | `development` |
| `LOG_LEVEL` | Logging level | `INFO` |

---

## Quick Start

### Development (Windows)
```powershell
# Train model first
rasa train

# Start servers
.\scripts\start_dev.ps1 -Debug
```

### Production (Linux/Docker)
```bash
# Set environment
export CONVERSATION_SERVER_URL="https://your-server.com/api/v2"
export CONVERSATION_SERVER_TOKEN="your-secure-token"

# Start
./scripts/start_prod.sh
```

### Docker
```dockerfile
FROM rasa/rasa:3.6.0

COPY . /app
WORKDIR /app

# Set environment
ENV RASA_ENV=production
ENV LOG_LEVEL=INFO

# Install dependencies
RUN pip install -r requirements.txt

# Start
CMD ["./scripts/start_prod.sh"]
```

---

## Admin Guide

### Managing Handover Rules

#### Via Admin API
```bash
# List rules
curl http://localhost:5005/webhooks/enhanced_orchestrator/admin/rules

# Add rule
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/admin/rules \
  -H "Content-Type: application/json" \
  -d '{
    "name": "VIP Support",
    "type": "keyword",
    "keywords": ["premium", "vip", "urgent"],
    "priority": 100,
    "message": "Connecting you to VIP support..."
  }'

# Update rule
curl -X PUT http://localhost:5005/webhooks/enhanced_orchestrator/admin/rules/rule_id \
  -H "Content-Type: application/json" \
  -d '{"enabled": false}'

# Delete rule
curl -X DELETE http://localhost:5005/webhooks/enhanced_orchestrator/admin/rules/rule_id
```

#### Via Config File
Edit `config/handover_rules.json` directly, then reload:
```bash
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/admin/config/reload
```

### Monitoring

```bash
# Health check
curl http://localhost:5005/webhooks/enhanced_orchestrator/health

# System stats
curl http://localhost:5005/webhooks/enhanced_orchestrator/admin/stats

# List sessions
curl http://localhost:5005/webhooks/enhanced_orchestrator/admin/sessions
```

---

## Testing

### Test Session Init
```bash
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/init \
  -H "Content-Type: application/json" \
  -d '{"userId": "test_user_123"}'
```

### Test Message
```bash
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/webhook \
  -H "Content-Type: application/json" \
  -d '{"sessionId": "SESSION_ID", "text": "Hello"}'
```

### Test Handover Trigger
```bash
# This should trigger handover rule
curl -X POST http://localhost:5005/webhooks/enhanced_orchestrator/webhook \
  -H "Content-Type: application/json" \
  -d '{"sessionId": "SESSION_ID", "text": "I want to talk to a human"}'
```

---

## Troubleshooting

### Common Issues

1. **Session not found** - Session may have expired from memory. Check `data/state/sessions.json` for backup.

2. **Backend connection failed** - Check `CONVERSATION_SERVER_URL` and network connectivity.

3. **Rules not triggering** - Verify rule is enabled and priority is correct. Check `/admin/rules`.

4. **Bot responding during handover** - Ensure `handover_active` flag is set. Check `/handover-status/<id>`.

### Debug Mode
```powershell
.\scripts\start_dev.ps1 -Debug
```
This enables verbose logging for troubleshooting.

---

## Migration from v1

If upgrading from the original implementation:

1. Keep original `custom_channel.py` as backup
2. Update `credentials.yml` to use `custom_channel_v2`
3. Create `config/` directory with config files
4. Test thoroughly before production deployment

The v2 implementation is backward compatible with existing Rasa actions.

---

## Support

For issues or questions, check:
- `markdownfiles/HANDOVER_DEBUG_GUIDE.md`
- `markdownfiles/QUICK_REFERENCE.md`
