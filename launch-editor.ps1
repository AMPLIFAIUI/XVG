# Launch XVG Editor on a specific port (default 8000)
# - Refuses to start if the requested port is already in use
# - Starts the Node static server with proper WASM headers
# - Handles Ctrl+C to stop the server started by this script

param(
    [int]$Port = 8000
)

# Function to check whether the requested port already has a listener
function Test-PortInUse {
    param([int]$PortNumber)
    try {
        return [bool](Get-NetTCPConnection -LocalPort $PortNumber -State Listen -ErrorAction SilentlyContinue)
    } catch {
        throw "Could not check whether port $PortNumber is available: $($_.Exception.Message)"
    }
}

Write-Host "Starting XVG Editor on port $Port..." -ForegroundColor Cyan
Write-Host "Press Ctrl+C to stop the server started by this script" -ForegroundColor Gray

# Move to editor directory (relative to this script)
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$editorDir = Join-Path $scriptDir "xvg-editor"
Set-Location $editorDir

if (Test-PortInUse -PortNumber $Port) {
    throw "Port $Port is already in use. No process was stopped; choose a different port or stop it yourself."
}

# Ensure Node is available
try { node -v | Out-Null } catch { throw "Node.js is required but not found in PATH." }

# Start server with port env var
$env:PORT = $Port
Write-Host "Launching server (node pkg/server.js) on http://localhost:$Port" -ForegroundColor Green

try {
    # Start the server in background
    $serverJob = Start-Job -ScriptBlock {
        param($port, $editorDir)
        Set-Location $editorDir
        $env:PORT = $port
        node pkg/server.js
    } -ArgumentList $Port, $editorDir

    # Wait a moment for server to start
    Start-Sleep -Seconds 2

    # Open default browser
    $url = "http://localhost:$Port"
    Write-Host "Opening default browser at $url..." -ForegroundColor Green
    try {
        Start-Process $url
    } catch {
        Write-Host "Warning: Could not launch browser automatically. Please open $url manually." -ForegroundColor Yellow
    }

    # Wait for server job to complete (keep script running)
    Write-Host "Server is running. Press Ctrl+C to stop and cleanup..." -ForegroundColor Gray
    Wait-Job $serverJob | Out-Null

} catch [System.Management.Automation.PipelineStoppedException] {
    # Handle Ctrl+C gracefully
    Write-Host "`nReceived Ctrl+C, shutting down server..." -ForegroundColor Yellow
} catch {
    # Handle other exceptions
    Write-Host "`nError occurred: $($_.Exception.Message)" -ForegroundColor Red
} finally {
    # Stop only the background job created by this script; never kill an unrelated port owner
    Write-Host "Performing cleanup..." -ForegroundColor Cyan

    # Also stop the background job if it exists
    if ($serverJob -and (Get-Job -Id $serverJob.Id -ErrorAction SilentlyContinue)) {
        Write-Host "Stopping server job..." -ForegroundColor Gray
        Stop-Job $serverJob -ErrorAction SilentlyContinue
        Remove-Job $serverJob -ErrorAction SilentlyContinue
    }

    Write-Host "Cleanup complete. Goodbye!" -ForegroundColor Green
}
