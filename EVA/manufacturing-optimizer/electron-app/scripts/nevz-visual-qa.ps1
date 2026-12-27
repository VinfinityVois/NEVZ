$ErrorActionPreference = 'Stop'

function Write-Section([string]$Message) {
    Write-Host ([Environment]::NewLine + "=== $Message ===") -ForegroundColor Cyan
}

function New-QaPassword {
    $bytes = New-Object byte[] 24
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($bytes)
    }
    finally {
        $rng.Dispose()
    }
    return ([Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', 'Q').Replace('/', 'Z') + '!')
}

function Test-PortListening([int]$Port) {
    try {
        $listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
        return [bool]$listener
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

$AppRoot = Split-Path -Parent $PSScriptRoot
$ProjectRoot = Split-Path -Parent $AppRoot
$RepoRoot = (Resolve-Path (Join-Path $ProjectRoot '..\..')).Path
$BackendRoot = Join-Path $ProjectRoot 'python-backend'

if (-not (Test-Path (Join-Path $AppRoot 'package.json'))) {
    throw "Run this script from the NEVZ checkout. App folder not found: $AppRoot"
}

Write-Section 'Preflight'
if (Test-PortListening 8000) {
    throw 'Port 8000 is already listening. Stop the other NEVZ/API instance first; QA mode refuses to reuse it.'
}

$PythonCandidates = @(
    (Join-Path $BackendRoot '.venv-build\Scripts\python.exe'),
    (Join-Path $BackendRoot '.venv\Scripts\python.exe'),
    (Join-Path $ProjectRoot '.venv\Scripts\python.exe')
)
$PythonExe = $PythonCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $PythonExe) {
    $PythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($PythonCommand) {
        $PythonExe = $PythonCommand.Source
    }
}
if (-not $PythonExe) {
    throw 'Python was not found. Create/activate the backend virtual environment first.'
}

$PythonCheck = & $PythonExe -c "import fastapi, uvicorn; print('Python backend dependencies: OK')"
if ($LASTEXITCODE -ne 0) {
    throw "The selected Python does not have FastAPI/Uvicorn installed: $PythonExe"
}
Write-Host $PythonCheck -ForegroundColor Green
Write-Host "Python: $PythonExe"

$ElectronExe = Join-Path $AppRoot 'node_modules\electron\dist\electron.exe'
if (-not (Test-Path $ElectronExe)) {
    Write-Section 'Install Electron dependencies'
    Push-Location $AppRoot
    try {
        & npm ci
        if ($LASTEXITCODE -ne 0) {
            throw 'npm ci failed.'
        }
    }
    finally {
        Pop-Location
    }
}
if (-not (Test-Path $ElectronExe)) {
    throw "Electron executable was not found: $ElectronExe"
}

Write-Section 'Prepare isolated synthetic data'
$DemoRoot = Join-Path $BackendRoot 'data\demo'
$DemoDb = Join-Path $DemoRoot 'manufacturing_demo.db'
$DemoCalendar = Join-Path $DemoRoot 'production_calendar.json'
$DemoDbExists = Test-Path $DemoDb
$DemoCalendarExists = Test-Path $DemoCalendar

if (-not $DemoDbExists -and -not $DemoCalendarExists) {
    Push-Location $BackendRoot
    try {
        & $PythonExe (Join-Path $BackendRoot 'scripts\create_demo_database.py')
        if ($LASTEXITCODE -ne 0) {
            throw 'Could not create the synthetic demo database.'
        }
    }
    finally {
        Pop-Location
    }
}
elseif ($DemoDbExists -and $DemoCalendarExists) {
    Write-Host 'An existing demo database/calendar pair was found. It will be copied without modification.'
}
else {
    throw 'The demo database and calendar are incomplete. Restore the matching pair manually; the QA script will not overwrite either file.'
}

if (-not (Test-Path $DemoDb) -or -not (Test-Path $DemoCalendar)) {
    throw "A complete demo database/calendar pair was not found in $DemoRoot"
}

$QaRoot = Join-Path $env:TEMP ('NEVZ-Visual-QA-' + [Guid]::NewGuid().ToString('N'))
$UserDataRoot = Join-Path $QaRoot 'electron-user-data'
$QaDb = Join-Path $QaRoot 'manufacturing.db'
New-Item -ItemType Directory -Path $QaRoot, $UserDataRoot -Force | Out-Null
Copy-Item $DemoDb $QaDb -Force
if (Test-Path $DemoCalendar) {
    Copy-Item $DemoCalendar (Join-Path $QaRoot 'production_calendar.json') -Force
}

$AdminPassword = New-QaPassword
$WorkerPassword = New-QaPassword
$BrigadierPassword = New-QaPassword

$SeedScript = @'
import sqlite3
import sys
from password_security import hash_password

db_path, worker_password, brigadier_password = sys.argv[1:4]
with sqlite3.connect(db_path) as conn:
    rows = conn.execute("SELECT id FROM workers ORDER BY id LIMIT 2").fetchall()
    if len(rows) < 2:
        raise SystemExit("Synthetic demo database must contain at least two workers.")
    brigadier_id = rows[0][0]
    worker_id = rows[1][0]

    conn.execute(
        "UPDATE workers SET login=?, password=?, is_brigadier=0 WHERE id=?",
        ("qa-worker", hash_password(worker_password), worker_id),
    )
    conn.execute(
        "UPDATE workers SET login=?, password=?, is_brigadier=1 WHERE id=?",
        ("qa-brigadier", hash_password(brigadier_password), brigadier_id),
    )
    conn.commit()

print("QA worker and brigadier accounts seeded with PBKDF2 password hashes.")
'@

Write-Section 'Seed temporary QA accounts'
$SeedScriptPath = Join-Path $QaRoot 'seed-qa-users.py'
Set-Content -Path $SeedScriptPath -Value $SeedScript -Encoding utf8
$PreviousPythonPath = $env:PYTHONPATH
if ([string]::IsNullOrWhiteSpace($PreviousPythonPath)) {
    $env:PYTHONPATH = $BackendRoot
} else {
    $env:PYTHONPATH = $BackendRoot + [IO.Path]::PathSeparator + $PreviousPythonPath
}
Push-Location $BackendRoot
try {
    & $PythonExe $SeedScriptPath $QaDb $WorkerPassword $BrigadierPassword
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not seed the temporary QA accounts.'
    }
}
finally {
    if ($null -eq $PreviousPythonPath) {
        Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
    } else {
        $env:PYTHONPATH = $PreviousPythonPath
    }
    Pop-Location
}

$VenvScripts = Split-Path -Parent $PythonExe
if ((Split-Path -Leaf $VenvScripts) -ieq 'Scripts') {
    $env:PATH = $VenvScripts + [IO.Path]::PathSeparator + $env:PATH
}

Push-Location $BackendRoot
try {
    $AdminPasswordHash = & $PythonExe -c "from password_security import hash_password; import sys; print(hash_password(sys.argv[1]))" $AdminPassword
    if ($LASTEXITCODE -ne 0 -or -not $AdminPasswordHash) {
        throw 'Could not hash the temporary admin password.'
    }
}
finally {
    Pop-Location
}

$env:NEVZ_UI_QA = '1'
$env:NEVZ_UI_QA_DB_PATH = $QaDb
$env:NEVZ_ADMIN_PASSWORD = ''
$env:NEVZ_ADMIN_PASSWORD_HASH = $AdminPasswordHash
$env:NEVZ_TEST_ADMIN_PASSWORD = $AdminPassword

Write-Section 'Start isolated Electron instance'
$StdoutLog = Join-Path $QaRoot 'electron.stdout.log'
$StderrLog = Join-Path $QaRoot 'electron.stderr.log'
$Arguments = '"." --user-data-dir="' + $UserDataRoot + '"'
$ElectronProcess = Start-Process -FilePath $ElectronExe -ArgumentList $Arguments -WorkingDirectory $AppRoot -RedirectStandardOutput $StdoutLog -RedirectStandardError $StderrLog -PassThru

Write-Host "Electron PID: $($ElectronProcess.Id)"
Write-Host 'Waiting for the local API health endpoint...'

$ApiReady = $false
for ($Attempt = 0; $Attempt -lt 60; $Attempt++) {
    if ($ElectronProcess.HasExited) {
        if (Test-Path $StderrLog) { Get-Content $StderrLog -Tail 40 }
        if (Test-Path $StdoutLog) { Get-Content $StdoutLog -Tail 40 }
        throw "Electron exited early with code $($ElectronProcess.ExitCode)."
    }

    try {
        $Health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 2
        if ($Health.status -in @('healthy', 'ok')) {
            $ApiReady = $true
            break
        }
    }
    catch {
        Start-Sleep -Seconds 1
    }
}
if (-not $ApiReady) {
    if (Test-Path $StderrLog) { Get-Content $StderrLog -Tail 60 }
    if (Test-Path $StdoutLog) { Get-Content $StdoutLog -Tail 60 }
    throw 'The API did not become healthy. See the Electron logs in the QA folder.'
}

function Test-QaLogin([string]$Login, [string]$Password, [string]$ExpectedRole) {
    $Body = @{ login = $Login; password = $Password } | ConvertTo-Json -Compress
    $Response = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/auth/login' -Method Post -ContentType 'application/json' -Body $Body
    if (-not $Response.success -or -not $Response.token) {
        throw "Login smoke test failed for $Login."
    }
    if ($ExpectedRole -and $Response.user.role -ne $ExpectedRole) {
        throw "Unexpected role for $Login. Expected $ExpectedRole; got $($Response.user.role)."
    }
}

Write-Section 'Verify all three QA accounts'
Test-QaLogin 'admin' $AdminPassword 'admin'
Test-QaLogin 'qa-worker' $WorkerPassword 'worker'
Test-QaLogin 'qa-brigadier' $BrigadierPassword 'brigadier'

Write-Host ''
Write-Host 'NEVZ visual QA is running with a temporary synthetic database.' -ForegroundColor Green
Write-Host "Admin:     admin         / $AdminPassword"
Write-Host "Worker:    qa-worker     / $WorkerPassword"
Write-Host "Brigadier: qa-brigadier  / $BrigadierPassword"
Write-Host ''
Write-Host 'The windows are resizable, browser zoom is set to 100%, and DevTools are enabled only in this QA process.'
Write-Host 'Check both themes and resize each role window to approximately 1366, 1024, 800, 600 and 390 px wide.'
Write-Host 'Inspect dashboard, operations, graph, Gantt, messages/requests, settings, worker tasks, and brigadier dashboard.'
Write-Host "QA data and logs: $QaRoot"
Write-Host 'Close the Electron window when finished. The original manufacturing.db is not used by this QA run.'
