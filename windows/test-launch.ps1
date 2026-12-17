# Run with powershell -NoProfile -File .\windows\test-launch.ps1.
# Stub processes, port checks and HTTP; never touch a running app or a save.
. (Join-Path $PSScriptRoot 'launch.ps1')

function Assert($Condition, $Message) {
    if (!$Condition) { throw $Message }
}
function Test-FreePort($Port) { return $Port -notin $busy }
function Start-Process($FilePath) { $script:opened = $FilePath }
function Read-Local($Path) {
    switch ($Path) {
        "$readyViewer/guide/" { return "Open World Simulator guide href=`"http://127.0.0.1:$readyApi/worlds`"" }
        "$readyViewer/replay/0" { return "{`"world`":`"$world`",`"agent`":`"juniper`"}" }
        "$readyViewer/" { return 'id="scrub"' }
        "$readyViewer/live/status" {
            if (!$legacyOnly) { return '{"protocol":"millbrook-live-1","paused":false}' }
            return 'Not found'
        }
        "$readyApi/worlds" { return '[{"id":"breakwater"},{"id":"living-millbrook"},{"id":"millbrook-atlas"},{"id":"north-pole-millbrook"}]' }
        default { return 'Another app' }
    }
}
function Test-Docker { return $docker }
function Find-Python { return $null }
function docker.exe {
    $global:LASTEXITCODE = 0
    $script:commands += ($args -join ' ')
    if ($args -contains 'ps' -and $running) { return 'already-running' }
    if ($args -contains 'port' -and $verified) { return "127.0.0.1:$($args[-1])" }
    if ($args -contains 'up') {
        $script:legacyOnly = $false
        $script:readyViewer = $env:OWS_VIEWER_PORT
        $script:readyApi = $env:OWS_API_PORT
    }
}
function Expect-Error($Pattern) {
    try {
        Start-Simulator
    } catch {
        if ($_.Exception.Message -match $Pattern) { return }
        throw
    }
    throw "Expected error matching $Pattern"
}

$world = 'north-pole-millbrook'
$busy = @(8081, 18084)
$readyViewer = $readyApi = $null
$docker = $true
$commands = @()
Start-Simulator
Assert ($opened -eq 'http://127.0.0.1:28081/' -and $readyApi -eq 28084) 'Did not skip both busy pairs'
Assert ($commands.Count -eq 2 -and $commands[1] -match 'up --build -d --wait') 'Expected Compose readiness check'

$busy = @(28081)
$opened = $null
Start-Simulator
Assert ($opened -eq 'http://127.0.0.1:28081/' -and $commands.Count -eq 2) 'Did not reuse alternate pair'

$busy = @(8081)
$readyViewer = 8081
$readyApi = 8080
Start-Simulator
Assert ($opened -eq 'http://127.0.0.1:8081/' -and $commands.Count -eq 2) 'Did not reuse native instance'

$world = 'living-millbrook'
$opened = $null
Start-Simulator
Assert ($opened -eq 'http://127.0.0.1:8081/' -and $commands.Count -eq 2) 'Did not reuse a Living Millbrook instance'
$world = 'millbrook-atlas'
$opened = $null
Start-Simulator
Assert ($opened -eq 'http://127.0.0.1:8081/' -and $commands.Count -eq 2) 'Did not reuse a Millbrook Atlas instance'
$world = 'north-pole-millbrook'

$busy = @(8084, 18084, 28084, 38084)
Expect-Error 'No free pair'
$busy = @()
$running = $true
Expect-Error 'container is running'
Assert (@($commands -match 'up --build').Count -eq 1 -and $commands[-1] -match 'port simulator 8084') 'Tried to replace an unknown container'
$verified = $legacyOnly = $true
$busy = @(8081, 8084)
$readyApi = 8084
Start-Simulator
Assert ($opened -eq 'http://127.0.0.1:8081/' -and !$legacyOnly -and $commands[-1] -match 'up --build') 'Old Compose upgrade failed'
$busy = @()
$docker = $false
Expect-Error 'install Python'
Write-Host 'Launcher scenarios passed.'
