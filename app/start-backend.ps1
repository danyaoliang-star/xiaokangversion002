param(
    [switch]$LocalNetwork,
    [switch]$BuildWeb,
    [ValidateRange(1024, 65535)][int]$Port = 8000
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$sha = [Security.Cryptography.SHA256]::Create()
try {
    $projectId = [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($PSScriptRoot.ToLowerInvariant()))).Replace('-', '')
} finally {
    $sha.Dispose()
}
$mutex = New-Object System.Threading.Mutex($false, "Local\Jiahe_$projectId")
$ownsMutex = $false
try {
    try { $ownsMutex = $mutex.WaitOne(0) }
    catch [System.Threading.AbandonedMutexException] { $ownsMutex = $true }
    if (-not $ownsMutex) {
        Write-Host 'Family Health is already running or starting for this project.'
        return
    }
    $listener = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
    if ($listener) {
        $health = try { Invoke-RestMethod "http://127.0.0.1:$Port/api/v1/health" -TimeoutSec 2 } catch { $null }
        if ($health.service -eq 'jiahe') {
            Write-Host "Family Health is already running at http://127.0.0.1:$Port"
            return
        }
        throw "Port $Port is already in use. Stop its current process before starting Family Health."
    }
    if ($BuildWeb) {
        if (-not (Test-Path -LiteralPath 'node_modules')) {
            & npm.cmd ci
            if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency installation failed.' }
        }
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
    }
    if (Test-Path -LiteralPath '.env') {
        foreach ($line in Get-Content -LiteralPath '.env' -Encoding UTF8) {
            if ($line -match '^\s*(OPENAI_API_KEY|OPENAI_MODEL|OPENAI_API_BASE|ASSISTANT_API_KEY|ASSISTANT_MODEL|ASSISTANT_API_BASE)\s*=(.*)$') {
                [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2].Trim().Trim('"').Trim("'"), 'Process')
            } elseif ($line -match '^\s*(DATABASE_URL|JIAHE_MYSQL_SERVER|JIAHE_MYSQL_CONFIG|KNOWLEDGE_TOP_K|KNOWLEDGE_LOG|KNOWLEDGE_DEBUG|KNOWLEDGE_EMBEDDING_MODEL|KNOWLEDGE_MODEL_CACHE|KNOWLEDGE_SOURCE_DIR|KNOWLEDGE_VECTOR_MIN_SCORE)\s*=(.*)$' -and
                -not [Environment]::GetEnvironmentVariable($Matches[1], 'Process')) {
                [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2].Trim().Trim('"').Trim("'"), 'Process')
            }
        }
    }
    if ($env:JIAHE_MYSQL_SERVER -and $env:JIAHE_MYSQL_CONFIG -and
        $env:DATABASE_URL -match '^mysql\+pymysql://[^/]+@127\.0\.0\.1:(\d+)/') {
        $mysqlPort = [int]$Matches[1]
        if (-not (Get-NetTCPConnection -State Listen -LocalPort $mysqlPort -ErrorAction SilentlyContinue)) {
            $mysqlServer = Start-Process -FilePath $env:JIAHE_MYSQL_SERVER -WindowStyle Hidden -PassThru `
                -ArgumentList ('"--defaults-file=' + $env:JIAHE_MYSQL_CONFIG + '"')
            for ($attempt = 0; $attempt -lt 20; $attempt++) {
                if (Get-NetTCPConnection -State Listen -LocalPort $mysqlPort -ErrorAction SilentlyContinue) { break }
                if ($mysqlServer.HasExited) { throw 'The project MySQL process exited during startup.' }
                Start-Sleep -Milliseconds 500
            }
            if (-not (Get-NetTCPConnection -State Listen -LocalPort $mysqlPort -ErrorAction SilentlyContinue)) {
                throw "The project MySQL server is not listening on port $mysqlPort."
            }
        }
    }
    $nativePython = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
    if (-not (Test-Path -LiteralPath $nativePython)) { $nativePython = (Get-Command python -ErrorAction Stop).Source }
    $env:PYTHONPATH = Join-Path $PSScriptRoot '.runtime'
    & $nativePython -c "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in ['fastapi', 'sqlalchemy', 'PIL', 'pypdfium2', 'httpx', 'multipart', 'reportlab', 'pymysql', 'cryptography', 'fastembed']) else 1)"
    if ($LASTEXITCODE -ne 0) {
        & $nativePython -m pip install --target .runtime -r backend/requirements.txt
        if ($LASTEXITCODE -ne 0) { throw 'Backend dependency installation failed.' }
    }
    $nativeBindAddress = if ($LocalNetwork) { '0.0.0.0' } else { '127.0.0.1' }
    Write-Host "Family Health is starting at http://127.0.0.1:$Port"
    Write-Host "Emulator address: http://10.0.2.2:$Port"
    & $nativePython -m uvicorn backend.main:app --host $nativeBindAddress --port $Port
    if ($LASTEXITCODE -ne 0) { throw 'Backend startup or execution failed.' }
} finally {
    if ($ownsMutex) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
