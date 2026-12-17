# Windows PowerShell 5.1. All paths resolve from the extracted project, not the caller.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$loopback = 'http://127.0.0.1'

function Test-FreePort([int]$Port) {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $Port)
    try {
        $listener.ExclusiveAddressUse = $true
        $listener.Start()
        return $true
    } catch {
        return $false
    } finally {
        $listener.Stop()
    }
}

function Read-Local([string]$Path) {
    # Only contact loopback; never follow a redirect from another app on a busy port.
    $request = [Net.WebRequest]::Create("${loopback}:$Path")
    $request.Proxy = $null
    $request.AllowAutoRedirect = $false
    $request.Timeout = 1500
    $request.ReadWriteTimeout = 1500
    $response = $request.GetResponse()
    try {
        if ([int]$response.StatusCode -ne 200 -or
            $response.ContentLength -lt 1 -or $response.ContentLength -gt 65536) {
            throw 'Not a simulator response'
        }
        $reader = [IO.StreamReader]::new($response.GetResponseStream())
        return $reader.ReadToEnd()
    } finally {
        $response.Close()
    }
}

function Get-RunningApi([int]$Viewer) {
    try {
        $guide = Read-Local "$Viewer/guide/"
        if ($guide -notmatch 'Open World Simulator guide' -or
            $guide -notmatch 'href="http://127\.0\.0\.1:(\d{1,5})/worlds"') { return }
        $api = [int]$Matches[1]
        if ($api -notin @(8080, 8084, 18084, 28084, 38084)) { return }
        $frame = Read-Local "$Viewer/replay/0" | ConvertFrom-Json
        if ($frame.world -notin @('north-pole-millbrook', 'living-millbrook', 'millbrook-atlas') -or $frame.agent -ne 'juniper') { return }
        if ((Read-Local "$Viewer/") -notmatch 'id="scrub"') { return }
        $worlds = Read-Local "$api/worlds" | ConvertFrom-Json
        if ($worlds.id -contains $frame.world) { return $api }
    } catch {
        # Nothing listening, an unrelated service or the stack is still starting.
        return
    }
}

function Test-Live([int]$Viewer) {
    try {
        $status = Read-Local "$Viewer/live/status" | ConvertFrom-Json
        return ($status.protocol -eq 'millbrook-live-1' -and $status.paused -is [bool])
    } catch {
        return $false
    }
}

function Open-Viewer([int]$Viewer, [int]$Api) {
    Write-Host "Viewer  ${loopback}:$Viewer/"
    Write-Host "Guide   ${loopback}:$Viewer/guide/"
    Write-Host "API     ${loopback}:$Api/worlds"
    try {
        Start-Process -FilePath "${loopback}:$Viewer/"
    } catch {
        Write-Warning 'Could not open a browser. Open the Viewer URL above manually.'
        Read-Host 'Press Enter to continue' | Out-Null
    }
}

function Find-Python {
    $ErrorActionPreference = 'Continue'
    $env:PYTHON_MANAGER_AUTOMATIC_INSTALL = 'false'
    foreach ($name in 'py.exe', 'python.exe', 'python3.exe') {
        $exe = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (!$exe) { continue }
        $prefix = @()
        if ($name -eq 'py.exe') { $prefix = @('-3') }
        $ok = & $exe.Source @prefix -c 'import sys, sqlite3; print(int(sys.version_info >= (3, 11)))' 2>$null
        if ($LASTEXITCODE -eq 0 -and $ok -eq '1') { return @{ Path = $exe.Source; Prefix = $prefix } }
    }
}

function Test-Docker {
    $ErrorActionPreference = 'Continue'
    if (!(Get-Command docker.exe -CommandType Application -ErrorAction SilentlyContinue)) { return $false }
    # Never bring up a stack on a remote Docker context.
    $endpoint = $env:DOCKER_HOST
    if (!$endpoint -or $env:DOCKER_CONTEXT) {
        $endpoint = docker.exe context inspect --format '{{.Endpoints.docker.Host}}' 2>$null
    }
    if (!$endpoint -or $endpoint -notmatch '^npipe://') {
        Write-Warning 'Select a local Docker Desktop context to use Compose.'
        return $false
    }
    docker.exe compose version 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) { return $false }

    $until = [DateTime]::UtcNow.AddSeconds(60)
    $waiting = $false
    do {
        $os = docker.exe info --format '{{.OSType}}' 2>$null
        if ($LASTEXITCODE -eq 0) {
            if ($os -eq 'linux') { return $true }
            Write-Warning 'Switch Docker Desktop to Linux containers.'
            return $false
        }
        if (!$waiting) {
            $desktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
            if (!(Test-Path -LiteralPath $desktop)) { return $false }
            Write-Host 'Waiting for Docker Desktop. Complete any first-launch prompts in Docker.'
            if (!(Get-Process -Name 'Docker Desktop' -ErrorAction SilentlyContinue)) {
                Start-Process -FilePath $desktop
            }
            $waiting = $true
        }
        Start-Sleep -Seconds 2
    } while ([DateTime]::UtcNow -lt $until)
    Write-Warning 'Docker Desktop is not ready yet.'
    return $false
}

function Start-Simulator {
    Set-Location -LiteralPath $root
    foreach ($file in 'compose.yaml', 'simulator\__main__.py', 'simulator\live.py', 'guide\index.html', 'worlds\north-pole-millbrook.json') {
        if (!(Test-Path -LiteralPath $file)) { throw "Missing $file. Extract the entire ZIP first." }
    }
    $viewer = 0
    $legacy = @{}
    foreach ($candidate in 8081, 18081, 28081, 38081) {
        if (!(Test-FreePort $candidate)) {
            $existing = Get-RunningApi $candidate
            if ($existing -and (Test-Live $candidate)) {
                Write-Host 'Live is already running. Reopening it without changing its state.'
                Open-Viewer $candidate $existing
                return
            }
            if ($existing) { $legacy[$candidate] = $existing }
        } elseif (!$viewer -and (Test-FreePort ($candidate + 3))) {
            $viewer = $candidate
        }
    }
    $native = $null
    $dockerReady = Test-Docker
    if ($dockerReady) {
        $compose = @('compose', '-p', 'open-world-simulator', '-f', 'compose.yaml')
        $running = docker.exe @compose ps --status running -q simulator
        if ($LASTEXITCODE -ne 0) { throw 'Cannot read Compose status. Check Docker Desktop and update Compose.' }
        if ($running) {
            # Only upgrade a verified old simulator in this exact Compose project.
            $published = docker.exe @compose port simulator 8081
            $catalog = docker.exe @compose port simulator 8084
            if ($published -notmatch '^127\.0\.0\.1:(\d+)$' -or
                !$legacy.ContainsKey([int]$Matches[1]) -or
                $catalog -ne "127.0.0.1:$($legacy[[int]$Matches[1]])") {
                throw 'A simulator container is running but could not be verified. Retry shortly or check docker compose logs simulator.'
            }
            $viewer = [int]$Matches[1]
            Write-Host 'Upgrading the old simulator container to Live. Keeping its ports and save volume.'
        } elseif ($legacy.Count -and (Find-Python)) {
            $dockerReady = $false
        }
    }
    if (!$viewer) {
        throw 'No free pair of ports. Close a simulator or release a forward on 8081 and 8084, then retry.'
    }
    $api = $viewer + 3
    if ($viewer -ne 8081) { Write-Host "Using ports $viewer and $api." }
    if ($dockerReady) {
        $env:OWS_VIEWER_PORT = "$viewer"
        $env:OWS_API_PORT = "$api"
        Write-Host 'Starting Docker. The first build may download Python. Saves: Compose volume open-world-simulator_saves.'
        docker.exe @compose up --build -d --wait --wait-timeout 90
        if ($LASTEXITCODE -ne 0) {
            throw 'Compose startup failed. Check the output above and docker compose logs simulator. Check Docker Desktop, internet for the first build and port availability, then retry.'
        }
        Write-Host 'Docker keeps running after this window closes. Stop with docker compose down in this folder.'
    } else {
        $python = Find-Python
        if (!$python) {
            throw 'Start Docker Desktop with Linux containers and Compose, or install Python 3.11+ with the py launcher. Then double-click Start Simulator again.'
        }
        $data = Join-Path $env:LOCALAPPDATA 'OpenWorldSimulator'
        [IO.Directory]::CreateDirectory($data) | Out-Null
        $db = Join-Path $data 'worlds.sqlite3'
        if ($legacy.Count) { Write-Host 'Leaving the old viewer running. Use the new Live URL below.' }
        Write-Host "Using native Python with its own save: $db"
        Write-Host 'Keep this window open. Press Ctrl+C here to stop.'
        $arguments = $python.Prefix + @('-m', 'simulator', '--db', "`"$db`"", 'start',
                                       '--port', $api, '--viewer-port', $viewer)
        # Start-Process treats brackets in -WorkingDirectory as wildcards.
        $info = [Diagnostics.ProcessStartInfo]::new($python.Path, ($arguments -join ' '))
        $info.WorkingDirectory = $root
        $info.UseShellExecute = $false
        $native = [Diagnostics.Process]::Start($info)
    }

    $until = [DateTime]::UtcNow.AddSeconds(30)
    do {
        if ($native -and $native.HasExited) {
            throw 'Python exited. Check its message above for a port, permissions or saved-world version error. Your existing save was not reset.'
        }
        if ((Get-RunningApi $viewer) -eq $api -and (Test-Live $viewer)) {
            Open-Viewer $viewer $api
            if ($native) { $native.WaitForExit() }
            return
        }
        Start-Sleep -Milliseconds 400
    } while ([DateTime]::UtcNow -lt $until)
    throw "Viewer or API did not become ready on $viewer and $api. Check the messages above, then retry."
}

if ($MyInvocation.InvocationName -ne '.') {
    try {
        Start-Simulator
    } catch {
        Write-Host "Could not start the simulator: $($_.Exception.Message)" -ForegroundColor Red
        exit 1
    }
}
