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
    $IsVirtualEnvironmentPython = $ResolvedCandidate -match '[\\/](Scripts|bin)[\\/]python(\.exe)?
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
    throw "The selected Python does not have FastAPI/Uvicorn installed: $PythonExe"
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

$PreviousDbPath = $env:NEVZ_DB_PATH
$PreviousDataMode = $env:NEVZ_DATA_MODE
$PreviousPython = $env:NEVZ_PYTHON_EXECUTABLE
$BackendProcess = $null
$BackendOut = Join-Path $env:TEMP 'nevz-demo-backend.stdout.log'
$BackendErr = Join-Path $env:TEMP 'nevz-demo-backend.stderr.log'

try {
    $env:NEVZ_DB_PATH = (Resolve-Path $DemoDb).Path
    $env:NEVZ_DATA_MODE = 'demo'
    $env:NEVZ_PYTHON_EXECUTABLE = $PythonExe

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
}

    if ($IsVirtualEnvironmentPython) {
        $EnvironmentRoot = Split-Path -Parent (Split-Path -Parent $ResolvedCandidate)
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
    throw "The selected Python does not have FastAPI/Uvicorn installed: $PythonExe"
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

$PreviousDbPath = $env:NEVZ_DB_PATH
$PreviousDataMode = $env:NEVZ_DATA_MODE
$PreviousPython = $env:NEVZ_PYTHON_EXECUTABLE
$BackendProcess = $null
$BackendOut = Join-Path $env:TEMP 'nevz-demo-backend.stdout.log'
$BackendErr = Join-Path $env:TEMP 'nevz-demo-backend.stderr.log'

try {
    $env:NEVZ_DB_PATH = (Resolve-Path $DemoDb).Path
    $env:NEVZ_DATA_MODE = 'demo'
    $env:NEVZ_PYTHON_EXECUTABLE = $PythonExe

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
}
