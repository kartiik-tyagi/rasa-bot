/**
 * Rasa Chatbot UI - Application Logic
 * 
 * This file contains the core UI logic for managing sessions,
 * rendering messages, and communicating with Rasa.
 * 
 * Architecture:
 * - UIState: manages all UI state (sessions, active session, connection status)
 * - RasaClient: handles communication with Rasa server
 * - SessionManager: manages session lifecycle
 * - MessageRenderer: renders messages to the DOM
 * - EventHandlers: wires up user interactions
 */

// ============================================================
// APPLICATION STATE
// ============================================================

/**
 * Global UI state object
 * Holds temporary, in-memory state only (no persistence)
 */
const UIState = {
  // Configuration loaded from config.js
  config: null,

  // List of active sessions
  // Each session: { id, conversationId, messages: [], isActive }
  sessions: [],

  // ID of currently active session
  activeSessionId: null,

  // Connection status to Rasa
  isConnected: false,

  // Whether a message send is in progress
  isSending: false,

  // Polling timer reference
  pollTimer: null
};

// ============================================================
// RASA CLIENT
// ============================================================

/**
 * Handles all communication with Rasa server
 */
const RasaClient = {
  /**
   * Makes a fetch request to Rasa with timeout
   */
  async request(method, endpoint, body = null) {
    const url = UIState.config.RASA_BASE_URL + endpoint;
    
    const options = {
      method: method,
      headers: {
        'Content-Type': 'application/json'
      }
    };

    if (body) {
      options.body = JSON.stringify(body);
    }

    // Create timeout promise
    const timeoutPromise = new Promise((_, reject) =>
      setTimeout(() => reject(new Error('Request timeout')), UIState.config.REQUEST_TIMEOUT)
    );

    try {
      const fetchPromise = fetch(url, options);
      const response = await Promise.race([fetchPromise, timeoutPromise]);
      
      if (!response.ok) {
        throw new Error(`Rasa error: ${response.status}`);
      }

      return await response.json();
    } catch (error) {
      throw new Error(`Failed to reach Rasa: ${error.message}`);
    }
  },

  /**
   * Send a user message to Rasa
   * Returns: { success, error?, response? }
   */
  async sendMessage(conversationId, messageText) {
    try {
      const activeSession = SessionManager.getActiveSession();
      const response = await this.request('POST', '/webhooks/orchestrator_rest/webhook', {
        sessionId: activeSession?.id,
        userId: activeSession?.userId || 'user',
        text: messageText
      });

      const normalized = Array.isArray(response?.responses) ? response.responses : [];
      console.debug('[RasaClient.sendMessage] responses:', normalized);
      return {
        success: true,
        response: normalized
      };
    } catch (error) {
      return {
        success: false,
        error: error.message
      };
    }
  },

  /**
   * Initialize session via orchestrator channel
   */
  async initSession(userId) {
    try {
      const response = await this.request('POST', '/webhooks/orchestrator_rest/init', {
        userId: userId
      });
      return { success: true, response };
    } catch (error) {
      return { success: false, error: error.message };
    }
  },

  /**
   * Poll for new agent messages
   * Returns: { success, error?, response? }
   */
  async pollMessages(sessionId) {
    try {
      const response = await this.request('GET', `/webhooks/orchestrator_rest/poll/${sessionId}`);
      return {
        success: true,
        response: Array.isArray(response?.responses) ? response.responses : []
      };
    } catch (error) {
      return {
        success: false,
        error: error.message
      };
    }
  },

  /**
   * Check Rasa server connectivity
   * Returns: { success, error? }
   */
  async checkConnection() {
    try {
      // Try to get Rasa version/health info
      // This is a lightweight way to verify Rasa is running
      const response = await this.request('GET', '/version');
      return { success: true };
    } catch (error) {
      return {
        success: false,
        error: error.message
      };
    }
  }
};

// ============================================================
// SESSION MANAGEMENT
// ============================================================

/**
 * Manages session lifecycle
 */
const SessionManager = {
  /**
   * Create a new chat session
   * Returns the new session ID, or null on error
   */
  async createNewSession(userId) {
    const init = await RasaClient.initSession(userId);
    if (!init.success) {
      UIHandler.showError('Failed to initialize session: ' + init.error);
      return null;
    }
    const { sessionId, conversationId, responses } = init.response;
    const newSession = {
      id: sessionId,
      conversationId: conversationId || sessionId,
      userId: userId,
      messages: [],
      isActive: true,
      createdAt: new Date()
    };
    // Preload any bot greetings returned by init
    (responses || []).forEach(botMsg => {
      newSession.messages.push({
        sender: 'bot',
        text: botMsg.text || '',
        timestamp: new Date().toISOString()
      });
    });
    UIState.sessions.push(newSession);
    return sessionId;
  },

  /**
   * Switch to a different session
   */
  switchSession(sessionId) {
    // Deactivate current session
    const currentSession = UIState.sessions.find(s => s.isActive);
    if (currentSession) {
      currentSession.isActive = false;
    }

    // Activate new session
    const targetSession = UIState.sessions.find(s => s.id === sessionId);
    if (targetSession) {
      targetSession.isActive = true;
      UIState.activeSessionId = sessionId;
      return true;
    }

    return false;
  },

  /**
   * Close a session (discard local state)
   */
  closeSession(sessionId) {
    const index = UIState.sessions.findIndex(s => s.id === sessionId);
    if (index >= 0) {
      UIState.sessions.splice(index, 1);

      // If closed session was active, activate another
      if (UIState.activeSessionId === sessionId) {
        if (UIState.sessions.length > 0) {
          this.switchSession(UIState.sessions[0].id);
        } else {
          UIState.activeSessionId = null;
        }
      }

      return true;
    }

    return false;
  },

  /**
   * Get the active session
   */
  getActiveSession() {
    return UIState.sessions.find(s => s.id === UIState.activeSessionId);
  },

  /**
   * Add a message to a session
   */
  addMessageToSession(sessionId, message) {
    const session = UIState.sessions.find(s => s.id === sessionId);
    if (session) {
      session.messages.push(message);
    }
  }
};

// ============================================================
// MESSAGE RENDERING
// ============================================================

/**
 * Renders messages to the DOM
 */
const MessageRenderer = {
  /**
   * Render all messages for the active session
   */
  renderMessages() {
    const messageList = document.getElementById('messageList');
    messageList.innerHTML = '';

    const activeSession = SessionManager.getActiveSession();
    if (!activeSession) {
      messageList.innerHTML = '<div class="empty-state">No session active. Create a new chat to begin.</div>';
      return;
    }

    if (activeSession.messages.length === 0) {
      messageList.innerHTML = '<div class="empty-state">Start a conversation by sending a message.</div>';
      return;
    }

    activeSession.messages.forEach(msg => {
      const messageEl = this.createMessageElement(msg);
      messageList.appendChild(messageEl);
    });

    // Auto-scroll to bottom
    messageList.scrollTop = messageList.scrollHeight;
  },

  /**
   * Create a DOM element for a single message
   */
  createMessageElement(message) {
    const div = document.createElement('div');
    
    // Determine CSS class based on sender
    // Agent and bot messages both appear on the right side
    const senderClass = message.sender === 'user' ? 'message-user' : 'message-bot';
    
    // Add additional class for agent styling if needed
    const extraClass = message.sender === 'agent' ? 'from-agent' : '';
    
    div.className = `message ${senderClass} ${extraClass}`.trim();
    div.innerHTML = `
      <div class="message-bubble">
        <div class="message-text">${this.escapeHtml(message.text || '')}</div>
        ${message.timestamp ? `<div class="message-timestamp">${this.formatTime(message.timestamp)}</div>` : ''}
      </div>
    `;

    return div;
  },

  /**
   * Escape HTML to prevent injection
   */
  escapeHtml(text) {
    const map = {
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#039;'
    };
    return text.replace(/[&<>"']/g, m => map[m]);
  },

  /**
   * Format timestamp for display
   */
  formatTime(timestamp) {
    const date = new Date(timestamp);
    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }
};

// ============================================================
// TAB RENDERING
// ============================================================

/**
 * Renders session tabs
 */
const TabRenderer = {
  /**
   * Render all session tabs
   */
  renderTabs() {
    const tabsContainer = document.getElementById('sessionTabs');
    tabsContainer.innerHTML = '';

    UIState.sessions.forEach(session => {
      const tab = this.createTabElement(session);
      tabsContainer.appendChild(tab);
    });
  },

  /**
   * Create a DOM element for a single tab
   */
  createTabElement(session) {
    const div = document.createElement('div');
    div.className = `session-tab ${session.isActive ? 'active' : ''}`;
    
    // Tab label: show conversation ID or generic name
    const tabLabel = session.conversationId.substring(0, 12) + '...';
    
    div.innerHTML = `
      <span class="tab-label">${this.escapeHtml(tabLabel)}</span>
      <button class="tab-close-btn" title="Close this session">×</button>
    `;

    // Click tab to switch session
    div.querySelector('.tab-label').addEventListener('click', () => {
      SessionManager.switchSession(session.id);
      this.renderTabs();
      MessageRenderer.renderMessages();
      UIHandler.updateInputState();
    });

    // Click X to close session
    div.querySelector('.tab-close-btn').addEventListener('click', (e) => {
      e.stopPropagation();
      SessionManager.closeSession(session.id);
      this.renderTabs();
      MessageRenderer.renderMessages();
      UIHandler.updateInputState();
    });

    return div;
  },

  /**
   * Escape HTML to prevent injection
   */
  escapeHtml(text) {
    const map = {
      '&': '&amp;',
      '<': '&lt;',
      '>': '&gt;',
      '"': '&quot;',
      "'": '&#039;'
    };
    return text.replace(/[&<>"']/g, m => map[m]);
  }
};

// ============================================================
// UI HANDLER
// ============================================================

/**
 * Handles all UI updates and user interactions
 */
const UIHandler = {
  /**
   * Update connection status display
   */
  updateConnectionStatus(isConnected, message = null) {
    const indicator = document.getElementById('statusIndicator');
    const statusText = document.getElementById('statusText');

    UIState.isConnected = isConnected;

    if (isConnected) {
      indicator.className = 'status-indicator status-connected';
      statusText.textContent = 'Connected to Rasa';
    } else {
      indicator.className = 'status-indicator status-disconnected';
      statusText.textContent = message || 'Not connected';
    }

    this.updateInputState();
  },

  /**
   * Update input field enabled/disabled state
   */
  updateInputState() {
    const messageInput = document.getElementById('messageInput');
    const sendBtn = document.getElementById('sendBtn');
    const activeSession = SessionManager.getActiveSession();

    const isEnabled = UIState.isConnected && !UIState.isSending && activeSession;

    messageInput.disabled = !isEnabled;
    sendBtn.disabled = !isEnabled;
  },

  /**
   * Show error banner
   */
  showError(message) {
    const banner = document.getElementById('errorBanner');
    const errorMessage = document.getElementById('errorMessage');
    
    errorMessage.textContent = message;
    banner.style.display = 'block';
  },

  /**
   * Hide error banner
   */
  hideError() {
    const banner = document.getElementById('errorBanner');
    banner.style.display = 'none';
  },

  /**
   * Disable input temporarily while sending
   */
  setInputSending(isSending) {
    UIState.isSending = isSending;
    this.updateInputState();
  }
};

// ============================================================
// POLLING FOR AGENT MESSAGES
// ============================================================

/**
 * Start polling for agent messages
 */
function startPolling() {
  if (UIState.pollTimer) return; // Already polling
  
  UIState.pollTimer = setInterval(async () => {
    const activeSession = SessionManager.getActiveSession();
    if (!activeSession || !UIState.isConnected) return;
    
    try {
      const result = await RasaClient.pollMessages(activeSession.id);
      if (result.success && result.response.length > 0) {
        console.debug('[Polling] Received agent messages:', result.response);
        result.response.forEach(msg => {
          const sender = (msg.source === 'agent' || msg.from === 'agent') ? 'agent' : 'bot';
          const text = msg.text || msg.message || '';
          const message = {
            sender,
            text,
            timestamp: new Date().toISOString()
          };
          SessionManager.addMessageToSession(activeSession.id, message);
        });
        MessageRenderer.renderMessages();
      }
    } catch (error) {
      console.error('[Polling] Error:', error);
    }
  }, 2000); // Poll every 2 seconds
}

/**
 * Stop polling for agent messages
 */
function stopPolling() {
  if (UIState.pollTimer) {
    clearInterval(UIState.pollTimer);
    UIState.pollTimer = null;
  }
}

// ============================================================
// EVENT HANDLERS
// ============================================================

/**
 * Wire up all event listeners
 */
const EventHandlers = {
  setup() {
    // New session button
    document.getElementById('newSessionBtn').addEventListener('click', async () => {
      await this.handleNewSession();
    });

    // Message form submission
    document.getElementById('messageForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      await this.handleSendMessage();
    });

    // Error banner close button
    document.getElementById('errorDismissBtn').addEventListener('click', () => {
      UIHandler.hideError();
    });
  },

  /**
   * Handle "New Session" button click
   */
  async handleNewSession() {
    const userId = UIState.config?.DEFAULT_USER_ID || 'user123';
    const sessionId = await SessionManager.createNewSession(userId);
    UIState.activeSessionId = sessionId;
    
    TabRenderer.renderTabs();
    MessageRenderer.renderMessages();
    UIHandler.updateInputState();

  },

  /**
   * Handle message form submission
   */
  async handleSendMessage() {
    const messageInput = document.getElementById('messageInput');
    const messageText = messageInput.value.trim();

    if (!messageText) {
      return;
    }

    const activeSession = SessionManager.getActiveSession();
    if (!activeSession) {
      return;
    }

    // Clear input
    messageInput.value = '';

    // Disable input while sending
    UIHandler.setInputSending(true);

    // Add user message to session
    const userMessage = {
      sender: 'user',
      text: messageText,
      timestamp: new Date().toISOString()
    };
    SessionManager.addMessageToSession(activeSession.id, userMessage);
    MessageRenderer.renderMessages();

    // Send to Rasa
    const result = await RasaClient.sendMessage(activeSession.id, messageText);

    // Re-enable input
    UIHandler.setInputSending(false);

    if (result.success) {
      // Add bot responses to session
      const botMessages = result.response || [];
      console.debug('[EventHandlers.handleSendMessage] botMessages:', botMessages);
      if (!Array.isArray(botMessages)) {
        UIHandler.showError('Unexpected response format from server.');
        return;
      }
      if (botMessages.length === 0) {
        console.warn('[UI] No bot messages received for this turn.');
      }
      botMessages.forEach(botMsg => {
        const sender = (botMsg.source === 'agent' || botMsg.from === 'agent') ? 'agent' : 'bot';
        const text = botMsg.text || botMsg.message || (botMsg.custom && botMsg.custom.text) || '';
        const botMessage = {
          sender,
          text,
          timestamp: new Date().toISOString()
        };
        SessionManager.addMessageToSession(activeSession.id, botMessage);
      });

      MessageRenderer.renderMessages();
      messageInput.focus();
    } else {
      UIHandler.showError(`Failed to send message: ${result.error}`);
      messageInput.focus();
    }
  }
};

// ============================================================
// INITIALIZATION
// ============================================================

/**
 * Initialize the application
 */
async function initializeApp() {
  // Validate configuration
  const validation = CONFIG.validate();
  if (!validation.isValid) {
    const errorMsg = 'Configuration error: ' + validation.errors.join('; ');
    UIHandler.showError(errorMsg);
    console.error(errorMsg);
    return;
  }

  // Store config in UIState
  UIState.config = CONFIG;

  // Set up event listeners
  EventHandlers.setup();

  // Check Rasa connection
  UIHandler.updateConnectionStatus(false, 'Checking connection...');
  const connectionResult = await RasaClient.checkConnection();

  if (connectionResult.success) {
    UIHandler.updateConnectionStatus(true);
    
    // Create initial session
    const userId = UIState.config?.DEFAULT_USER_ID || 'user123';
    const sessionId = await SessionManager.createNewSession(userId);
    UIState.activeSessionId = sessionId;
    TabRenderer.renderTabs();
    MessageRenderer.renderMessages();
    UIHandler.updateInputState();
    
    // Start polling for agent messages
    startPolling();
  } else {
    UIHandler.updateConnectionStatus(false, 'Cannot connect to Rasa');
    UIHandler.showError(`Connection failed: ${connectionResult.error}. Check config.js RASA_BASE_URL.`);
  }
}

// Start application when DOM is ready
document.addEventListener('DOMContentLoaded', initializeApp);
