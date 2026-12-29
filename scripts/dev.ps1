param(
    [ValidateSet("demo", "self_hosted")]
    [string]$AppMode = "demo",

    [string]$PgContainerName = "invest-kongming-pg-dev",

    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$DefaultDatabaseUrl = "postgresql+psycopg://postgres:postgres@localhost:5432/invest_kongming"
$DatabaseUrl = if ($env:DATABASE_URL) { $env:DATABASE_URL } else { $DefaultDatabaseUrl }

function Require-Command {
    param([string]$Name)
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Required command not found in PATH: $Name"
    }
}

function Wait-HttpReady {
    param(
        [string]$Url,
        [int]$TimeoutSeconds = 25
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 500) {
                return $true
            }
        } catch {
            Start-Sleep -Milliseconds 500
        }
    }
    return $false
}

function Test-DockerReady {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $null = docker info 2>&1
        return ($LASTEXITCODE -eq 0)
    } finally {
        $ErrorActionPreference = $prev
    }
}

function Ensure-DockerRunning {
    param([int]$TimeoutSeconds = 120)

    if (Test-DockerReady) {
        return
    }

    $candidates = @(
        (Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe"),
        (Join-Path $env:LOCALAPPDATA "Docker\Docker Desktop.exe")
    ) | Where-Object { $_ -and (Test-Path $_) }

    $dockerDesktopExe = $candidates | Select-Object -First 1
    if (-not $dockerDesktopExe) {
        throw "Docker daemon is not running and Docker Desktop.exe was not found. Please start Docker Desktop manually and try again."
    }

    if (-not (Get-Process -Name "Docker Desktop" -ErrorAction SilentlyContinue)) {
        Write-Host "[dev] Docker daemon is not running. Launching Docker Desktop..." -ForegroundColor Yellow
        Start-Process -FilePath $dockerDesktopExe
    } else {
        Write-Host "[dev] Docker Desktop is starting. Waiting for Docker daemon..." -ForegroundColor Yellow
    }

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $elapsed = 0
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 2
        $elapsed += 2
        if (Test-DockerReady) {
            Write-Host "[dev] Docker daemon is ready (${elapsed}s)." -ForegroundColor Green
            return
        }
        if ($elapsed % 10 -eq 0) {
            Write-Host "[dev] Still waiting for Docker daemon (${elapsed}s/${TimeoutSeconds}s)..." -ForegroundColor DarkYellow
        }
    }

    throw "Timed out waiting for Docker Desktop daemon to become ready (${TimeoutSeconds}s). Please check Docker Desktop and try again."
}

function Ensure-BackendVenv {
    param([string]$Dir)

    $venvDir = Join-Path $Dir ".venv"
    $activatePath = Join-Path $venvDir "Scripts\activate"
    if (-not (Test-Path $activatePath)) {
        return
    }

    $match = Select-String -Path $activatePath -Pattern "^VIRTUAL_ENV='(.+)'$" | Select-Object -First 1
    if ($match) {
        $recordedPath = $match.Matches[0].Groups[1].Value.TrimEnd('\', '/')
        $expectedPath = $venvDir.TrimEnd('\', '/')
        if ($recordedPath -ine $expectedPath) {
            Write-Host "[dev] Detected relocated backend .venv (was '$recordedPath'). Rebuilding with uv sync..." -ForegroundColor Yellow
            Remove-Item -Recurse -Force $venvDir
            Push-Location $Dir
            try {
                uv sync
                if ($LASTEXITCODE -ne 0) {
                    throw "Failed to rebuild backend virtual environment with uv sync."
                }
            } finally {
                Pop-Location
            }
        }
    }
}

Write-Host "[dev] Checking required tools (docker, uv, npm)..." -ForegroundColor Cyan
Require-Command "docker"
Require-Command "uv"
Require-Command "npm"

Write-Host "[dev] Checking Docker daemon..." -ForegroundColor Cyan
Ensure-DockerRunning -TimeoutSeconds 120

Write-Host "[dev] Ensuring PostgreSQL container '$PgContainerName' is running..." -ForegroundColor Cyan
$containerInfo = docker ps -a --filter "name=^/$PgContainerName$" --format "{{.Names}}|{{.State}}"
if (-not $containerInfo) {
    Write-Host "[dev] Creating PostgreSQL 16 container '$PgContainerName'..." -ForegroundColor Yellow
    docker run -d --name $PgContainerName `
        -e POSTGRES_USER=postgres `
        -e POSTGRES_PASSWORD=postgres `
        -e POSTGRES_DB=invest_kongming `
        -p 127.0.0.1:5432:5432 `
        postgres:16-alpine | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create PostgreSQL container '$PgContainerName'."
    }
} elseif ($containerInfo -notmatch "\|running$") {
    Write-Host "[dev] Starting existing container '$PgContainerName'..." -ForegroundColor Yellow
    docker start $PgContainerName | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to start PostgreSQL container '$PgContainerName'."
    }
} else {
    Write-Host "[dev] Container '$PgContainerName' is already running." -ForegroundColor Green
}

Write-Host "[dev] Waiting for PostgreSQL to accept connections..." -ForegroundColor Cyan
$pgReady = $false
for ($i = 0; $i -lt 30; $i++) {
    $null = docker exec $PgContainerName pg_isready -U postgres -d invest_kongming 2>&1
    if ($LASTEXITCODE -eq 0) {
        $pgReady = $true
        break
    }
    Start-Sleep -Seconds 1
}
if (-not $pgReady) {
    throw "Timed out waiting for PostgreSQL container '$PgContainerName' to become ready."
}

Ensure-BackendVenv -Dir $BackendDir

Write-Host "[dev] Running Alembic migrations (alembic upgrade head)..." -ForegroundColor Cyan
Push-Location $BackendDir
try {
    $env:DATABASE_URL = $DatabaseUrl
    uv run alembic upgrade head
    if ($LASTEXITCODE -ne 0) {
        throw "Alembic migration failed."
    }
} finally {
    Pop-Location
}

if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    Write-Host "[dev] Installing frontend dependencies (npm ci)..." -ForegroundColor Yellow
    Push-Location $FrontendDir
    try {
        npm ci
        if ($LASTEXITCODE -ne 0) {
            throw "Frontend npm ci failed."
        }
    } finally {
        Pop-Location
    }
}

$escapedBackendDir = $BackendDir.Replace("'", "''")
$escapedFrontendDir = $FrontendDir.Replace("'", "''")
$escapedDbUrl = $DatabaseUrl.Replace("'", "''")

$backendCmd = @"
`$Host.UI.RawUI.WindowTitle = 'Invest Kongming Backend ($AppMode) :8000'
Set-Location '$escapedBackendDir'
`$env:ENV = 'dev'
`$env:APP_MODE = '$AppMode'
`$env:DATABASE_URL = '$escapedDbUrl'
Write-Host '[backend] Starting FastAPI with --reload (ENV=dev, APP_MODE=$AppMode)...' -ForegroundColor Cyan
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
"@

$frontendCmd = @"
`$Host.UI.RawUI.WindowTitle = 'Invest Kongming Frontend :5173'
Set-Location '$escapedFrontendDir'
Write-Host '[frontend] Starting Vite dev server (HMR)...' -ForegroundColor Cyan
npm run dev
"@

Write-Host "[dev] Launching backend window (http://127.0.0.1:8000, APP_MODE=$AppMode)..." -ForegroundColor Cyan
Start-Process powershell.exe -ArgumentList @("-NoExit", "-NoProfile", "-Command", $backendCmd)

Write-Host "[dev] Launching frontend window (http://127.0.0.1:5173)..." -ForegroundColor Cyan
Start-Process powershell.exe -ArgumentList @("-NoExit", "-NoProfile", "-Command", $frontendCmd)

Write-Host "[dev] Waiting for backend and frontend servers to become ready..." -ForegroundColor Cyan
$backendUp = Wait-HttpReady -Url "http://127.0.0.1:8000/health" -TimeoutSeconds 25
$frontendUp = Wait-HttpReady -Url "http://127.0.0.1:5173" -TimeoutSeconds 25

Write-Host ""
Write-Host "==========================================" -ForegroundColor Green
Write-Host " Invest Kongming Local Dev Ready ($AppMode)" -ForegroundColor Green
Write-Host " Frontend (HMR): http://127.0.0.1:5173" -ForegroundColor Green
Write-Host " Backend Docs:   http://127.0.0.1:8000/docs" -ForegroundColor Green
Write-Host "==========================================" -ForegroundColor Green
Write-Host "Edit files in frontend/src/ or backend/app/ and save to see changes immediately."
Write-Host "Close the two launched PowerShell windows (or press Ctrl+C in each) to stop."

if (-not $NoBrowser) {
    if ($frontendUp) {
        Start-Process "http://127.0.0.1:5173"
    } else {
        Write-Host "[warn] Frontend did not respond within timeout; check the Frontend window and open http://127.0.0.1:5173 manually." -ForegroundColor Yellow
    }
}
if (-not $backendUp) {
    Write-Host "[warn] Backend /health did not respond within timeout; check the Backend window for errors." -ForegroundColor Yellow
}
