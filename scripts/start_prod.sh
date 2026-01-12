#!/bin/bash
# Production Startup Script for Rasa Chatbot Server
# ==================================================
# This script is designed for production deployment

set -e

# Configuration (can be overridden by environment)
RASA_PORT="${RASA_PORT:-5005}"
ACTIONS_PORT="${ACTIONS_PORT:-5055}"
LOG_LEVEL="${LOG_LEVEL:-INFO}"
WORKERS="${RASA_WORKERS:-1}"
ENABLE_API="${ENABLE_API:-true}"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

echo -e "${CYAN}=============================================${NC}"
echo -e "${CYAN}  Rasa Chatbot Server - Production Mode     ${NC}"
echo -e "${CYAN}=============================================${NC}"

# Check required environment variables
check_env() {
    if [ -z "$CONVERSATION_SERVER_URL" ]; then
        echo -e "${YELLOW}[WARN] CONVERSATION_SERVER_URL not set, using default${NC}"
        export CONVERSATION_SERVER_URL="http://localhost:5000"
    fi
}

# Start action server
start_actions() {
    echo -e "${GREEN}[INFO] Starting Action Server on port $ACTIONS_PORT...${NC}"
    rasa run actions \
        --port $ACTIONS_PORT \
        2>&1 | tee -a logs/actions.log &
    ACTIONS_PID=$!
    echo -e "${GREEN}[INFO] Action Server PID: $ACTIONS_PID${NC}"
}

# Start Rasa server
start_rasa() {
    echo -e "${GREEN}[INFO] Starting Rasa Server on port $RASA_PORT...${NC}"
    
    RASA_ARGS="run --port $RASA_PORT --cors '*'"
    
    if [ "$ENABLE_API" = "true" ]; then
        RASA_ARGS="$RASA_ARGS --enable-api"
    fi
    
    rasa $RASA_ARGS 2>&1 | tee -a logs/rasa.log &
    RASA_PID=$!
    echo -e "${GREEN}[INFO] Rasa Server PID: $RASA_PID${NC}"
}

# Health check
health_check() {
    echo -e "${YELLOW}[INFO] Waiting for servers to start...${NC}"
    sleep 10
    
    # Check Rasa
    if curl -s "http://localhost:$RASA_PORT/status" > /dev/null; then
        echo -e "${GREEN}[OK] Rasa server is healthy${NC}"
    else
        echo -e "${RED}[ERROR] Rasa server is not responding${NC}"
    fi
    
    # Check Actions
    if curl -s "http://localhost:$ACTIONS_PORT/health" > /dev/null 2>&1 || \
       curl -s "http://localhost:$ACTIONS_PORT/" > /dev/null 2>&1; then
        echo -e "${GREEN}[OK] Action server is healthy${NC}"
    else
        echo -e "${YELLOW}[WARN] Action server health check not available${NC}"
    fi
}

# Cleanup on exit
cleanup() {
    echo -e "${YELLOW}[INFO] Shutting down servers...${NC}"
    
    if [ ! -z "$RASA_PID" ]; then
        kill $RASA_PID 2>/dev/null || true
    fi
    
    if [ ! -z "$ACTIONS_PID" ]; then
        kill $ACTIONS_PID 2>/dev/null || true
    fi
    
    echo -e "${GREEN}[INFO] Shutdown complete${NC}"
    exit 0
}

# Setup trap for cleanup
trap cleanup SIGINT SIGTERM

# Main execution
main() {
    check_env
    
    # Create logs directory
    mkdir -p logs
    
    # Start servers
    start_actions
    sleep 3
    start_rasa
    
    # Health check
    health_check
    
    echo ""
    echo -e "${CYAN}Servers are running:${NC}"
    echo -e "  Rasa API:       http://localhost:$RASA_PORT"
    echo -e "  Custom Channel: http://localhost:$RASA_PORT/webhooks/enhanced_orchestrator"
    echo -e "  Actions:        http://localhost:$ACTIONS_PORT"
    echo ""
    echo -e "${YELLOW}Press Ctrl+C to stop${NC}"
    
    # Wait for processes
    wait
}

main
