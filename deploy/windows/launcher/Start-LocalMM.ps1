[CmdletBinding()]
param([Parameter(Mandatory)][string]$ProfilePath, [switch]$NoBrowser, [switch]$ShowErrors, [switch]$BackendOnly)

$ErrorActionPreference = 'Stop'
$profileFile = (Resolve-Path -LiteralPath $ProfilePath).Path
$configDir = Split-Path -Parent $profileFile
$config = Get-Content -LiteralPath $profileFile -Raw -Encoding UTF8 | ConvertFrom-Json
function Resolve-ProfileFile([string]$Name) {
    if (![IO.Path]::IsPathRooted($Name)) { $Name = Join-Path $configDir $Name }
    return (Resolve-Path -LiteralPath $Name).Path
}
if ($BackendOnly) {
    $entry = Resolve-ProfileFile $config.backendScript
    $params = @{}
    foreach ($arg in $config.backendArguments.PSObject.Properties) { $params[$arg.Name] = $arg.Value }
    & $entry @params
    exit
}

$timeout = if ($config.waitSeconds) { [int]$config.waitSeconds } else { 240 }
$logDir = Join-Path $configDir 'launcher-logs'
[void][IO.Directory]::CreateDirectory($logDir)
$logFile = Join-Path $logDir ('start-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + "-$PID.log")
function Write-Stage([string]$Message) {
    $line = (Get-Date -Format 'HH:mm:ss') + ' ' + $Message
    Add-Content -LiteralPath $logFile -Value $line -Encoding UTF8
    Write-Host $line
}
function Local-Url([string]$Address) {
    $uri = [uri]$Address
    if (!$uri.IsAbsoluteUri -or !$uri.IsLoopback -or $uri.Scheme -notin @('http','https') -or $uri.UserInfo) {
        throw 'Expected a local HTTP URL in the launcher profile.'
    }
    return $uri
}

Add-Type -AssemblyName System.Net.Http
$handler = New-Object System.Net.Http.HttpClientHandler
$handler.UseProxy = $false
$handler.AllowAutoRedirect = $false
$http = New-Object System.Net.Http.HttpClient($handler)
$http.Timeout = [TimeSpan]::FromSeconds(4)
function Read-Local([uri]$Address, [int]$Redirects = 0) {
    try {
        $response = $http.GetAsync($Address).GetAwaiter().GetResult()
        try {
            if ($Redirects -gt 0 -and [int]$response.StatusCode -in 301,302,303,307,308 -and $response.Headers.Location) {
                $next = [uri]::new($Address, $response.Headers.Location)
                if ($next.Authority -eq $Address.Authority -and $next.Scheme -eq $Address.Scheme) {
                    return (Read-Local $next ($Redirects - 1))
                }
            }
            if ($response.IsSuccessStatusCode) { return $response.Content.ReadAsStringAsync().GetAwaiter().GetResult() }
        } finally { $response.Dispose() }
    } catch { return $null }
}
function Wait-Until([scriptblock]$Probe, [string]$Label) {
    $until = [DateTime]::UtcNow.AddSeconds($timeout)
    do {
        if (& $Probe) { return }
        Start-Sleep -Seconds 1
    } while ([DateTime]::UtcNow -lt $until)
    throw "$Label did not become ready in $timeout seconds."
}
function Backend-Ready {
    $body = Read-Local $backendHealth
    if (!$body) { return $false }
    $state = $body | ConvertFrom-Json
    if ($null -eq $state.is_busy -or !$state.status) { throw 'Unexpected service on the backend health URL.' }
    if ($state.status -eq 'runtime_exit_unconfirmed') { throw 'Previous inference exit is unconfirmed. Check the backend health log.' }
    return ($state.status -in @('ready','busy') -or $state.is_busy -eq $true)
}

$mutex = $null
$locked = $false
try {
    $chat = Local-Url $config.chatUrl
    $backendHealth = Local-Url $config.backendHealth
    $probes = @($config.readyUrls | ForEach-Object { Local-Url $_ })
    $digest = [Security.Cryptography.SHA256]::Create()
    try { $id = [BitConverter]::ToString($digest.ComputeHash([Text.Encoding]::UTF8.GetBytes($profileFile.ToLowerInvariant()))).Replace('-','') }
    finally { $digest.Dispose() }
    $mutex = New-Object System.Threading.Mutex($false, "Local\LocalMM-$id")
    try { $locked = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $locked = $true }
    if (!$locked) { Write-Stage 'Another launch is in progress.'; return }
    $docker = if ($config.dockerCli) { Resolve-ProfileFile $config.dockerCli } else { (Get-Command docker.exe -ErrorAction Stop).Source }
    $contextArgs = @()
    if ($config.dockerContext) { $contextArgs = @('--context',[string]$config.dockerContext) }
    function Docker-Ready {
        try {
            $null = & $docker @contextArgs info --format '{{.ServerVersion}}' 2>$null
            return ($LASTEXITCODE -eq 0)
        } catch { return $false }
    }
    Write-Stage 'Checking Docker Desktop.'
    if (!(Docker-Ready)) {
        $app = if ($config.dockerDesktop) { Resolve-ProfileFile $config.dockerDesktop } else { Resolve-ProfileFile (Join-Path $env:ProgramFiles 'Docker/Docker/Docker Desktop.exe') }
        Start-Process -FilePath $app -WindowStyle Hidden
        Wait-Until { Docker-Ready } 'Docker Desktop'
    }
    $containers = @($config.containers)
    if (!$containers.Count) { throw 'Configure the containers belonging to this installation.' }
    foreach ($name in $containers) {
        if ($name -notmatch '^[a-zA-Z0-9][a-zA-Z0-9_.-]*$') { throw 'Invalid container name in the profile.' }
        $state = & $docker @contextArgs inspect --type container --format '{{.State.Status}}' $name 2>$null
        if ($LASTEXITCODE -ne 0) { throw "Missing container $name. Complete the installation first." }
        if ($state -notin @('running','restarting')) {
            Write-Stage "Starting $name."
            $null = & $docker @contextArgs start $name
            if ($LASTEXITCODE -ne 0) { throw "Could not start $name." }
        }
    }
    foreach ($url in $probes) {
        Write-Stage ("Waiting for " + $url.GetLeftPart('Authority') + $url.AbsolutePath)
        Wait-Until { $null -ne (Read-Local $url) } $url.AbsolutePath
    }
    if (!(Backend-Ready)) {
        $socket = New-Object Net.Sockets.TcpClient
        try {
            try { $socket.Connect($backendHealth.Host, $backendHealth.Port) } catch [Net.Sockets.SocketException] {}
            $occupied = $socket.Connected
        } finally { $socket.Dispose() }
        if (!$occupied) {
            $null = Resolve-ProfileFile $config.backendScript
            $stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
            Write-Stage 'Starting the configured backend.'
            $child = @{
                FilePath = (Get-Process -Id $PID).Path
                ArgumentList = "-NoProfile -ExecutionPolicy RemoteSigned -File ""$PSCommandPath"" -ProfilePath ""$profileFile"" -BackendOnly"
                WorkingDirectory = $configDir
                WindowStyle = 'Hidden'
                RedirectStandardOutput = Join-Path $logDir "backend-$stamp.out.log"
                RedirectStandardError = Join-Path $logDir "backend-$stamp.err.log"
            }
            Start-Process @child
        } else { Write-Stage 'Waiting for the existing backend process.' }
        Wait-Until { Backend-Ready } 'LocalMM backend'
    } else { Write-Stage 'Reusing the running backend.' }
    Wait-Until { $body = Read-Local $chat 6; $body -and $body -match '(?i)<!doctype html|<html' } 'Chat page'
    Write-Stage ("Ready " + $chat.AbsoluteUri)
    if (!$NoBrowser) { Start-Process -FilePath $chat.AbsoluteUri; Write-Stage 'Opened the default browser.' }
} catch {
    Write-Stage ("Launch failed. " + $_.Exception.Message)
    if ($ShowErrors) {
        Add-Type -AssemblyName System.Windows.Forms
        [void][Windows.Forms.MessageBox]::Show(($_.Exception.Message + [Environment]::NewLine + $logFile),'LocalMM-RAG')
    }
    throw
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    if ($mutex) { $mutex.Dispose() }
    $http.Dispose()
}
