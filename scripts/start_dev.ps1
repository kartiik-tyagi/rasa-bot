# Development Startup Script for Rasa Chatbot Server
# ===================================================
# This script starts all required services for development

param(
    [switch]$ActionsOnly,     # Start only action server
    [switch]$RasaOnly,        # Start only Rasa server
    [switch]$All,             # Start both (default)
    [switch]$Debug,           # Enable debug logging
    [string]$RasaPort = "5005",
    [string]$ActionsPort = "5055"
)

Write-Host "=============================================" -ForegroundColor Cyan
Write-Host "  Rasa Chatbot Server - Development Mode    " -ForegroundColor Cyan
Write-Host "=============================================" -ForegroundColor Cyan

# Set environment
$env:RASA_ENV = "development"
$env:LOG_LEVEL = if ($Debug) { "DEBUG" } else { "INFO" }
$env:RASA_API_URL = "http://localhost:$RasaPort"
$env:CONVERSATION_SERVER_URL = "http://localhost:5000"

# Project root
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

Write-Host ""
Write-Host "Environment:" -ForegroundColor Yellow
Write-Host "  RASA_ENV: $env:RASA_ENV"
Write-Host "  LOG_LEVEL: $env:LOG_LEVEL"
Write-Host "  Rasa Port: $RasaPort"
Write-Host "  Actions Port: $ActionsPort"
Write-Host ""

function Start-ActionServer {
    Write-Host "[INFO] Starting Rasa Action Server..." -ForegroundColor Green
    $actionProcess = Start-Process -FilePath "rasa" -ArgumentList "run", "actions", "--port", $ActionsPort, "--debug" -PassThru -NoNewWindow
    Write-Host "[INFO] Action Server started with PID: $($actionProcess.Id)" -ForegroundColor Green
    return $actionProcess
}

function Start-RasaServer {
    Write-Host "[INFO] Starting Rasa Server..." -ForegroundColor Green
    $rasaProcess = Start-Process -FilePath "rasa" -ArgumentList "run", "--enable-api", "--cors", "*", "--port", $RasaPort, "--debug" -PassThru -NoNewWindow
    Write-Host "[INFO] Rasa Server started with PID: $($rasaProcess.Id)" -ForegroundColor Green
    return $rasaProcess
}

try {
    if ($ActionsOnly) {
        $actionProc = Start-ActionServer
        Write-Host ""
        Write-Host "[INFO] Action Server running. Press Ctrl+C to stop." -ForegroundColor Cyan
        Wait-Process -Id $actionProc.Id
    }
    elseif ($RasaOnly) {
        $rasaProc = Start-RasaServer
        Write-Host ""
        Write-Host "[INFO] Rasa Server running. Press Ctrl+C to stop." -ForegroundColor Cyan
        Wait-Process -Id $rasaProc.Id
    }
    else {
        # Start both
        $actionProc = Start-ActionServer
        Start-Sleep -Seconds 3
        $rasaProc = Start-RasaServer
        
        Write-Host ""
        Write-Host "[INFO] Both servers running. Press Ctrl+C to stop." -ForegroundColor Cyan
        Write-Host ""
        Write-Host "Endpoints:" -ForegroundColor Yellow
        Write-Host "  Rasa API:      http://localhost:$RasaPort" -ForegroundColor White
        Write-Host "  Custom Channel: http://localhost:$RasaPort/webhooks/enhanced_orchestrator" -ForegroundColor White
        Write-Host "  Actions API:    http://localhost:$ActionsPort/webhook" -ForegroundColor White
        Write-Host "  Admin API:      http://localhost:$RasaPort/webhooks/enhanced_orchestrator/admin" -ForegroundColor White
        Write-Host ""
        
        # Wait for any to exit
        while ($true) {
            if ($actionProc.HasExited -or $rasaProc.HasExited) {
                Write-Host "[WARN] A server has stopped!" -ForegroundColor Yellow
                break
            }
            Start-Sleep -Seconds 1
        }
    }
}
catch {
    Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red
}
finally {
    Write-Host "[INFO] Shutting down..." -ForegroundColor Yellow
    if ($actionProc -and -not $actionProc.HasExited) {
        Stop-Process -Id $actionProc.Id -Force -ErrorAction SilentlyContinue
    }
    if ($rasaProc -and -not $rasaProc.HasExited) {
        Stop-Process -Id $rasaProc.Id -Force -ErrorAction SilentlyContinue
    }
    Write-Host "[INFO] Shutdown complete." -ForegroundColor Green
}
