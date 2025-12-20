# Agent Handover Fix Plan (Rasa)

## Goal

Ensure that **once a conversation is handed over to a human agent**, the bot **never responds again** for that conversation, while still:

* Persisting user messages
* Forwarding user messages to the agent
* Relaying agent messages to the user

This plan fixes the current issue where the **bot continues to talk even after handover**.

---

## Root Cause (Why Bot Is Still Talking)

* Setting a slot like `handover_active = true` **does not stop Rasa dialogue execution**
* Rasa policies continue predicting actions unless explicitly blocked
* Current implementation only *marks* handover, but does not *enforce* it

**Key Insight**:

> Slots are passive state. Policies control behavior.

---

## Correct Design Principle

* Handover is a **conversation-level mode**, not a story decision
* Backend is the **source of truth** for conversation mode (`BOT` / `AGENT`)
* Rasa must **check this mode on every user turn** and abort bot execution when in `AGENT` mode

---

## High-Level Fix Strategy

1. Introduce a **global handover gate** in Rasa
2. Ensure **no dialogue, rules, or actions execute** during agent mode
3. Make bot silence **impossible to bypass**
4. Remove reliance on in-memory flags for correctness

---

## Step 1: Define Conversation Mode Authority

* Conversation mode lives in **backend**
* Values:

  * `BOT`
  * `AGENT`

Rasa **must not** rely on:

* In-memory dicts
* Local variables
* Slots alone

Slots may be used as a cache, but backend remains authoritative.

---

## Step 2: Enforce Global Bot Suppression (RECOMMENDED)

### Implement a Custom Rasa Policy

Create a new policy whose **sole responsibility** is to block bot responses during agent mode.

**Policy behavior:**

* On every user turn:

  * Check conversation mode (via backend call or cached slot)
  * If mode == `AGENT`:

    * Predict **no action** (or a silent action)
    * Prevent all other policies from running

This ensures:

* No stories fire
* No rules trigger
* No responses are sent

This is the safest and most production-grade solution.

---

## Step 3: Alternative (Fallback) — Silent Action Rule

If a custom policy is not implemented yet:

1. Add a global rule:

   * Condition: `handover_active == true`
   * Action: `action_silent_handover`

2. Implement `action_silent_handover`:

   * Returns no events
   * Sends no messages

⚠️ This works but is weaker:

* Can be bypassed by future rules
* Depends on rule ordering

---

## Step 4: Correct User Message Handling During Agent Mode

When user sends a message and conversation mode is `AGENT`:

Rasa must:

1. Persist user message to backend (existing behavior)
2. Forward message to agent system
3. **Stop processing**
4. Not respond to user

NLU and dialogue must be skipped entirely.

---

## Step 5: Agent Message Injection (Already Implemented, Validate)

Agent messages:

* Are persisted by backend first
* Are injected into Rasa via a dedicated endpoint
* Must bypass NLU and dialogue
* Must be relayed directly to UI

Ensure:

* No slots are modified by agent messages
* No policies are triggered

---

## Step 6: Remove Fragile State

Eliminate or de-prioritize:

* `_handover_sessions` in-memory dicts

Why:

* Breaks on restart
* Breaks in multi-worker setups
* Causes inconsistent behavior

Backend conversation mode must be the source of truth.

---

## Step 7: Verification Checklist

Use this checklist to confirm the fix:

* Trigger "talk to agent"
* Bot sends final acknowledgement
* Agent sends message → user sees agent message
* User replies
* ✅ Bot does NOT respond
* ✅ User message reaches agent
* Restart Rasa
* ✅ Conversation remains in agent mode

If all checks pass, the fix is correct.

---

## Non-Negotiable Rules (For Future Changes)

* Bot must never speak during agent mode
* Handover logic must be centralized
* No story or action should contain handover logic
* Backend owns conversation state

---

## Expected Outcome

After applying this plan:

* Bot silence during agent handover is guaranteed
* No accidental bot responses
* Architecture remains scalable and correct
* Future developers cannot bypass handover unintentionally

---


