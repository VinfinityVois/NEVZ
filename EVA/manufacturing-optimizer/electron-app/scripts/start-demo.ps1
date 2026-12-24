$ErrorActionPreference = 'Stop'

$AppRoot = Split-Path -Parent $PSScriptRoot
$ProjectRoot = Split-Path -Parent $AppRoot
$BackendRoot = Join-Path $ProjectRoot 'python-backend'
$DemoRoot = Join-Path $BackendRoot 'data\demo'
$DemoDb = Join-Path $DemoRoot 'manufacturing_demo.db'
$DemoCalendar = Join-Path $DemoRoot 'production_calendar.json'

function Test-Port8000 {
    try {
        return [bool](Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1)
    }
    catch {
        $client = [System.Net.Sockets.TcpClient]::new()
        try {
            $client.Connect('127.0.0.1', 8000)
            return $true
        }
        catch {
            return $false
        }
        finally {
            $client.Dispose()
        }
    }
}


function Test-PortInUse([int]$Port) {
    try {
        return [bool](Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1)
    }
    catch {
        $client = [System.Net.Sockets.TcpClient]::new()
        try {
            $client.Connect('127.0.0.1', $Port)
            return $true
        }
        catch {
            return $false
        }
        finally {
            $client.Dispose()
        }
    }
}

function Test-OllamaApi {
    try {
        $null = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2
        return $true
    }
    catch {
        return $false
    }
}

function Start-OllamaForDemo {
    $Provider = if ([string]::IsNullOrWhiteSpace($env:NEVZ_QWEN_PROVIDER)) { 'ollama' } else { $env:NEVZ_QWEN_PROVIDER.Trim().ToLowerInvariant() }
    if ($Provider -ne 'ollama') { return }

    if (Test-OllamaApi) {
        Write-Host 'Ollama is already responding on 127.0.0.1:11434.' -ForegroundColor Green
    }
    elseif (Test-PortInUse 11434) {
        Write-Warning 'Port 11434 is occupied, but Ollama API did not answer. Qwen will remain unavailable; inspect the process using this port.'
        return
    }
    else {
        $OllamaCommand = Get-Command ollama -ErrorAction SilentlyContinue
        if (-not $OllamaCommand) {
            Write-Warning 'Ollama executable was not found in PATH. NEVZ will start, but local Qwen requires Ollama.'
            return
        }

        $OllamaLogPrefix = Join-Path $env:TEMP ('nevz-ollama-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
        $OllamaOut = $OllamaLogPrefix + '.stdout.log'
        $OllamaErr = $OllamaLogPrefix + '.stderr.log'
        Write-Host 'Starting the installed local Ollama service (no model downloads)...' -ForegroundColor Cyan
        try {
            $null = Start-Process -FilePath $OllamaCommand.Source -ArgumentList @('serve') -WindowStyle Hidden -PassThru -RedirectStandardOutput $OllamaOut -RedirectStandardError $OllamaErr
        }
        catch {
            Write-Warning ('Could not start Ollama: ' + $_.Exception.Message)
            return
        }

        $Ready = $false
        for ($Attempt = 1; $Attempt -le 12; $Attempt++) {
            if (Test-OllamaApi) { $Ready = $true; break }
            Start-Sleep -Seconds 1
        }
        if (-not $Ready) {
            Write-Warning "Ollama did not become ready. Logs: $OllamaOut and $OllamaErr. NEVZ will continue without Qwen."
            return
        }
    }

    try {
        $Tags = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 3
        $Installed = @($Tags.models | ForEach-Object {
            if ($_.name) { [string]$_.name } elseif ($_.model) { [string]$_.model }
        })
        $ExpectedModel = if ([string]::IsNullOrWhiteSpace($env:NEVZ_QWEN_MODEL)) { 'qwen2.5:3b' } else { $env:NEVZ_QWEN_MODEL.Trim() }
        if ($Installed -notcontains $ExpectedModel) {
            Write-Warning "Ollama is running, but '$ExpectedModel' is not installed. Install it manually with: ollama pull $ExpectedModel"
        }
        else {
            Write-Host "Qwen model found: $ExpectedModel" -ForegroundColor Green
        }
    }
    catch {
        Write-Warning ('Ollama responded, but model discovery failed: ' + $_.Exception.Message)
    }
}

if (Test-Port8000) {
    throw 'Port 8000 is already in use. Stop the other API before starting the isolated demo stack.'
}

$PythonExe = $null
$PythonCandidates = @()
if ($env:NEVZ_PYTHON_EXECUTABLE) {
    $PythonCandidates += $env:NEVZ_PYTHON_EXECUTABLE
}
$PythonCandidates += @(
    (Join-Path $BackendRoot '.venv311\Scripts\python.exe'),
    (Join-Path $BackendRoot '.venv\Scripts\python.exe'),
    (Join-Path $BackendRoot '.venv-build\Scripts\python.exe'),
    (Join-Path $ProjectRoot '.venv\Scripts\python.exe')
)

foreach ($Candidate in $PythonCandidates) {
    if (-not (Test-Path $Candidate)) { continue }
    $ResolvedCandidate = (Resolve-Path $Candidate).Path
    $CandidateDirectory = Split-Path -Parent $ResolvedCandidate
    $CandidateDirectoryName = Split-Path -Leaf $CandidateDirectory
    $IsVirtualEnvironmentPython = $CandidateDirectoryName -match '^(?i:Scripts|bin)$'

    if ($IsVirtualEnvironmentPython) {
        $EnvironmentRoot = Split-Path -Parent $CandidateDirectory
        if (-not (Test-Path (Join-Path $EnvironmentRoot 'pyvenv.cfg'))) {
            Write-Warning "Skipping broken virtual environment (pyvenv.cfg missing): $ResolvedCandidate"
            continue
        }
    }

    $PythonExe = $ResolvedCandidate
    break
}

if (-not $PythonExe) {
    $PythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($PythonCommand) {
        $PythonExe = $PythonCommand.Source
    }
}
if (-not $PythonExe) {
    throw 'Python was not found. Create python-backend\.venv311 or install Python and add it to PATH.'
}

& $PythonExe --version
if ($LASTEXITCODE -ne 0) {
    throw "Python executable failed: $PythonExe"
}
& $PythonExe -c "import fastapi, uvicorn; print('FastAPI/Uvicorn: OK')"
if ($LASTEXITCODE -ne 0) {
    throw "The selected Python does not have FastAPI/Uvicorn installed: $PythonExe. Repair the environment with: py -3.11 -m venv .venv311; .\.venv311\Scripts\python.exe -m pip install -r .\requirements.txt"
}

New-Item -ItemType Directory -Force -Path $DemoRoot | Out-Null
if (-not (Test-Path $DemoDb) -or -not (Test-Path $DemoCalendar)) {
    if (Test-Path $DemoDb) {
        throw "Demo database/calendar pair is incomplete. Inspect $DemoRoot; the script will not overwrite existing data."
    }
    Write-Host 'Creating isolated synthetic NEVZ demo database...' -ForegroundColor Cyan
    Push-Location $BackendRoot
    try {
        & $PythonExe '.\scripts\create_demo_database.py'
        if ($LASTEXITCODE -ne 0) {
            throw 'Synthetic database generation failed.'
        }
    }
    finally {
        Pop-Location
    }
}

if (-not (Test-Path $DemoDb) -or -not (Test-Path $DemoCalendar)) {
    throw 'A complete demo database/calendar pair was not created.'
}

# Enrich only the isolated synthetic demo database. The helper validates
# demo_metadata.dataset_type and makes a one-time backup before its first edit.
Write-Host "Demo Python: $PythonExe" -ForegroundColor DarkGray
Write-Host 'Preparing demo operation states, brigade groups and 7-day staff schedule...' -ForegroundColor Cyan
Push-Location $BackendRoot
try {
    & $PythonExe '.\scripts\enrich_demo_database.py' --db $DemoDb
    if ($LASTEXITCODE -ne 0) {
        throw 'Demo data enrichment failed. The previous database is preserved in its backup.'
    }
}
finally {
    Pop-Location
}

# Start the installed local Ollama service when needed; never download weights on app startup.
Start-OllamaForDemo

$PreviousDbPath = $env:NEVZ_DB_PATH
$PreviousDataMode = $env:NEVZ_DATA_MODE
$PreviousPython = $env:NEVZ_PYTHON_EXECUTABLE
$PreviousExternalApi = $env:NEVZ_EXTERNAL_API
$BackendProcess = $null
$BackendOut = Join-Path $env:TEMP 'nevz-demo-backend.stdout.log'
$BackendErr = Join-Path $env:TEMP 'nevz-demo-backend.stderr.log'

try {
    $env:NEVZ_DB_PATH = (Resolve-Path $DemoDb).Path
    $env:NEVZ_DATA_MODE = 'demo'
    $env:NEVZ_PYTHON_EXECUTABLE = $PythonExe
    # PowerShell owns the demo API process. Electron must reuse it and never
    # try to spawn a second Uvicorn instance on the same port.
    $env:NEVZ_EXTERNAL_API = '1'

    Write-Host "Demo database: $env:NEVZ_DB_PATH" -ForegroundColor Green
    $BackendProcess = Start-Process -FilePath $PythonExe -ArgumentList @('-m', 'uvicorn', 'api:app', '--host', '127.0.0.1', '--port', '8000') -WorkingDirectory $BackendRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput $BackendOut -RedirectStandardError $BackendErr

    $ApiReady = $false
    for ($Attempt = 1; $Attempt -le 60; $Attempt++) {
        if ($BackendProcess.HasExited) {
            $OutText = if (Test-Path $BackendOut) { Get-Content $BackendOut -Raw } else { '' }
            $ErrText = if (Test-Path $BackendErr) { Get-Content $BackendErr -Raw } else { '' }
            throw ("NEVZ backend exited early." + [Environment]::NewLine + $OutText + [Environment]::NewLine + $ErrText)
        }
        try {
            $Health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 2
            if ($Health.status -eq 'healthy' -or $Health.status -eq 'ok') {
                $HealthOperations = [int]$Health.operations
                $HealthBrigades = [int]$Health.brigades
                $HealthWorkers = [int]$Health.workers
                if ($HealthOperations -le 0) {
                    throw 'Demo API is healthy but returned 0 operations. Check NEVZ_DB_PATH before opening Electron.'
                }
                Write-Host ("Demo API database verified: operations={0}, brigades={1}, workers={2}" -f $HealthOperations, $HealthBrigades, $HealthWorkers) -ForegroundColor Green
                $ApiReady = $true
                break
            }
        }
        catch { }
        Start-Sleep -Seconds 1
    }
    if (-not $ApiReady) {
        $ErrText = if (Test-Path $BackendErr) { Get-Content $BackendErr -Raw } else { '' }
        throw ("NEVZ API did not become ready." + [Environment]::NewLine + $ErrText)
    }

    Write-Host 'Backend is ready. Starting Electron in demo mode...' -ForegroundColor Green
    Push-Location $AppRoot
    try {
        npm start
        if ($LASTEXITCODE -ne 0) {
            throw "Electron exited with code $LASTEXITCODE"
        }
    }
    finally {
        Pop-Location
    }
}
finally {
    if ($BackendProcess -and -not $BackendProcess.HasExited) {
        Stop-Process -Id $BackendProcess.Id -Force -ErrorAction SilentlyContinue
        Wait-Process -Id $BackendProcess.Id -Timeout 5 -ErrorAction SilentlyContinue
    }
    $env:NEVZ_DB_PATH = $PreviousDbPath
    $env:NEVZ_DATA_MODE = $PreviousDataMode
    $env:NEVZ_PYTHON_EXECUTABLE = $PreviousPython
    $env:NEVZ_EXTERNAL_API = $PreviousExternalApi
}
