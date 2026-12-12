# Optional and separate from launch: never install or expose an Ollama server.
$ErrorActionPreference = 'Stop'

function Get-OllamaInfo($Path) {
    $request = [Net.WebRequest]::Create("http://127.0.0.1:11434/api/$Path")
    $request.Proxy = $null
    $request.AllowAutoRedirect = $false
    $request.Timeout = $request.ReadWriteTimeout = 3000
    $response = $request.GetResponse()
    try {
        if ([int]$response.StatusCode -ne 200) { throw 'Local Ollama unavailable.' }
        $reader = [IO.StreamReader]::new($response.GetResponseStream())
        return $reader.ReadToEnd() | ConvertFrom-Json
    } finally {
        $response.Close()
    }
}

function Install-Qwen {
    Write-Host 'Optional: Qwen 3.5 4B for local Live decisions. The simulator also works without it.'
    $command = Get-Command ollama.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (!$command) { throw 'Install Ollama 0.30+ from https://ollama.com/download/windows and open it first.' }
    $version = (Get-OllamaInfo 'version').version
    if ($version -notmatch '^(\d+\.\d+)' -or [version]$Matches[1] -lt [version]'0.30') {
        throw 'Please update Ollama to version 0.30 or newer first.'
    }
    if ((Get-OllamaInfo 'tags').models.name -contains 'qwen3.5:4b') {
        Write-Host 'qwen3.5:4b is already installed. No download needed.'
        return
    }
    $consent = Read-Host 'Download qwen3.5:4b from Ollama now (about 3.3 GB of internet data and disk space)? Type YES to proceed'
    if ($consent -ne 'YES') {
        Write-Host 'Cancelled. Nothing downloaded.'
        return
    }
    $env:OLLAMA_HOST = '127.0.0.1:11434'
    & $command.Source pull qwen3.5:4b
    if ($LASTEXITCODE -ne 0) { throw 'Download failed. Check disk space and internet access, then retry.' }
    Write-Host 'Ready. Open Start Simulator or return to Live. Look for Ollama on the next choice.'
}

if ($MyInvocation.InvocationName -ne '.') {
    try {
        Install-Qwen
    } catch {
        Write-Host $_.Exception.Message -ForegroundColor Red
        Write-Host 'Open Ollama and retry, or run Start Simulator without downloading a model.'
        exit 1
    }
}
