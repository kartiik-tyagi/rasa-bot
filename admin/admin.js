/**
 * Rasa Chatbot Admin Dashboard - JavaScript
 * 
 * This file handles all the client-side logic for the admin dashboard.
 * All API calls are made to the local chatbot server only.
 */

// ============= Configuration =============
let config = {
    apiBaseUrl: localStorage.getItem('apiBaseUrl') || 'http://localhost:5005',
    webhookPath: '/webhooks/enhanced_orchestrator',
    adminPath: '/webhooks/enhanced_orchestrator/admin',
    autoRefresh: localStorage.getItem('autoRefresh') !== 'false',
    refreshInterval: parseInt(localStorage.getItem('refreshInterval')) || 30
};

let refreshTimer = null;
let testSessionId = null;
let testUserId = 'test_user_' + Date.now();
let pollTimer = null;
let logs = [];

// ============= Initialization =============
document.addEventListener('DOMContentLoaded', function() {
    // Setup navigation
    document.querySelectorAll('.nav-link').forEach(link => {
        link.addEventListener('click', function(e) {
            e.preventDefault();
            const section = this.dataset.section;
            if (section) {
                showSection(section);
            }
        });
    });

    // Setup config tabs
    document.querySelectorAll('[data-config-tab]').forEach(tab => {
        tab.addEventListener('click', function(e) {
            e.preventDefault();
            const tabId = this.dataset.configTab;
            if (tabId) {
                showConfigTab(tabId);
            }
        });
    });

    // Load settings
    document.getElementById('settingsApiUrl').value = config.apiBaseUrl;
    document.getElementById('settingsRefreshInterval').value = config.refreshInterval;
    document.getElementById('settingsAutoRefresh').checked = config.autoRefresh;

    // Initial data load
    refreshData();

    // Setup auto refresh
    if (config.autoRefresh) {
        startAutoRefresh();
    }

    // Session filter
    const sessionFilter = document.getElementById('sessionFilter');
    if (sessionFilter) {
        sessionFilter.addEventListener('change', loadSessions);
    }

    addLog('INFO', 'Admin dashboard initialized');
});

// ============= Navigation =============
function showSection(sectionId) {
    // Hide all sections
    document.querySelectorAll('.section-content').forEach(s => s.style.display = 'none');
    
    // Show selected section
    document.getElementById('section-' + sectionId).style.display = 'block';
    
    // Update nav
    document.querySelectorAll('.nav-link').forEach(l => l.classList.remove('active'));
    document.querySelector(`[data-section="${sectionId}"]`).classList.add('active');
    
    // Update title
    const titles = {
        'dashboard': 'Dashboard',
        'sessions': 'Sessions',
        'rules': 'Handover Rules',
        'config': 'Configuration',
        'test': 'Chat Test',
        'logs': 'Activity Logs'
    };
    document.getElementById('pageTitle').textContent = titles[sectionId] || sectionId;

    // Load section-specific data
    if (sectionId === 'sessions') loadSessions();
    if (sectionId === 'rules') loadRules();
    if (sectionId === 'config') loadConfig();
}

// ============= API Helpers =============
async function apiCall(endpoint, method = 'GET', data = null) {
    const url = config.apiBaseUrl + endpoint;
    const options = {
        method,
        headers: {
            'Content-Type': 'application/json'
        }
    };
    
    if (data) {
        options.body = JSON.stringify(data);
    }

    try {
        const response = await fetch(url, options);
        const result = await response.json();
        
        if (!response.ok) {
            throw new Error(result.error || `HTTP ${response.status}`);
        }
        
        return result;
    } catch (error) {
        addLog('ERROR', `API call failed: ${endpoint} - ${error.message}`);
        throw error;
    }
}

function getWebhookUrl(path) {
    return config.webhookPath + path;
}

function getAdminUrl(path) {
    return config.adminPath + path;
}

// ============= Data Loading =============
async function refreshData() {
    const refreshIcon = document.getElementById('refreshIcon');
    refreshIcon.classList.add('refreshing');
    
    try {
        await Promise.all([
            loadStats(),
            loadRecentSessions(),
            checkHealth()
        ]);
        
        document.getElementById('lastUpdated').textContent = 
            'Last updated: ' + new Date().toLocaleTimeString();
        
    } catch (error) {
        showToast('Error refreshing data', 'danger');
    } finally {
        refreshIcon.classList.remove('refreshing');
    }
}

async function loadStats() {
    try {
        const stats = await apiCall(getAdminUrl('/stats'));
        
        document.getElementById('statTotalSessions').textContent = stats.total_sessions || 0;
        document.getElementById('statAiMode').textContent = stats.ai_mode || 0;
        document.getElementById('statHandovers').textContent = stats.active_handovers || 0;
        document.getElementById('statRules').textContent = `${stats.enabled_rules || 0}/${stats.total_rules || 0}`;
        
    } catch (error) {
        console.error('Failed to load stats:', error);
        // Set defaults on error
        document.getElementById('statTotalSessions').textContent = '-';
        document.getElementById('statAiMode').textContent = '-';
        document.getElementById('statHandovers').textContent = '-';
        document.getElementById('statRules').textContent = '-';
    }
}

async function loadRecentSessions() {
    try {
        const data = await apiCall(getAdminUrl('/sessions'));
        const sessions = data.sessions || [];
        
        const tbody = document.querySelector('#recentSessionsTable tbody');
        tbody.innerHTML = '';
        
        sessions.slice(0, 5).forEach(session => {
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td><code>${session.session_id.substring(0, 12)}...</code></td>
                <td>${session.user_id || 'N/A'}</td>
                <td>${getStatusBadge(session.status)}</td>
                <td>${session.message_count || 0}</td>
                <td>${formatTime(session.last_activity)}</td>
            `;
            tbody.appendChild(tr);
        });
        
        if (sessions.length === 0) {
            tbody.innerHTML = '<tr><td colspan="5" class="text-center text-muted">No sessions yet</td></tr>';
        }
        
    } catch (error) {
        console.error('Failed to load recent sessions:', error);
    }
}

async function loadSessions() {
    try {
        const filter = document.getElementById('sessionFilter').value;
        let url = getAdminUrl('/sessions');
        if (filter) {
            url += `?status=${filter}`;
        }
        
        const data = await apiCall(url);
        const sessions = data.sessions || [];
        
        const tbody = document.querySelector('#sessionsTable tbody');
        tbody.innerHTML = '';
        
        sessions.forEach(session => {
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td><code>${session.session_id}</code></td>
                <td>${session.user_id || 'N/A'}</td>
                <td>${getStatusBadge(session.status)}</td>
                <td>${session.assigned_agent_name || '-'}</td>
                <td>${session.message_count || 0}</td>
                <td>${formatTime(session.created_at)}</td>
                <td>${formatTime(session.last_activity)}</td>
                <td>
                    ${session.handover_active ? 
                        `<button class="btn btn-warning btn-action" onclick="forceRelease('${session.session_id}')">
                            <i class="bi bi-box-arrow-right"></i> Release
                        </button>` :
                        `<button class="btn btn-info btn-action" onclick="forceHandover('${session.session_id}')">
                            <i class="bi bi-person-badge"></i> Handover
                        </button>`
                    }
                </td>
            `;
            tbody.appendChild(tr);
        });
        
        if (sessions.length === 0) {
            tbody.innerHTML = '<tr><td colspan="8" class="text-center text-muted">No sessions found</td></tr>';
        }
        
    } catch (error) {
        showToast('Failed to load sessions', 'danger');
    }
}

async function loadRules() {
    try {
        const data = await apiCall(getAdminUrl('/rules'));
        const rules = data.rules || [];
        
        const container = document.getElementById('rulesContainer');
        container.innerHTML = '';
        
        rules.forEach(rule => {
            const card = document.createElement('div');
            card.className = 'rule-card';
            card.innerHTML = `
                <div class="rule-header">
                    <div>
                        <span class="rule-name">${rule.name}</span>
                        <span class="rule-type ms-2">${rule.type}</span>
                        ${!rule.enabled ? '<span class="badge bg-secondary ms-2">Disabled</span>' : ''}
                    </div>
                    <div>
                        <span class="badge bg-dark me-2">Priority: ${rule.priority}</span>
                        <button class="btn btn-sm btn-outline-primary" onclick='editRule(${JSON.stringify(rule)})'>
                            <i class="bi bi-pencil"></i>
                        </button>
                        <button class="btn btn-sm btn-outline-danger" onclick="deleteRule('${rule.id}')">
                            <i class="bi bi-trash"></i>
                        </button>
                    </div>
                </div>
                <div class="rule-details">
                    ${getRuleDetails(rule)}
                    ${rule.message ? `<br><em>"${rule.message}"</em>` : ''}
                </div>
            `;
            container.appendChild(card);
        });
        
        if (rules.length === 0) {
            container.innerHTML = '<p class="text-muted text-center">No rules configured. Click "Add Rule" to create one.</p>';
        }
        
    } catch (error) {
        showToast('Failed to load rules', 'danger');
    }
}

async function loadConfig() {
    try {
        const data = await apiCall(getAdminUrl('/config'));
        
        // Store config data
        window.currentConfig = data;
        
        // Raw JSON tab
        document.getElementById('botConfigJson').textContent = 
            JSON.stringify(data.bot || {}, null, 2);
        document.getElementById('apiConfigJson').textContent = 
            JSON.stringify(data.api || {}, null, 2);
        
        // Populate API Settings form
        const api = data.api || {};
        const convServer = api.conversation_server || {};
        document.getElementById('configApiBaseUrl').value = convServer.base_url || '';
        document.getElementById('apiBotId').value = convServer.bot_id || '';
        document.getElementById('apiAuthToken').value = convServer.auth_token || '';
        document.getElementById('apiTimeout').value = convServer.timeout_seconds || 10;
        document.getElementById('apiStandaloneMode').checked = convServer.standalone_mode || false;
        
        // Populate endpoints
        const endpoints = convServer.endpoints || {};
        document.getElementById('apiEndpointSession').value = endpoints.session_init || '';
        document.getElementById('apiEndpointMessage').value = endpoints.message_persist || '';
        document.getElementById('apiEndpointHandover').value = endpoints.handover_notify || '';
        document.getElementById('apiEndpointStatus').value = endpoints.session_status || '';
        
        // Populate Bot Settings form
        const bot = data.bot || {};
        const greetings = bot.greetings || [];
        document.getElementById('botGreetings').value = greetings.join('\n');
        document.getElementById('botHandoverMsg').value = bot.handover_message || '';
        document.getElementById('botSenderName').value = bot.bot_sender_name || 'Assistant';
        
        const session = bot.session || {};
        document.getElementById('botSessionTimeout').value = session.timeout_seconds || 1800;
        document.getElementById('botHandoverTimeout').value = session.handover_timeout_seconds || 300;
        document.getElementById('botMaxHistory').value = session.max_history || 100;
            
    } catch (error) {
        document.getElementById('botConfigJson').textContent = 'Failed to load config';
        document.getElementById('apiConfigJson').textContent = 'Failed to load config';
    }
}

// ============= Config Tab Navigation =============
function showConfigTab(tabId) {
    // Hide all config tabs
    document.querySelectorAll('.config-tab-content').forEach(t => t.style.display = 'none');
    
    // Show selected tab
    const tabElement = document.getElementById('config-tab-' + tabId);
    if (tabElement) {
        tabElement.style.display = 'block';
    }
    
    // Update nav
    document.querySelectorAll('[data-config-tab]').forEach(l => l.classList.remove('active'));
    const activeTab = document.querySelector(`[data-config-tab="${tabId}"]`);
    if (activeTab) {
        activeTab.classList.add('active');
    }
}

// ============= Config Save Functions =============
async function saveApiConfig() {
    try {
        const apiConfig = {
            conversation_server: {
                base_url: document.getElementById('configApiBaseUrl').value,
                bot_id: document.getElementById('apiBotId').value,
                auth_token: document.getElementById('apiAuthToken').value,
                timeout_seconds: parseInt(document.getElementById('apiTimeout').value),
                standalone_mode: document.getElementById('apiStandaloneMode').checked,
                endpoints: {
                    session_init: document.getElementById('apiEndpointSession').value,
                    message_persist: document.getElementById('apiEndpointMessage').value,
                    handover_notify: document.getElementById('apiEndpointHandover').value,
                    session_status: document.getElementById('apiEndpointStatus').value
                }
            }
        };
        
        const result = await apiCall(getAdminUrl('/config/api'), 'POST', apiConfig);
        showToast('API configuration saved successfully!', 'success');
        addLog('INFO', 'API configuration updated');
        
        // Refresh config display
        loadConfig();
        
    } catch (error) {
        showToast('Failed to save API config: ' + error.message, 'danger');
    }
}

async function saveBotConfig() {
    try {
        const greetingsText = document.getElementById('botGreetings').value;
        const greetings = greetingsText.split('\n').map(s => s.trim()).filter(s => s);
        
        const config = {
            greetings: greetings,
            handover_message: document.getElementById('botHandoverMsg').value,
            bot_sender_name: document.getElementById('botSenderName').value,
            session: {
                timeout_seconds: parseInt(document.getElementById('botSessionTimeout').value),
                handover_timeout_seconds: parseInt(document.getElementById('botHandoverTimeout').value),
                max_history: parseInt(document.getElementById('botMaxHistory').value)
            }
        };
        
        const result = await apiCall(getAdminUrl('/config/bot'), 'POST', config);
        showToast('Bot configuration saved successfully!', 'success');
        addLog('INFO', 'Bot configuration updated');
        
        // Refresh config display
        loadConfig();
        
    } catch (error) {
        showToast('Failed to save bot config: ' + error.message, 'danger');
    }
}

async function checkHealth() {
    try {
        const health = await apiCall(getWebhookUrl('/health'));
        
        updateHealthIndicator('serverHealth', health.status === 'healthy');
        document.getElementById('serverStatus').textContent = 
            health.status === 'healthy' ? 'Online' : 'Degraded';
        
        // Update server mode banner
        const backend = health.backend || {};
        const isStandalone = backend.standalone_mode;
        const banner = document.getElementById('serverModeBanner');
        const modeText = document.getElementById('serverModeText');
        const modeDesc = document.getElementById('serverModeDescription');
        const toggleBtn = document.getElementById('toggleModeBtn');
        
        if (isStandalone) {
            banner.className = 'alert alert-warning mb-4';
            modeText.textContent = 'Standalone Mode';
            modeDesc.textContent = 'Running without conversation server. Chat works but messages not persisted externally.';
            toggleBtn.innerHTML = '<i class="bi bi-cloud"></i> Connect to Server';
        } else if (backend.connected) {
            banner.className = 'alert alert-success mb-4';
            modeText.textContent = 'Connected Mode';
            modeDesc.textContent = 'Connected to conversation server. Full functionality enabled.';
            toggleBtn.innerHTML = '<i class="bi bi-pc-display"></i> Go Standalone';
        } else {
            banner.className = 'alert alert-danger mb-4';
            modeText.textContent = 'Disconnected';
            modeDesc.textContent = backend.message || 'Cannot reach conversation server. Consider switching to standalone mode.';
            toggleBtn.innerHTML = '<i class="bi bi-pc-display"></i> Go Standalone';
        }
        
        // Update dashboard health
        document.getElementById('healthRasa').innerHTML = 
            `<span class="health-indicator healthy"></span> Online`;
        document.getElementById('healthActions').innerHTML = 
            `<span class="health-indicator healthy"></span> Online`;
        document.getElementById('healthState').innerHTML = 
            `<span class="health-indicator healthy"></span> ${health.sessions} sessions`;
        
        if (isStandalone) {
            document.getElementById('healthBackend').innerHTML = 
                `<span class="health-indicator degraded"></span> Standalone`;
        } else {
            document.getElementById('healthBackend').innerHTML = 
                `<span class="health-indicator ${backend.connected ? 'healthy' : 'unhealthy'}"></span> 
                 ${backend.connected ? 'Connected' : 'Disconnected'}`;
        }
             
    } catch (error) {
        updateHealthIndicator('serverHealth', false);
        document.getElementById('serverStatus').textContent = 'Offline';
        document.getElementById('healthRasa').innerHTML = 
            `<span class="health-indicator unhealthy"></span> Offline`;
        
        // Update banner to show error
        const banner = document.getElementById('serverModeBanner');
        banner.className = 'alert alert-danger mb-4';
        document.getElementById('serverModeText').textContent = 'Server Offline';
        document.getElementById('serverModeDescription').textContent = 'Cannot reach Rasa server. Make sure it is running.';
    }
}

// ============= Server Mode Management =============
async function toggleServerMode() {
    try {
        const result = await apiCall(getAdminUrl('/backend/toggle-mode'), 'POST');
        showToast(result.message, 'success');
        addLog('INFO', `Server mode changed: ${result.standalone_mode ? 'Standalone' : 'Connected'}`);
        await checkHealth();
    } catch (error) {
        showToast('Failed to toggle server mode: ' + error.message, 'danger');
    }
}

async function testBackendConnection() {
    try {
        showToast('Testing connection...', 'info');
        const result = await apiCall(getAdminUrl('/backend/test-connection'), 'POST');
        
        if (result.connected) {
            showToast('Connection successful! Server is reachable.', 'success');
        } else {
            showToast('Connection failed: ' + (result.message || 'Unknown error'), 'warning');
        }
        addLog('INFO', `Backend connection test: ${result.connected ? 'Success' : 'Failed'} - ${result.message}`);
        
    } catch (error) {
        showToast('Connection test failed: ' + error.message, 'danger');
    }
}

// ============= Rule Management =============
function openRuleModal(rule = null) {
    document.getElementById('ruleModalTitle').textContent = rule ? 'Edit Rule' : 'Add Handover Rule';
    document.getElementById('ruleForm').reset();
    document.getElementById('ruleId').value = '';
    document.getElementById('ruleEnabled').checked = true;
    updateRuleFields();
}

function editRule(rule) {
    document.getElementById('ruleModalTitle').textContent = 'Edit Rule';
    document.getElementById('ruleId').value = rule.id;
    document.getElementById('ruleName').value = rule.name;
    document.getElementById('ruleType').value = rule.type;
    document.getElementById('rulePriority').value = rule.priority;
    document.getElementById('ruleEnabled').checked = rule.enabled;
    document.getElementById('ruleMessage').value = rule.message || '';
    
    // Set type-specific fields
    if (rule.intents) {
        document.getElementById('ruleIntents').value = rule.intents.join(', ');
    }
    if (rule.keywords) {
        document.getElementById('ruleKeywords').value = rule.keywords.join(', ');
    }
    if (rule.threshold !== undefined) {
        document.getElementById('ruleThreshold').value = rule.threshold;
    }
    if (rule.start_time) {
        document.getElementById('ruleStartTime').value = rule.start_time;
    }
    if (rule.end_time) {
        document.getElementById('ruleEndTime').value = rule.end_time;
    }
    
    updateRuleFields();
    
    const modal = new bootstrap.Modal(document.getElementById('ruleModal'));
    modal.show();
}

function updateRuleFields() {
    const type = document.getElementById('ruleType').value;
    
    document.getElementById('intentFields').style.display = 'none';
    document.getElementById('keywordFields').style.display = 'none';
    document.getElementById('thresholdFields').style.display = 'none';
    document.getElementById('businessHoursFields').style.display = 'none';
    
    switch(type) {
        case 'intent':
            document.getElementById('intentFields').style.display = 'block';
            break;
        case 'keyword':
            document.getElementById('keywordFields').style.display = 'block';
            break;
        case 'confidence':
        case 'fallback_count':
        case 'message_count':
            document.getElementById('thresholdFields').style.display = 'block';
            break;
        case 'business_hours':
            document.getElementById('businessHoursFields').style.display = 'block';
            break;
    }
}

async function saveRule() {
    const id = document.getElementById('ruleId').value;
    const type = document.getElementById('ruleType').value;
    
    const rule = {
        name: document.getElementById('ruleName').value,
        type: type,
        priority: parseInt(document.getElementById('rulePriority').value),
        enabled: document.getElementById('ruleEnabled').checked,
        message: document.getElementById('ruleMessage').value || undefined
    };
    
    // Add type-specific fields
    switch(type) {
        case 'intent':
            rule.intents = document.getElementById('ruleIntents').value
                .split(',').map(s => s.trim()).filter(s => s);
            break;
        case 'keyword':
            rule.keywords = document.getElementById('ruleKeywords').value
                .split(',').map(s => s.trim()).filter(s => s);
            break;
        case 'confidence':
        case 'fallback_count':
        case 'message_count':
            rule.threshold = parseFloat(document.getElementById('ruleThreshold').value);
            break;
        case 'business_hours':
            rule.start_time = document.getElementById('ruleStartTime').value;
            rule.end_time = document.getElementById('ruleEndTime').value;
            break;
    }
    
    try {
        if (id) {
            await apiCall(getAdminUrl(`/rules/${id}`), 'PUT', rule);
            showToast('Rule updated successfully', 'success');
        } else {
            await apiCall(getAdminUrl('/rules'), 'POST', rule);
            showToast('Rule created successfully', 'success');
        }
        
        bootstrap.Modal.getInstance(document.getElementById('ruleModal')).hide();
        loadRules();
        loadStats();
        addLog('INFO', `Rule ${id ? 'updated' : 'created'}: ${rule.name}`);
        
    } catch (error) {
        showToast('Failed to save rule: ' + error.message, 'danger');
    }
}

async function deleteRule(id) {
    if (!confirm('Are you sure you want to delete this rule?')) return;
    
    try {
        await apiCall(getAdminUrl(`/rules/${id}`), 'DELETE');
        showToast('Rule deleted', 'success');
        loadRules();
        loadStats();
        addLog('INFO', `Rule deleted: ${id}`);
    } catch (error) {
        showToast('Failed to delete rule', 'danger');
    }
}

// ============= Session Actions =============
async function forceHandover(sessionId) {
    try {
        await apiCall(getAdminUrl(`/sessions/${sessionId}/force-handover`), 'POST', {
            reason: 'Admin forced handover'
        });
        showToast('Handover initiated', 'success');
        loadSessions();
        loadStats();
        addLog('INFO', `Forced handover for session: ${sessionId}`);
    } catch (error) {
        showToast('Failed to initiate handover', 'danger');
    }
}

async function forceRelease(sessionId) {
    try {
        await apiCall(getAdminUrl(`/sessions/${sessionId}/force-release`), 'POST');
        showToast('Session released', 'success');
        loadSessions();
        loadStats();
        addLog('INFO', `Force released session: ${sessionId}`);
    } catch (error) {
        showToast('Failed to release session', 'danger');
    }
}

// ============= Chat Test =============
async function initTestChat() {
    try {
        const response = await apiCall(getWebhookUrl('/init'), 'POST', {
            userId: testUserId
        });
        
        testSessionId = response.sessionId;
        document.getElementById('testSessionId').textContent = testSessionId.substring(0, 12) + '...';
        document.getElementById('chatInput').disabled = false;
        document.getElementById('sendBtn').disabled = false;
        document.getElementById('agentMsgBtn').disabled = false;
        document.getElementById('releaseBtn').disabled = false;
        
        // Clear chat and show greeting
        const chatMessages = document.getElementById('chatMessages');
        chatMessages.innerHTML = '';
        
        if (response.responses && response.responses.length > 0) {
            response.responses.forEach(msg => {
                addChatMessage(msg.text, 'bot');
            });
        }
        
        updateTestSessionInfo();
        startPolling();
        
        addLog('INFO', `Test chat started: ${testSessionId}`);
        
    } catch (error) {
        showToast('Failed to start chat: ' + error.message, 'danger');
    }
}

async function sendTestMessage() {
    const input = document.getElementById('chatInput');
    const text = input.value.trim();
    if (!text || !testSessionId) return;
    
    input.value = '';
    addChatMessage(text, 'user');
    
    try {
        const response = await apiCall(getWebhookUrl('/webhook'), 'POST', {
            sessionId: testSessionId,
            text: text
        });
        
        if (response.responses && response.responses.length > 0) {
            response.responses.forEach(msg => {
                addChatMessage(msg.text || msg, 'bot');
            });
        }
        
        if (response.handover) {
            addChatMessage('🔄 Session transferred to agent', 'system');
        }
        
        updateTestSessionInfo();
        
    } catch (error) {
        addChatMessage('Error: ' + error.message, 'system');
    }
}

async function sendAgentMessage() {
    const input = document.getElementById('agentMessage');
    const text = input.value.trim();
    if (!text || !testSessionId) return;
    
    input.value = '';
    addChatMessage(`[Agent] ${text}`, 'bot');
    
    try {
        await apiCall(getWebhookUrl('/send-agent-msg'), 'POST', {
            sessionId: testSessionId,
            agentName: 'Admin Agent',
            text: text
        });
        
        addLog('INFO', `Agent message sent to ${testSessionId}`);
        
    } catch (error) {
        showToast('Failed to send agent message', 'danger');
    }
}

async function releaseSession() {
    if (!testSessionId) return;
    
    try {
        await apiCall(getWebhookUrl('/agent-release'), 'POST', {
            sessionId: testSessionId
        });
        
        addChatMessage('🔄 Agent released the session', 'system');
        updateTestSessionInfo();
        addLog('INFO', `Session released: ${testSessionId}`);
        
    } catch (error) {
        showToast('Failed to release session', 'danger');
    }
}

function resetTestChat() {
    stopPolling();
    testSessionId = null;
    testUserId = 'test_user_' + Date.now();
    
    document.getElementById('testSessionId').textContent = 'No Session';
    document.getElementById('chatInput').disabled = true;
    document.getElementById('sendBtn').disabled = true;
    document.getElementById('agentMsgBtn').disabled = true;
    document.getElementById('releaseBtn').disabled = true;
    
    document.getElementById('chatMessages').innerHTML = `
        <div class="text-center text-muted py-5">
            <i class="bi bi-chat-dots" style="font-size: 3rem;"></i>
            <p class="mt-2">Start a conversation to test the chatbot</p>
            <button class="btn btn-primary" onclick="initTestChat()">Start Chat</button>
        </div>
    `;
    
    document.getElementById('testSessionInfo').innerHTML = '<p class="text-muted">No active test session</p>';
}

function addChatMessage(text, type) {
    const chatMessages = document.getElementById('chatMessages');
    const div = document.createElement('div');
    div.className = `chat-message ${type}`;
    div.innerHTML = `<div class="message-bubble">${text}</div>`;
    chatMessages.appendChild(div);
    chatMessages.scrollTop = chatMessages.scrollHeight;
}

async function updateTestSessionInfo() {
    if (!testSessionId) return;
    
    try {
        const response = await apiCall(getWebhookUrl(`/handover-status/${testSessionId}`));
        
        document.getElementById('testSessionInfo').innerHTML = `
            <p><strong>Session ID:</strong><br><code>${response.sessionId}</code></p>
            <p><strong>Status:</strong> ${getStatusBadge(response.status)}</p>
            <p><strong>Handover Active:</strong> ${response.handover_active ? 'Yes' : 'No'}</p>
            ${response.assigned_agent ? `<p><strong>Agent:</strong> ${response.assigned_agent}</p>` : ''}
        `;
        
    } catch (error) {
        console.error('Failed to update session info:', error);
    }
}

function startPolling() {
    stopPolling();
    pollTimer = setInterval(async () => {
        if (!testSessionId) return;
        
        try {
            const response = await apiCall(getWebhookUrl(`/poll/${testSessionId}`));
            
            if (response.responses && response.responses.length > 0) {
                response.responses.forEach(msg => {
                    const text = msg.content || msg.text || msg;
                    const type = msg.sender === 'system' ? 'system' : 'bot';
                    addChatMessage(`[Agent] ${text}`, type);
                });
            }
            
        } catch (error) {
            console.error('Poll error:', error);
        }
    }, 2000);
}

function stopPolling() {
    if (pollTimer) {
        clearInterval(pollTimer);
        pollTimer = null;
    }
}

// ============= Config =============
async function reloadConfig() {
    try {
        await apiCall(getAdminUrl('/config/reload'), 'POST');
        showToast('Configuration reloaded', 'success');
        loadConfig();
        addLog('INFO', 'Configuration reloaded');
    } catch (error) {
        showToast('Failed to reload config', 'danger');
    }
}

// ============= Settings =============
function saveSettings() {
    config.apiBaseUrl = document.getElementById('settingsApiUrl').value;
    config.refreshInterval = parseInt(document.getElementById('settingsRefreshInterval').value);
    config.autoRefresh = document.getElementById('settingsAutoRefresh').checked;
    
    localStorage.setItem('apiBaseUrl', config.apiBaseUrl);
    localStorage.setItem('refreshInterval', config.refreshInterval.toString());
    localStorage.setItem('autoRefresh', config.autoRefresh.toString());
    
    if (config.autoRefresh) {
        startAutoRefresh();
    } else {
        stopAutoRefresh();
    }
    
    bootstrap.Modal.getInstance(document.getElementById('settingsModal')).hide();
    showToast('Settings saved', 'success');
    refreshData();
}

function startAutoRefresh() {
    stopAutoRefresh();
    refreshTimer = setInterval(refreshData, config.refreshInterval * 1000);
}

function stopAutoRefresh() {
    if (refreshTimer) {
        clearInterval(refreshTimer);
        refreshTimer = null;
    }
}

// ============= Logging =============
function addLog(level, message) {
    const timestamp = new Date().toISOString();
    logs.unshift({ timestamp, level, message });
    if (logs.length > 100) logs.pop();
    
    updateLogsDisplay();
}

function updateLogsDisplay() {
    const container = document.getElementById('logsContainer');
    container.textContent = logs.map(log => 
        `[${log.timestamp}] ${log.level}: ${log.message}`
    ).join('\n');
}

function clearLogs() {
    logs = [];
    updateLogsDisplay();
}

// ============= Helpers =============
function getStatusBadge(status) {
    const badges = {
        'ai_mode': '<span class="badge badge-ai">AI Mode</span>',
        'handover_pending': '<span class="badge badge-pending">Pending</span>',
        'agent_mode': '<span class="badge badge-agent">Agent Mode</span>',
        'closed': '<span class="badge badge-closed">Closed</span>'
    };
    return badges[status] || `<span class="badge bg-secondary">${status}</span>`;
}

function getRuleDetails(rule) {
    switch(rule.type) {
        case 'intent':
            return `Triggers on intents: <strong>${(rule.intents || []).join(', ')}</strong>`;
        case 'keyword':
            return `Triggers on keywords: <strong>${(rule.keywords || []).join(', ')}</strong>`;
        case 'confidence':
            return `Triggers when confidence < <strong>${rule.threshold}</strong>`;
        case 'fallback_count':
            return `Triggers after <strong>${rule.threshold}</strong> consecutive fallbacks`;
        case 'message_count':
            return `Triggers after <strong>${rule.threshold}</strong> messages`;
        case 'business_hours':
            return `Triggers outside <strong>${rule.start_time} - ${rule.end_time}</strong>`;
        default:
            return '';
    }
}

function formatTime(isoString) {
    if (!isoString) return 'N/A';
    return new Date(isoString).toLocaleString();
}

function updateHealthIndicator(id, healthy) {
    const el = document.getElementById(id);
    el.className = 'health-indicator ' + (healthy ? 'healthy' : 'unhealthy');
}

function showToast(message, type = 'info') {
    const container = document.getElementById('toastContainer');
    const toast = document.createElement('div');
    toast.className = `toast show align-items-center text-white bg-${type} border-0`;
    toast.setAttribute('role', 'alert');
    toast.innerHTML = `
        <div class="d-flex">
            <div class="toast-body">${message}</div>
            <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
        </div>
    `;
    container.appendChild(toast);
    
    setTimeout(() => toast.remove(), 3000);
}
