[CmdletBinding()]
param([Parameter(Mandatory)][string]$ProfilePath, [string]$Hotkey = 'CTRL+ALT+F10',
      [string]$ShortcutDirectory = [Environment]::GetFolderPath('DesktopDirectory'))
$ErrorActionPreference = 'Stop'
$config = (Resolve-Path -LiteralPath $ProfilePath).Path
$launcher = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot 'Start-LocalMM.ps1')).Path
$target = Join-Path (Resolve-Path -LiteralPath $ShortcutDirectory).Path 'LocalMM-RAG.lnk'
$shell = New-Object -ComObject WScript.Shell
$wasPresent = Test-Path -LiteralPath $target
$link = $shell.CreateShortcut($target)
if ($wasPresent -and $link.Arguments -notlike '*Start-LocalMM.ps1*') { throw "A different shortcut already uses $target." }
$link.TargetPath = (Get-Process -Id $PID).Path
$link.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File ""$launcher"" -ProfilePath ""$config"" -ShowErrors"
$link.WorkingDirectory = Split-Path -Parent $config
$link.Description = 'Start the local knowledge assistant and open chat'
$icon = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot 'LocalMM-RAG.ico')).Path
$link.IconLocation = "$icon,0"
$link.Hotkey = $Hotkey
$link.Save()
if (!('LocalMM.ShellNotification' -as [type])) {
    $signature = '[System.Runtime.InteropServices.DllImport("shell32.dll", CharSet=System.Runtime.InteropServices.CharSet.Unicode)] public static extern void SHChangeNotify(int change, uint flags, string item, System.IntPtr unused);'
    Add-Type -Namespace LocalMM -Name ShellNotification -MemberDefinition $signature
}
$change = if ($wasPresent) { 0x2000 } else { 0x2 }
[LocalMM.ShellNotification]::SHChangeNotify($change, 0x1005, $target, [IntPtr]::Zero)
Write-Output $target
