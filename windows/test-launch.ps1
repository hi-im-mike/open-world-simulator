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
        "$readyViewer/replay/0" { return '{"world":"north-pole-millbrook","agent":"juniper"}' }
        "$readyViewer/" { return 'id="scrub"' }
        "$readyApi/worlds" { return '[{"id":"breakwater"},{"id":"north-pole-millbrook"}]' }
        default { return 'Another app' }
    }
}
function Test-Docker { return $docker }
function Find-Python { return $null }
function docker.exe {
    $global:LASTEXITCODE = 0
    $script:commands += ($args -join ' ')
    if ($args -contains 'ps' -and $running) { return 'already-running' }
    if ($args -contains 'up') {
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

$busy = @(8084, 18084, 28084, 38084)
Expect-Error 'No free pair'
$busy = @()
$running = $true
Expect-Error 'container is running'
Assert ($commands.Count -eq 3) 'Tried to replace a running container'
$docker = $false
Expect-Error 'install Python'
Write-Host 'Launcher scenarios passed.'
