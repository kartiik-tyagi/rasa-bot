# Rasa Backend-Orchestration Implementation Plan

## 1. Purpose of This Document

This document defines **all required changes and additions** to the existing Rasa setup so that it correctly:

* Acts as an **orchestrator** between UI and backend
* Owns **zero persistence**
* Uses backend-generated `conversationId` as the source of truth
* Persists **every user and bot message** via backend APIs

This plan assumes:

* Your existing Rasa project structure remains mostly intact
* NLU, stories, rules, and responses already exist
* We are **augmenting**, not redesigning, the Rasa project

---

## 2. Reconfirmed Architectural Role of Rasa

Rasa is responsible for:

* Receiving messages from the UI
* Creating conversations via backend
* Mapping backend `conversationId` to Rasa sessions
* Running NLU + dialogue
* Persisting all messages (user + bot) to backend
* Returning bot responses to the UI

Rasa must **never**:

* Be the system of record
* Store conversations long-term
* Expose backend APIs to the UI
* Generate conversation IDs

---

## 3. High-Level Change Summary

To support the desired architecture, the Rasa setup must be extended in **four areas**:

1. **Inbound API layer** (UI → Rasa)
2. **Backend integration layer** (Rasa → Backend)
3. **Conversation ID & session strategy**
4. **Message interception & persistence hooks**

Each is detailed below.

---

## 4. Inbound API Layer (UI → Rasa)

### 4.1 Required Logical Endpoints

Rasa must expose **two logical entry points** for the UI:

1. **Conversation Initialization**
2. **Send Message (Conversation Turn)**

These may be implemented using:

* Custom HTTP endpoints
* Or existing Rasa channels, wrapped with orchestration logic

UI must never interact with Rasa internals directly.

---

### 4.2 Conversation Initialization Flow

**Goal**: Create a backend conversation and bind it to a Rasa session.

Flow:

1. UI requests a new conversation
2. Rasa calls backend `/chat/getId`
3. Backend returns `conversationId`
4. Rasa initializes a new session using this ID
5. Rasa returns `conversationId` to UI

Rules:

* Backend `conversationId` becomes the **Rasa sender/session ID**
* Rasa does not create its own conversation identifiers

---

## 5. Conversation ID Strategy (Critical)

### 5.1 Source of Truth

* Backend-generated `conversationId` is the **only valid conversation identifier**
* Rasa must treat it as opaque

### 5.2 Internal Usage in Rasa

Recommended strategy:

* Use backend `conversationId` directly as Rasa `sender_id`

Benefits:

* No mapping tables required
* Restart-safe
* Easier debugging

Rasa trackers must never outlive backend conversations.

---

## 6. Backend Integration Layer (Rasa → Backend)

### 6.1 Backend API Responsibilities

Rasa must call backend APIs for:

1. Conversation creation
2. User message persistence
3. Bot message persistence

Rasa must treat backend responses as authoritative.

---

### 6.2 Message Persistence Contract

For **every conversational turn**:

* User message is persisted **before** NLU execution
* Bot message is persisted **after** generation, before turn completion

Persistence failures must abort the turn.

---

## 7. User Message Handling Plan

### 7.1 Turn Execution Order (Non-Negotiable)

1. Receive user message from UI
2. Call backend `/chat/message` with:

   * sender = userId
   * content = user message
3. Wait for backend ACK
4. Run NLU + dialogue
5. Decide next action

If step 2 or 3 fails → stop immediately.

---

## 8. Bot Message Handling Plan

### 8.1 Global Interception Requirement

All bot messages must pass through a **single interception layer** that:

* Captures final bot output
* Persists it to backend
* Ensures immutability of content

No story, rule, or action should bypass this layer.

---

### 8.2 Bot Response Flow

1. Rasa generates bot message(s)
2. Message(s) are sent to UI
3. The **same message(s)** are persisted to backend

Rules:

* No regeneration
* No post-send modification

---

## 9. Statelessness & Tracker Strategy

### 9.1 Tracker Usage

* Trackers are runtime-only
* No long-term reliance on Rasa tracker store
* Backend is the system of record

### 9.2 Restart Behavior

On Rasa restart:

* Active conversations may resume
* Backend data remains intact
* UI can re-initiate sessions

Rasa must not attempt to recover state from itself.

---

## 10. Error Handling Strategy

### 10.1 Backend Unavailable

* Abort turn immediately
* Return error to UI
* Do not generate bot response

### 10.2 Partial Failures

* No partial message persistence allowed
* Either both user + bot messages are stored, or none

---

## 11. Security & Exposure Rules

* Backend URLs and tokens live only in Rasa
* UI never sees backend details
* Rasa acts as a security boundary

---

## 12. Required Changes to Existing Rasa Project (Conceptual)

Without altering your existing NLU or dialogue logic, you will need to:

* Add a backend communication layer
* Add conversation initialization handling
* Add message persistence hooks
* Add error propagation to UI

No changes required to:

* NLU training data
* Stories
* Rules
* Domain responses (content-wise)

---

## 13. Common Pitfalls to Avoid

* Using Rasa tracker store as a database
* Persisting messages after responding to UI
* Allowing UI to supply conversation history
* Generating conversation IDs inside Rasa

---

## 14. Final Mental Model

* UI = presentation
* Rasa = orchestrator
* Backend = system of record

Each component must stay within its boundary.

---

**End of Rasa Implementation Plan**
\

---

## Implementation Addendum: Concrete Components & Placement

### Components to Add

- **Backend client**: `actions/backend_client.py`
   - Methods: `create_conversation()`, `persist_user_message()`, `persist_bot_messages()`
   - Reads `BACKEND_BASE_URL` and optional `BACKEND_TOKEN` from env; no secrets in repo.

- **Custom input channel**: `actions/custom_channel.py` (`OrchestratorRestInput`)
   - Exposes `/init` and `/webhook` endpoints.
   - Uses backend `conversationId` as `sender_id`.
   - Persists user message BEFORE calling Rasa NLU/dialogue.
   - Wraps output channel with a collector to ensure bot messages are persisted AFTER send.

- **Global bot-message interceptor**: `actions/response_interceptor.py`
   - `PersistingOutputCollector` records the exact messages sent and flushes them to backend.

### Where Changes Belong in Rasa

- **Inbound API layer**: register input channel in `[credentials.yml](credentials.yml)` as `orchestrator_rest`.
- **Backend integration**: code lives under `[actions/](actions/)`; action server deploys with env vars.
- **Conversation ID strategy**: `sender_id == conversationId` enforced inside custom channel.
- **Message persistence hooks**: user (pre-NLU) in `/webhook` before `on_new_message`; bot (post-send) via `flush_and_persist()`.

### Exact Message Flow Ordering

1. UI calls `/init` (optional): channel calls backend `/chat/getId`, returns `conversationId`.
2. UI calls `/webhook` with `text` and optional `conversationId`:
    - If missing, channel calls `/chat/getId` and sets it.
    - Channel calls `/chat/message` to persist the user message (abort on failure).
    - Channel constructs `UserMessage(sender_id=conversationId)` and invokes `on_new_message`.
    - Bot generates responses; output is sent to UI via wrapped output channel and recorded.
    - Channel calls `/chat/bot` to persist recorded bot messages (abort and return error on failure).
    - Channel returns `{ conversationId, responses }` to UI.

### Missing Hooks or Risks

- **Bypass risk**: Any direct use of default `rest` channel will not enforce pre/post persistence. Mitigation: standardize on `orchestrator_rest` only.
- **Custom actions**: Ensure any `FollowupAction` or `ReminderScheduled` still flows through the output collector; with this channel, dispatcher calls resolve through the output channel wrapper.
- **Attachments/non-text**: Extend `PersistingOutputCollector` for all message types used (images, buttons, custom payloads).
- **Partial failures**: If backend persistence fails after bot generation, return error and avoid acknowledging the turn as successful.
- **Tracker store**: Keep default in-memory or minimal store; do not rely on it for recovery.

### Maintainability Notes

- Keep backend client thin and typed; isolate retries and timeouts there.
- Normalize bot messages once in the collector so persistence schema stays stable.
- Avoid domain content changes; all orchestration is at the channel boundary.
- Environment-only configuration for backend URL/token; no leakage to UI.

### Ensuring No Message Bypasses Persistence

- Only expose and use `orchestrator_rest` in `[credentials.yml](credentials.yml)`.
- Block or remove `rest` channel usage in production deployments.
- All bot outputs pass through `PersistingOutputCollector`, which is the single interception point.
