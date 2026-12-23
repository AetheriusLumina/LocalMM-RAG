<#
Run the launcher and its shortcut installer against a throwaway local profile.
These checks do not require Docker, model downloads or a browser session.
#>
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$launcherDir = Join-Path $repo 'deploy/windows/launcher'
$start = Join-Path $launcherDir 'Start-LocalMM.ps1'
$installer = Join-Path $launcherDir 'Install-Shortcut.ps1'
$shellPath = (Get-Process -Id $PID).Path
$scratch = Join-Path ([IO.Path]::GetTempPath()) ('localmm-launch-test-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($scratch)
$file = Join-Path $scratch 'profile.json'
$output = Join-Path $scratch 'called.txt'
$fake = Join-Path $scratch 'fake-backend.ps1'
Set-Content -Encoding utf8 -LiteralPath $fake -Value 'param([string]$OutputFile,[string]$Message) [IO.File]::WriteAllText($OutputFile,$Message)'
$profileData = @{
    backendScript='fake-backend.ps1'
    backendArguments=@{OutputFile=$output;Message='参数可以包含空格 and words'}
    chatUrl='http://127.0.0.1:17080/chat'
    backendHealth='http://127.0.0.1:18770/health'
    readyUrls=@()
}
function Save-Profile { $profileData | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $file -Encoding utf8 }
Save-Profile
& $shellPath -NoProfile -File $start -ProfilePath $file -BackendOnly
if ($LASTEXITCODE -ne 0 -or [IO.File]::ReadAllText($output) -ne $profileData.backendArguments.Message) { throw 'Backend argument forwarding failed.' }

$sha = [Security.Cryptography.SHA256]::Create()
try { $profileKey = [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($file.ToLowerInvariant()))).Replace('-','') }
finally { $sha.Dispose() }
$busy = [Threading.Mutex]::new($true,"Local\LocalMM-$profileKey")
try {
    $message = & $shellPath -NoProfile -File $start -ProfilePath $file -NoBrowser
    if ($LASTEXITCODE -ne 0 -or ($message -join ' ') -notmatch 'Another launch is in progress') { throw 'Concurrent launch was not skipped.' }
} finally { $busy.ReleaseMutex(); $busy.Dispose() }

$profileData.chatUrl='https://example.invalid/chat'
Save-Profile
$rejected = & $shellPath -NoProfile -File $start -ProfilePath $file -NoBrowser 2>&1
if ($LASTEXITCODE -eq 0 -or ($rejected -join ' ') -notmatch 'Expected a local HTTP URL') { throw 'Non-local chat address was accepted.' }

$null = & $installer -ProfilePath $file -ShortcutDirectory $scratch
$linkPath = Join-Path $scratch 'LocalMM-RAG.lnk'
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($linkPath)
if (($link.IconLocation -split ',')[0] -ne (Join-Path $launcherDir 'LocalMM-RAG.ico') -or $link.Hotkey -notmatch 'F10') { throw 'Shortcut icon or shortcut key differs.' }
if ($link.TargetPath -ne $shellPath -or !$link.Arguments.Contains($file)) { throw 'Shortcut target or profile differs.' }
Write-Output 'Passed backend arguments, concurrent launch, local URL guard and desktop shortcut checks.'
# The rejected URL deliberately left a nonzero child exit code. Report the test result to CI.
exit 0
